import type { PlanRequest, Estimate, Profile } from './plan'
import type { Brand, Settings, Create } from './editor'
export type Asset = {
  id: string
  name: string
  width: number
  height: number
  url: string
  created_at: string
}
export type Preset<T> = { id: string; name: string; official: boolean; favorite: boolean; config: T }
export type Output = {
  id: string
  kind: string
  url: string
  width: number
  height: number
  module?: string
}
export type Job = {
  id: string
  created_at: string
  status: 'queued' | 'running' | 'succeeded' | 'failed'
  outputs: Output[]
  error: string | null
  total: number
  config: Create
}
export type Page<T> = { items: T[]; total: number }
export type Capabilities = {
  draft_scope: string
  cloud: boolean
  ai_write: boolean
  profiles: Profile[]
}
export const prefix = '/api/media/v1'
export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
  ) {
    super(message)
  }
}
export async function call<T>(path: string, init: RequestInit = {}, blob = false): Promise<T> {
  const controller = new AbortController()
  const timeout = setTimeout(() => controller.abort(), blob ? 180000 : 90000)
  try {
    const res = await fetch(prefix + path, {
      ...init,
      signal: controller.signal,
      credentials: 'same-origin',
    })
    if (!res.ok) {
      const detail = (await res.json().catch(() => null))?.detail
      const reason = Array.isArray(detail)
        ? detail.map((d) => d.msg).join('，')
        : typeof detail === 'string'
          ? detail
          : ''
      throw new ApiError(reason || '请求未完成（' + res.status + '）', res.status)
    }
    if (res.status === 204) return undefined as T
    if (blob) return (await res.blob()) as T
    const text = await res.text()
    return text ? JSON.parse(text) : (undefined as T)
  } catch (e) {
    if (e instanceof ApiError) throw e
    throw new ApiError(
      controller.signal.aborted ? '请求超时，请查看创作记录后重试' : '连接服务失败，请检查后端是否启动',
      0,
    )
  } finally {
    clearTimeout(timeout)
  }
}
export const json = (body: unknown, method = 'POST', key?: string, revision?: number): RequestInit => ({
  method,
  body: JSON.stringify(body),
  headers: {
    'Content-Type': 'application/json',
    ...(key ? { 'Idempotency-Key': key } : {}),
    ...(revision !== undefined ? { 'X-Dispatch-Revision': String(revision) } : {}),
  },
})
function library<T>(name: string) {
  return {
    list: () => call<Preset<T>[]>(name),
    save: (title: string, config: T, id?: string) =>
      call<Preset<T>>(id ? name + '/' + id : name, json({ name: title, config }, id ? 'PUT' : 'POST')),
    remove: (id: string) => call<void>(name + '/' + id, { method: 'DELETE' }),
  }
}
export const api = {
  plan: (input: PlanRequest) => call<Estimate>('/plans', json(input)),
  capabilities: () => call<Capabilities>('/capabilities'),
  assets: (q: string, offset: number) =>
    call<Page<Asset>>('/assets?' + new URLSearchParams({ q, offset: String(offset), limit: '24' })),
  asset: (id: string) => call<Asset>('/assets/' + encodeURIComponent(id)),
  removeAsset: (id: string) => call<void>('/assets/' + encodeURIComponent(id), { method: 'DELETE' }),
  upload: (file: File) => {
    const body = new FormData()
    body.set('file', file)
    return call<Asset>('/assets', { method: 'POST', body })
  },
  styles: library<Brand>('/styles'),
  templates: library<Settings>('/templates'),
  favorite: (id: string, favorite: boolean) =>
    call<Preset<Settings>>('/templates/' + id + '/favorite', json({ favorite }, 'PATCH')),
  assist: (s: Pick<Create, 'asset_ids' | 'description'>, use_cloud: boolean, provider_id?: string) =>
    call<{ text: string }>(
      '/assist',
      json({ use_cloud, provider_id, asset_ids: s.asset_ids, description: s.description }),
    ),
  create: (data: Create, key: string, revision?: number) =>
    call<Job>('/creations', json(data, 'POST', key, revision)),
  job: (id: string) => call<Job>('/creations/' + encodeURIComponent(id)),
  jobs: (params: Record<string, string>) => call<Page<Job>>('/creations?' + new URLSearchParams(params)),
  zip: (ids: string[]) => call<Blob>('/downloads', json({ ids }), true),
}
export const reason = (error: unknown) =>
  error instanceof Error ? error.message : '操作失败，请稍后重试'
export function saveBlob(blob: Blob, name: string) {
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = name
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 30000)
}
export function dateLabel(value: string) {
  return new Date(value).toLocaleString('zh-CN', { timeZone: 'Asia/Shanghai', hour12: false })
}
export const statuses = { queued: '排队中', running: '生成中', succeeded: '已完成', failed: '生成失败' }
