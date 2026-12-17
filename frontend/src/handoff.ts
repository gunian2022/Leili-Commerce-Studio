import type { RouteLocationNormalizedLoaded } from 'vue-router'
export function receivePrompt(route: RouteLocationNormalizedLoaded, scope?: string) {
  const id = route.query.handoff
  if (typeof id === 'string' && /^[a-f0-9-]{36}$/i.test(id) && scope) {
    const key = 'leili:agent:' + scope + ':' + id
    try {
      const raw = sessionStorage.getItem(key)
      if (!raw) return ''
      const item = JSON.parse(raw)
      if (item.path !== route.path) return ''
      sessionStorage.removeItem(key)
      if (
        typeof item.expires === 'number' &&
        item.expires > Date.now() &&
        typeof item.prompt === 'string'
      )
        return item.prompt.slice(0, 2600)
    } catch {
      return ''
    }
  }
  return typeof route.query.prompt === 'string' ? route.query.prompt.slice(0, 2600) : ''
}
