import type { RouteRecordRaw } from 'vue-router'
import catalog from './catalog.json'
function view(t: (typeof catalog)[number]) {
  switch (t.id) {
    case 'studio':
      return () => import('./Studio.vue')
    case 'assets':
      return () => import('./Resources.vue')
    case 'batches':
      return () => import('./Batches.vue')
    case 'dispatch':
      return () => import('./Dispatch.vue')
    case 'models':
      return () => import('./Models.vue')
    case 'history':
      return () => import('./Records.vue')
  }
  if (t.group === '视频') return () => import('./Film.vue')
  if (t.group === '运营提效') return () => import('./Operations.vue')
  if (t.group.startsWith('智能')) return () => import('./Intel.vue')
  if (t.group === '工作空间') return () => import('./Home.vue')
  return () => import('./Visual.vue')
}
export const mediaRoutes: RouteRecordRaw[] = catalog.map((t) => ({
  name: t.id,
  path: t.path,
  component: view(t),
  props: { tool: t.id },
}))
