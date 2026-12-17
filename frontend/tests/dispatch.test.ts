import { afterEach, expect, it, vi } from 'vitest'
import {
  modelsFor,
  parseMinor,
  useDispatch,
  type DispatchSnapshot,
  budgetFor,
  eventPrice,
} from '../src/dispatchApi'
import type { ProviderInfo } from '../src/modelApi'

const cloud = {
  model: 'gemini-omni-1.2-flash',
  url: 'https://generativelanguage.googleapis.com/v1beta',
}
const image: ProviderInfo = {
  id: 'a',
  name: '商品图',
  kind: 'openai',
  base_url: 'https://example.org/v1',
  model: 'proxy-image',
}
const video: ProviderInfo = {
  id: 'v',
  name: '商品视频',
  kind: 'gemini',
  base_url: cloud.url,
  model: cloud.model,
}
const choices = modelsFor(
  [image, ...['b', 'c', 'd'].map((id) => ({ ...image, id })), video],
  cloud,
  true,
)

function snapshot(revision = 1, calls = 0): DispatchSnapshot {
  return {
    policy: {
      revision,
      workers: 4,
      cloud_limit: 2,
      retries: 2,
      daily_minor: 0,
      currency: 'CNY',
      routes: [{ provider_id: 'a', kind: 'image', price_minor: 120, fallback_ids: [] }],
    },
    metrics: {
      queued: 7,
      running: 2,
      failed: 1,
      active_cloud: 1,
      charged_minor: 0,
      held_minor: 0,
      calls,
      retried: 0,
      switched: 0,
      blocked: 0,
      worker_cap: 4,
      unpriced: 0,
      day: '2026-12-17',
    },
    events: [],
  }
}

afterEach(() => vi.unstubAllGlobals())

it('只有拦截记录时可切换币种，不用新币种标注旧记录的金额', () => {
  expect(eventPrice({ state: 'blocked', amount_minor: 177 }, 'USD')).toBe('未占预算')
  expect(eventPrice({ state: 'success', amount_minor: 177 }, 'CNY')).toBe('单价 ¥1.77')
  expect(eventPrice({ state: 'uncertain', amount_minor: 177 }, 'USD')).toBe('单价 $1.77')
  expect(eventPrice({ state: 'started', amount_minor: 0 }, 'USD')).toBe('未标价')
})

it('按已计入与预留之和计算剩余预算，降低上限后不出现负余额，无上限单独表示', () => {
  const data = snapshot()
  data.metrics.charged_minor = 31
  data.metrics.held_minor = 19
  expect(budgetFor(data)).toEqual({ used: 50, remaining: null })
  data.policy.daily_minor = 200
  expect(budgetFor(data)).toEqual({ used: 50, remaining: 150 })
  data.policy.daily_minor = 40
  expect(budgetFor(data)).toEqual({ used: 50, remaining: 0 })
})

it('仅接受官方 Gemini 视频模型，图片保留自定义网关，服务端启用后才提供默认模型', () => {
  const providers = [
    image,
    video,
    { ...video, id: 'bad-host', base_url: cloud.url + '/other' },
    { ...video, id: 'bad-kind', kind: 'openai' as const },
  ]
  expect(modelsFor(providers, cloud, false).map((m) => [m.id, m.kind])).toEqual([
    ['a', 'image'],
    ['v', 'video'],
  ])
  expect(choices).toContainEqual(expect.objectContaining({ id: 'default', kind: 'image' }))
})

it.each([
  ['0', 0],
  ['0.07', 7],
  ['1.1', 110],
  ['4.35', 435],
  ['0008.99', 899],
  ['', null],
  ['-1', null],
  ['2.009', null],
  ['2e5', null],
  ['90071992547410.00', null],
] as const)('金额 %s 只接受可以精确表示的分', (input, expected) => {
  expect(parseMinor(input)).toBe(expected)
})

it('实时刷新保留未保存的价格和切换顺序，不用新版 revision 覆盖旧草稿', async () => {
  const data = snapshot(2, 8)
  data.policy.routes[0].price_minor = 440
  vi.stubGlobal(
    'fetch',
    vi.fn().mockResolvedValueOnce(Response.json(snapshot())).mockResolvedValueOnce(Response.json(data)),
  )
  const state = useDispatch()
  await state.refresh()
  state.draft.value!.routes[0].price = '1.32'
  state.draft.value!.routes[0].fallback_ids.push('b')
  await state.refresh()
  expect(state.live.value?.metrics.calls).toBe(8)
  expect(state.live.value?.policy.routes[0].fallback_ids).toEqual([])
  expect(state.draft.value?.routes[0]).toMatchObject({ price: '1.32', fallback_ids: ['b'] })
  expect(state.stale.value).toBe(true)
  expect(await state.save(choices)).toBe(false)
  state.reset()
  expect(state.draft.value?.routes[0]).toMatchObject({ price: '4.40', fallback_ids: [] })
  expect(state.dirty.value).toBe(false)
})

