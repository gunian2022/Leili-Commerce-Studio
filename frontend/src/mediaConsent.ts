import { call } from './api'
import { confirmAction } from './dialogs'
import type { MediaQuote } from './batch'

export async function confirmMedia(
  kind: 'image' | 'video',
  id: string | undefined | null,
  count: number,
  scope: string,
) {
  const params = new URLSearchParams({ kind, provider_id: id || 'default', count: String(count) })
  const q = await call<MediaQuote>('/dispatch/estimate?' + params)
  if (q.error) throw new Error(q.error)
  const destinations = q.destinations
    .map(
      (d) =>
        (d.fallback ? '备用模型' : '主模型') +
        ' · ' +
        [d.name, d.model, d.url].filter(Boolean).join(' '),
    )
    .join('。')
  const cost =
    q.upper_minor === null
      ? '单价未配置，可能产生费用。'
      : '按配置单价最高预估 ' +
        q.currency +
        ' ' +
        (q.upper_minor / 100).toFixed(2) +
        '，以供应商账单为准。'
  const times =
    q.max_attempts > count ? '含安全重试最多请求 ' + q.max_attempts + ' 次，结果不明时不会重发。' : ''
  const approved = await confirmAction(
    scope + '。' + destinations + '。共 ' + count + ' 次生成。' + times + cost,
    '确认云端生成',
    '确认调用',
  )
  return approved ? q.revision : undefined
}
