import { createSSRApp, h, ref } from 'vue'
import { renderToString } from 'vue/server-renderer'
import { createPinia } from 'pinia'
import { createMemoryHistory, createRouter, RouterView } from 'vue-router'
import { afterAll, beforeAll, expect, it, vi } from 'vitest'
import { uiKey } from '../src/dialogs'
import { mediaRoutes } from '../src/routes'
import catalog from '../src/catalog.json'
import { useStudio } from '../src/store'

beforeAll(() => {
  vi.stubGlobal('location', { origin: 'http://127.0.0.1:5178' })
  vi.stubGlobal('localStorage', { getItem: () => null })
})
afterAll(() => vi.unstubAllGlobals())

it.each(catalog)(
  '实际组件可挂载并渲染 $title ($path)',
  async (entry) => {
    const router = createRouter({ history: createMemoryHistory(), routes: mediaRoutes })
    const app = createSSRApp({ render: () => h(RouterView) })
    const pinia = createPinia()
    app.use(pinia).use(router).provide(uiKey, ref(null))
    const studio = useStudio(pinia)
    studio.caps = { draft_scope: 'sample', cloud: false, ai_write: false, profiles: [] }
    studio.ready = true
    await router.push(entry.path)
    await router.isReady()
    expect(router.currentRoute.value.name).toBe(entry.id)
    const html = await renderToString(app)
    expect(html).toMatch(/<(h1|h2|h3|article|button|input|section)\b/)
    expect(html.replace(/<[^>]+>/g, '').trim().length).toBeGreaterThan(8)
  },
  15000,
)
