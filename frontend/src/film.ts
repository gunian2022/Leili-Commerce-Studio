import { call, json, type Job, type Page } from './api'

export type FilmSource = {
  id: string
  name: string
  width: number
  height: number
  seconds: number
  size: number
  audio: boolean
  url: string
}
export type Motion = {
  name: string
  images: number
  minimum: number
  maximum: number
  sounds: number
  seconds: number
}
export type FilmOptions = {
  version: number
  models: Record<string, Motion>
  cloud: { url: string; model: string }
}
export type FilmRecipe = {
  provider_id?: string | null
  remote_mode?: 'create' | 'edit' | 'extend'
  authorize_cloud?: boolean
  tool: string
  version: number
  images: string[]
  clips: string[]
  sounds: string[]
  name: string
  facts: string
  script: string
  shots: string[]
  platform: string
  market: string
  audience: string
  source: string
  rights: boolean
  retain: boolean
  ratio: string
  quality: number
  duration: number
  audio: boolean
  captions: boolean
  effect: string
  model: string
  start: number
  end: number
  speed: number
}
export type FilmJob = {
  id: string
  status: Job['status']
  config: FilmRecipe
  sources: FilmSource[]
  width: number
  height: number
  seconds: number
  cuts: number[]
  url: string | null
  error: string | null
  created_at: string
}

export const tools: Record<string, string> = {
  'video-creation': '视频创作',
  'product-video-pro': '磊励汇影',
  'video-replica': '视频复刻',
  'video-editing': '视频编辑',
  'video-merge': '视频拼接',
  history: '视频记录',
}
export const ratios = ['9:16', '16:9', '1:1', '3:4', '4:3', '21:9']

export function applyPrompt(recipe: FilmRecipe, prompt: unknown) {
  if (
    recipe.tool === 'video-creation' &&
    typeof prompt === 'string' &&
    !recipe.facts &&
    !recipe.script
  ) {
    recipe.facts = prompt.trim().slice(0, 5000)
  }
}

export function takePrompt(
  storage: Pick<Storage, 'getItem' | 'removeItem'>,
  scope: string | undefined,
  token: unknown,
  path: string,
): string {
  if (
    !scope ||
    typeof token !== 'string' ||
    !/^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i.test(token) ||
    path !== '/create/video-creation'
  )
    return ''
  const key = 'leili:agent:' + scope + ':' + token
  try {
    const data = JSON.parse(storage.getItem(key) || 'null')
    storage.removeItem(key)
    const now = Date.now()
    return data?.path === path &&
      Number.isFinite(data.expires) &&
      data.expires > now &&
      data.expires <= now + 300000 &&
      typeof data.prompt === 'string'
      ? data.prompt
      : ''
  } catch {
    return ''
  }
}

export function cloudRecipe(recipe: FilmRecipe): FilmRecipe {
  return {
    ...recipe,
    model: 'studio',
    start: 0,
    end: 0,
    speed: 1,
    effect: 'normal',
    audio: true,
    captions: false,
    shots: [],
    sounds: [],
    platform: '',
    ratio: recipe.tool === 'video-editing' ? 'auto' : recipe.ratio,
  }
}

export function initialRecipe(tool: string): FilmRecipe {
  return {
    tool,
    version: 0,
    model: 'studio',
    ratio: tool === 'video-creation' || tool === 'product-video-pro' ? '9:16' : 'auto',
    quality: 720,
    duration: tool === 'product-video-pro' ? 30 : 15,
    images: [],
    clips: [],
    sounds: [],
    name: '',
    facts: '',
    script: '',
    shots: [],
    source: '',
    platform: '',
    market: '',
    audience: '',
    rights: false,
    retain: true,
    audio: true,
    captions: tool !== 'video-merge',
    effect: 'normal',
    start: 0,
    end: 0,
    speed: 1,
  }
}

export function moveItem<T>(items: T[], from: number, to: number) {
  if (from < 0 || to < 0 || to >= items.length || from >= items.length) return
  items.splice(to, 0, items.splice(from, 1)[0])
}

export function shape(ratio: string, clips: { width: number; height: number }[]) {
  if (ratio !== 'auto') return ratio
  if (!clips.length) return '跟随首段'
  const { width, height } = clips[0]
  let a = width,
    b = height
  while (b) [a, b] = [b, a % b]
  return width / a + ':' + height / a
}

export function makeShots(name: string, facts: string) {
  return [name, ...facts.split(/[。！？\n]+/)]
    .flatMap((t) => t.trim().match(/.{1,72}/gu) || [])
    .slice(0, 24)
}

export function exportRatios(
  ratio: string,
  clips: { width: number; height: number }[],
  extra: string[],
) {
  const selected = shape(ratio, clips)
  return [ratio, ...new Set(extra.filter((r) => r !== selected && ratios.includes(r)))]
}

export const films = {
  options: () => call<FilmOptions>('/films/capabilities'),
  upload: (file: File) => {
    const body = new FormData()
    body.set('file', file)
    return call<FilmSource>('/films/upload', { method: 'POST', body })
  },
  list: (tool: string, offset: number) =>
    call<Page<FilmJob>>(
      '/films?offset=' +
        offset +
        '&limit=8' +
        (tool === 'history' ? '' : '&tool=' + encodeURIComponent(tool)),
    ),
  submit: (config: FilmRecipe, key: string, revision?: number) =>
    call<FilmJob>('/films', json(config, 'POST', key, revision)),
}
