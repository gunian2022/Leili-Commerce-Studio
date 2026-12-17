import { describe, it, expect, vi } from 'vitest'
import { createSSRApp } from 'vue'
import { renderToString } from 'vue/server-renderer'
import { createMemoryHistory, createRouter } from 'vue-router'
import Intel from '../src/Intel.vue'
import { receivePrompt } from '../src/handoff'
import { takePrompt } from '../src/film'
import { agentLink, filterRecords, exportTable, ocrQueue, ocrNotice } from '../src/intel'

describe('intelligence tools', () => {
  it('preserves CSV cells and neutralizes formulas', () => {
    const csv = exportTable([
      { row: 2, sku: '=2+2', title: 'A,B', text: 'a"b\nc', hits: ['Acme'], error: '' },
    ])
    expect(csv).toContain("'=2+2")
    expect(csv).toContain('"A,B"')
    expect(csv).toContain('"a""b\nc"')
    expect(csv).toContain('Acme')
  })
  it('forwards prompts to the selected editor with its length constraint', () => {
    const store = new Map<string, string>()
    const storage = { setItem: (key: string, value: string) => store.set(key, value) }
    for (const [intent, expected] of [
      ['image', '/create/goods-image'],
      ['set', '/create/product-image-set'],
      ['video', '/create/video-creation'],
    ]) {
      const result = agentLink(intent, '镜头', 'scope', storage)
      expect(result.path).toBe(expected)
      expect(JSON.stringify(result)).not.toContain('镜头')
      const value = JSON.parse(store.get('leili:agent:scope:' + result.query.handoff)!)
      expect(value.prompt).toBe('镜头')
      expect(value.path).toBe(expected)
      expect(value.expires).toBeGreaterThan(Date.now())
    }
    const long = '杯'.repeat(2599) + '💡'
    const id = agentLink('image', long, 'scope', storage).query.handoff
    expect(JSON.parse(store.get('leili:agent:scope:' + id)!).prompt).toBe('杯'.repeat(2599))
  })
  it('charges at most once per untranscribed image and discloses the destination', () => {
    const ids = ocrQueue([
      { asset: 'a', body: '' },
      { asset: 'b', body: 'manual' },
      { asset: null, body: '' },
      { asset: 'a', body: '' },
      { asset: 'c', body: ' ' },
    ])
    expect(ids).toEqual(['a', 'c'])
    const notice = ocrNotice(ids.length, { model: 'Vision', base_url: 'https://test.example/vision' })
    expect(notice).toContain('2 次')
    expect(notice).toContain('https://test.example/vision')
    expect(notice).toContain('Vision')
  })
  it('delivers a single-use prompt to the intended editor and account', async () => {
    const memory = new Map<string, string>()
    const storage = {
      getItem: (k: string) => memory.get(k) || null,
      removeItem: (k: string) => memory.delete(k),
      setItem: (k: string, v: string) => memory.set(k, v),
    }
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [{ path: '/:pathMatch(.*)*', component: Intel }],
    })
    vi.stubGlobal('sessionStorage', storage)
    try {
      for (const intent of ['image', 'set', 'video']) {
        const result = agentLink(intent, '咖啡杯', 'alice', storage)
        await router.push(result)
        const route = router.currentRoute.value
        const receive = (account: string) =>
          intent === 'video'
            ? takePrompt(storage, account, route.query.handoff, route.path)
            : receivePrompt(route, account)
        expect(receive('bob')).toBe('')
        expect(receive('alice')).toBe('咖啡杯')
        expect(receive('alice')).toBe('')
        expect(memory.size).toBe(0)
      }
    } finally {
      vi.unstubAllGlobals()
    }
  })
  it.each([
    ['copy', '原始标题'],
    ['chat', '整理卖点'],
    ['agent', '增强提示词'],
    ['selling', '五点描述'],
    ['listing', 'Amazon Listing'],
    ['translate', '目标语言'],
    ['batch-copy', '新建任务'],
    ['batch-risk', '检测方式'],
    ['trademark', '英文标题'],
    ['image-mark', '核对图中文字'],
    ['patent', '美国站'],
    ['copyright', '参考图片'],
  ])('renders the %s input surface without network access', async (tool, marker) => {
    const app = createSSRApp(Intel, { tool })
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [{ path: '/:pathMatch(.*)*', component: Intel }],
    })
    app.use(router)
    await router.push('/')
    const html = await renderToString(app)
    expect(html).toContain(marker)
  })
  it('filters records by name, platform, date, status and method in China time', () => {
    const record = {
      id: 'a',
      name: 'abc',
      created_at: '2026-06-28T16:00:00Z',
      total: 1,
      platform: 'Amazon',
      status: 'partial',
      mode: 'image',
    }
    const filters = { q: 'BC', platform: 'Amazon', status: 'partial', day: '2026-06-29', mode: 'image' }
    expect(
      filterRecords(
        [
          record,
          { ...record, mode: 'text' },
          { ...record, status: 'done' },
          { ...record, platform: 'TikTok' },
          { ...record, name: 'xx' },
          { ...record, created_at: '2026-06-28T15:00:00Z' },
        ],
        filters,
      ),
    ).toEqual([record])
  })
})
