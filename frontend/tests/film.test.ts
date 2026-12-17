import { expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { parse, compileTemplate } from 'vue/compiler-sfc'
import { takePrompt, cloudRecipe } from '../src/film'

it('consumes only a fresh handoff scoped to this account and route', () => {
  const token = '7569fa96-8745-48fc-b55c-1cc1170131f4'
  const key = 'leili:agent:alice:' + token
  const store = new Map([
    [
      key,
      JSON.stringify({ prompt: '咖啡杯', expires: Date.now() + 30000, path: '/create/video-creation' }),
    ],
  ])
  const storage = {
    getItem: (id: string) => store.get(id) || null,
    removeItem: (id: string) => store.delete(id),
  }
  expect(takePrompt(storage, 'alice', token, '/create/video-editing')).toBe('')
  expect(takePrompt(storage, 'bob', token, '/create/video-creation')).toBe('')
  expect(takePrompt(storage, 'alice', token, '/create/video-creation')).toBe('咖啡杯')
  expect(takePrompt(storage, 'alice', token, '/create/video-creation')).toBe('')
  store.set(
    key,
    JSON.stringify({ prompt: 'old', expires: Date.now() - 1000, path: '/create/video-creation' }),
  )
  expect(takePrompt(storage, 'alice', token, '/create/video-creation')).toBe('')
})

it('keeps local audio, captions and filters out of a paid request', () => {
  const recipe = initialRecipe('video-editing')
  Object.assign(recipe, {
    sounds: ['s'],
    clips: ['clip'],
    effect: 'warm',
    end: 4,
    script: 'slow push',
    provider_id: 'provider',
    remote_mode: 'extend',
  })
  const result = cloudRecipe(recipe)
  expect(result).toMatchObject({
    sounds: [],
    clips: ['clip'],
    effect: 'normal',
    captions: false,
    end: 0,
    remote_mode: 'extend',
  })
  expect(recipe.sounds).toEqual(['s'])
})
import { moveItem, shape, makeShots, initialRecipe, applyPrompt, exportRatios } from '../src/film'

it('retains the selected export and deduplicates additional formats against the first clip', () => {
  const clips = [{ width: 1280, height: 720 }]
  expect(exportRatios('auto', clips, ['1:1', '16:9', '9:16'])).toEqual(['auto', '1:1', '9:16'])
  expect(exportRatios('1:1', clips, ['1:1', '16:9'])).toEqual(['1:1', '16:9'])
})

it('imports the assistant prompt once without replacing existing copy', () => {
  const recipe = initialRecipe('video-creation')
  applyPrompt(recipe, '保温杯')
  expect(recipe.facts).toBe('保温杯')
  applyPrompt(recipe, '书包')
  expect(recipe.facts).toBe('保温杯')
  const other = initialRecipe('video-replica')
  applyPrompt(other, '保温杯')
  expect(other.facts).toBe('')
})

it('updates the automatic output shape after dragging while keeping manual choices', () => {
  const clips = [
    { width: 640, height: 360 },
    { width: 720, height: 1280 },
  ]
  expect(shape('auto', clips)).toBe('16:9')
  moveItem(clips, 1, 0)
  expect(shape('auto', clips)).toBe('9:16')
  expect(shape('3:4', clips)).toBe('3:4')
  moveItem(clips, 0, -1)
  expect(shape('auto', clips)).toBe('9:16')
})
it('splits copy into short editable storyboard cards', () => {
  expect(makeShots('杯子', '双层。红色\n350ml')).toEqual(['杯子', '双层', '红色', '350ml'])
  expect(makeShots('', '很'.repeat(200)).every((line) => line.length <= 72)).toBe(true)
})
it('compiles all video workspace event handlers after formatting', () => {
  const file = readFileSync(new URL('../src/Film.vue', import.meta.url), 'utf8')
  const { descriptor } = parse(file)
  const compiled = compileTemplate({
    id: 'film',
    filename: 'Film.vue',
    source: descriptor.template!.content,
  })
  expect(compiled.errors).toEqual([])
})
