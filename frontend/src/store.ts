import { defineStore } from 'pinia'
import { ref, computed, watch } from 'vue'
import { api, ApiError, reason, saveBlob, type Asset, type Job, type Capabilities } from './api'
import {
  clone,
  fingerprint,
  countOutputs,
  fresh,
  hydrate,
  normalizeRefs,
  validation,
  type Create,
} from './editor'
type Submission = { key: string; id?: string }
function read(k: string) {
  try {
    return sessionStorage.getItem(k)
  } catch {
    return null
  }
}
function save(k: string, v: string) {
  try {
    sessionStorage.setItem(k, v)
  } catch {
    /* 编辑仍然可用 */
  }
}
export const useStudio = defineStore('mediaStudio', () => {
  const draft = ref<Create>(fresh())
  const scope = ref(''),
    ready = ref(false)
  const storageKey = (part: string) => 'leili:v2:' + scope.value + ':' + part
  const pending = ref(new Map<string, Submission>())
  function remember() {
    if (scope.value) save(storageKey('pending'), JSON.stringify([...pending.value]))
  }
  const assets = ref<Record<string, Asset>>({})
  const count = computed(() => countOutputs(draft.value.settings))
  const caps = ref<Capabilities>(),
    connection = ref(''),
    busy = ref(false),
    uploading = ref(false)
  const notice = ref(''),
    error = ref(''),
    downloadBusy = ref(false)
  const active = ref<Job>(),
    preview = ref(0),
    restoring = ref(false)
  const duplicate = computed(
    () =>
      !!active.value &&
      ['queued', 'running'].includes(active.value.status) &&
      fingerprint(active.value.config) === fingerprint(draft.value),
  )
  const resumable = computed(() => !!pending.value.get(fingerprint(draft.value))?.id)
  let timer: ReturnType<typeof setTimeout>
  function toast(msg: string) {
    notice.value = msg
    clearTimeout(timer)
    timer = setTimeout(() => (notice.value = ''), 3500)
  }
  function report(e: unknown) {
    error.value = reason(e)
  }
  watch(
    draft,
    (d) => {
      if (scope.value) save(storageKey('draft'), JSON.stringify({ version: 1, data: d }))
    },
    { deep: true },
  )
  async function replace(data: Create) {
    if (uploading.value || restoring.value) {
      error.value = uploading.value ? '请等待图片上传完成后再复用配置' : '正在载入配置，请稍后重试'
      throw new Error(error.value)
    }
    restoring.value = true
    try {
      const all = await Promise.allSettled(data.asset_ids.map((id) => assets.value[id] || api.asset(id)))
      for (const result of all)
        if (result.status === 'fulfilled') assets.value[result.value.id] = result.value
      const failed = all.find((r) => r.status === 'rejected')
      if (failed) throw failed.reason
      draft.value = clone(data)
      error.value = ''
    } catch (e) {
      report(e)
      throw e
    } finally {
      restoring.value = false
    }
  }
  async function init() {
    ready.value = false
    connection.value = ''
    try {
      const capabilities = await api.capabilities()
      if (!capabilities.draft_scope) throw new Error('无法确认工作空间，请检查服务版本')
      caps.value = capabilities
      if (scope.value !== capabilities.draft_scope) {
        assets.value = {}
        active.value = undefined
        error.value = ''
        notice.value = ''
        scope.value = capabilities.draft_scope
        draft.value = hydrate(read(storageKey('draft')))
        try {
          const entries = JSON.parse(read(storageKey('pending')) || '[]')
          pending.value = new Map(
            entries.filter(
              (entry: unknown) =>
                Array.isArray(entry) &&
                typeof entry[0] === 'string' &&
                typeof entry[1]?.key === 'string' &&
                (!entry[1].id || typeof entry[1].id === 'string'),
            ),
          )
        } catch {
          pending.value.clear()
        }
      }
      await replace(draft.value).catch(() => {})
      const id = read(storageKey('job'))
      if (id) {
        try {
          setJob(await api.job(id))
        } catch (e) {
          if (e instanceof ApiError && e.status === 404) setJob()
          else report(e)
        }
      }
      ready.value = true
    } catch (e) {
      connection.value = reason(e)
    }
  }
  function setJob(job?: Job) {
    active.value = job
    save(storageKey('job'), job?.id || '')
    if (job && ['failed', 'succeeded'].includes(job.status)) {
      for (const [body, entry] of pending.value) if (entry.id === job.id) pending.value.delete(body)
      remember()
    }
  }
  function reset() {
    draft.value = fresh()
    setJob()
    error.value = ''
  }
  function add(list: Asset[]) {
    for (const a of list) {
      assets.value[a.id] = a
      if (!draft.value.asset_ids.includes(a.id) && draft.value.asset_ids.length < 9)
        draft.value.asset_ids.push(a.id)
    }
  }
  async function upload(files: File[], attach = true) {
    if (uploading.value || restoring.value) return []
    const original = draft.value
    uploading.value = true
    error.value = ''
    const valid: Asset[] = [],
      errors: string[] = []
    try {
      for (const f of files) {
        if (attach ? draft.value.asset_ids.length >= 9 : valid.length >= 50) {
          errors.push(attach ? '超过 9 张的图片已跳过' : '资源池单次最多上传 50 张')
          break
        }
        if (f.size > 10 * 1024 * 1024 || !['image/png', 'image/jpeg', 'image/webp'].includes(f.type)) {
          errors.push(f.name + ' 格式不支持或超过 10 MB')
          continue
        }
        try {
          const a = await api.upload(f)
          if (attach && draft.value !== original) return valid
          valid.push(a)
          if (attach) add([a])
        } catch (e) {
          if (attach && draft.value !== original) return valid
          errors.push(f.name + ' ' + reason(e))
        }
      }
      error.value = errors.slice(0, 3).join('，')
      return valid
    } finally {
      uploading.value = false
    }
  }
  async function generate(revision?: number) {
    if (!ready.value || busy.value || uploading.value || restoring.value || duplicate.value) return
    error.value = validation(draft.value)
    if (error.value) return
    if (
      !resumable.value &&
      draft.value.model === 'cloud' &&
      !draft.value.provider_id &&
      !caps.value?.cloud
    ) {
      error.value = '云端模型未配置，请改用本地排版'
      return
    }
    busy.value = true
    const payload = clone(normalizeRefs(draft.value)),
      body = fingerprint(payload)
    try {
      const entry = pending.value.get(body) ?? { key: crypto.randomUUID() }
      pending.value.set(body, entry)
      remember()
      const job = entry.id ? await api.job(entry.id) : await api.create(payload, entry.key, revision)
      pending.value.set(body, { ...entry, id: job.id })
      remember()
      setJob(job)
      return job
    } catch (e) {
      if (e instanceof ApiError && [404, 409, 422].includes(e.status)) {
        pending.value.delete(body)
        remember()
      }
      report(e)
    } finally {
      busy.value = false
    }
  }
  async function download(ids: string[]) {
    if (!ids.length || downloadBusy.value) return
    if (ids.length > 100) {
      error.value = '一次最多下载 100 条记录，请分批选择'
      return
    }
    downloadBusy.value = true
    try {
      saveBlob(await api.zip(ids), '磊励创作-' + new Date().toISOString().slice(0, 10) + '.zip')
    } catch (e) {
      report(e)
    } finally {
      downloadBusy.value = false
    }
  }
  return {
    draft,
    assets,
    active,
    duplicate,
    ready,
    resumable,
    count,
    caps,
    connection,
    busy,
    uploading,
    restoring,
    notice,
    error,
    preview,
    downloadBusy,
    toast,
    report,
    replace,
    init,
    setJob,
    reset,
    add,
    upload,
    generate,
    download,
  }
})
