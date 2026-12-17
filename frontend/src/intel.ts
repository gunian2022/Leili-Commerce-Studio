import { call, json } from './api'
import type { ProviderInfo } from './modelApi'

export const intents: Record<string, string> = { image: '商品图', video: '视频', set: '电商套图' }
export const platforms = [
  'Amazon',
  'TikTok',
  'Instagram',
  'Facebook',
  '小红书',
  '淘宝',
  '京东',
  'AliExpress',
  'Shopee',
  'TEMU',
  'eBay',
  'Walmart',
  'OZON',
  'Lazada',
  '拼多多',
  'Mercado Libre',
]
export const languages = [
  '中文',
  '英语',
  '日语',
  '德语',
  '西班牙语',
  '法语',
  '葡萄牙语',
  '意大利语',
  '韩语',
  '俄语',
  '印尼语',
  '泰语',
  '阿拉伯语',
]
export const statusLabel: Record<string, string> = {
  done: '已完成',
  partial: '部分失败',
  failed: '失败',
}
export const actions: Record<string, string> = {
  selling: '优化卖点',
  copy: '生成文案',
  listing: '诊断 Listing',
  translate: '翻译',
  chat: '发送',
  agent: '增强提示词',
  trademark: '检测参考词',
  'image-mark': '开始初筛',
  patent: '比对外观',
  copyright: '比对图案',
  'batch-copy': '批量生成',
  'batch-risk': '批量检测',
}
export const tips: Record<string, string[]> = {
  selling: ['按行填写现有卖点', '关键词优先，移除重复行', '输出最多五点，逐条复核'],
  copy: ['先填原始资料', '选择渠道与表达策略', '核对标题、文案与关键词'],
  translate: ['本地支持中英商品术语', '完整句子可选择云端文本模型', '译文可直接修改并复制'],
  listing: ['首行填写标题', '每个卖点独占一行', '检查格式、重复词和关键词覆盖'],
  trademark: ['填写英文标题或描述', '粘贴自有的参考词表', '复查命中词和品牌授权'],
  'image-mark': ['上传清晰的包装正面图', '核对图中文字，添加词表', '比对获授权的图形参考资料'],
  patent: ['使用单色背景的正视图', '选取角度一致的参考图', '人工对照整体轮廓与细节'],
  copyright: ['裁出完整的图案主体', '选择有来源记录的参考图', '核对作者、原稿及授权范围'],
  chat: ['整理商品卖点', '诊断标题和描述', '翻译商品术语'],
  agent: ['选择创作类型', '描述商品、场景与想法', '增强提示词后进入创作工具'],
}
export const inputMeta: Record<string, string[]> = {
  selling: ['五点描述', '每行一条，例如「双层不锈钢杯身」'],
  copy: ['核心卖点', '填写已确认的材质、规格、用途和目标人群'],
  translate: ['原文', '输入待翻译的商品文字，例如「不锈钢 保温杯 500 ml」'],
  listing: ['Amazon Listing', '第一行填商品标题，后续分行填写卖点与描述'],
  trademark: ['英文描述', '可粘贴多行商品说明'],
  'image-mark': ['核对图中文字', '手动填写包装上的品牌文字，需要与下方参考词比对时填写'],
  chat: ['消息', '输入你的商品信息或问题，Ctrl + Enter 发送'],
  agent: ['创作需求', '描述商品、光线、使用场景与目标人群'],
}

