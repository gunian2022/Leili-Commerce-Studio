<script setup lang="ts">
import { ref, computed, onBeforeUnmount } from 'vue'
import { ElDialog } from 'element-plus'
import { Sparkles } from '@lucide/vue'
import { api, reason } from './api'
import { useStudio } from './store'
import { listProviders, type ProviderInfo } from './modelApi'

const props = defineProps<{ ids: string[]; description: string; disabled?: boolean; append?: boolean }>()
const emit = defineEmits<{ apply: [text: string] }>()
const store = useStudio(),
  visible = ref(false),
  loading = ref(false),
  busy = ref(false),
  error = ref(''),
  choice = ref('local'),
  options = ref<ProviderInfo[]>([])
const selected = computed(() => options.value.find((p) => p.id === choice.value))
const ids = computed(() => [...new Set(props.ids)])
const snapshot = computed(() => JSON.stringify([ids.value, props.description]))
let closed = false
onBeforeUnmount(() => {
  closed = true
})
async function open() {
  if (busy.value || loading.value) return
  error.value = ''
  choice.value = 'local'
  visible.value = true
  options.value = []
  loading.value = true
  try {
    options.value = await listProviders('text')
  } catch (e) {
    error.value = reason(e) + '，仍可本地处理'
  } finally {
    loading.value = false
  }
}
async function write() {
  if (busy.value || props.disabled || !ids.value.length) return
  const source = snapshot.value
  const cloud = choice.value !== 'local'
  const provider = selected.value
  if (cloud && !provider && !(choice.value === 'default' && store.caps?.ai_write)) return
  const input = ids.value.slice()
  const description = props.append ? '' : props.description.slice(0, 2600)
  busy.value = true
  error.value = ''
  const output: string[] = []
  try {
    for (let i = 0; i < input.length; i += 9) {
      if (closed) return
      if (source !== snapshot.value) throw Error('素材或描述已更改，请重新分析')
      const r = await api.assist({ asset_ids: input.slice(i, i + 9), description }, cloud, provider?.id)
      output.push(r.text.replace(/@图(\d+)/g, (_, n) => '@图' + (Number(n) + i)))
    }
    if (closed) return
    if (source !== snapshot.value) throw Error('素材或描述已更改，请重新分析')
    emit('apply', output.join('\n'))
    visible.value = false
  } catch (e) {
    error.value = reason(e) + (cloud ? '。请先核对服务商的调用记录。' : '')
  } finally {
    busy.value = false
  }
}
</script>
<template>
  <button
    type="button"
    class="textAction"
    :disabled="disabled || !ids.length || busy || loading"
    @click="open"
  >
    <Sparkles />AI 帮写
  </button>
  <ElDialog
    append-to-body
    v-if="visible"
    :model-value="true"
    title="根据图片填写商品信息"
    width="500px"
    :close-on-click-modal="false"
    :show-close="!busy"
    :close-on-press-escape="!busy"
    @close="visible = false"
  >
    <div class="flow">
      <select v-model="choice" aria-label="分析图片的模型" :disabled="loading || busy">
        <option value="local">本地提取 · 尺寸和参考色</option>
        <option v-if="store.caps?.ai_write" value="default">服务器默认文案模型</option>
        <option v-for="p in options" :key="p.id" :value="p.id">{{ p.name }} · {{ p.model }}</option>
      </select>
      <p v-if="loading">正在加载模型…</p>
      <p v-else-if="choice === 'local'" class="note">
        本地分析 {{ ids.length }} 张图片，不外发。要识别商品外观和细节，请在<RouterLink
          class="textAction"
          to="/models"
          target="_blank"
          rel="noopener"
          >模型配置</RouterLink
        >添加支持看图的文本模型，重新打开此窗口后选择。
      </p>
      <p class="note" v-else>
        请确认模型支持图片输入。将发送 {{ ids.length }} 张图片{{
          append ? '' : '及当前描述的前 2600 字'
        }}至 {{ selected ? selected.model + ' · ' + selected.base_url : '服务器默认文案服务' }}，最多调用
        {{ Math.ceil(ids.length / 9) }} 次，可能产生费用。
      </p>
      <p v-if="error" role="alert" class="danger">{{ error }}</p>
    </div>
    <template #footer>
      <div class="bar">
        <span class="grow"></span
        ><button class="btn" :disabled="busy" @click="visible = false">取消</button
        ><button class="btn dark" :disabled="disabled || busy || !ids.length || loading" @click="write">
          {{ busy ? '分析中…' : choice === 'local' ? '本地提取' : '确认发送并分析' }}
        </button>
      </div>
    </template>
  </ElDialog>
</template>
