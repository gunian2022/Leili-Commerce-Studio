<script setup lang="ts">
import { ref } from 'vue'
import { Images, Upload, X } from '@lucide/vue'
import AssetChooser from './AssetChooser.vue'
import { api, prefix, reason, type Asset } from './api'
import type { Form } from './intel'
const props = defineProps<{ form: Form }>()
const emit = defineEmits<{ busy: [value: boolean] }>()
const pool = ref(false),
  error = ref(''),
  reference = ref(false),
  busy = ref(false)
function choose(refs: boolean) {
  reference.value = refs
  pool.value = true
}
function picked(items: Asset[]) {
  const f = props.form
  if (reference.value) f.refs = Array.from(new Set([...f.refs, ...items.map((a) => a.id)])).slice(0, 20)
  else {
    const id = items[0]?.id || null
    if (f.asset && f.asset !== id) f.body = ''
    f.asset = id
  }
}
async function upload(e: Event, refs: boolean) {
  const input = e.target as HTMLInputElement
  const files = Array.from(input.files || [])
  input.value = ''
  error.value = ''
  if (files.length > (refs ? 20 - props.form.refs.length : 1)) {
    error.value = '图片数量超限，请分批选择'
    return
  }
  reference.value = refs
  emit('busy', true)
  busy.value = true
  try {
    for (const f of files) {
      if (f.size > 10485760) throw new Error(f.name + ' 超过 10 MB')
      picked([await api.upload(f)])
    }
  } catch (e) {
    error.value = reason(e)
  } finally {
    busy.value = false
    emit('busy', false)
  }
}
</script>
<template>
  <div class="flow">
    <div v-for="refs in form.tool === 'batch-risk' ? [true] : [false, true]" :key="String(refs)">
      <div class="bar split">
        <b>{{ refs ? '参考图片 ' + form.refs.length + ' / 20' : '待检图片' }}</b>
        <div class="row" v-if="!refs || form.refs.length < 20">
          <label class="btn small"
            ><Upload />上传<input
              type="file"
              hidden
              :multiple="refs"
              accept="image/png,image/jpeg,image/webp"
              :disabled="busy"
              @change="upload($event, refs)"
          /></label>
          <button class="btn small" type="button" :disabled="busy" @click="choose(refs)">
            <Images />资源池
          </button>
        </div>
      </div>
      <div class="ii-images">
        <div v-for="(id, i) in refs ? form.refs : form.asset ? [form.asset] : []" :key="id">
          <a :href="prefix + '/assets/' + id + '/file'" target="_blank" rel="noopener"
            ><img
              :src="prefix + '/assets/' + id + '/file'"
              :alt="(refs ? '参考图' : '待检图') + (i + 1)"
          /></a>
          <button
            type="button"
            class="icon"
            aria-label="移除图片"
            :disabled="busy"
            @click="refs ? form.refs.splice(i, 1) : ((form.asset = null), (form.body = ''))"
          >
            <X />
          </button>
        </div>
      </div>
      <small>{{
        refs
          ? '选择有权使用、角度一致的参考图。无需重复加入待检图。'
          : '单张 JPG / PNG / WebP，≤ 10 MB。点击预览图可放大核对。'
      }}</small>
    </div>
    <p v-if="busy || error" role="status" class="danger">{{ busy ? '正在上传…' : error }}</p>
    <AssetChooser
      v-if="pool"
      :limit="reference ? 20 - form.refs.length : 1"
      @picked="picked"
      @close="pool = false"
    />
  </div>
</template>
