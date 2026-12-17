import { describe, it, expect } from 'vitest'
import { fresh, countOutputs, reorder, removeAt, validation, hydrate, changeAType } from '../src/editor'

describe('套图编辑器', () => {
  it('选对比图时要求填写依据，与预估一致', () => {
    const s = fresh()
    s.asset_ids = ['a']
    s.settings.counts = { comparison: 1 }
    expect(validation(s)).toContain('对比依据')
  })
  it('仅计算勾选项，按 A+ 尺寸与模块计算输出', () => {
    const s = fresh()
    expect(countOutputs(s.settings)).toBe(1)
    s.settings.counts.white = 2
    s.settings.aplus.types = ['premium', 'mobile']
    s.settings.aplus.modules = ['首屏海报', '解决方案']
    expect(countOutputs(s.settings)).toBe(7)
    changeAType(s.settings.aplus, 'premium')
    expect(s.settings.aplus.types).toEqual([])
    expect(countOutputs(s.settings)).toBe(3)
  })
  it('重排同时替换多个引用，不会级联串图', () => {
    const s = fresh()
    s.asset_ids = ['a', 'b', 'c']
    s.description = '@图1 与 @图2，@图3'
    reorder(s, 0, 2)
    expect(s.asset_ids).toEqual(['b', 'c', 'a'])
    expect(s.description).toBe('@图3 与 @图1，@图2')
    removeAt(s, 0)
    expect(validation(s)).toContain('引用')
  })
  it('防止引用删除后因新上传而错指', () => {
    const s = fresh()
    s.asset_ids = ['a', 'b']
    s.description = '使用 @图1 的背景'
    removeAt(s, 0)
    s.asset_ids.push('c')
    expect(validation(s)).toContain('引用')
  })
  it('重排和移除时按原图位置更新全角引用', () => {
    const s = fresh()
    s.asset_ids = ['a', 'b']
    s.description = '规格２ @图２ 与 @图1'
    expect(validation(s)).toBe('')
    reorder(s, 1, 0)
    expect(s.description).toBe('规格２ @图1 与 @图2')
    s.description = '@图１ 与 @图２'
    removeAt(s, 0)
    expect(s.description).toBe('@已移除 与 @图1')
  })
  it.each(['０', '３', '０1', '1２', '٢', '𝟙', '1٢'])(
    '拒绝无效数字引用 @图%s，重排后仍然无效',
    (ref) => {
      const s = fresh()
      s.asset_ids = ['a', 'b']
      s.description = '@图' + ref
      expect(validation(s)).toContain('引用')
      reorder(s, 1, 0)
      expect(validation(s)).toContain('引用')
    },
  )
  it('拒绝缺尺寸或空任务，保留 2600 字上限', () => {
    const s = fresh()
    s.asset_ids = ['A']
    s.settings.counts = { size: 1 }
    expect(validation(s)).toContain('尺寸')
    s.dimensions = '7 cm'
    expect(validation(s)).toBe('')
    s.settings.counts = {}
    expect(validation(s)).toContain('图')
    s.description = 'A'.repeat(2601)
    expect(validation(s)).toContain('2600')
  })
  it('损坏或过期的浏览器草稿不能破坏页面', () => {
    expect(hydrate('not-json')).toEqual(fresh())
    expect(hydrate('{"version":1,"data":{"asset_ids":[9]}}')).toEqual(fresh())
    const s = fresh()
    s.description = '测试'
    expect(hydrate(JSON.stringify({ version: 1, data: s }))).toEqual(s)
  })
})
