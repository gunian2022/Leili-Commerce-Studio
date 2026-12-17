<script setup lang="ts">
import { computed, nextTick, onMounted, ref, shallowRef } from 'vue'
import { useRouter } from 'vue-router'
import { ElDialog } from 'element-plus'
import { ArrowRight, Check, Copy, Download, History, Plus, RotateCcw, Sparkles } from '@lucide/vue'
import { api, dateLabel, prefix, reason, saveBlob } from './api'
import { confirmAction } from './dialogs'
import { tools, icons } from './suite'
import {
  actions,
  agentLink,
  initialForm,
  intelApi,
  intents,
  statusLabel,
  tips,
  type Report,
  type ImageInput,
  type Summary,
} from './intel'
import { listProviders, type ProviderInfo } from './modelApi'
import IntelFields from './IntelFields.vue'
import IntelHistory from './IntelHistory.vue'
import IntelRows from './IntelRows.vue'
import './intel.css'
const { tool } = defineProps<{ tool: string }>()
const router = useRouter()
const info = tools[tool]
const batch = tool.startsWith('batch-')
const chat = tool === 'agent' || tool === 'chat'
const risk = info.group === '智能风控'
const form = ref(initialForm(tool))
const records = ref<Summary[]>([])
const report = shallowRef<Report>()
const file = shallowRef<File>()
const images = ref<ImageInput[]>([])
let scope = ''
const providers = ref<ProviderInfo[]>([])
const cloud = ref(false)
const busy = ref(false),
  uploading = ref(false),
  showHistory = ref(false),
  creating = ref(false)
const error = ref(''),
  note = ref(''),
  text = ref(''),
  copied = ref(false)
const pane = ref<HTMLElement>(),
  feed = ref<HTMLElement>()
