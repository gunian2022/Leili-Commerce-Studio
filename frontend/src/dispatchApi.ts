import { computed, ref, shallowRef, watch } from 'vue'
import { call, json, reason } from './api'
import type { FilmOptions } from './film'
import type { ProviderInfo } from './modelApi'

type Kind = 'image' | 'video'
type Route = {
  provider_id: string
  kind: Kind
  fallback_ids: string[]
  price_minor: number
}
type Policy = {
  revision: number
  workers: number
  cloud_limit: number
  retries: number
  daily_minor: number
  currency: 'CNY' | 'USD'
  routes: Route[]
}
export type DispatchSnapshot = {
  policy: Policy
  metrics: {
    queued: number
    running: number
    failed: number
    active_cloud: number
    charged_minor: number
    held_minor: number
    calls: number
    retried: number
    switched: number
    blocked: number
    worker_cap: number
    unpriced: number
    day: string
  }
  events: {
    id: string
    created_at: string
    provider_id: string
    kind: Kind
    state: 'started' | 'success' | 'uncertain' | 'rejected' | 'blocked'
    reason: string
    amount_minor: number
    attempt: number
    switched: boolean
    task: string
  }[]
}
export type Destination = { id: string; kind: Kind; name: string; detail: string }

const decimal = new Intl.NumberFormat('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
export function formatMoney(amount: number, currency: Policy['currency']) {
  return (currency === 'USD' ? '$' : '¥') + decimal.format(amount / 100)
}
export function eventPrice(
  event: Pick<DispatchSnapshot['events'][number], 'state' | 'amount_minor'>,
  currency: Policy['currency'],
) {
  // Blocked attempts alone do not lock the currency for the day.
  if (event.state === 'blocked') return '未占预算'
  return event.amount_minor ? '单价 ' + formatMoney(event.amount_minor, currency) : '未标价'
}

export function budgetFor({ policy, metrics }: DispatchSnapshot) {
  const used = metrics.charged_minor + metrics.held_minor
  return { used, remaining: policy.daily_minor ? Math.max(0, policy.daily_minor - used) : null }
}

export function modelsFor(providers: ProviderInfo[], cloud: FilmOptions['cloud'], hasDefault: boolean) {
  const destinations: Destination[] = []
  if (hasDefault)
    destinations.push({
      id: 'default',
      kind: 'image',
      name: '服务器默认模型',
      detail: 'OpenAI 兼容 · 地址由服务器配置',
    })
  for (const { id, name, model, base_url, kind } of providers) {
    const video = model === cloud.model
    if (video && (kind !== 'gemini' || base_url !== cloud.url)) continue
    destinations.push({ id, name, detail: model + ' · ' + base_url, kind: video ? 'video' : 'image' })
  }
  return destinations
}

export const maxDaily = 1_000_000_000_000
export const maxPrice = 100_000_000

export function parseMinor(value: string, max = Number.MAX_SAFE_INTEGER) {
  const parts = /^(\d+)(?:\.(\d{1,2}))?$/.exec(value.trim())
  if (!parts) return null
  const amount = Number(parts[1] + (parts[2] || '').padEnd(2, '0'))
  return Number.isSafeInteger(amount) && amount <= max ? amount : null
}

function edit({ daily_minor, routes, ...settings }: Policy) {
  return {
    ...settings,
    daily: (daily_minor / 100).toFixed(2),
    routes: routes.map(({ price_minor, fallback_ids, ...model }) => ({
      ...model,
      price: (price_minor / 100).toFixed(2),
      fallback_ids: [...fallback_ids],
    })),
  }
}

type Draft = ReturnType<typeof edit>

function policyFor(draft: Draft, destinations: Destination[], approved: boolean): Policy {
  const { revision, workers, cloud_limit, retries, currency } = draft
  const daily_minor = parseMinor(draft.daily, maxDaily)
  if (daily_minor === null) throw new Error('日预算须在 0 至 100 亿之间，最多两位小数')
  const models = new Map(destinations.map((m) => [m.id, m]))
  const routes = draft.routes.map(({ provider_id, kind, price, fallback_ids }) => {
    const model = models.get(provider_id)
    if (!model || model.kind !== kind) throw new Error('模型不可用，请移除对应规则')
    const price_minor = parseMinor(price, maxPrice)
    if (price_minor === null)
      throw new Error('「' + model.name + '」单价须在 0 至 100 万之间，最多两位小数')
    if (
      fallback_ids.length > 3 ||
      new Set(fallback_ids).size !== fallback_ids.length ||
      fallback_ids.some((id) => id === provider_id || models.get(id)?.kind !== kind)
    )
      throw new Error('请检查「' + model.name + '」的备用模型，最多选择 3 个不同的同类模型')
    if (fallback_ids.length && !approved) throw new Error('请先确认向备用模型发送素材')
    return { provider_id, kind, price_minor, fallback_ids }
  })
  return { revision, workers, cloud_limit, retries, currency, daily_minor, routes }
}

export function useDispatch() {
  const live = shallowRef<DispatchSnapshot>()
  const draft = ref<Draft>()
  const approved = ref(false)
  const saving = ref(false),
    refreshing = ref(false)
  const saveError = ref(''),
    refreshError = ref('')
  const initial = ref('')
  const dirty = computed(() => !!draft.value && JSON.stringify(draft.value) !== initial.value)
  const stale = computed(() => draft.value?.revision !== live.value?.policy.revision)
  let generation = 0
  watch(
    draft,
    () => {
      approved.value = false
      saveError.value = ''
    },
    { deep: true, flush: 'sync' },
  )
  function reset() {
    if (!live.value) return
    draft.value = edit(live.value.policy)
    initial.value = JSON.stringify(draft.value)
  }
  function available(models: Destination[], route?: Draft['routes'][number]) {
    if (route)
      return route.fallback_ids.length === 3
        ? []
        : models.filter(
            (m) =>
              m.kind === route.kind && m.id !== route.provider_id && !route.fallback_ids.includes(m.id),
          )
    const used = new Set(draft.value?.routes.map((r) => r.provider_id))
    return used.size >= 200 ? [] : models.filter((m) => !used.has(m.id))
  }
  async function refresh() {
    if (refreshing.value || saving.value) return
    const before = generation
    refreshing.value = true
    try {
      const data = await call<DispatchSnapshot>('/dispatch')
      if (before !== generation) return
      live.value = data
      refreshError.value = ''
      if (!draft.value || (!dirty.value && stale.value)) reset()
    } catch (e) {
      if (before === generation) refreshError.value = reason(e)
    } finally {
      if (before === generation) refreshing.value = false
    }
  }
  async function save(models: Destination[]) {
    if (!live.value || !draft.value || saving.value || stale.value || !dirty.value) return false
    try {
      if (live.value.metrics.calls > 0 && draft.value.currency !== live.value.policy.currency)
        throw new Error('今天已有调用，请恢复原币种')
      const body = policyFor(draft.value, models, approved.value)
      // A GET started before this PUT must never replace its result.
      generation++
      refreshing.value = false
      saving.value = true
      saveError.value = ''
      live.value = await call<DispatchSnapshot>('/dispatch', json(body, 'PUT'))
      refreshError.value = ''
      reset()
      return true
    } catch (e) {
      saveError.value = reason(e)
      return false
    } finally {
      saving.value = false
    }
  }
  return {
    live,
    draft,
    approved,
    dirty,
    stale,
    saving,
    refreshing,
    saveError,
    refreshError,
    reset,
    refresh,
    save,
    available,
  }
}
