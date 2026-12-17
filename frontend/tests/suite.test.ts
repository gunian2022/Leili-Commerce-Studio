import { expect, it } from 'vitest'
import catalog from '../src/catalog.json'
import { filterTools, amount, bodyOptions, type Recipe } from '../src/suite'
import { packing, wordStats, ideas } from '../src/operations'
import { relinkReferences, invalidReferences } from '../src/editor'
it('图片创作的引用在重排后跟随素材，移除后必须重新选择', () => {
  const text = relinkReferences('前 @图1 后 @图２', ['red', 'green'], ['green', 'red'])
  expect(text).toBe('前 @图2 后 @图1')
  expect(invalidReferences(text, ['green', 'red'])).toBe(false)
  const removed = relinkReferences(text, ['green', 'red'], ['red'])
  expect(removed).toBe('前 @图1 后 @已移除')
  expect(invalidReferences(removed, ['red'])).toBe(true)
  expect(invalidReferences('@图10', ['red'])).toBe(true)
})
it('覆盖各工作台及参考公开路径，路由唯一', () => {
  expect(catalog.length).toBeGreaterThanOrEqual(45)
  expect(new Set(catalog.map((p) => p.path)).size).toBe(catalog.length)
  expect(filterTools('图片翻译').length).toBe(2)
  expect(filterTools('listing')[0].id).toBe('listing')
})
it('爆款按参考数量、服装按选中图种、翻译按笛卡尔积计数', () => {
  const opt = {
    counts: { model: 3, scene: 0 },
    aplus: 'single',
    targets: ['英语', '日语'],
  } as unknown as Recipe
  expect(amount('product-scene-swap', 2, 5, 3, opt)).toBe(15)
  expect(amount('clothing-image-set', 1, 0, 1, opt)).toBe(4)
  expect(amount('batch-image-translation', 12, 0, 1, opt)).toBe(24)
  expect(bodyOptions('ai-eraser', opt)).not.toHaveProperty('counts')
})
it('装箱体积、大小写词频和可控候选规模', () => {
  const best = packing(10, 20, 30, 8)
  expect(best.volume).toBe(48000)
  expect(wordStats('Bag bag BAG.', false).top[0]).toEqual(['bag', 3])
  expect(wordStats('Bag bag BAG.', true).top.length).toBe(3)
  expect(new Set(ideas(25, 5, 'L', 'mixed')).size).toBe(25)
})
