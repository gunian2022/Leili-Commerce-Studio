<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElDialog } from 'element-plus'
import {
  ChevronLeft,
  ChevronRight,
  Download,
  ArrowLeft,
  Film,
  Play,
  Pause,
  RefreshCw,
  FolderOpen,
  Plus,
  Image as Photo,
  Square,
} from '@lucide/vue'
import { batches, states, placements, type Batch, type FileInfo, type Failure } from './batch'
import { dateLabel, reason, prefix } from './api'
import { confirmAction } from './dialogs'
import { kinds, type Kind } from './editor'

defineEmits<{ new: [] }>()
const route = useRoute(),
  router = useRouter()
const id =
  typeof route.query.id === 'string' && /^[0-9a-f]{32}$/.test(route.query.id) ? route.query.id : ''
const batch = ref<Batch>(),
  records = ref<Batch[]>([]),
  files = ref<FileInfo[]>([]),
  failures = ref<Failure[]>([])
const page = ref(0),
  failedOnly = ref(false),
  total = ref(0),
  loading = ref(false),
  changing = ref(false),
  error = ref(''),
  selected = ref<FileInfo>()
const archiveIndex = ref(0)
const running = (b: Batch) => ['queued', 'running'].includes(b.status)
const label = (f: FileInfo) => (f.kind === 'video' ? '版本 ' + f.index : kinds[f.type as Kind] || f.type)
const packSize = computed(() => (batch.value?.videos ? 10 : 100))
const archives = computed(() => Math.ceil((batch.value?.completed || 0) / packSize.value))
let timer: ReturnType<typeof setTimeout>,
  version = 0,
  closed = false
