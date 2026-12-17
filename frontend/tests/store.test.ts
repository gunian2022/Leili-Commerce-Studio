import { beforeEach, afterEach, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { api, ApiError, type Job } from '../src/api'
import { useStudio } from '../src/store'
import { fresh } from '../src/editor'

beforeEach(() => {
  setActivePinia(createPinia())
  vi.spyOn(api, 'capabilities').mockResolvedValue({
    draft_scope: 'first',
    profiles: [],
    cloud: false,
    ai_write: false,
  })
  const values = new Map<string, string>()
  vi.stubGlobal('sessionStorage', {
    getItem: (k: string) => values.get(k) ?? null,
    setItem: (k: string, v: string) => values.set(k, v),
  })
})
afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

async function submitFixture() {
  const store = useStudio()
  await store.init()
  const s = fresh()
  s.asset_ids = ['a'.repeat(32)]
  store.draft = s
  const job: Job = {
    id: 'test',
    status: 'queued',
    config: { model: s.model, ...structuredCloneWithoutModel(s) },
    total: 1,
    created_at: new Date().toISOString(),
    outputs: [],
    error: null,
  }
  const submit = vi.spyOn(api, 'create').mockResolvedValue(job)
  return { store, job, submit }
}
function structuredCloneWithoutModel({ model, ...s }: ReturnType<typeof fresh>) {
  return structuredClone(s)
}

function uploadFixture() {
  const file = new File(['abc'], 'test.jpg', { type: 'image/jpeg' })
  const asset = { id: '9', width: 1, height: 1, name: file.name, url: '/img', created_at: '' }
  vi.spyOn(api, 'upload').mockResolvedValue(asset)
  return { file, asset }
}

it('上传尚未结束时拒绝复用，结束后允许切换商品', async () => {
  const { store } = await submitFixture()
  const { file, asset } = uploadFixture()
  const history = { ...fresh(), description: '商品 B' }
  const uploading = store.upload([file])
  await expect(store.replace(history)).rejects.toThrow('上传')
  await uploading
  expect(store.draft.asset_ids).toEqual(['a'.repeat(32), asset.id])
  await store.replace(history)
  expect(store.draft).toEqual(history)
})
it('复用配置期间不会启动新的商品上传或第二次复用', async () => {
  const { store } = await submitFixture()
  const { file } = uploadFixture()
  const history = { ...fresh(), description: '商品 B' }
  const restoring = store.replace(history)
  const uploading = store.upload([file])
  await expect(store.replace(fresh())).rejects.toThrow()
  expect(await uploading).toEqual([])
  await restoring
  expect(store.draft).toEqual(history)
})
it('重置后到达的上传结果不会添加到新商品', async () => {
  const { store } = await submitFixture()
  const { file } = uploadFixture()
  const uploading = store.upload([file])
  store.reset()
  await uploading
  expect(store.draft.asset_ids).toEqual([])
})
it('只规范化图片引用的全角数字，服务端返回半角引用时仍能阻止重复提交', async () => {
  const { store, job, submit } = await submitFixture()
  store.draft.description = '规格２ @图１'
  job.config.description = '规格２ @图1'
  await store.generate()
  expect(submit.mock.calls[0][0].description).toBe('规格２ @图1')
  expect(store.duplicate).toBe(true)
  expect(store.resumable).toBe(true)
})

it('排队期间阻止同一配置重复提交，允许修改或完成后再发', async () => {
  const { store, job, submit } = await submitFixture()
  await store.generate()
  await store.generate()
  expect(submit).toHaveBeenCalledTimes(1)
  store.draft.description = '已更改'
  await store.generate()
  expect(submit).toHaveBeenCalledTimes(2)
  store.draft.description = ''
  store.setJob({ ...job, status: 'succeeded' })
  await store.generate()
  expect(submit).toHaveBeenCalledTimes(3)
})
it('请求超时后恢复草稿并复用提交键', async () => {
  const { store, submit } = await submitFixture()
  submit.mockRejectedValueOnce(new ApiError('请求超时', 0))
  await store.generate()
  expect(store.error).toBe('请求超时')
  setActivePinia(createPinia())
  const second = useStudio()
  vi.spyOn(api, 'asset').mockRejectedValue(new Error('unavailable'))
  await second.init()
  await second.generate()
  expect(submit).toHaveBeenCalledTimes(2)
  expect(submit.mock.calls[1][1]).toBe(submit.mock.calls[0][1])
})
it('素材失效时保留仍能从草稿恢复的其他图片', async () => {
  const { store } = await submitFixture()
  const asset = {
    id: 'b'.repeat(32),
    url: '/img',
    name: 'still.jpg',
    width: 10,
    height: 10,
    created_at: '',
  }
  store.draft.asset_ids.push(asset.id)
  vi.spyOn(api, 'asset')
    .mockRejectedValueOnce(new ApiError('找不到素材', 404))
    .mockResolvedValueOnce(asset)
  await store.init()
  expect(store.assets[asset.id]).toEqual(asset)
  expect(store.draft.asset_ids).toHaveLength(2)
  expect(store.error).toContain('素材')
})
it('未启用云端模型时不提交', async () => {
  const { store, submit } = await submitFixture()
  store.draft.model = 'cloud'
  await store.generate()
  expect(submit).not.toHaveBeenCalled()
  expect(store.error).toContain('云端')
})
it('关闭展示再提交只打开已排队的记录', async () => {
  const { store, job, submit } = await submitFixture()
  await store.generate()
  store.setJob()
  vi.spyOn(api, 'job').mockResolvedValue({ ...job, status: 'running' })
  await store.generate()
  expect(submit).toHaveBeenCalledTimes(1)
  expect(store.active?.status).toBe('running')
})
it('切换账户前不读取个人草稿，切换后不复用旧资料', async () => {
  const { store } = await submitFixture()
  store.draft.description = '私人商品资料'
  await Promise.resolve()
  setActivePinia(createPinia())
  expect(useStudio().draft.description).toBe('')
  vi.mocked(api.capabilities).mockResolvedValue({
    draft_scope: 'second',
    profiles: [],
    cloud: false,
    ai_write: false,
  })
  await store.init()
  expect(store.draft.description).toBe('')
  expect(store.draft.asset_ids).toEqual([])
})
it('无效文件不占最后一个名额', async () => {
  const { store } = await submitFixture()
  store.draft.asset_ids = Array.from({ length: 8 }, (_, i) => String(i))
  const { file } = uploadFixture()
  await store.upload([new File(['a'], 'wrong.txt'), file])
  expect(store.draft.asset_ids).toContain('9')
  expect(store.error).toContain('wrong.txt')
})