it('只有确认转发素材后才保存，调整备用顺序须重新确认，只提交精确的策略字段', async () => {
  const requests: Array<[string, string, unknown]> = []
  vi.stubGlobal('fetch', async (url: string, init: RequestInit) => {
    const data = snapshot()
    if (init.body) {
      data.policy = JSON.parse(String(init.body))
      requests.push([url, init.method!, JSON.parse(String(init.body))])
      data.policy.revision++
    }
    return Response.json(data)
  })
  const state = useDispatch()
  await state.refresh()
  const draft = state.draft.value!
  draft.daily = '320.55'
  draft.routes[0].price = '0.29'
  draft.routes[0].fallback_ids.push('default', 'b')
  expect(await state.save(choices)).toBe(false)
  state.approved.value = true
  draft.routes[0].fallback_ids.reverse()
  expect(await state.save(choices)).toBe(false)
  expect(requests).toHaveLength(0)
  state.approved.value = true
  expect(await state.save(choices)).toBe(true)
  expect(requests).toEqual([
    [
      '/api/media/v1/dispatch',
      'PUT',
      {
        revision: 1,
        currency: 'CNY',
        workers: 4,
        cloud_limit: 2,
        retries: 2,
        daily_minor: 32055,
        routes: [{ provider_id: 'a', kind: 'image', price_minor: 29, fallback_ids: ['b', 'default'] }],
      },
    ],
  ])
  expect(state.draft.value?.revision).toBe(2)
  expect(state.approved.value).toBe(false)
  expect(state.dirty.value).toBe(false)
})

it.each([['a'], ['v'], ['b', 'b'], ['deleted'], ['b', 'c', 'default', 'd']])(
  '阻止无效的备用模型组合 %s',
  async (...ids) => {
    const fetch = vi.fn().mockResolvedValueOnce(Response.json(snapshot()))
    vi.stubGlobal('fetch', fetch)
    const state = useDispatch()
    await state.refresh()
    state.draft.value!.routes[0].fallback_ids = ids
    state.approved.value = true
    expect(await state.save(choices)).toBe(false)
    expect(state.saveError.value).toMatch(/备用/)
    expect(fetch).toHaveBeenCalledTimes(1)
  },
)

it('编辑时新增当日调用后锁定币种，禁止错误金额或币种覆盖生效策略', async () => {
  const fetch = vi
    .fn()
    .mockResolvedValueOnce(Response.json(snapshot()))
    .mockResolvedValueOnce(Response.json(snapshot(1, 1)))
  vi.stubGlobal('fetch', fetch)
  const state = useDispatch()
  await state.refresh()
  state.draft.value!.currency = 'USD'
  await state.refresh()
  expect(await state.save(choices)).toBe(false)
  expect(state.saveError.value).toMatch(/币种/)
  state.draft.value!.currency = 'CNY'
  state.draft.value!.daily = '0.006'
  expect(await state.save(choices)).toBe(false)
  expect(state.saveError.value).toMatch(/预算/)
  state.draft.value!.daily = '55'
  state.draft.value!.routes[0].price = ''
  expect(await state.save(choices)).toBe(false)
  expect(state.saveError.value).toMatch(/单价/)
  expect(fetch).toHaveBeenCalledTimes(2)
})

it('旧刷新完成时不回退刚保存的配置，冲突后保留用户草稿和服务端提示', async () => {
  const updated = snapshot(2)
  updated.policy.workers = 6
  let finish!: (response: Response) => void
  const pending = new Promise<Response>((resolve) => {
    finish = resolve
  })
  vi.stubGlobal(
    'fetch',
    vi
      .fn()
      .mockResolvedValueOnce(Response.json(snapshot()))
      .mockReturnValueOnce(pending)
      .mockResolvedValueOnce(Response.json(updated))
      .mockResolvedValueOnce(Response.json({ detail: '策略版本已更新' }, { status: 409 })),
  )
  const state = useDispatch()
  await state.refresh()
  const reading = state.refresh()
  state.draft.value!.workers = 6
  expect(await state.save(choices)).toBe(true)
  finish(Response.json(snapshot()))
  await reading
  expect(state.draft.value?.workers).toBe(6)
  expect(state.live.value?.policy.revision).toBe(2)
  state.draft.value!.workers = 7
  expect(await state.save(choices)).toBe(false)
  expect(state.draft.value?.workers).toBe(7)
  expect(state.saveError.value).toContain('策略版本已更新')
})

it('单价与日预算精确到分，允许后端上限，超过 1 分即拦截', async () => {
  const fetch = vi
    .fn()
    .mockResolvedValueOnce(Response.json(snapshot()))
    .mockResolvedValueOnce(Response.json(snapshot(2)))
  vi.stubGlobal('fetch', fetch)
  const state = useDispatch()
  await state.refresh()
  const draft = state.draft.value!
  draft.daily = '10000000000.01'
  expect(await state.save(choices)).toBe(false)
  expect(state.saveError.value).toMatch(/预算/)
  draft.daily = '10000000000.00'
  draft.routes[0].price = '1000000.01'
  expect(await state.save(choices)).toBe(false)
  expect(state.saveError.value).toMatch(/单价/)
  draft.routes[0].price = '1000000.00'
  expect(await state.save(choices)).toBe(true)
  expect(fetch).toHaveBeenCalledTimes(2)
})

it('可选备用模型排除自身、跨用途和已选择的配置，三个后停止添加', async () => {
  vi.stubGlobal('fetch', async () => Response.json(snapshot()))
  const state = useDispatch()
  await state.refresh()
  const route = state.draft.value!.routes[0]
  route.fallback_ids.push('b')
  expect(
    state
      .available(choices, route)
      .map((m) => m.id)
      .sort(),
  ).toEqual(['c', 'd', 'default'])
  route.fallback_ids.push('c', 'd')
  expect(state.available(choices, route)).toEqual([])
  expect(
    state
      .available(choices)
      .map((m) => m.id)
      .sort(),
  ).toEqual(['b', 'c', 'd', 'default', 'v'])
})
