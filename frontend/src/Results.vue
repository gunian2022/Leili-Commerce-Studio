<script setup lang="ts">
import { computed, ref, watch, onUnmounted } from 'vue'
import { ElDialog } from 'element-plus'
import {
  ChevronLeft,
  ChevronRight,
  Download,
  LoaderCircle,
  RotateCcw,
  ArrowLeft,
  Maximize2,
} from '@lucide/vue'
import { api, dateLabel, statuses, reason, type Job, type Output } from './api'
import { useStudio } from './store'
import { kinds, fingerprint } from './editor'
import { confirmAction } from './dialogs'
import ReuseOutputs from './ReuseOutputs.vue'
const props = defineProps<{ job: Job; history?: boolean }>(),
  emit = defineEmits<{ update: [job: Job]; close: []; edit: [] }>()
const studio = useStudio(),
  idx = ref(-1),
  warning = ref('')
const labels: Record<string, string> = {
  ...kinds,
  aplus_normal: '普通 A+',
  aplus_premium: '高级 A+',
  aplus_mobile: '手机 A+',
}
const pending = computed(() => ['queued', 'running'].includes(props.job.status))
const selected = computed(() => props.job.outputs[idx.value])
const title = (out: Output) => (labels[out.kind] || out.kind) + (out.module ? ' · ' + out.module : '')
function move(d: number) {
  const n = props.job.outputs.length
  idx.value = (idx.value + n + d) % n
}
let handle: ReturnType<typeof setTimeout>,
  closed = false
async function poll() {
  try {
    const updated = await api.job(props.job.id)
    if (!closed) {
      emit('update', updated)
      warning.value = ''
    }
  } catch (e) {
    warning.value = reason(e) + '，正在重新连接'
  }
  if (!closed && pending.value) handle = setTimeout(poll, warning.value ? 5000 : 1600)
}
watch(
  pending,
  (b) => {
    clearTimeout(handle)
    if (b) handle = setTimeout(poll, 650)
  },
  { immediate: true },
)
onUnmounted(() => {
  closed = true
  clearTimeout(handle)
})
async function reuse() {
  if (
    fingerprint(studio.draft) !== fingerprint(props.job.config) &&
    !(await confirmAction('当前未提交的表单内容将被此记录覆盖。', '重新使用本套配置', '继续'))
  )
    return
  try {
    await studio.replace(props.job.config)
    emit('edit')
    studio.toast('配置已载入，确认后可重新生成')
  } catch {
    /* error in store */
  }
}
</script>
<template>
  <section class="results">
    <div class="row titleRow">
      <button class="textAction" @click="emit('close')">
        <ArrowLeft />{{ history ? '返回记录' : '效果示例' }}</button
      ><span class="grow"></span>
      <ReuseOutputs
        v-if="job.outputs.length"
        :key="job.id"
        source="studio"
        :job-id="job.id"
        :outputs="job.outputs"
      />
      <button class="btn" :disabled="studio.restoring || studio.uploading" @click="reuse">
        <RotateCcw />{{ job.status === 'failed' ? '修改后重试' : '复用配置' }}
      </button>
      <button
        class="btn dark"
        :disabled="studio.downloadBusy || job.status !== 'succeeded'"
        @click="studio.download([job.id])"
      >
        <Download />打包下载
      </button>
    </div>
    <div class="resultHead">
      <div class="row">
        <h2>{{ job.config.brand.platform }} · {{ job.config.brand.language }}</h2>
        <span class="state" :class="job.status">{{ statuses[job.status] }}</span>
      </div>
      <p>
        {{ dateLabel(job.created_at) }}　·　{{
          job.config.model === 'local' ? '本地智能排版' : '云端 AI 编辑'
        }}　·　{{ job.config.settings.quality }}　·　{{ job.config.settings.ratio }}
      </p>
      <p class="desc" v-if="job.config.description">{{ job.config.description }}</p>
      <div v-if="pending" class="row">
        <LoaderCircle class="spin" />{{
          job.config.model === 'cloud' ? '已完成 ' + job.outputs.length + ' / ' : '本次共 '
        }}{{ job.total }} 张，离开后可在创作记录中查看。
      </div>
      <p v-if="job.status === 'failed' && job.outputs.length">
        已保留 {{ job.outputs.length }} /
        {{ job.total }} 张，可逐张下载。重新提交会生成整套图片，请先核对用量。
      </p>
      <p class="danger" v-if="job.error || warning">{{ job.error || warning }}</p>
    </div>
    <div class="outputGrid">
      <article v-for="(out, i) in job.outputs" :key="out.id">
        <button class="outputImg" @click="idx = i">
          <img :src="out.url" loading="lazy" :alt="title(out)" /><Maximize2 />
        </button>
        <div class="row">
          <div class="grow">
            <b>{{ title(out) }}</b><small>{{ out.width }} × {{ out.height }}</small>
          </div>
          <a
            class="icon"
            :href="out.url"
            :download="title(out) + '-' + (i + 1) + '.png'"
            aria-label="下载单图"
            ><Download
          /></a>
        </div>
      </article>
    </div>
    <ElDialog
      v-if="selected"
      :model-value="true"
      :title="title(selected) + '　' + (idx + 1) + ' / ' + job.outputs.length"
      width="810px"
      @close="idx = -1"
    >
      <img class="zoom" :src="selected.url" :alt="title(selected)" /><template #footer
        ><div class="bar">
          <button class="icon" aria-label="上一张" @click="move(-1)"><ChevronLeft /></button
          ><button class="icon" aria-label="下一张" @click="move(1)"><ChevronRight /></button>
          <span class="grow"></span
          ><a
            class="btn dark"
            :href="selected.url"
            :download="title(selected) + '-' + (idx + 1) + '.png'"
            ><Download />下载原图</a
          >
        </div></template
      ></ElDialog
    >
  </section>
</template>