const locked = computed(() => busy.value || uploading.value)
const fields = computed(() => ({ form: form.value, providers: providers.value, cloud: cloud.value }))
async function refresh() {
  try {
    records.value = await intelApi.history(tool)
  } catch (e) {
    note.value = '历史读取失败，' + reason(e)
  }
}
onMounted(async () => {
  await refresh()
  if ((!risk && !batch) || tool === 'image-mark' || tool === 'batch-risk') {
    try {
      const caps = await api.capabilities()
      scope = caps.draft_scope
      cloud.value = caps.ai_write
      providers.value = await listProviders('text')
    } catch (e) {
      note.value = '模型列表读取失败，' + reason(e)
    }
  }
})
function reset() {
  images.value = []
  form.value = initialForm(tool)
  file.value = undefined
  report.value = undefined
  error.value = ''
  text.value = ''
  copied.value = false
}
function display(r: Report) {
  report.value = r
  text.value = r.text || ''
  if (chat) form.value.body = ''
  copied.value = false
  file.value = undefined
  creating.value = false
  showHistory.value = false
  nextTick(() => {
    if (feed.value) feed.value.scrollTop = feed.value.scrollHeight
    if (window.innerWidth < 920) pane.value?.scrollIntoView({ block: 'start' })
  })
}
async function submit() {
  if (locked.value) return
  busy.value = true
  error.value = ''
  try {
    const f = form.value
    if (f.engine !== 'local') {
      const destination = providers.value.find((p) => p.id === f.engine)
      const title = destination ? destination.model + ' · ' + destination.base_url : '默认云端文本模型'
      if (
        !(await confirmAction(
          '将所填文字' +
            (chat ? '和最近 6 轮对话' : '') +
            '发送至 ' +
            title +
            '，可能产生费用。请核对授权和敏感信息。',
          '确认调用文本模型',
          '发送',
        ))
      )
        return
    }
    if (batch) {
      if (!file.value || file.value.size > 10485760) throw new Error('请选择一个不超过 10 MB 的表格')
      if (f.mode === 'image') {
        if (!images.value.length) throw new Error('请先导入有效图片表格')
        display(await intelApi.imageCheck(f, images.value))
      } else display(await intelApi.batch(f, file.value))
    } else display(await intelApi.run(f, chat ? report.value : undefined))
    await refresh()
  } catch (e) {
    error.value = reason(e)
  } finally {
    busy.value = false
  }
}
async function open(id: string) {
  if (locked.value) return
  busy.value = true
  error.value = ''
  try {
    const r = await intelApi.detail(id)
    const f = { ...initialForm(tool), ...r.params }
    if (
      f.engine !== 'local' &&
      !(f.engine === 'cloud' && cloud.value) &&
      !providers.value.some((m) => m.id === f.engine)
    ) {
      f.engine = 'local'
      note.value = '原模型不可用，已选本地引擎。'
    }
    form.value = f
    display(r)
  } catch (e) {
    error.value = reason(e)
  } finally {
    busy.value = false
  }
}
async function remove(id: string) {
  if (
    locked.value ||
    !(await confirmAction('删除这条记录及其中的所有结果？删除后无法恢复。', '删除记录', '删除'))
  )
    return
  busy.value = true
  try {
    await intelApi.remove(id)
    records.value = records.value.filter((v) => v.id !== id)
    if (report.value?.id === id) reset()
  } catch (e) {
    error.value = reason(e)
  } finally {
    busy.value = false
  }
}
async function copy() {
  try {
    await navigator.clipboard.writeText(text.value)
    copied.value = true
    setTimeout(() => (copied.value = false), 1800)
  } catch {
    error.value = '浏览器未允许复制，请选中文字后手动复制'
  }
}
function download() {
  saveBlob(new Blob([text.value], { type: 'text/plain;charset=utf-8' }), info.title + '.txt')
}
async function transfer() {
  if (!report.value || locked.value) return
  try {
    const location = agentLink(report.value.params.intent, text.value, scope)
    const key = 'leili:agent:' + scope + ':' + location.query.handoff
    setTimeout(() => {
      try {
        sessionStorage.removeItem(key)
      } catch {
        /* 浏览器可能已清理会话 */
      }
    }, 300000)
    await router.push(location)
  } catch {
    error.value = '无法写入当前工作空间的会话，请复制提示词后手动进入创作页。'
  }
}
function createBatch() {
  reset()
  creating.value = true
}
</script>
<template>
  <div class="pageScroll">
    <div class="ii-page">
      <header class="bar split">
        <div class="row">
          <div class="ii-symbol"><component :is="icons[info.icon]" /></div>
          <div>
            <h1>{{ info.title }}</h1>
            <small>{{ info.description }}</small>
          </div>
        </div>
        <button v-if="batch" class="btn accent" @click="createBatch" :disabled="locked">
          <Plus />新建任务
        </button>
        <div v-else class="bar">
          <button v-if="chat" class="btn" @click="reset" :disabled="locked"><Plus />新对话</button
          ><button class="btn" :disabled="locked" @click="showHistory = true">
            <History />历史记录
          </button>
        </div>
      </header>
      <p class="danger" role="alert" v-if="note">{{ note }}</p>
      <div class="ii-grid">
        <aside v-if="batch" class="ii-card flow">
          <div class="row split">
            <h2>任务记录</h2>
            <button class="textAction" @click="refresh"><RotateCcw />刷新</button>
          </div>
          <p class="danger" v-if="error && !creating" role="alert">{{ error }}</p>
          <IntelHistory :tool="tool" :items="records" :busy="locked" @open="open" @remove="remove" />
        </aside>
        <form v-else class="ii-card flow" @submit.prevent="submit">
          <fieldset class="ii-fieldset" :disabled="busy">
            <IntelFields v-bind="fields" @busy="uploading = $event" @run="submit" />
          </fieldset>
          <div class="ii-footer">
            <p v-if="error && !showHistory" class="danger" role="alert">{{ error }}</p>
            <div class="row">
              <button type="submit" class="btn accent grow" :disabled="locked">
                <Sparkles />{{ busy ? '处理中…' : actions[tool] }}
              </button>
              <button v-if="!chat" type="button" class="btn" :disabled="locked" @click="reset">
                <RotateCcw />重置
              </button>
            </div>
          </div>
        </form>
        <section ref="pane" class="ii-card ii-output flow" aria-live="polite">
          <div class="bar split">
            <h2>
              {{
                batch
                  ? report?.name || '任务详情'
                  : chat
                    ? '对话'
                    : risk
                      ? '初筛报告'
                      : tool === 'translate'
                        ? '译文'
                        : '编辑结果'
              }}
            </h2>
            <div v-if="report && !batch" class="row">
              <button class="textAction" @click="copy" :disabled="!text">
                <Check v-if="copied" /><Copy v-else />{{ copied ? '已复制' : '复制' }}
              </button>
              <button class="textAction" @click="download" :disabled="!text"><Download />导出</button>
            </div>
          </div>
          <template v-if="report">
            <small
              >{{ dateLabel(report.created_at) }} · {{ statusLabel[report.status]
              }}<template v-if="!batch">
                · {{ report.params.engine === 'local' ? '本地处理' : '云端模型' }}</template
              ></small
            >
            <IntelRows v-if="report.rows" :key="report.id" :rows="report.rows" />
            <template v-else>
              <div v-if="report.turns" ref="feed" class="ii-feed">
                <article v-for="(turn, i) in report.turns" :key="i">
                  <p>{{ turn.prompt }}</p>
                  <div v-if="i !== report.turns.length - 1">{{ turn.answer }}</div>
                </article>
              </div>
              <p v-if="risk" class="ii-report">{{ text }}</p>
              <textarea
                v-else
                v-model="text"
                aria-label="编辑本次结果"
                class="ii-text"
                :rows="chat ? 6 : 14"
              />
              <small v-if="!risk">可直接编辑后复制，历史保留原始输出。</small>
              <template v-if="report.matches?.length">
                <b>参考图相似度 · 100 分制</b>
                <div class="ii-matches">
                  <a
                    v-for="m in report.matches"
                    :key="m.id"
                    :href="prefix + '/assets/' + m.id + '/file'"
                    target="_blank"
                    rel="noopener"
                    ><img
                      loading="lazy"
                      :src="prefix + '/assets/' + m.id + '/file'"
                      :alt="m.name"
                    /><span>{{ m.score }}　{{ m.name }}</span></a
                  >
                </div>
              </template>
              <template v-if="tool === 'agent' && text.trim()">
                <button @click="transfer" type="button" class="btn dark" :disabled="locked">
                  带入{{ intents[report.params.intent] }}创作<ArrowRight />
                </button>
                <small>仅带入前 2600 字提示词，进入工作台后确认再生成。</small>
              </template>
            </template>
            <p v-if="report.notes" class="ii-note">{{ report.notes }}</p>
          </template>
          <div v-else class="ii-start">
            <div class="ii-art"><component :is="icons[info.icon]" /></div>
            <h2>
              {{
                batch
                  ? '从一份表格开始'
                  : risk
                    ? '准备比对资料'
                    : chat
                      ? '今天要创作什么？'
                      : '从商品信息开始'
              }}
            </h2>
            <div>
              <p
                v-for="(tip, i) in tips[tool] || [
                  '新建任务并下载对应模板',
                  '导入 CSV 或 XLSX 文件',
                  '逐行核对结果，导出表格',
                ]"
                :key="tip"
              >
                <b>{{ i + 1 }}</b>{{ tip }}
              </p>
            </div>
          </div>
        </section>
      </div>
      <ElDialog
        v-if="!batch"
        v-model="showHistory"
        title="历史记录"
        width="640px"
        append-to-body
        destroy-on-close
      >
        <p class="danger" v-if="error" role="alert">{{ error }}</p>
        <IntelHistory :tool="tool" :items="records" :busy="locked" @open="open" @remove="remove" />
      </ElDialog>
      <ElDialog
        v-else
        v-model="creating"
        title="新建任务"
        width="560px"
        append-to-body
        destroy-on-close
        :close-on-click-modal="false"
        :show-close="!locked"
        :close-on-press-escape="!locked"
      >
        <form class="flow" @submit.prevent="submit">
          <fieldset class="ii-fieldset" :disabled="busy">
            <IntelFields
              v-bind="fields"
              @busy="uploading = $event"
              @file="file = $event"
              @images="images = $event"
            />
          </fieldset>
          <p v-if="error" role="alert" class="danger">{{ error }}</p>
          <div class="bar split">
            <button type="button" class="btn" @click="creating = false" :disabled="locked">取消</button
            ><button type="submit" class="btn accent" :disabled="locked">
              {{ busy ? '处理中…' : actions[tool] }}
            </button>
          </div>
        </form>
      </ElDialog>
    </div>
  </div>
</template>
