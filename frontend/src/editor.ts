import { z } from 'zod'

export const kinds = {
  white: '白底图',
  scene: '场景图',
  feature: '功能图',
  comparison: '对比图',
  size: '尺寸图',
  detail: '细节图',
}
export type Kind = keyof typeof kinds
export const ratios = ['1:1', '2:3', '3:2', '3:4', '4:3', '4:5', '5:4', '9:16', '16:9', '21:9'] as const
export const modules = [
  '首屏海报',
  '解决方案',
  '核心优势',
  '规格参数',
  '产品细节',
  '工艺结构',
  '使用场景',
  '品牌理念',
]
export const types = { normal: '普通 A+', premium: '高级 A+', mobile: '手机 A+' }
export const modes = { new: '新版单图', old: '旧版单图', long: '长图' }
export type AType = keyof typeof types
const quantity = z.number().int().min(1).max(4)
export const settingsSchema = z.object({
  counts: z.partialRecord(z.enum(Object.keys(kinds) as Kind[]), quantity),
  ratio: z.enum(ratios),
  quality: z.enum(['1K', '2K', '4K']),
  layouts: z.record(z.string(), z.string()),
  aplus: z.object({
    mode: z.enum(['new', 'old', 'long']),
    types: z.array(z.enum(['normal', 'premium', 'mobile'])),
    modules: z.array(z.string()),
    counts: z.record(z.string(), quantity),
  }),
})
export const brandSchema = z.object({
  color: z.string().regex(/^(auto|#[\da-fA-F]{6})$/),
  font: z.string(),
  platform: z.string(),
  country: z.string(),
  language: z.string(),
  notes: z.string().max(500),
})
const creation = z.object({
  asset_ids: z.array(z.string()).max(9),
  description: z.string(),
  model: z.enum(['local', 'cloud']),
  provider_id: z
    .string()
    .regex(/^[0-9a-f]{32}$/)
    .optional(),
  brand: brandSchema,
  settings: settingsSchema,
  dimensions: z.string(),
})
export type Brand = z.infer<typeof brandSchema>
export type Settings = z.infer<typeof settingsSchema>
export type Create = z.infer<typeof creation>
export type Aplus = Settings['aplus']
export function fresh(): Create {
  return {
    asset_ids: [],
    description: '',
    model: 'local',
    dimensions: '',
    brand: {
      color: 'auto',
      font: '智能字体',
      platform: 'Amazon',
      country: '美国',
      language: '英语',
      notes: '',
    },
    settings: {
      counts: { scene: 1 },
      ratio: '1:1',
      quality: '2K',
      layouts: {},
      aplus: { mode: 'new', types: [], modules: [], counts: {} },
    },
  }
}
export function hydrate(raw: string | null): Create {
  try {
    const obj = JSON.parse(raw || 'null')
    if (obj?.version === 1) return creation.parse(obj.data)
  } catch {
    /* Corrupt or previous format */
  }
  return fresh()
}
export function countOutputs(s: Settings) {
  const a = s.aplus
  return (
    Object.values(s.counts).reduce<number>((n, x) => n + (x || 0), 0) +
    a.types.reduce((n, t) => n + (a.mode === 'new' ? a.modules.length : (a.counts[t] ?? 1)), 0)
  )
}
export function changeAType(a: Aplus, t: AType) {
  if (t === 'mobile' && !a.types.includes('premium')) return
  if (a.types.includes(t)) {
    a.types = a.types.filter((x) => x !== t && !(t === 'premium' && x === 'mobile'))
    delete a.counts[t]
    if (t === 'premium') delete a.counts.mobile
  } else {
    a.types.push(t)
    if (a.mode !== 'new') a.counts[t] = 1
    else if (!a.modules.length) a.modules = ['首屏海报']
  }
  if (!a.types.length) a.modules = []
}
// Match the entire decimal run so mixed or unsupported digits cannot become a partial reference.
const reference = /@图(\p{Nd}+)/gu
function referenceIndex(digits: string) {
  return /^[1-9１-９]$/.test(digits) ? Number(digits.normalize('NFKC')) - 1 : -1
}
export function normalizeRefs(s: Create): Create {
  const description = s.description.replace(reference, (token, digits) => {
    const i = referenceIndex(digits)
    return i < 0 ? token : '@图' + (i + 1)
  })
  return { ...s, description }
}
export function relinkReferences(text: string, before: string[], after: string[]) {
  return text.replace(reference, (token, digits) => {
    const index = referenceIndex(digits)
    if (index < 0) return token
    const i = after.indexOf(before[index])
    return i < 0 ? '@已移除' : '@图' + (i + 1)
  })
}
export function invalidReferences(text: string, ids: string[]) {
  return (
    text.includes('@已移除') || [...text.matchAll(reference)].some((m) => !ids[referenceIndex(m[1])])
  )
}
function updateRefs(s: Create, before: string[]) {
  s.description = relinkReferences(s.description, before, s.asset_ids)
}
export function reorder(s: Create, from: number, to: number) {
  if (!s.asset_ids[from] || !s.asset_ids[to] || from === to) return
  const before = [...s.asset_ids]
  s.asset_ids.splice(to, 0, ...s.asset_ids.splice(from, 1))
  updateRefs(s, before)
}
export function removeAt(s: Create, i: number) {
  if (!s.asset_ids[i]) return
  const before = [...s.asset_ids]
  s.asset_ids.splice(i, 1)
  updateRefs(s, before)
}
export function validation(s: Create) {
  const a = s.settings.aplus
  if (!s.asset_ids.length) return '请上传产品图片或从资源池选择'
  if (s.description.length > 2600) return '产品信息不能超过 2600 字'
  if (invalidReferences(s.description, s.asset_ids)) return '图片引用失效，请修改产品信息中的 @ 标记'
  if (s.settings.counts.size && !s.dimensions.trim()) return '请填写商品尺寸'
  if (s.settings.counts.comparison && !s.description.trim())
    return '请在产品信息中填写对比依据，或取消对比图'
  if (a.types.length && a.mode === 'new' && !a.modules.length) return '请选择至少一个 A+ 内容模块'
  const total = countOutputs(s.settings)
  if (!total) return '请至少选择一种图片或 A+ 类型'
  if (total > 48) return '单次最多生成 48 张图片'
  return ''
}
// Server field order can differ from Vue form state. Preserve array order for @ references.
export function fingerprint(v: Create) {
  return JSON.stringify(normalizeRefs(v), (_, item) =>
    item && typeof item === 'object' && !Array.isArray(item)
      ? Object.fromEntries(
          Object.keys(item)
            .sort()
            .map((k) => [k, item[k]]),
        )
      : item,
  )
}
export const clone = <T>(v: T): T => JSON.parse(JSON.stringify(v))
