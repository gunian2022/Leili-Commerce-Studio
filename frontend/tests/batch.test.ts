import { afterEach, describe, expect, it, vi } from 'vitest'
import { makeInput, totals, bindingsFor, createLine, batches, type Quote } from '../src/batch'
import { createProvider, deleteProvider, testProvider, listProviders } from '../src/modelApi'
import { fresh } from '../src/editor'
import type { Profile } from '../src/plan'
const profiles: Profile[] = [
  { id: 'a', kind: 'image', width: 1080, height: 1350, platform: 'instagram', placement: 'carousel' },
  {
    id: 'b',
    kind: 'video',
    platform: 'tiktok',
    width: 1080,
    height: 1920,
    duration_sec: 15,
    placement: 'video',
  },
]
const draft = fresh()
draft.asset_ids = ['a'.repeat(32)]
draft.description = '商品资料'
const line = createLine(draft, 'SKU-01')
const opts = {
  title: '首批产品',
  model: 'local',
  variants: 2,
  music: true,
  counts: { white: 1, scene: 2 },
  brand: draft.brand,
}
describe('批量生产', () => {
  it('云视频单独授权并跳过视频专用的生图请求', () => {
    const videoId = 'f'.repeat(32)
    const options = { ...opts, model: 'cloud', videoId, videoPrompt: '拍摄杯口' }
    expect(() => makeInput([line], [profiles[1]], options)).toThrow('授权')
    const result = makeInput([line], [profiles[1]], { ...options, authorizeVideo: true })
    expect(result.production.model).toBe('local')
    expect(result.video).toEqual({
      variants: 2,
      duration_sec: 15,
      generated_clip_sec: 15,
      provider_id: videoId,
      authorize_cloud: true,
      prompt: '拍摄杯口',
    })
    expect(makeInput([line], [profiles[0]], options).video).toBeUndefined()
  })
  afterEach(() => vi.unstubAllGlobals())
  it('按用途隔离视频、图片和识图选项，兼容自定义网关模型', async () => {
    const ids = ['gemini-omni-1.2-flash', 'gpt-image-2', 'gemini-3.1-flash-image', 'my-gateway']
    vi.stubGlobal('fetch', async () => Response.json(ids.map((model) => ({ model }))))
    expect((await listProviders('image')).map((x) => x.model)).toEqual(ids.slice(1))
    expect((await listProviders('text')).map((x) => x.model)).toEqual(['my-gateway'])
    expect((await listProviders()).map((x) => x.model)).toEqual(ids)
  })
  it('从套图继承目标和图片引用，视频标题清理引用', () => {
    const row = createLine(
      {
        ...draft,
        description: '@图1 随行杯，保温设计',
        brand: { ...draft.brand, country: '日本', language: '日语' },
      },
      '001',
    )
    expect(row.name).toBe('随行杯')
    expect(row.facts).toContain('@图1')
    expect(row.targets).toEqual([{ market: 'JP', locale: 'ja' }])
    expect(row.ordered_assets).toEqual(draft.asset_ids)
  })
  it('只在保存模型时提交密钥，探测和删除使用 ID', async () => {
    const mock = vi.fn(async (_url: string, _opts: RequestInit) => Response.json({}))
    vi.stubGlobal('fetch', mock)
    const key = 'isolated-example-test-secret'
    await createProvider({
      kind: 'openai',
      name: '店铺一',
      model: 'model-example',
      base_url: 'https://api.openai.com/v1',
      api_key: key,
    })
    await listProviders()
    await testProvider('test-id')
    await deleteProvider('test-id')
    const requests = mock.mock.calls
    expect(JSON.parse(String(requests[0][1].body)).api_key).toBe(key)
    expect(JSON.stringify(requests.slice(1))).not.toContain(key)
    expect(requests[2][0]).toBe('/api/media/v1/providers/test-id/test')
    expect(requests[3][1].method).toBe('DELETE')
  })
  it('相同确认使用相同提交键，带上已核对的调用数', async () => {
    const mock = vi.fn(async (_url: string, _opts: RequestInit) => Response.json({}))
    vi.stubGlobal('fetch', mock)
    const p = { plan_id: 'plan-id', hash: 'digest', cloud_calls: 6 } as Quote
    await batches.launch(p)
    await batches.launch(p)
    const [first, second] = mock.mock.calls
    expect(first[1].headers).toEqual(second[1].headers)
    expect(first[1].headers).toHaveProperty('Idempotency-Key', 'batch-plan-id')
    expect(JSON.parse(String(first[1].body))).toEqual({
      plan_id: p.plan_id,
      hash: p.hash,
      confirmed_calls: 6,
      confirm: true,
    })
  })
  it('仅已选版位生成，切换到仅视频自动取消出图', () => {
    const row = { ...line, targets: [...line.targets, { market: 'CN', locale: 'zh' }] }
    expect(totals([row], profiles, opts)).toEqual({ images: 6, videos: 4, targets: 2 })
    const body = makeInput([row], [profiles[1]], opts)
    expect(body.image_counts).toEqual({})
    expect(body.video?.variants).toBe(2)
    expect(body.production.provider_id).toBeUndefined()
  })
  it('云端配置仅携带标识，未选择商品时禁止提交', () => {
    expect(makeInput([line], profiles, { ...opts, model: 'c'.repeat(32) }).production.provider_id).toBe(
      'c'.repeat(32),
    )
    expect(() => makeInput([], profiles, opts)).toThrow(/商品/)
    expect(() => makeInput([line], [], opts)).toThrow(/版位/)
    expect(() => makeInput([line], profiles, { ...opts, counts: {} })).toThrow(/图种/)
  })
  it('多文件重名阻止错误匹配，SKU 不转换为数字', () => {
    expect(() => bindingsFor([new File([], 'a.png'), new File([], 'a.png')])).toThrow(/重名/)
    expect(createLine(draft, '0001').product_version).toBe('0001')
  })
})
