import { call, json, type Asset } from './api'
type Target = 'video-creation' | 'product-video-pro'
let pending:
  { token: string; target: Target; scope: string; expires: number; assets: Asset[] } | undefined
export function holdImages(scope: string | undefined, target: Target, assets: Asset[]) {
  if (!scope) throw Error('请重新加载工作空间')
  const token = crypto.randomUUID()
  pending = { scope, token, target, assets, expires: Date.now() + 300000 }
  return token
}
export function takeImages(scope: string | undefined, target: string, token: unknown): Asset[] {
  if (!pending || pending.scope !== scope || pending.target !== target || pending.token !== token)
    return []
  const data = pending
  pending = undefined
  return data.expires > Date.now() ? data.assets : []
}
export function canAnimate(image: { width: number; height: number }) {
  const a = Math.min(image.width, image.height),
    b = Math.max(image.width, image.height)
  return a >= 240 && b <= 8000 && b <= 8 * a
}
export function saveResults(source: 'visual' | 'studio', jobId: string, ids: string[]) {
  return call<Asset[]>('/visual/save-assets', json({ source, job_id: jobId, ids }))
}
