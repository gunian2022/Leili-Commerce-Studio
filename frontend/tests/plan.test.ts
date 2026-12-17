import { it, expect } from 'vitest'
import { fresh } from '../src/editor'
import { makePlan } from '../src/plan'
const profiles = [
  {
    id: 'tt_video',
    platform: 'tiktok',
    placement: 'video',
    kind: 'video',
    width: 1080,
    height: 1920,
    duration_sec: 15,
  },
  {
    id: 'ig_carousel',
    platform: 'instagram',
    placement: 'carousel',
    kind: 'image',
    width: 1080,
    height: 1350,
  },
] as const
it('多平台预估按实际语言和版位生成，保留素材顺序并排除 A+', () => {
  const d = fresh()
  d.asset_ids = ['b', 'a']
  d.brand.country = '日本'
  d.brand.language = '英语'
  d.settings.aplus.types = ['normal']
  d.settings.aplus.modules = ['首屏海报']
  const mixed = makePlan(d, profiles, 2)
  expect(mixed.items[0].targets).toEqual([{ market: 'JP', locale: 'en' }])
  expect(mixed.items[0].ordered_assets).toEqual(['b', 'a'])
  expect(mixed.image_counts).toEqual({ scene: 1 })
  expect(mixed.video?.variants).toBe(2)
  expect(makePlan(d, [profiles[0]], 1).image_counts).toEqual({})
  expect(makePlan(d, [profiles[1]], 1).video).toBeUndefined()
})
it('未选素材或图片类型时禁止空计划', () => {
  const d = fresh()
  expect(() => makePlan(d, profiles, 1)).toThrow(/产品图/)
  d.asset_ids = ['a']
  d.settings.counts = {}
  expect(() => makePlan(d, profiles, 1)).toThrow(/图片/)
  expect(() => makePlan(d, [], 1)).toThrow(/版位/)
})
