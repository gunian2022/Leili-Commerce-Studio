import catalog from './catalog.json'
import {
  House,
  Gift,
  ShoppingBag,
  ImagePlus,
  Shirt,
  CopyPlus,
  Megaphone,
  SlidersHorizontal,
  Eraser,
  Languages,
  Video,
  Clapperboard,
  Repeat2,
  Scissors,
  Film,
  Files,
  ScanLine,
  Layers3,
  Images,
  History,
  Settings2,
  Bot,
  Sparkles,
  PenLine,
  MessagesSquare,
  ListChecks,
  ScanText,
  ScanSearch,
  ListFilter,
  Box,
  Copyright,
  Globe2,
  CaseSensitive,
  ChartColumn,
  Coins,
  Boxes,
  Tag,
  Activity,
  Bell,
  BookOpen,
  ShieldCheck,
} from '@lucide/vue'
import type { Brand } from './editor'
export const icons: Record<string, typeof House> = {
  House,
  Gift,
  ShoppingBag,
  ImagePlus,
  Shirt,
  CopyPlus,
  Megaphone,
  SlidersHorizontal,
  Eraser,
  Languages,
  Video,
  Clapperboard,
  Repeat2,
  Scissors,
  Film,
  Files,
  ScanLine,
  Layers3,
  Images,
  History,
  Settings2,
  Bot,
  Sparkles,
  PenLine,
  MessagesSquare,
  ListChecks,
  ScanText,
  ScanSearch,
  ListFilter,
  Box,
  Copyright,
  Globe2,
  CaseSensitive,
  ChartColumn,
  Coins,
  Boxes,
  Tag,
  Activity,
  Bell,
  BookOpen,
  ShieldCheck,
}
export type Tool = (typeof catalog)[number]
export const tools = Object.fromEntries(catalog.map((t) => [t.id, t]))
export const filterTools = (q: string) =>
  catalog.filter((t) =>
    (t.title + t.group + t.description + t.id).toLowerCase().includes(q.trim().toLowerCase()),
  )
export const sections = ['图片', '视频', '批量生图']
export const ops = [
  'zones',
  'countries',
  'casing',
  'words',
  'rates',
  'package',
  'naming',
  'monitor',
  'similar',
]
export const groups = [...new Set(catalog.map((t) => t.group))]
export const fitKinds: Record<string, string> = {
  model: '模特图',
  scene: '场景图',
  social: '种草图',
  feature: '卖点图',
  size: '尺码图',
}
export const adjust = { brightness: '亮度', contrast: '对比度', saturation: '饱和度', sharpness: '锐度' }
export type Stroke = { radius: number; points: [number, number][] }
export const initial = () => ({
  counts: { model: 1, scene: 1 } as Record<string, number>,
  dimensions: '',
  template: '智能推荐',
  style: '自然光棚拍',
  aplus: 'none',
  strength: 'medium',
  white_key: false,
  promotion: '新品上市',
  price: '',
  currency: 'USD',
  deadline: '',
  brightness: 5,
  contrast: 10,
  saturation: 5,
  sharpness: 25,
  background: 'transparent',
  size: 'original',
  strokes: [] as Stroke[],
  source: '自动识别',
  targets: ['英语'],
})
export type Recipe = ReturnType<typeof initial>
export function bodyOptions(tool: string, o: Recipe) {
  const {
    counts,
    dimensions,
    template,
    style,
    aplus,
    strength,
    promotion,
    price,
    currency,
    deadline,
    brightness,
    contrast,
    saturation,
    sharpness,
    background,
    size,
    strokes,
    source,
    targets,
  } = o
  switch (tool) {
    case 'clothing-image-set':
      return {
        counts: Object.fromEntries(Object.entries(counts).filter(([, n]) => n > 0)),
        dimensions,
        template,
        style,
        aplus,
      }
    case 'product-scene-swap':
      return { strength, ...(o.white_key ? { white_key: true } : {}) }
    case 'marketing-poster':
      return { promotion, price, currency: price ? currency : '', deadline }
    case 'product-retouching':
      return { brightness, contrast, saturation, sharpness }
    case 'ai-eraser':
      return { strokes }
    case 'batch-image-cutout':
      return { background, size, ...(o.white_key ? { white_key: true } : {}) }
    case 'image-translation':
    case 'batch-image-translation':
      return { source, targets }
    default:
      return {}
  }
}
export function amount(tool: string, n: number, r: number, count: number, o: Recipe) {
  if (tool === 'ai-eraser' || tool === 'product-retouching') return 1
  if (tool === 'clothing-image-set')
    return Object.values(o.counts).reduce((a, b) => a + b, 0) + Number(o.aplus !== 'none')
  if (tool === 'product-scene-swap') return r * count
  if (tool.endsWith('translation')) return n * o.targets.length
  if (tool === 'batch-image-cutout') return n
  return count
}
export type VisualBody = {
  tool: string
  assets: string[]
  references: string[]
  description: string
  prompt: string
  brand: Brand
  model: 'local' | 'cloud'
  provider_id?: string | null
  ratio: string
  quality: string
  count: number
  options: Partial<Recipe>
}
export type Picture = { url: string; id: string; name: string; width: number; height: number }
export type VisualJob = {
  tool: string
  id: string
  status: 'queued' | 'running' | 'succeeded' | 'failed'
  error: string | null
  created_at: string
  completed: number
  total: number
  outputs: Picture[]
  config: VisualBody
}