async function load() {
  if (closed) return
  const current = ++version
  clearTimeout(timer)
  loading.value = true
  let poll = false
  try {
    const offset = page.value * 12
    if (id) {
      const data = await batches.get(id)
      if (current !== version) return
      batch.value = data
      poll = running(data) || data.status === 'paused'
      if (failedOnly.value) {
        const response = await batches.failures(id, offset)
        if (current !== version) return
        failures.value = response.items
        total.value = response.total
      } else {
        const response = await batches.files(id, offset)
        if (current !== version) return
        files.value = response.items
        total.value = response.total
      }
    } else {
      const response = await batches.list(offset)
      if (current !== version) return
      records.value = response.items
      total.value = response.total
      poll = records.value.some(running)
    }
    if (current === version) error.value = ''
  } catch (e) {
    if (current === version) {
      error.value = reason(e)
      poll = true
    }
  } finally {
    if (!closed && current === version) {
      loading.value = false
      if (poll) timer = setTimeout(load, error.value ? 6000 : 2400)
    }
  }
}
onMounted(load)
onBeforeUnmount(() => {
  closed = true
  version++
  clearTimeout(timer)
})
function gotoPage(n: number, failed = failedOnly.value) {
  page.value = n
  failedOnly.value = failed
  load()
}
async function control(action: 'pause' | 'resume' | 'cancel') {
  if (
    action === 'cancel' &&
    !(await confirmAction(
      '停止后续生产，已交付文件保留。进行中的单张图或视频可能继续完成，云端费用不会自动退还。',
      '取消此批次',
      '确认取消',
    ))
  )
    return
  if (
    action === 'resume' &&
    !!batch.value?.cloud_calls &&
    !(await confirmAction(
      '继续尚未生成的文件，跳过已交付文件。失败的商品不会自动重试。请先确认供应商用量与配置。',
      '继续调用云端模型',
      '继续生产',
    ))
  )
    return
  changing.value = true
  try {
    await batches.control(id, action)
    await load()
  } catch (e) {
    error.value = reason(e)
  } finally {
    changing.value = false
  }
}
</script>
<template>
  <section class="batchCard productionRecords">
    <div class="batchTitle">
      <button
        v-if="id"
        class="textAction"
        @click="router.push({ name: 'batches', query: { view: 'history' } })"
      >
        <ArrowLeft />全部批次
      </button>
      <h2 v-else>批次记录</h2>
      <button class="textAction" :disabled="loading" @click="load">
        <RefreshCw :class="{ spin: loading }" />刷新
      </button>
    </div>
    <p v-if="error" role="alert" class="danger">{{ error }}</p>
    <div v-if="!id">
      <button
        v-for="b in records"
        :key="b.id"
        class="batchRecord"
        @click="router.push({ name: 'batches', query: { id: b.id } })"
      >
        <span class="batchIcon"><Film v-if="b.videos" /><Photo v-else /></span>
        <span class="batchName"
          ><b>{{ b.title }}</b
          ><small>{{ dateLabel(b.created_at) }} · {{ b.sku_count }} 个 SKU</small></span
        >
        <span class="batchStats"
          >{{ b.images }} 张图 · {{ b.videos }} 条视频<small
            >{{ b.completed }} / {{ b.total }} 已交付</small
          ></span
        >
        <span class="state" :class="b.status">{{ states[b.status] }}</span><ChevronRight />
      </button>
      <div class="empty" v-if="!records.length">
        <FolderOpen />
        <h3>{{ loading ? '正在查询…' : '还没有生产批次' }}</h3>
        <button class="btn dark" @click="$emit('new')"><Plus />新建批次</button>
      </div>
    </div>
    <div v-else-if="batch" class="batchDetail">
      <div class="row split">
        <h2>{{ batch.title }}</h2>
        <span class="state" :class="batch.status">{{ states[batch.status] }}</span>
      </div>
      <p class="note">
        {{ dateLabel(batch.created_at) }}　·　{{
          batch.quote?.video_calls
            ? batch.quote.image_calls
              ? '云端生图与视频'
              : 'AI 视频'
            : batch.model === 'cloud'
              ? '云端生图'
              : '本地排版'
        }}　·　{{ batch.sku_count }} 个 SKU　·　{{ batch.images }} 张图，{{ batch.videos }} 条视频
      </p>
      <div class="bar">
        <b>已交付 {{ batch.completed }} / {{ batch.total }} 份</b><span class="grow"></span>
        <button class="btn" v-if="running(batch)" :disabled="changing" @click="control('pause')">
          <Pause />暂停
        </button>
        <button
          class="btn"
          v-if="batch.status === 'paused'"
          :disabled="changing"
          @click="control('resume')"
        >
          <Play />继续生产
        </button>
        <button
          class="btn"
          v-if="running(batch) || batch.status === 'paused'"
          :disabled="changing"
          @click="control('cancel')"
        >
          <Square />取消批次
        </button>
        <template v-if="!running(batch) && batch.completed">
          <select v-if="archives > 1" aria-label="下载分包" v-model.number="archiveIndex">
            <option v-for="n in archives" :key="n" :value="n - 1">
              第 {{ n }} 包，共 {{ archives }} 包
            </option>
          </select>
          <a class="btn dark" download :href="batches.archive(id, archiveIndex * packSize, packSize)"
            ><Download />打包下载</a
          ></template
        >
      </div>
      <progress :max="batch.total" :value="batch.completed"></progress>
      <p v-if="batch.status === 'paused'" class="batchWarning">
        已暂停领取新商品，当前商品仍会完成。云端出错时会自动暂停后续任务，请先检查失败记录。
      </p>
      <div class="tabs">
        <button :class="{ chosen: !failedOnly }" @click="gotoPage(0, false)">成品文件</button
        ><button :class="{ chosen: failedOnly }" @click="gotoPage(0, true)">
          失败记录 · {{ batch.failed }}
        </button>
      </div>
      <template v-if="failedOnly">
        <p v-for="f in failures" :key="f.id" class="batchWarning">
          <b>{{ f.sku }} · {{ f.market }} / {{ f.locale }}</b
          >　{{ f.error }}
          <a
            v-if="f.cover_asset_id"
            class="textAction"
            :href="prefix + '/assets/' + f.cover_asset_id + '/file'"
            :download="f.sku + '-主视觉.jpg'"
            >下载主视觉</a
          >
        </p>
        <p v-if="!failures.length" class="note">暂无失败记录</p></template
      >
      <template v-else>
        <div v-if="files.length" class="deliveryGrid">
          <article v-for="f in files" :key="f.id">
            <button
              class="filePreview"
              :aria-label="'预览 ' + f.sku + ' ' + placements[f.profile] + ' ' + label(f)"
              @click="selected = f"
            >
              <img v-if="f.kind === 'image'" :src="f.url" :alt="f.name" loading="lazy" />
              <template v-else
                ><video muted playsinline preload="metadata" :src="f.url + '#t=0.1'"></video
                ><span><Play />{{ f.duration_sec }} 秒</span></template
              >
            </button>
            <div class="row">
              <b class="grow">{{ f.sku }}</b><a
                :download="f.filename"
                :href="f.url"
                class="icon"
                aria-label="下载成品"
                ><Download
              /></a>
            </div>
            <small>{{ placements[f.profile] }} · {{ label(f) }}</small
            ><small>{{ f.width }} × {{ f.height }} · {{ f.market }} / {{ f.locale }}</small>
          </article>
        </div>
        <p v-else class="note">
          {{ running(batch) ? '正在准备素材，成品会陆续显示在这里。' : '没有可用成品。' }}
        </p></template
      >
    </div>
    <div class="bar batchPagination" v-if="total > 12">
      <button :disabled="!page || loading" class="icon" @click="gotoPage(page - 1)" aria-label="上一页">
        <ChevronLeft /></button
      >{{ page + 1 }} / {{ Math.ceil(total / 12)
      }}<button
        :disabled="(page + 1) * 12 >= total || loading"
        class="icon"
        aria-label="下一页"
        @click="gotoPage(page + 1)"
      >
        <ChevronRight />
      </button>
    </div>
    <ElDialog
      v-if="selected"
      :model-value="true"
      width="680px"
      :title="selected.sku + ' · ' + placements[selected.profile]"
      @close="selected = undefined"
    >
      <video
        v-if="selected.kind === 'video'"
        class="zoom"
        :src="selected.url"
        autoplay
        controls
        playsinline
      ></video>
      <img v-else class="zoom" :src="selected.url" :alt="selected.name" />
      <template #footer
        ><a class="btn dark" :href="selected.url" :download="selected.filename"
          ><Download />下载原文件</a
        ></template
      >
    </ElDialog>
  </section>
</template>
