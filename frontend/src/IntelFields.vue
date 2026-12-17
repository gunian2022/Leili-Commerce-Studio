<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Download, Plus, X } from '@lucide/vue'
import { reason, saveBlob } from './api'
import { confirmAction } from './dialogs'
import IntelAssets from './IntelAssets.vue'
import IntelOcr from './IntelOcr.vue'
import { intelApi, inputMeta, intents, languages, platforms, type Form, type ImageInput } from './intel'
import type { ProviderInfo } from './modelApi'
const props = defineProps<{ form: Form; providers: ProviderInfo[]; cloud: boolean }>()
const emit = defineEmits<{
  file: [file?: File]
  images: [items: ImageInput[]]
  busy: [value: boolean]
  run: []
}>()
const review = ref<ImageInput[]>([])
const ocrBusy = ref(false)
const assetsBusy = ref(false)
function assetPending(value: boolean) {
  assetsBusy.value = value
  emit('busy', value)
}
function ocrPending(value: boolean) {
  ocrBusy.value = value
  emit('busy', value)
}
const f = computed(() => props.form)
const tool = props.form.tool
const batch = tool.startsWith('batch-')
const risk = ['batch-risk', 'trademark', 'image-mark', 'patent', 'copyright'].includes(tool)
const image = ['image-mark', 'patent', 'copyright'].includes(tool)
const cap = tool === 'selling' ? 3000 : tool === 'copy' ? 2500 : 5000
const asin = ref(''),
  error = ref(''),
  pending = ref(false)
