import { api, call, json, prefix, type Page } from './api'
import type { Create, Brand, Kind } from './editor'
import { draftItem, type Estimate, type PlanRequest, type Profile } from './plan'

export type Product = PlanRequest['items'][number] & { name: string }
export type Options = {
  title: string
  model: string
  music: boolean
  variants: number
  videoId?: string
  authorizeVideo?: boolean
  videoPrompt?: string
  counts: Partial<Record<Kind, number>>
  brand: Brand
}
export type Report = {
  rows: number
  items: Product[]
  errors: { row: number; sku: string; reason: string }[]
}
export type MediaQuote = {
  currency: string
  upper_minor: number | null
  remaining_minor: number | null
  video_calls: number
  image_calls: number
  max_attempts: number
  error: string
  revision: number
  destinations: {
    kind: 'image' | 'video'
    name: string
    model: string
    url: string
    fallback: boolean
    price_minor: number
  }[]
}
export type Quote = Estimate & {
  quote?: MediaQuote | null
  cloud_calls: number
  sku_count: number
  sku_targets: number
  executable: boolean
}
export const states = {
  queued: '排队中',
  running: '生产中',
  paused: '已暂停',
  cancelled: '已取消',
  succeeded: '已完成',
  partial: '部分完成',
  failed: '生成失败',
}
export type Batch = {
  quote?: MediaQuote | null
  id: string
  title: string
  model: string
  status: keyof typeof states
  created_at: string
  completed: number
  total: number
  failed: number
  images: number
  videos: number
  cloud_calls: number
  profiles: string[]
  sku_count: number
  targets: number
}
export type FileInfo = {
  id: string
  url: string
  sku: string
  name: string
  market: string
  locale: string
  profile: string
  kind: 'image' | 'video'
  type: string
  index: number
  width: number
  height: number
  filename: string
  duration_sec: number | null
}
export type Failure = {
  id: string
  position: number
  sku: string
  market: string
  locale: string
  error: string
  cover_asset_id: string | null
}
export const placements: Record<string, string> = {
  tt_photo: 'TikTok 图文',
  tt_video: 'TikTok 视频',
  ig_carousel: 'Instagram 轮播',
  ig_reels: 'Instagram Reels',
  fb_feed: 'Facebook 动态',
  fb_reels: 'Facebook Reels',
}
export function bindingsFor(files: File[]) {
  const seen = new Set<string>()
  for (const file of files) {
    if (seen.has(file.name)) throw new Error('存在重名文件，请修改名称后重新选择')
    if (!/\.(jpe?g|png|webp)$/i.test(file.name) || file.size > 10 * 1024 * 1024)
      throw new Error(file.name + ' 格式不支持或大于 10 MiB')
    seen.add(file.name)
  }
  return files
}
export function createLine(d: Create, sku: string): Product {
  const name = d.description
    .replace(/@图[0-9０-９]+/g, '')
    .trim()
    .split(/[。\n，]/)[0]
    .slice(0, 80)
  return { ...draftItem(d, sku), name: name || sku }
}
export function totals(items: Product[], profiles: Profile[], opt: Options) {
  const targets = items.reduce((n, p) => n + p.targets.length, 0)
  const pictures = profiles.filter((p) => p.kind === 'image').length
  const count = Object.values(opt.counts).reduce((n, v) => n + (v || 0), 0)
  return {
    targets,
    images: targets * pictures * count,
    videos: targets * (profiles.length - pictures) * opt.variants,
  }
}
export function makeInput(items: Product[], profiles: Profile[], opt: Options) {
  if (!items.length) throw new Error('请先导入商品')
  if (!profiles.length) throw new Error('请至少选择一个版位')
  if (!opt.title.trim()) throw new Error('请填写批次名称')
  const hasImages = profiles.some((p) => p.kind === 'image')
  const video = profiles.find((p) => p.kind === 'video')
  const aiVideo = !!(video && opt.videoId)
  if (aiVideo && !opt.authorizeVideo) throw new Error('请先确认视频模型的外发授权和费用')
  const model = aiVideo && !hasImages ? 'local' : opt.model
  if (hasImages && !Object.values(opt.counts).some(Boolean)) throw new Error('请至少选择一个图片图种')
  return {
    items,
    brand_version: 'studio.v2',
    template_version: 'batch.v2',
    image_counts: hasImages ? opt.counts : {},
    video: video
      ? {
          variants: opt.variants,
          duration_sec: video.duration_sec,
          generated_clip_sec: aiVideo ? video.duration_sec : 0,
          ...(aiVideo
            ? { provider_id: opt.videoId, authorize_cloud: true, prompt: opt.videoPrompt?.trim() || '' }
            : {}),
        }
      : undefined,
    profiles: profiles.map((p) => p.id),
    purpose: 'organic_export',
    production: {
      title: opt.title.trim(),
      music: opt.music,
      brand: opt.brand,
      model: model === 'local' ? 'local' : 'cloud',
      provider_id: ['local', 'cloud'].includes(model) ? undefined : model,
    },
  }
}
export async function importRows(file: File, bindings: Record<string, string>) {
  const data = new FormData()
  data.set('file', file)
  data.set('bindings', JSON.stringify(bindings))
  return call<Report>('/imports', { method: 'POST', body: data })
}
export async function uploadSet(files: File[], known: Map<File, string>, progress: (n: number) => void) {
  const remaining = [...files]
  let count = 0
  const failures: string[] = []
  async function next() {
    while (remaining.length && !failures.length) {
      const f = remaining.shift()!
      try {
        if (!known.has(f)) known.set(f, (await api.upload(f)).id)
        progress(++count)
      } catch (e) {
        failures.push(f.name + ' ' + (e instanceof Error ? e.message : '上传失败'))
      }
    }
  }
  await Promise.all(Array.from({ length: 3 }, next))
  if (failures.length) throw new Error(failures.join('，'))
  return Object.fromEntries(files.map((f) => [f.name, known.get(f)!]))
}
export const batches = {
  preview: (input: ReturnType<typeof makeInput>) => call<Quote>('/plans', json(input)),
  launch: (p: Quote) =>
    call<Batch>(
      '/batches',
      json(
        { plan_id: p.plan_id, hash: p.hash, confirm: true, confirmed_calls: p.cloud_calls },
        'POST',
        'batch-' + p.plan_id,
      ),
    ),
  list: (offset: number) => call<Page<Batch>>('/batches?limit=12&offset=' + offset),
  get: (id: string) => call<Batch>('/batches/' + id),
  files: (id: string, offset: number) =>
    call<Page<FileInfo>>('/batches/' + id + '/files?limit=12&offset=' + offset),
  failures: (id: string, offset: number) =>
    call<Page<Failure>>('/batches/' + id + '/items?failed=true&limit=12&offset=' + offset),
  control: (id: string, action: 'pause' | 'resume' | 'cancel') =>
    call<Batch>('/batches/' + id + '/' + action, { method: 'POST' }),
  archive: (id: string, offset: number, limit: number) =>
    prefix + '/batches/' + id + '/archive?limit=' + limit + '&offset=' + offset,
}
