<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from 'vue'
import { ScanText } from '@lucide/vue'
import { prefix, reason } from './api'
import { confirmAction } from './dialogs'
import { intelApi, ocrNotice, ocrQueue, type Form, type ImageInput } from './intel'
import type { ProviderInfo } from './modelApi'

const props = defineProps<{
  form: Form
  items: ImageInput[]
  providers: ProviderInfo[]
  disabled: boolean
}>()
const emit = defineEmits<{ busy: [value: boolean] }>()
const selected = ref(''),
  running = ref(false),
  stop = ref(false),
  status = ref(''),
  error = ref('')
const provider = computed(() => props.providers.find((m) => m.id === selected.value))
const batch = props.form.tool === 'batch-risk'
const records = computed(() => (batch ? props.items : [props.form]))
const queue = computed(() => ocrQueue(records.value))
onBeforeUnmount(() => {
  stop.value = true
})
async function recognize() {
  const p = provider.value
  const ids = queue.value
  if (!p || !ids.length || running.value || props.disabled) return
  running.value = true
  stop.value = false
  status.value = ''
  error.value = ''
  emit('busy', true)
  try {
    if (
      !(await confirmAction(
        ocrNotice(ids.length, p),
        '确认发送图片识别文字',
        '确认调用 ' + ids.length + ' 次',
      ))
    )
      return
    let finished = 0,
      empty = 0
    for (const id of ids) {
      if (stop.value) break
      status.value = '识别中　' + (finished + 1) + ' / ' + ids.length
      const result = await intelApi.ocr(id, p)
      for (const row of records.value) if (row.asset === id && !row.body.trim()) row.body = result.text
      if (!result.text) empty++
      finished++
    }
    status.value =
      (stop.value ? '已停止，' : '') +
      '处理 ' +
      finished +
      ' / ' +
      ids.length +
      ' 张，其中 ' +
      empty +
      ' 张未识别到文字。请按原图核对。'
  } catch (e) {
    error.value = reason(e) + ' 已停止后续请求，已填入的结果保留。'
    status.value = ''
  } finally {
    running.value = false
    emit('busy', false)
  }
}
</script>
<template>
  <div class="ii-detail flow">
    <label
      ><RouterLink to="/models" class="configLink">配置模型</RouterLink>图中文字
      <select v-model="selected" :disabled="running || disabled">
        <option value="">本地 · 人工核对</option>
        <option v-for="p in providers" :key="p.id" :value="p.id">
          云端 OCR · {{ p.name }} · {{ p.model }}
        </option>
      </select>
    </label>
    <small v-if="!provider"
      >手动填写，或选择支持图片输入的多模态模型识别文字。仅在确认后发送待检图片。</small
    >
    <template v-else>
      <small
        >目标 {{ provider.base_url }} · {{ provider.model
        }}<br />仅识别待检图中未填文字的项，已填写的内容不会被覆盖。{{
          batch ? '重复图只调用一次。' : ''
        }}</small
      >
      <button
        type="button"
        v-if="!running"
        class="btn"
        :disabled="!queue.length || disabled"
        @click="recognize"
      >
        <ScanText />识别文字 · {{ queue.length }} 次调用
      </button>
      <button v-else-if="batch" type="button" class="btn" :disabled="stop" @click="stop = true">
        {{ stop ? '等待当前请求结束' : '当前图片完成后停止' }}
      </button>
    </template>
    <p role="status" v-if="status">{{ status }}</p>
    <p role="alert" v-if="error" class="danger">{{ error }}</p>
    <template v-if="batch && items.length">
      <b>逐行核对 · {{ items.length }} 条</b>
      <div class="ocr-review">
        <div class="row" v-for="row in items" :key="row.row">
          <a
            v-if="row.asset"
            target="_blank"
            rel="noopener"
            :href="prefix + '/assets/' + row.asset + '/file'"
            ><img :src="prefix + '/assets/' + row.asset + '/file'" :alt="row.title" loading="lazy"
          /></a>
          <label class="grow"
            >第 {{ row.row }} 行 · {{ row.sku || row.title }}
            <textarea
              v-if="row.asset"
              v-model="row.body"
              maxlength="5000"
              :disabled="running"
              rows="2"
              placeholder="填写或核对图中文字"
            />
            <span v-else class="danger">图片缺失或重名，请改用资源 ID</span>
          </label>
        </div>
      </div>
    </template>
  </div>
</template>
<style scoped>
.ocr-review {
  max-height: 270px;
  overflow: auto;
}
.ocr-review .row {
  padding: 10px 4px;
  border-top: 1px solid var(--line);
}
.ocr-review label,
.ii-detail small {
  overflow-wrap: anywhere;
}
.ocr-review img {
  width: 74px;
  height: 74px;
  object-fit: contain;
  background: white;
  border-radius: 8px;
}
</style>