const available = computed(() => (f.value.engine === 'local' ? languages.slice(0, 2) : languages))
watch(
  () => f.value.engine,
  () => {
    if (!available.value.includes(f.value.language)) f.value.language = '英语'
  },
)
const template = computed(() =>
  tool === 'batch-copy'
    ? 'sku,title,body,keywords'
    : f.value.mode === 'image'
      ? 'sku,asset,body'
      : 'sku,title,body',
)
function download() {
  saveBlob(
    new Blob(['\uFEFF' + template.value + '\r\n'], { type: 'text/csv;charset=utf-8' }),
    tool + '-' + f.value.mode + '.csv',
  )
}
function resetFile() {
  emit('file', undefined)
  review.value = []
  emit('images', [])
  error.value = ''
}
async function pickFile(e: Event) {
  const input = e.target as HTMLInputElement
  resetFile()
  const file = input.files?.[0]
  if (!file) return
  pending.value = true
  emit('busy', true)
  try {
    if (file.size > 10485760) throw new Error('表格不能超过 10 MB')
    if (f.value.mode === 'image') {
      review.value = await intelApi.inputs(file)
      emit('images', review.value)
    }
    emit('file', file)
  } catch (e) {
    error.value = reason(e)
    input.value = ''
  } finally {
    pending.value = false
    emit('busy', false)
  }
}
async function retrieve() {
  pending.value = true
  emit('busy', true)
  error.value = ''
  try {
    const result = await intelApi.product(asin.value.trim())
    if (tool === 'copy') {
      if (f.value.competitors.length >= 4) throw new Error('最多可添加 4 个竞品')
      f.value.competitors.push([result.title, result.body].join('\n').slice(0, 2500))
    } else {
      if ((f.value.body || f.value.title) && !(await confirmAction('替换已填写的标题和正文？'))) return
      if (tool === 'listing') f.value.body = [result.title, result.body].join('\n').slice(0, 5000)
      else {
        f.value.title = result.title
        f.value.body = result.body
      }
    }
    asin.value = ''
  } catch (e) {
    error.value = reason(e)
  } finally {
    pending.value = false
    emit('busy', false)
  }
}
</script>
<template>
  <div class="flow">
    <template v-if="batch">
      <label>任务名称<input v-model="f.name" maxlength="64" required placeholder="最多 64 字" /></label>
      <label v-if="risk"
        >检测方式<select
          v-model="f.mode"
          :disabled="ocrBusy || pending || assetsBusy"
          @change="resetFile"
        >
          <option value="text">文字商标</option>
          <option value="image">图片商标</option>
        </select></label
      >
    </template>
    <template v-if="!batch && !risk">
      <label
        ><RouterLink class="configLink" to="/models">配置模型</RouterLink>处理引擎
        <select v-model="f.engine">
          <option value="local">
            {{ tool === 'translate' ? '本地 · 中英商品词典' : '本地 · 编辑规则' }}
          </option>
          <option v-if="cloud" value="cloud">云端 · 默认文本模型</option>
          <option v-for="m in providers" :key="m.id" :value="m.id">{{ m.name }} · {{ m.model }}</option>
        </select></label
      >
      <small v-if="f.engine !== 'local'"
        >请选择支持文本的模型。提交会发送填写的文本，可能产生费用。</small
      >
    </template>
    <template v-if="risk">
      <div class="ii-note">
        {{
          ['trademark', 'patent'].includes(tool) ? '美国站 US · ' : ''
        }}本地初筛仅使用你提供的资料。未连接商标、专利或版权数据库，结果不能判断侵权或授权状态。
      </div>
    </template>
    <div v-if="tool === 'agent'" class="ii-options">
      <button
        type="button"
        v-for="(title, id) in intents"
        :key="id"
        :aria-pressed="f.intent === id"
        @click="f.intent = String(id)"
      >
        {{ title }}
      </button>
    </div>
    <div v-if="['copy', 'listing', 'translate', 'batch-copy'].includes(tool)" class="ii-pair">
      <label v-if="tool === 'translate'"
        >原文语言<select v-model="f.source">
          <option>自动识别</option>
          <option v-for="v in languages" :key="v">{{ v }}</option>
        </select></label
      >
      <label v-else-if="tool !== 'listing'"
        >目标平台<select v-model="f.platform">
          <option v-for="platform in platforms" :key="platform">{{ platform }}</option>
        </select></label
      >
      <label
        >{{
          tool === 'translate'
            ? '目标语言'
            : f.engine === 'local' && tool !== 'listing'
              ? '栏目语言'
              : '输出语言'
        }}<select v-model="f.language">
          <option v-for="v in available" :key="v">{{ v }}</option>
        </select></label
      >
    </div>
    <label v-if="['copy', 'batch-copy'].includes(tool)"
      >提示词策略<select v-model="f.strategy">
        <option value="balanced">自然表达</option>
        <option value="search">关键词优先</option>
        <option value="brief">短句精简</option>
      </select></label
    >
    <template v-if="batch">
      <div class="bar split">
        <b>导入表格</b
        ><button class="textAction" type="button" @click="download"><Download />下载模板</button>
      </div>
      <input
        :key="f.mode"
        class="ii-file"
        type="file"
        required
        :disabled="ocrBusy || pending || assetsBusy"
        aria-label="单个表格"
        accept=".csv,.xlsx"
        @change="pickFile"
      />
      <small
        >CSV / XLSX · 单文件 ≤ 10 MB · 最多 {{ risk ? 200 : 5000 }} 条，忽略表头和全空行。{{
          f.mode === 'image'
            ? 'asset 填唯一资源名或 ID，body 可填已核对的文字。'
            : 'title 填标题，body 填描述，sku 可选。'
        }}</small
      >
      <label v-if="!risk"><input type="checkbox" v-model="f.check" /> 同时检测商标参考词</label>
      <p v-if="pending || error" role="status" class="danger">{{ error || '正在本地解析表格…' }}</p>
    </template>
    <fieldset v-if="image || f.mode === 'image'" class="ii-fieldset" :disabled="ocrBusy || pending">
      <IntelAssets :form="f" @busy="assetPending" />
    </fieldset>
    <IntelOcr
      v-if="tool === 'image-mark' || f.mode === 'image'"
      :form="f"
      :items="review"
      :providers="providers"
      :disabled="pending || assetsBusy"
      @busy="ocrPending"
    />
    <details v-if="['copy', 'listing', 'trademark'].includes(tool)" class="ii-detail">
      <summary>
        {{ tool === 'copy' ? '对标竞品 · ' + f.competitors.length + ' / 4' : '从本地商品库获取' }}
      </summary>
      <div class="flow">
        <div class="row">
          <input
            v-model.trim="asin"
            placeholder="ASIN 或 Amazon 商品链接"
            aria-label="输入竞品 ASIN 或链接"
            maxlength="2000"
            @keydown.enter.prevent="retrieve"
          /><button type="button" class="btn" :disabled="!asin || pending" @click="retrieve">
            获取
          </button>
        </div>
        <small
          >仅查询已在 <RouterLink to="/competitor-monitor">竞品监控</RouterLink> 保存的内容。{{
            tool === 'copy' ? '每条保留前 2500 字。' : '最多读取 5000 字正文。'
          }}</small
        >
        <p v-if="error" role="alert" class="danger">{{ error }}</p>
        <template v-if="tool === 'copy'">
          <div v-for="(_, i) in f.competitors" :key="i" class="row">
            <textarea
              v-model="f.competitors[i]"
              :aria-label="'竞品 ' + (i + 1)"
              maxlength="2500"
              rows="2"
              placeholder="竞品标题或文案"
              required
            />
            <button class="icon" type="button" aria-label="移除竞品" @click="f.competitors.splice(i, 1)">
              <X />
            </button>
          </div>
          <button
            type="button"
            class="btn small"
            v-if="f.competitors.length < 4"
            @click="f.competitors.push('')"
          >
            <Plus />手动添加竞品
          </button>
        </template>
      </div>
    </details>
    <label v-if="['copy', 'trademark'].includes(tool)"
      >{{ risk ? '英文标题' : '原始标题'
      }}<input v-model="f.title" maxlength="500" placeholder="最多 500 字"
    /></label>
    <label v-if="['copy', 'selling', 'listing'].includes(tool)"
      >关键词<input v-model="f.keywords" maxlength="500" placeholder="逗号分隔，最多 500 字"
    /></label>
    <div class="bar" v-if="tool === 'chat'">
      <button
        class="btn small"
        type="button"
        v-for="txt in ['整理卖点', '诊断标题', '翻译']"
        :key="txt"
        @click="f.body = (txt + ' ' + f.body).slice(0, 5000)"
      >
        {{ txt }}
      </button>
    </div>
    <label v-if="inputMeta[tool]"
      >{{ inputMeta[tool][0]
      }}<textarea
        v-model="f.body"
        :disabled="ocrBusy"
        :rows="tool === 'translate' ? 11 : 5"
        :maxlength="cap"
        :placeholder="inputMeta[tool][1]"
        @keydown.ctrl.enter.prevent="emit('run')"
      /><small>{{ f.body.length }} / {{ cap }}</small></label
    >
    <label v-if="tool === 'selling'"
      >附加要求<textarea
        v-model="f.instructions"
        rows="2"
        maxlength="1000"
        placeholder="本地支持精简，更多指令请选云端模型"
      />
    </label>
    <label
      v-if="
        tool === 'trademark' || (tool === 'image-mark' && f.body.trim()) || (batch && (risk || f.check))
      "
      >商标参考词表<textarea
        v-model="f.terms"
        rows="4"
        maxlength="12000"
        :required="f.mode === 'text' || !f.refs.length"
        placeholder="每行一个词或用逗号分隔，最多 300 个"
      /><small>忽略英文大小写和全半角差异</small></label
    >
  </div>
</template>
