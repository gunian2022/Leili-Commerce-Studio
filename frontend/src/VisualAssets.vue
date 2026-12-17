<script setup lang="ts">
import { ref } from 'vue'
import { ChevronLeft, Images, Upload, FolderOpen, X, ImagePlus, Plus } from '@lucide/vue'
import AssetChooser from './AssetChooser.vue'
import { api, reason, type Asset } from './api'
import { useStudio } from './store'
const props = defineProps<{ title: string; limit: number; required?: boolean }>()
const items = defineModel<Asset[]>({ required: true }),
  busy = defineModel<boolean>('busy', { required: true })
const store = useStudio(),
  picker = ref(false),
  input = ref<HTMLInputElement>(),
  folder = ref<HTMLInputElement>(),
  progress = ref(''),
  over = ref(false)
function append(data: Asset[]) {
  const existing = new Set(items.value.map((a) => a.id))
  items.value = [...items.value, ...data.filter((x) => !existing.has(x.id))].slice(0, props.limit)
}
async function add(files: File[]) {
  if (busy.value || !files.length) return
  const slots = props.limit - items.value.length
  if (files.length > slots) return store.toast('最多再选 ' + slots + ' 张，请缩小选择范围')
  if (files.some((f) => f.size > 10485760 || !/\.(png|webp|jpe?g)$/i.test(f.name)))
    return store.toast('请使用单张不超过 10 MiB 的 JPG、PNG 或 WebP')
  busy.value = true
  try {
    for (let i = 0; i < files.length; i += 3) {
      progress.value = '上传 ' + (i + 1) + ' / ' + files.length
      const part = await Promise.allSettled(files.slice(i, i + 3).map(api.upload))
      append(part.flatMap((p) => (p.status === 'fulfilled' ? [p.value] : [])))
      const err = part.find((p) => p.status === 'rejected')
      if (err) throw err.reason
    }
  } catch (e) {
    store.report(new Error(reason(e)))
  } finally {
    busy.value = false
    progress.value = ''
  }
}
function choose(el?: HTMLInputElement) {
  if (el?.files) {
    add(Array.from(el.files).filter((f) => f.webkitRelativePath.split('/').length <= 2))
    el.value = ''
  }
}
function drop(e: DragEvent) {
  over.value = false
  if (e.dataTransfer?.files.length) add(Array.from(e.dataTransfer.files))
}
function move(a: number, b: number) {
  if (a === b || a < 0 || a >= items.value.length || busy.value) return
  const ordered = items.value.slice()
  ordered.splice(b, 0, ...ordered.splice(a, 1))
  items.value = ordered
}
function reorder(e: DragEvent, i: number) {
  over.value = false
  const id = e.dataTransfer?.getData('text/asset')
  if (id)
    move(
      items.value.findIndex((a) => a.id === id),
      i,
    )
  else drop(e)
}
defineExpose({ add })
</script>
<template>
  <div
    class="vpicker"
    :class="{ over }"
    @dragover.prevent="over = true"
    @dragleave="over = false"
    @drop.prevent="drop"
  >
    <div class="row split">
      <b><em v-if="required">*</em>{{ title }}</b
      ><small>{{ progress || items.length + ' / ' + limit }}</small>
    </div>
    <div v-if="items.length" class="vthumbs">
      <div
        v-for="(item, i) in items"
        :key="item.id"
        draggable="true"
        @dragstart="$event.dataTransfer?.setData('text/asset', item.id)"
        @dragover.prevent
        @drop.stop.prevent="reorder($event, i)"
      >
        <img draggable="false" :src="item.url" :alt="item.name" /><span>{{ i + 1 }}</span>
        <button
          type="button"
          v-if="i"
          :aria-label="'前移第 ' + (i + 1) + ' 张'"
          class="shift"
          :disabled="busy"
          @click="move(i, i - 1)"
        >
          <ChevronLeft />
        </button>
        <button
          type="button"
          :aria-label="'移除第 ' + (i + 1) + ' 张'"
          :disabled="busy"
          @click="items = items.filter((a) => a.id !== item.id)"
        >
          <X />
        </button>
      </div>
      <button
        type="button"
        v-if="limit > items.length"
        class="vplus"
        aria-label="添加图片"
        @click="input?.click()"
        :disabled="busy"
      >
        <Plus />
      </button>
    </div>
    <div v-if="items.length < limit" class="vdock" :class="{ filled: items.length }">
      <ImagePlus v-if="!items.length && required" class="vuicon" />
      <div class="row">
        <button type="button" class="btn dark" :disabled="busy" @click="input?.click()">
          <Upload />本地上传
        </button>
        <button type="button" class="btn" :disabled="busy" @click="picker = true">
          <Images />资源池
        </button>
        <button
          type="button"
          v-if="limit > 9"
          class="icon"
          aria-label="上传文件夹"
          title="上传文件夹"
          :disabled="busy"
          @click="folder?.click()"
        >
          <FolderOpen />
        </button>
      </div>
      <small v-if="!items.length && required">拖拽或粘贴图片 · 单张最多 10 MiB</small>
    </div>
    <input
      hidden
      type="file"
      ref="input"
      :multiple="limit > 1"
      accept="image/jpeg,image/png,image/webp"
      @change="choose(input)"
    />
    <input hidden type="file" ref="folder" multiple webkitdirectory @change="choose(folder)" />
    <AssetChooser v-if="picker" :limit="limit - items.length" @close="picker = false" @picked="append" />
  </div>
</template>
