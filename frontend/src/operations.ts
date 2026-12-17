export function packing(l: number, w: number, h: number, n: number) {
  if (
    ![l, w, h, n].every(Number.isFinite) ||
    Math.min(l, w, h, n) <= 0 ||
    n > 1000 ||
    !Number.isInteger(n)
  )
    throw Error('请输入有效尺寸和 1–1000 的整数装箱量')
  let best = { x: n, y: 1, z: 1, a: n * l, b: w, c: h, volume: n * l * w * h },
    rank = Infinity
  for (let x = 1; x <= n; x++)
    for (let y = 1; y <= Math.ceil(n / x); y++) {
      const z = Math.ceil(n / x / y),
        a = l * x,
        b = w * y,
        c = h * z,
        volume = a * b * c
      const score = volume / (l * w * h * n) + 0.05 * (Math.max(a, b, c) / Math.cbrt(volume) - 1)
      if (rank > score) {
        best = { a, b, c, x, y, z, volume }
        rank = score
      }
    }
  return best
}
export function wordStats(text: string, strict: boolean) {
  const clean = strict ? text : text.toLowerCase()
  const words = Array.from(new Intl.Segmenter(undefined, { granularity: 'word' }).segment(clean)).filter(
    (w) => w.isWordLike,
  )
  const map = new Map<string, number>()
  for (const w of words) map.set(w.segment, (map.get(w.segment) || 0) + 1)
  const top = [...map.entries()].sort((a, b) => b[1] - a[1])
  return {
    top,
    count: words.length,
    characters: Array.from(text).length,
    sentences: clean.split(/[。！？.!?\n]+/).filter((s) => s.trim()).length,
  }
}
export function ideas(n: number, length: number, first: string, type: string) {
  if (
    !Number.isInteger(n) ||
    n < 1 ||
    n > 1000 ||
    !Number.isInteger(length) ||
    length < 2 ||
    length > 8 ||
    !/^([a-zA-Z]?)$/.test(first)
  )
    throw Error('首字母可留空或填写一个英文字母，长度 2–8，数量 1–1000')
  const result = new Set<string>(),
    alphabet = 'abcdefghijklmnopqrstuvwxyz',
    vowels = 'aeiou',
    cons = 'bcdfghjklmnpqrstvwxyz'
  const groups = Array.from({ length }, (_, i) =>
    i === 0 && first
      ? first.toLowerCase()
      : type === 'soft'
        ? i % 2
          ? vowels
          : cons
        : type === 'tech'
          ? alphabet + '0123456789'
          : alphabet,
  )
  if (n > groups.reduce((total, opts) => total * opts.length, 1))
    throw Error('可用组合不足，请增加名称长度或减少数量')
  for (let attempt = 0; result.size < n && attempt < 25000; attempt++) {
    const s = groups.map((g) => g[Math.floor(Math.random() * g.length)]).join('')
    result.add(s[0].toUpperCase() + s.slice(1))
  }
  if (result.size !== n) throw Error('请重新生成')
  return Array.from(result)
}
export function convert(text: string, mode: string) {
  switch (mode) {
    case '全大写':
      return text.toUpperCase()
    case '全小写':
      return text.toLowerCase()
    case '句首大写':
      return text.toLowerCase().replace(/(^|[.!?。！？]\s*|\n)\p{L}/gu, (m) => m.toUpperCase())
    default:
      return text.toLowerCase().replace(/(^|[\s_-])\p{L}/gu, (m) => m.toUpperCase())
  }
}
export type Region = {
  name: string
  code: string
  languages: { code: string; name: string }[]
  zones: { tz: string; city: string }[]
}
export const timeAt = (value: Date, tz: string) => {
  try {
    return new Intl.DateTimeFormat('sv-SE', {
      timeZone: tz,
      dateStyle: 'short',
      timeStyle: 'short',
      hour12: false,
    }).format(value)
  } catch {
    return '系统暂不支持此时区'
  }
}
export type ProductInfo = {
  description: string
  asset_id: string | null
  available: boolean
  cart: boolean
  rank: number
  promotion: string
}
export type RecordInput = { asin: string; price: number; title: string; info: ProductInfo }
export type Sample = Omit<ProductInfo, 'description' | 'asset_id'> & { date: string; price: number }
export type Listing = RecordInput & {
  id: string
  samples: Sample[]
  previous: Sample | null
  score?: number
}
export function change(item: Listing) {
  const prev = item.previous
  if (!prev) return '首次记录'
  return (
    [
      prev.price !== item.price
        ? '价格 ' + (item.price - prev.price > 0 ? '+' : '') + (item.price - prev.price).toFixed(2)
        : '',
      prev.rank !== item.info.rank ? '排名变化' : '',
      prev.promotion !== item.info.promotion ? '促销变化' : '',
      prev.available !== item.info.available ? '库存变化' : '',
      prev.cart !== item.info.cart ? '购物车变化' : '',
    ]
      .filter(Boolean)
      .join(' · ') || '无变化'
  )
}
