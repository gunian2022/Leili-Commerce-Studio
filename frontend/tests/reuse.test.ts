import { it, expect, vi } from 'vitest'
import { holdImages, takeImages, canAnimate } from '../src/reuse'
import type { Asset } from '../src/api'

it('图转视频只允许当前工作空间在指定页面接收一次', () => {
  const input = [{ id: 'a', width: 768, height: 1024 }] as Asset[]
  const token = holdImages('scope', 'video-creation', input)
  expect(takeImages('other', 'video-creation', token)).toEqual([])
  expect(takeImages('scope', 'product-video-pro', token)).toEqual([])
  expect(takeImages('scope', 'video-creation', token)).toEqual(input)
  expect(takeImages('scope', 'video-creation', token)).toEqual([])
  vi.useFakeTimers()
  try {
    const old = holdImages('scope', 'product-video-pro', input)
    vi.advanceTimersByTime(301000)
    expect(takeImages('scope', 'product-video-pro', old)).toEqual([])
  } finally {
    vi.useRealTimers()
  }
})
it('拒绝视频规格之外的图片', () => {
  expect(canAnimate({ width: 200, height: 1024 })).toBe(false)
  expect(canAnimate({ width: 240, height: 2000 })).toBe(false)
  expect(canAnimate({ width: 768, height: 1024 })).toBe(true)
})
