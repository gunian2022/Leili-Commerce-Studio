<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElDialog } from 'element-plus'
import { Video, Check } from '@lucide/vue'
import { reason } from './api'
import { useStudio } from './store'
import { saveResults, holdImages, canAnimate } from './reuse'
const props = defineProps<{
  source: 'studio' | 'visual'
  jobId: string
  outputs: { id: string; url: string; width: number; height: number }[]
}>()
const router = useRouter(),
  studio = useStudio()
const opened = ref(false),
  busy = ref(false),
  ids = ref<string[]>([]),
  error = ref('')
const target = ref<'video-creation' | 'product-video-pro' | 'pool'>('video-creation')
const max = computed(() => (target.value === 'product-video-pro' ? 6 : 50))
const valid = computed(
  () =>
    new Set(
      props.outputs.filter((x) => target.value !== 'video-creation' || canAnimate(x)).map((x) => x.id),
    ),
)
function show() {
  error.value = ''
  target.value = 'video-creation'
  ids.value = Array.from(valid.value).slice(0, 6)
  opened.value = true
}
function toggle(id: string) {
  const i = ids.value.indexOf(id)
  if (i >= 0) ids.value.splice(i, 1)
  else if (ids.value.length < max.value) ids.value.push(id)
}
let closed = false
onBeforeUnmount(() => {
  closed = true
})
async function send() {
  if (busy.value || !ids.value.length) return
  error.value = ''
  busy.value = true
  const destination = target.value
  try {
    const assets = await saveResults(props.source, props.jobId, ids.value)
    if (closed) return
    if (destination !== 'pool') {
      const token = holdImages(studio.caps?.draft_scope, destination, assets)
      await router.push({ name: destination, query: { selection: token } })
    }
    opened.value = false
    studio.toast('已存入资源池 · ' + assets.length + ' 张')
  } catch (e) {
    error.value = reason(e)
  } finally {
    busy.value = false
  }
}
</script>
<template>
  <button class="btn" type="button" @click="show"><Video />转视频 / 存入资源池</button>
  <ElDialog
    v-if="opened"
    :model-value="true"
    title="选择要复用的成品"
    width="740px"
    append-to-body
    @close="opened = false"
    :show-close="!busy"
    :close-on-press-escape="!busy"
    :close-on-click-modal="!busy"
  >
    <div class="bar">
      <label
        >用途
        <select
          aria-label="成品用途"
          v-model="target"
          :disabled="busy"
          @change="ids = ids.filter((k) => valid.has(k)).slice(0, max)"
        >
          <option value="video-creation">视频创作</option>
          <option value="product-video-pro">万象汇影</option>
          <option value="pool">仅存入资源池</option>
        </select>
      </label>
      <span class="grow"></span>
      <button class="textAction" :disabled="busy" @click="ids = Array.from(valid).slice(0, max)">
        选取前 {{ Math.min(max, valid.size) }} 张
      </button>
      <button :disabled="busy" @click="ids = []">清空</button>
    </div>
    <p class="note">
      按勾选顺序存入资源池。超过 10 MiB 的图片使用白底 JPEG
      副本，保留原成品。转视频只填入素材，需在视频页确认生成。
    </p>
    <p v-if="valid.size !== outputs.length" class="note">
      尺寸不符合视频创作要求的图片已禁选，可改用万象汇影。
    </p>
    <div class="reuseGrid">
      <button
        v-for="(pic, i) in outputs"
        :key="pic.id"
        type="button"
        :aria-pressed="ids.includes(pic.id)"
        :aria-label="'选择第 ' + (i + 1) + ' 张成品'"
        :disabled="busy || !valid.has(pic.id) || (!ids.includes(pic.id) && ids.length >= max)"
        @click="toggle(pic.id)"
      >
        <img loading="lazy" :src="pic.url" :alt="'成品 ' + (i + 1)" />
        <span v-if="ids.includes(pic.id)"><Check />{{ ids.indexOf(pic.id) + 1 }}</span>
      </button>
    </div>
    <p v-if="error" class="danger" role="alert">{{ error }}</p>
    <template #footer
      ><div class="bar">
        已选 {{ ids.length }} / {{ max }} 张
        <span class="grow"></span>
        <button class="btn" :disabled="busy" @click="opened = false">取消</button>
        <button class="btn dark" :disabled="busy || !ids.length" @click="send">
          {{ busy ? '正在保存…' : target === 'pool' ? '存入资源池' : '保存并去创作' }}
        </button>
      </div></template
    >
  </ElDialog>
</template>
<style scoped>
.reuseGrid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(104px, 1fr));
  gap: 12px;
  max-height: 46vh;
  overflow: auto;
  margin-top: 14px;
}
.reuseGrid button {
  border: 2px solid var(--line);
  border-radius: 10px;
  position: relative;
  overflow: hidden;
}
.reuseGrid button[aria-pressed='true'] {
  border-color: var(--accent);
}
.reuseGrid img {
  width: 100%;
  aspect-ratio: 1;
  object-fit: contain;
}
.reuseGrid span {
  position: absolute;
  bottom: 4px;
  right: 4px;
  color: white;
  display: flex;
  gap: 2px;
  align-items: center;
  background: var(--ink);
  border-radius: 6px;
  padding: 3px 6px;
}
</style>
