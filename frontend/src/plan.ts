import type { Create, Kind } from './editor'
export const langs: Record<string, string> = {
  美国: '英语',
  日本: '日语',
  中国: '简体中文',
  英国: '英语',
  印度尼西亚: '印尼语',
  泰国: '泰语',
  越南: '越南语',
  马来西亚: '马来语',
  菲律宾: '菲律宾语',
  沙特阿拉伯: '阿拉伯语',
  新加坡: '英语',
  西班牙: '西班牙语',
  爱尔兰: '英语',
  巴西: '葡萄牙语',
  墨西哥: '西班牙语',
  韩国: '韩语',
  澳大利亚: '英语',
  法国: '法语',
  德国: '德语',
  意大利: '意大利语',
  阿联酋: '阿拉伯语',
  土耳其: '土耳其语',
  埃及: '阿拉伯语',
  哥伦比亚: '西班牙语',
  阿根廷: '西班牙语',
  智利: '西班牙语',
  秘鲁: '西班牙语',
  南非: '英语',
  巴基斯坦: '乌尔都语',
  尼日利亚: '英语',
  孟加拉国: '孟加拉语',
}
const markets: Record<string, string> = {
  美国: 'US',
  日本: 'JP',
  中国: 'CN',
  英国: 'GB',
  印度尼西亚: 'ID',
  泰国: 'TH',
  越南: 'VN',
  马来西亚: 'MY',
  菲律宾: 'PH',
  沙特阿拉伯: 'SA',
  新加坡: 'SG',
  西班牙: 'ES',
  爱尔兰: 'IE',
  巴西: 'BR',
  墨西哥: 'MX',
  韩国: 'KR',
  澳大利亚: 'AU',
  法国: 'FR',
  德国: 'DE',
  意大利: 'IT',
  阿联酋: 'AE',
  土耳其: 'TR',
  埃及: 'EG',
  哥伦比亚: 'CO',
  阿根廷: 'AR',
  智利: 'CL',
  秘鲁: 'PE',
  南非: 'ZA',
  巴基斯坦: 'PK',
  尼日利亚: 'NG',
  孟加拉国: 'BD',
}
const languages: Record<string, string> = {
  英语: 'en',
  日语: 'ja',
  简体中文: 'zh-Hans',
  印尼语: 'id',
  泰语: 'th',
  越南语: 'vi',
  马来语: 'ms',
  菲律宾语: 'fil',
  阿拉伯语: 'ar',
  西班牙语: 'es',
  葡萄牙语: 'pt',
  韩语: 'ko',
  法语: 'fr',
  德语: 'de',
  意大利语: 'it',
  土耳其语: 'tr',
  乌尔都语: 'ur',
  孟加拉语: 'bn',
}
export type Profile = {
  id: string
  platform: string
  placement: string
  kind: 'image' | 'video'
  width: number
  height: number
  duration_sec?: number
}
export type PlanRequest = {
  items: {
    product_version: string
    ordered_assets: string[]
    facts: string
    dimensions: string
    targets: { market: string; locale: string }[]
  }[]
  brand_version: string
  template_version: string
  image_counts: Partial<Record<Kind, number>>
  video?: { variants: number; duration_sec: number; generated_clip_sec: number }
  profiles: string[]
  purpose: 'organic_export'
}
export type Estimate = {
  plan_id: string
  hash: string
  images: number
  videos: number
  by_profile: Record<string, number>
  blocked: { row: number; kind: string; reason: string }[]
}

export function draftItem(d: Create, sku: string): PlanRequest['items'][number] {
  if (!d.asset_ids.length) throw new Error('请先添加产品图')
  const market = markets[d.brand.country],
    locale = languages[d.brand.language]
  if (!market || !locale) throw new Error('请在品牌风格中重新选择地区和画面语种')
  return {
    product_version: sku,
    ordered_assets: [...d.asset_ids],
    targets: [{ market, locale }],
    facts: d.description,
    dimensions: d.dimensions,
  }
}
export function makePlan(d: Create, profiles: readonly Profile[], variants: number): PlanRequest {
  const item = draftItem(d, 'draft-' + d.asset_ids[0])
  if (!profiles.length) throw new Error('请至少选择一个版位')
  const pics = profiles.some((p) => p.kind === 'image'),
    video = profiles.find((p) => p.kind === 'video')
  if (pics && !Object.keys(d.settings.counts).length)
    throw new Error('请先选择常规图片类型，或仅勾选视频版位')
  return {
    items: [item],
    brand_version: 'draft',
    template_version: 'draft',
    purpose: 'organic_export',
    profiles: profiles.map((p) => p.id),
    image_counts: pics ? { ...d.settings.counts } : {},
    video: video
      ? { variants, duration_sec: video.duration_sec ?? 15, generated_clip_sec: 0 }
      : undefined,
  }
}