export function agentLink(
  intent: string,
  text: string,
  scope: string,
  storage: Pick<Storage, 'setItem'> = sessionStorage,
) {
  const paths: Record<string, string> = {
    image: '/create/goods-image',
    set: '/create/product-image-set',
    video: '/create/video-creation',
  }
  const prompt = text.slice(0, 2600).replace(/[\uD800-\uDBFF]$/, '')
  if (!scope || !Object.hasOwn(paths, intent)) throw new Error('无法确认工作空间或创作类型')
  const path = paths[intent]
  const handoff = crypto.randomUUID()
  storage.setItem(
    'leili:agent:' + scope + ':' + handoff,
    JSON.stringify({ path, prompt, expires: Date.now() + 300000 }),
  )
  return { path, query: { handoff } }
}
export type ImageInput = { row: number; asset: string | null; title: string; sku: string; body: string }
export function ocrQueue(items: Pick<ImageInput, 'asset' | 'body'>[]) {
  return [...new Set(items.flatMap((item) => (item.asset && !item.body.trim() ? [item.asset] : [])))]
}
export function ocrNotice(count: number, p: Pick<ProviderInfo, 'base_url' | 'model'>) {
  return (
    '将 ' +
    count +
    ' 张待检图片转为去除元数据的 JPEG 后发送到 ' +
    p.base_url +
    '，使用模型 ' +
    p.model +
    '。最多调用 ' +
    count +
    ' 次，每张一次，可能产生费用。不会发送词表和参考图。遇到错误停止，系统不会自动重试。'
  )
}
export function initialForm(tool: string) {
  return {
    tool,
    title: '',
    body: '',
    engine: 'local',
    intent: 'image',
    keywords: '',
    instructions: '',
    competitors: [] as string[],
    platform: 'Amazon',
    language: tool === 'translate' ? '英语' : '中文',
    source: '自动识别',
    strategy: 'balanced',
    name: '',
    terms: '',
    check: false,
    mode: 'text',
    asset: null as string | null,
    refs: [] as string[],
  }
}
export type Form = ReturnType<typeof initialForm>
export type Summary = {
  id: string
  name: string
  created_at: string
  total: number
  status: string
  platform: string
  mode: string
}
export type Match = { id: string; name: string; score: number }
export type Row = {
  row: number
  sku: string
  title: string
  text: string
  hits: string[]
  error: string
  matches?: Match[]
}
export type Report = Summary & {
  params: Form
  text?: string
  notes?: string
  rows?: Row[]
  turns?: { prompt: string; answer: string; intent: string }[]
  matches?: Match[]
  version: number
}
export function filterRecords(
  records: Summary[],
  filters: { q: string; platform: string; status: string; day: string; mode: string },
) {
  return records.filter(
    (x) =>
      x.name.toLowerCase().includes(filters.q.trim().toLowerCase()) &&
      (!filters.platform || filters.platform === x.platform) &&
      (!filters.status || filters.status === x.status) &&
      (!filters.mode || filters.mode === x.mode) &&
      (!filters.day ||
        new Date(Date.parse(x.created_at) + 8 * 3600000).toISOString().startsWith(filters.day)),
  )
}
function csvCell(s: string) {
  const value = /^(?:\s*[=+\-@＝＋－＠]|[\t\r\n])/.test(s) ? "'" + s : s
  return '"' + value.replaceAll('"', '""') + '"'
}
export function exportTable(rows: Row[]) {
  return (
    '\uFEFF原行号,编号,商品或图片,处理结果,命中参考词,参考图与相似度,异常原因\r\n' +
    rows
      .map((x) =>
        [
          String(x.row),
          x.sku,
          x.title,
          x.text,
          x.hits.join('、'),
          x.matches?.map((m) => m.name + ' ' + m.score).join('、') || '',
          x.error,
        ]
          .map(csvCell)
          .join(','),
      )
      .join('\r\n')
  )
}
export const intelApi = {
  inputs: (file: File) => {
    const body = new FormData()
    body.set('file', file)
    return call<ImageInput[]>('/intel/image-inputs', { method: 'POST', body })
  },
  imageCheck: (params: Form, items: ImageInput[]) =>
    call<Report>('/intel/image-check', json({ params, items })),
  ocr: (asset: string, p: ProviderInfo) =>
    call<{ text: string }>(
      '/intel/ocr',
      json({ asset, provider_id: p.id, target: p.base_url, model: p.model, consent: true }),
    ),
  history: (tool: string) => call<Summary[]>('/intel/history?tool=' + encodeURIComponent(tool)),
  detail: (id: string) => call<Report>('/intel/history/' + id),
  remove: (id: string) => call('/intel/history/' + id, { method: 'DELETE' }),
  product: (q: string) =>
    call<{ title: string; body: string }>('/intel/product?' + new URLSearchParams({ q })),
  run: (form: Form, thread?: Report) =>
    call<Report>(
      '/intel/run',
      json({ ...form, thread: thread?.id, version: thread?.version, consent: form.engine !== 'local' }),
    ),
  batch: (form: Form, file: File) => {
    const body = new FormData()
    body.set('params', JSON.stringify(form))
    body.set('file', file)
    return call<Report>('/intel/batch', { method: 'POST', body })
  },
}
