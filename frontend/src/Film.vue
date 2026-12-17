<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { listProviders, type ProviderInfo } from './modelApi'
import { useStudio } from './store'
import { useRoute } from 'vue-router'
import {
  ArrowDown,
  ArrowUp,
  AudioLines,
  Clapperboard,
  ChevronLeft,
  ChevronRight,
  Download,
  Film,
  GripVertical,
  Images,
  Plus,
  RefreshCw,
  Scissors,
  Upload,
  X,
} from '@lucide/vue'
import { api, call, dateLabel, reason, statuses, type Asset } from './api'
import Writer from './Writer.vue'
import AssetChooser from './AssetChooser.vue'
import { takeImages } from './reuse'
import {
  tools,
  films,
  ratios,
  initialRecipe,
  applyPrompt,
  takePrompt,
  cloudRecipe,
  exportRatios,
  makeShots,
  shape,
  moveItem,
  type FilmOptions,
  type FilmSource,
  type FilmJob,
} from './film'
import './film.css'
import { confirmMedia } from './mediaConsent'

const props = defineProps<{ tool: string }>()
const route = useRoute()
const studio = useStudio()
const tool = props.tool
const history = tool === 'history',
  create = tool === 'video-creation',
  pro = tool === 'product-video-pro',
  replica = tool === 'video-replica',
  edit = tool === 'video-editing',
  merge = tool === 'video-merge'
const definitions: Record<string, string> = {
  'video-creation': '把商品图、脚本和音乐剪成短片，画面按顺序轻推或拉远。',
  'product-video-pro': '按卖点拆分镜头，逐段修改字幕，再导出完整商品片。',
  'video-replica': '提取参考片的转场节奏，用你的商品图和新配乐重新剪辑。',
  'video-editing': '截取时间段，调整速度、画面效果和字幕。',
  'video-merge': '拖动调整顺序。自动统一画幅与帧率，为无声片段补静音。',
}
const hints: Record<string, string> = {
  normal: '保留原始画面，画幅不同时以黑边填充。',
  product: '用居中的商品卡片覆盖原画面局部，不做逐帧抠像或物体跟踪。',
  blur: '用原片虚化背景填满画幅，前景保留完整内容。',
  warm: '暖红色调，适合节庆促销。',
  cool: '冷色调，突出简洁的产品轮廓。',
  mono: '移除色彩，保留明暗层次。',
  sharp: '重采样并锐化轮廓，无法恢复缺失细节。',
}
const cfg = ref(initialRecipe(tool)),
  options = ref<FilmOptions>(),
  busy = ref(''),
  error = ref(''),
  listError = ref('')
const images = ref<Asset[]>([]),
  clips = ref<FilmSource[]>([]),
  sounds = ref<FilmSource[]>([])
const cloud = ref(false),
  approved = ref(false),
  providers = ref<ProviderInfo[]>([]),
  providerError = ref('')
const destination = computed(() => providers.value.find((p) => p.id === cfg.value.provider_id))
watch(
  [cloud, cfg, images, clips],
  () => {
    approved.value = false
  },
  { deep: true, flush: 'sync' },
)
async function readModels() {
  providerError.value = ''
  try {
    providers.value = (await listProviders()).filter(
      (p) =>
        p.kind === 'gemini' &&
        p.base_url === options.value?.cloud?.url &&
        p.model === options.value?.cloud?.model,
    )
  } catch (e) {
    providerError.value = reason(e)
  }
}
function chooseMode(remote: boolean) {
  cloud.value = remote
  cfg.value.provider_id = null
  cfg.value.remote_mode = remote && edit ? 'edit' : 'create'
  if (remote) {
    if (create && !['9:16', '16:9'].includes(cfg.value.ratio)) cfg.value.ratio = '9:16'
    if (edit) cfg.value.ratio = 'auto'
    cfg.value.duration = 8
    void readModels()
  }
}
const chooser = ref(false),
  pictureInput = ref<HTMLInputElement>(),
  videoInput = ref<HTMLInputElement>(),
  soundInput = ref<HTMLInputElement>()
const page = ref<HTMLElement>(),
  monitor = ref<HTMLElement>(),
  drag = ref(-1)
const jobs = ref<FilmJob[]>([]),
  total = ref(0),
  offset = ref(0),
  selected = ref(''),
  active = ref(0)
const current = computed(() => jobs.value.find((item) => item.id === selected.value))
const model = computed(() => options.value?.models[cfg.value.model])
const photoLimit = computed(() =>
  cloud.value
    ? 6
    : create
      ? model.value?.images || 0
      : pro
        ? 6
        : replica
          ? 5
          : edit && cfg.value.effect === 'product'
            ? 1
            : 0,
)
const clipLimit = merge ? 5 : 1
const soundTime = computed(() => sounds.value.reduce((sum, s) => sum + s.seconds, 0))
const seconds = computed(() => {
  const r = cfg.value
  if (cloud.value && edit)
    return (clips.value[0]?.seconds || 0) + (r.remote_mode === 'extend' ? Number(r.duration) : 0)
  if (merge) return clips.value.reduce((sum, c) => sum + c.seconds, 0)
  if (edit) return Math.max(0, ((r.end || clips.value[0]?.seconds || 0) - r.start) / r.speed)
  if (replica && r.retain) return clips.value[0]?.seconds || 0
  return Number(r.duration)
})
const aspect = computed(() => shape(cfg.value.ratio, clips.value))
const extraRatios = ref<string[]>([])
const formats = computed(() =>
  cloud.value ? [cfg.value.ratio] : exportRatios(cfg.value.ratio, clips.value, extraRatios.value),
)
const previewPhoto = ref(false)
const chosenClip = computed(() =>
  previewPhoto.value && photoLimit.value && images.value.length
    ? undefined
    : clips.value[active.value] || clips.value[0],
)
const previewImage = computed(() => images.value[active.value] || images.value[0])
const prompt = computed(() => {
  if (!model.value) return '等待加载视频能力'
  const r = cfg.value
  if (merge && clips.value.length < 2) return '请上传至少 2 段视频'
  if ((edit || replica) && !clips.value.length) return '请上传视频'
  if (cloud.value) {
    if (!destination.value) return '请先选择可用的官方 Gemini 视频配置'
    if (images.value.length > 6) return '云端最多 6 张参考图'
    if (!r.facts.trim() && !r.script.trim()) return '请填写创作要求'
    if (edit && (clips.value[0].seconds < 1 || clips.value[0].seconds > 15))
      return '请使用 1–15 秒的原始视频'
    const max = r.remote_mode === 'extend' ? 10 : 15
    if (!Number.isInteger(r.duration) || r.duration < 3 || r.duration > max)
      return '时长需为 3–' + max + ' 秒的整数'
    if (!approved.value) return '请核对云端地址与外发范围，并确认费用'
    return ''
  }
  if (photoLimit.value && (!images.value.length || images.value.length > photoLimit.value))
    return '请选择 1–' + photoLimit.value + ' 张商品图'
  if (pro && !r.name.trim()) return '请填写商品名称'
  if (replica && !r.rights) return '请确认素材使用权'
  if (
    create &&
    r.audio &&
    (sounds.value.length > model.value.sounds || soundTime.value > model.value.seconds)
  )
    return '音频数量或总时长超出上限'
  if (!Number.isFinite(seconds.value) || seconds.value < 0.1 || seconds.value > 300)
    return '请检查成片时长，最多 300 秒'
  if (
    (create || pro || (replica && !r.retain)) &&
    (!Number.isInteger(r.duration) || r.duration < 3 || r.duration > 60)
  )
    return '请输入 3–60 之间的整数时长'
  if (edit && (typeof r.start !== 'number' || r.start < 0 || r.end > (clips.value[0]?.seconds || 0)))
    return '请选择有效的裁剪时间段'
  if (pro && (r.shots.length || makeShots(r.name, r.facts).length) > seconds.value * 2)
    return '每个分镜至少需要半秒，请减少分镜或增加时长'
  return ''
})

let timer: ReturnType<typeof setTimeout>,
  seq = 0,
  closed = false
async function load(at = 0) {
  if (closed) return
  const id = ++seq
  clearTimeout(timer)
  try {
    const list = await films.list(tool, at)
    if (id !== seq) return
    listError.value = ''
    jobs.value = list.items
    total.value = list.total
    offset.value = at
    if (jobs.value.some((j) => j.status === 'running' || j.status === 'queued'))
      timer = setTimeout(() => load(at), 2000)
  } catch (e) {
    if (id === seq) listError.value = reason(e)
  }
}
async function initialize() {
  error.value = ''
  try {
    options.value = await films.options()
    if (closed) return
    if ((create || pro) && route.query.selection) {
      const selection = takeImages(studio.caps?.draft_scope, tool, route.query.selection)
      if (selection.length) addImages(selection)
      else error.value = '上次选图已失效，可从资源池再次选择'
    } else if (typeof route.query.film === 'string' && !history) {
      const j = await call<FilmJob>('/films/' + encodeURIComponent(route.query.film))
      if (j.config.tool === tool) await restore(j)
    } else if (create && route.query.handoff)
      applyPrompt(
        cfg.value,
        takePrompt(sessionStorage, studio.caps?.draft_scope, route.query.handoff, route.path),
      )
  } catch (e) {
    error.value = reason(e)
  }
}
onMounted(() => {
  void load()
  if (!history) void initialize()
})
onBeforeUnmount(() => {
  closed = true
  seq++
  clearTimeout(timer)
})

function preview(i = 0, photo = false) {
  previewPhoto.value = photo
  active.value = i
  selected.value = ''
}
function setEffect(effect: string) {
  cfg.value.effect = effect
  if (effect === 'sharp') cfg.value.quality = 1080
}
function changePicture(from: number, to?: number) {
  if (to === undefined) images.value.splice(from, 1)
  else moveItem(images.value, from, to)
  preview(to || 0, true)
}
function preset(ratio: string, platform: string) {
  cfg.value.ratio = ratio
  cfg.value.platform = platform
}
function inspect(id: string) {
  selected.value = id
  monitor.value?.scrollIntoView({ block: 'start' })
}
function sortClip(from: number, to: number) {
  moveItem(clips.value, from, to)
  drag.value = -1
  preview()
}
function removeClip(i: number) {
  clips.value.splice(i, 1)
  cfg.value.start = cfg.value.end = 0
  cfg.value.rights = false
  preview()
}
function addImages(items: Asset[]) {
  images.value.push(...items.slice(0, photoLimit.value - images.value.length))
  preview()
}
async function upload(event: Event, kind: 'photo' | 'clip' | 'audio') {
  const el = event.target as HTMLInputElement,
    files = Array.from(el.files || [])
  el.value = ''
  if (!files.length || busy.value) return
  const room =
    kind === 'photo'
      ? photoLimit.value - images.value.length
      : kind === 'clip'
        ? clipLimit - clips.value.length
        : (model.value?.sounds || 0) - sounds.value.length
  const max = kind === 'photo' ? 10 : kind === 'audio' ? 15 : replica ? 50 : 100
  error.value = ''
  try {
    if (files.length > room) throw new Error('还可添加 ' + room + ' 个文件')
    for (const [index, file] of files.entries()) {
      if (closed) break
      busy.value = '上传并检测 ' + (index + 1) + ' / ' + files.length
      if (file.size > max * 1024 * 1024) throw new Error(file.name + ' 超出 ' + max + ' MB')
      if (kind === 'photo') addImages([await api.upload(file)])
      else {
        const item = await films.upload(file)
        if (kind === 'clip') {
          if (!item.width) throw new Error('需要视频文件')
          if (
            replica &&
            (item.seconds < 3 ||
              item.seconds > 60 ||
              Math.min(item.width, item.height) < 360 ||
              Math.max(item.width, item.height) > 2.5 * Math.min(item.width, item.height))
          )
            throw new Error('参考视频时长或尺寸不符合要求')
          clips.value.push(item)
          if (edit) cfg.value.end = item.seconds
          preview()
        } else {
          if (item.width) throw new Error('请上传 MP3 或 WAV')
          sounds.value.push(item)
        }
      }
    }
  } catch (e) {
    error.value = reason(e)
  } finally {
    busy.value = ''
  }
}

function appendAnalysis(text: string) {
  const joined = [cfg.value.facts, text].filter(Boolean).join('\n')
  cfg.value.facts = joined.slice(0, 5000)
  if (joined.length > 5000) studio.toast('已保留前 5000 字，请核对内容')
}
function write(mode: 'basic' | 'hook') {
  const r = cfg.value
  const intro = r.name.trim() || images.value[0]?.name.replace(/\.[^.]+$/, '') || '商品展示'
  const cards = makeShots(intro, r.facts)
  if (mode === 'hook') cards.unshift('选' + intro + '，先看这些细节')
  r.script = cards.join('\n').slice(0, 5000)
}
function storyboard() {
  const r = cfg.value
  r.shots = makeShots(r.name, r.facts)
  while (r.shots.length < images.value.length) r.shots.push('')
}
async function restore(item: FilmJob) {
  busy.value = '读取原始素材'
  error.value = ''
  try {
    const assets = await Promise.all(item.config.images.map((id) => api.asset(id)))
    cfg.value = { ...item.config, shots: [...item.config.shots] }
    cloud.value = Boolean(item.config.provider_id)
    if (cloud.value) await readModels()
    cfg.value.rights = false
    extraRatios.value = []
    clips.value = item.sources.filter((s) => s.width)
    sounds.value = item.sources.filter((s) => !s.width)
    images.value = assets
    preview()
    page.value?.scrollTo({ top: 0 })
  } catch (e) {
    error.value = reason(e)
  } finally {
    busy.value = ''
  }
}
let lastKey = '',
  lastBody = ''
async function submit() {
  if (busy.value || prompt.value || !options.value) return
  busy.value = '提交中'
  error.value = ''
  try {
    let recipe = {
      ...cfg.value,
      images: photoLimit.value ? images.value.map((x) => x.id) : [],
      clips: clips.value.map((x) => x.id),
      sounds: cfg.value.audio ? sounds.value.map((x) => x.id) : [],
      version: options.value.version,
    }
    if (pro && !recipe.shots.length) recipe.shots = makeShots(recipe.name, recipe.facts)
    if (edit) recipe.end = recipe.end || 0
    if (cloud.value) {
      recipe = cloudRecipe({ ...recipe, authorize_cloud: approved.value })
      approved.value = false
    }
    const choices = formats.value.map((ratio, index) => ({
      ...recipe,
      ratio,
      platform: index ? '' : recipe.platform,
    }))
    let revision: number | undefined
    if (recipe.provider_id) {
      revision = await confirmMedia(
        'video',
        recipe.provider_id,
        choices.length,
        '将发送已授权的视频参考素材和创作要求',
      )
      if (revision === undefined) return
    }
    const body = JSON.stringify(choices)
    if (lastBody !== body) {
      lastKey = crypto.randomUUID()
      lastBody = body
    }
    for (const [index, choice] of choices.entries()) {
      busy.value = choices.length === 1 ? '提交中' : '提交 ' + (index + 1) + ' / ' + choices.length
      const job = await films.submit(choice, lastKey + '-' + index, revision)
      if (!index) selected.value = job.id
    }
    lastBody = ''
    await load()
    monitor.value?.scrollIntoView({ block: 'nearest' })
  } catch (e) {
    error.value = reason(e)
    await load()
  } finally {
    busy.value = ''
  }
}
</script>

<template>
  <main class="filmPage pageScroll" ref="page">
    <div class="filmWrap">
      <div class="filmHead bar split">
        <div>
          <h1>{{ tools[tool] }}</h1>
          <p v-if="!history">
            {{
              cloud
                ? '提交后由 Google Gemini 根据提示词处理，实际结果和时长以返回文件为准。'
                : definitions[tool]
            }}
          </p>
        </div>
        <div v-if="!history" class="filmLocal">
          <span></span>{{ cloud ? '云端生成' : '本地剪辑' }} · MP4
        </div>
      </div>
      <div class="filmColumns" :class="{ filmOnly: history }">
        <section v-if="!history" class="filmPanel filmForm">
          <template v-if="options && model">
            <div v-if="create || edit" class="filmGroup">
              <div class="filmPills">
                <button :disabled="!!busy" :aria-pressed="!cloud" @click="!cloud || chooseMode(false)">
                  本地剪辑
                </button>
                <button :disabled="!!busy" :aria-pressed="cloud" @click="cloud || chooseMode(true)">
                  云端 · Gemini Omni
                </button>
              </div>
              <template v-if="cloud">
                <div class="filmLine">
                  <label
                    >视频模型<select v-model="cfg.provider_id">
                      <option :value="null" disabled>请选择模型配置</option>
                      <option v-for="p in providers" :key="p.id" :value="p.id">
                        {{ p.name }} · {{ p.model }}
                      </option>
                    </select></label
                  >
                  <label v-if="edit"
                    >操作<select v-model="cfg.remote_mode">
                      <option value="edit">按提示词编辑</option>
                      <option value="extend">延长片尾</option>
                    </select></label
                  >
                  <label v-else
                    >画幅<select v-model="cfg.ratio">
                      <option>9:16</option>
                      <option>16:9</option>
                    </select></label
                  >
                </div>
                <small v-if="providerError" class="danger">{{ providerError }}</small>
                <small
                  >仅支持 Gemini 官方 v1beta，模型 ID 为
                  {{ options.cloud.model }}。请核对账号、地区、配额和模型权限。</small
                >
                <div class="bar">
                  <RouterLink class="textAction" :to="{ name: 'models' }">前往模型配置</RouterLink
                  ><button class="textAction" @click="readModels"><RefreshCw />刷新配置</button>
                </div>
                <small v-if="edit"
                  >仅接受 1–15
                  秒短片。可要求调整产品、背景、色调或延长片尾。延长为提示词目标，不支持新增对白。部分地区不开放上传视频编辑或延长。</small
                >
              </template>
            </div>
            <div v-if="create && !cloud" class="filmLine">
              <label
                >运镜方案<select v-model="cfg.model">
                  <option v-for="(m, key) in options.models" :key="key" :value="key">
                    {{ m.name }} · 最多 {{ m.images }} 张
                  </option>
                </select></label
              >
              <label
                >创作画幅<select v-model="cfg.ratio" aria-label="创作画幅">
                  <option v-for="r in ratios" :key="r" :value="r">{{ r }}</option>
                </select></label
              >
            </div>
            <div v-if="edit || merge || replica" class="filmGroup">
              <div class="bar split">
                <h3>{{ merge ? '视频片段' : replica ? '参考视频' : '原始视频' }} <em>*</em></h3>
                <small>{{ clips.length }} / {{ clipLimit }}</small>
              </div>
              <input
                hidden
                ref="videoInput"
                type="file"
                accept=".mp4,.mov"
                :multiple="merge"
                @change="upload($event, 'clip')"
              />
              <div
                v-for="(clip, i) in clips"
                :key="clip.id"
                class="filmClip"
                :draggable="merge"
                @dragstart="drag = i"
                @dragend="drag = -1"
                @dragover.prevent
                @drop.prevent="sortClip(drag, i)"
              >
                <GripVertical v-if="merge" />
                <button class="filmThumb" @click="preview(i)">
                  <video :src="clip.url" muted playsinline preload="metadata"></video
                  ><span>{{ i + 1 }}</span>
                </button>
                <div class="grow clamp">
                  <b>{{ clip.name }}</b><small
                    >{{ clip.seconds }}s · {{ clip.width }}×{{ clip.height }} ·
                    {{ clip.audio ? '有声' : '无声' }}</small
                  >
                </div>
                <button
                  v-if="merge"
                  class="icon"
                  :disabled="!i"
                  aria-label="上移片段"
                  @click="sortClip(i, i - 1)"
                >
                  <ArrowUp />
                </button>
                <button
                  v-if="merge"
                  class="icon"
                  :disabled="i === clips.length - 1"
                  aria-label="下移片段"
                  @click="sortClip(i, i + 1)"
                >
                  <ArrowDown />
                </button>
                <button class="icon" aria-label="移除视频" @click="removeClip(i)"><X /></button>
              </div>
              <button
                class="filmDrop"
                v-if="clips.length < clipLimit"
                :disabled="!!busy"
                @click="videoInput?.click()"
              >
                <Upload /> {{ clips.length ? '继续添加' : '上传视频' }}
              </button>
              <small
                >{{
                  replica
                    ? 'MP4 / MOV，≤50 MB，3–60 秒，边长 360–4096，长短边比 ≤2.5。'
                    : cloud
                      ? 'MP4 / MOV，单段 ≤100 MB，1–15 秒。'
                      : (merge ? '选择 2–5 段，合计 ≤300 秒。' : '') +
                        'MP4 / MOV，单段 ≤100 MB，0.1–300 秒，边长 16–4096。'
                }}
                上传后自动检测。</small
              >
              <label v-if="replica"
                >来源链接（选填）<input
                  v-model="cfg.source"
                  maxlength="500"
                  placeholder="仅记录授权来源，请另上传本地视频"
              /></label>
            </div>

            <div v-if="edit && !cloud" class="filmGroup">
              <div class="bar split">
                <h3>片段与速度</h3>
                <small>调整后 {{ seconds.toFixed(2) }} 秒</small>
              </div>
              <div class="filmLine three">
                <label
                  >起点 / 秒<input type="number" step="0.1" min="0" v-model.number="cfg.start"
                /></label>
                <label
                  >终点 / 秒<input type="number" step="0.1" min="0" v-model.number="cfg.end"
                /></label>
                <label
                  >倍速<select v-model="cfg.speed">
                    <option v-for="speed in [0.5, 0.75, 1, 1.25, 1.5, 2]" :key="speed" :value="speed">
                      {{ speed }}×
                    </option>
                  </select></label
                >
              </div>
              <h3>画面处理</h3>
              <div class="filmPills">
                <button
                  v-for="(text, k) in {
                    normal: '自由编辑',
                    product: '商品卡片',
                    blur: '虚化背景',
                    warm: '节日暖调',
                    cool: '清冷色调',
                    mono: '黑白',
                    sharp: '分辨率增强',
                  }"
                  :key="k"
                  :aria-pressed="cfg.effect === k"
                  @click="setEffect(String(k))"
                >
                  {{ text }}
                </button>
              </div>
              <small>{{ hints[cfg.effect] }}</small>
            </div>

            <div v-if="photoLimit" class="filmGroup">
              <div class="bar split">
                <h3>
                  {{ cloud ? '参考图（可选）' : '商品图' }} <em v-if="!cloud">*</em>　<small
                    >{{ images.length }} / {{ photoLimit }}</small
                  >
                </h3>
                <button
                  class="textAction"
                  :disabled="images.length >= photoLimit || !!busy"
                  @click="chooser = true"
                >
                  <Images /> 从资源池选择
                </button>
              </div>
              <input
                hidden
                ref="pictureInput"
                type="file"
                accept=".jpg,.jpeg,.webp,.png"
                :multiple="photoLimit > 1"
                @change="upload($event, 'photo')"
              />
              <div class="filmPictures">
                <div
                  v-for="(img, i) in images"
                  :key="img.id + i"
                  class="filmPicture"
                  draggable="true"
                  @dragstart="drag = i"
                  @dragend="drag = -1"
                  @dragover.prevent
                  @drop.prevent="changePicture(drag, i)"
                >
                  <button @click="preview(i, true)">
                    <img :src="img.url" :alt="img.name" /><span>{{ i + 1 }}</span>
                  </button>
                  <button aria-label="移除图片" @click="changePicture(i)">
                    <X />
                  </button>
                  <button v-if="i > 0" aria-label="图片左移" @click="changePicture(i, i - 1)">
                    <ChevronLeft />
                  </button>
                </div>
                <button
                  v-if="images.length < photoLimit"
                  class="filmDrop"
                  :class="{ mini: images.length }"
                  :disabled="!!busy"
                  @click="pictureInput?.click()"
                >
                  <Upload /> {{ images.length ? '添加' : '上传商品图' }}
                </button>
              </div>
              <small
                >JPG / PNG / WebP，每张 ≤10 MB。{{
                  replica
                    ? '边长 384–4096，长短边比 ≤2.5。'
                    : create && !cloud
                      ? '边长 ' + model.minimum + '–' + model.maximum + '，长短边比 ≤8。'
                      : ''
                }}{{
                  cloud ? '不上传图片时仅依据提示词和已选视频处理。' : '按顺序使用，可拖动排序。'
                }}</small
              >
            </div>

            <div v-if="create || pro || replica" class="filmGroup">
              <label v-if="!replica"
                >商品名称 <em v-if="pro">*</em
                ><input v-model="cfg.name" maxlength="160" placeholder="例如 随行保温杯"
              /></label>
              <div class="bar split">
                <h3>{{ replica ? '复刻要求' : pro ? '尺寸、卖点与规格' : '产品信息' }}</h3>
                <Writer
                  v-if="create"
                  :ids="images.map((i) => i.id)"
                  :description="cfg.facts"
                  :disabled="!!busy"
                  append
                  @apply="appendAnalysis"
                />
              </div>
              <textarea
                v-model="cfg.facts"
                rows="3"
                :maxlength="replica ? 2500 : 5000"
                :aria-label="replica ? '复刻要求' : '产品信息'"
                :placeholder="
                  replica
                    ? '记录创意要求，供核对。实际剪辑由切点与下方设置决定。'
                    : '按行填写卖点，建议每行一句'
                "
              ></textarea>
              <small class="filmCount">{{ cfg.facts.length }} / {{ replica ? 2500 : 5000 }}</small>
              <template v-if="replica">
                <div class="filmLine three">
                  <label>平台<input v-model="cfg.platform" maxlength="64" placeholder="TikTok" /></label
                  ><label
                    >国家 / 地区<input v-model="cfg.market" maxlength="64" placeholder="美国" /></label
                  ><label
                    >目标客群<input v-model="cfg.audience" maxlength="120" placeholder="通勤人群"
                  /></label>
                </div>
                <small
                  >以上信息仅保存在任务中。只使用参考片的画幅和剪辑节奏，未检测到切换时按商品图均分时长。</small
                >
                <label class="filmCheck"
                  ><input
                    type="checkbox"
                    v-model="cfg.rights"
                  />我已确认参考视频及商品图有权用于本次创作</label
                >
              </template>
              <template v-if="pro">
                <div class="bar split">
                  <h3>分镜字幕 <small>每段最多 72 字</small></h3>
                  <button class="btn small" @click="storyboard">
                    <Scissors />{{ cfg.shots.length ? '重新拆分' : '拆分分镜' }}
                  </button>
                </div>
                <div v-for="(_, i) in cfg.shots" :key="i" class="filmShot">
                  <img v-if="images.length" :src="images[i % images.length].url" alt="" />
                  <b>{{ i + 1 }}</b><input
                    v-model="cfg.shots[i]"
                    :aria-label="'第 ' + (i + 1) + ' 段字幕'"
                    maxlength="72"
                    placeholder="留空则该段不显示字幕"
                  />
                  <button
                    class="icon"
                    :disabled="!i"
                    aria-label="字幕上移"
                    @click="moveItem(cfg.shots, i, i - 1)"
                  >
                    <ArrowUp />
                  </button>
                  <button class="icon" @click="cfg.shots.splice(i, 1)" aria-label="移除字幕">
                    <X />
                  </button>
                </div>
                <div class="bar split">
                  <button
                    class="textAction"
                    :disabled="cfg.shots.length >= 24"
                    @click="cfg.shots.push('')"
                  >
                    <Plus /> 添加分镜</button
                  ><small>均分时长，图片和字幕不足时循环使用</small>
                </div>
                <small v-if="cfg.shots.length"
                  >使用以上分镜。上方文案有变化时，可重新拆分覆盖当前字幕。</small
                >
              </template>
            </div>

            <div class="filmGroup" v-if="!pro && (!merge || cfg.captions)">
              <div class="bar split">
                <h3>{{ cloud ? '创作要求' : create ? '视频脚本' : '字幕文案' }}</h3>
                <div class="bar" v-if="create">
                  <button class="textAction" @click="write('basic')">按卖点帮写</button
                  ><button class="textAction" @click="write('hook')">提问式开场</button>
                </div>
              </div>
              <textarea
                v-model="cfg.script"
                rows="3"
                maxlength="5000"
                :aria-label="cloud ? '创作要求' : create ? '视频脚本' : '字幕文案'"
                :placeholder="
                  cloud ? '描述画面、动作、镜头、光影或要修改的部分' : '每行一句，勾选字幕后显示在视频中'
                "
              ></textarea>
              <small v-if="cloud"
                >模型生成原声。需要精确字幕时，请下载视频后使用本地编辑。<span
                  >{{ cfg.script.length }} / 5000</span
                ></small
              >
              <small v-else
                >取前 24 句，每句最多 72 字。{{ create ? '留空时使用商品名和产品信息。' : '' }}
                <span>{{ cfg.script.length }} / 5000</span></small
              >
            </div>

            <div v-if="cloud" class="filmGroup">
              <div class="filmLine">
                <label
                  >清晰度<select v-model="cfg.quality">
                    <option :value="720">720p</option>
                    <option :value="1080">1080p</option>
                  </select></label
                >
                <label v-if="create || cfg.remote_mode === 'extend'"
                  >{{ edit ? '延长秒数（3–10）' : '时长（3–15 秒）'
                  }}<input
                    type="number"
                    min="3"
                    :max="edit ? 10 : 15"
                    step="1"
                    v-model.number="cfg.duration"
                /></label>
              </div>
              <div class="filmConsent" v-if="destination">
                <b>{{ destination.model }}</b>
                <small>{{ destination.base_url }}/interactions</small>
                <small
                  >本次向 Google 发送{{ create ? '商品名称、产品信息、' : '' }}创作要求、{{
                    images.length
                  }}
                  张参考图{{
                    edit ? '和 1 段完整视频（含原声）' : ''
                  }}。可能按用量收费。提交前可核对备用模型与预计费用，结果不明时不会自动重发。</small
                >
                <label class="filmCheck"
                  ><input
                    v-model="approved"
                    type="checkbox"
                  />我有权使用这些素材，同意本次外发和可能产生的费用</label
                >
              </div>
            </div>
            <div class="filmGroup" v-else>
              <h3>成片设置</h3>
              <div v-if="edit" class="filmPills">
                <button
                  v-for="(v, p) in { TikTok: '9:16', Reels: '9:16', 方形动态: '1:1', 横屏视频: '16:9' }"
                  :key="p"
                  :aria-pressed="cfg.platform === p"
                  @click="preset(v, String(p))"
                >
                  {{ p }} · {{ v }}
                </button>
              </div>
              <div class="filmLine">
                <label v-if="!create"
                  >画幅<select v-model="cfg.ratio" @change="edit && (cfg.platform = '')">
                    <option v-if="!pro" value="auto">
                      跟随{{ merge ? '首段' : '原片' }}{{ clips.length ? ' · ' + aspect : '' }}
                    </option>
                    <option v-for="r in ratios" :key="r">{{ r }}</option>
                  </select></label
                >
                <label
                  >清晰度<select v-model="cfg.quality">
                    <option :value="720">720p</option>
                    <option :value="1080">1080p</option>
                  </select></label
                >
                <label v-if="create || pro || (replica && !cfg.retain)"
                  >时长 / 秒<input type="number" min="3" max="60" step="1" v-model.number="cfg.duration"
                /></label>
              </div>
              <template v-if="edit">
                <small>批量变体 · 除主画幅外，可额外导出以下比例，每种比例生成一个独立任务。</small>
                <div class="bar">
                  <label
                    class="filmCheck"
                    v-for="ratio in ratios.filter((r) => r !== aspect)"
                    :key="ratio"
                  >
                    <input type="checkbox" v-model="extraRatios" :value="ratio" />{{ ratio }}
                  </label>
                </div>
              </template>
              <div class="bar">
                <label class="filmCheck" v-if="replica"
                  ><input type="checkbox" v-model="cfg.retain" />保留时长</label
                >
                <label class="filmCheck"
                  ><input type="checkbox" v-model="cfg.audio" />{{
                    edit || merge ? '保留原声' : '添加配乐'
                  }}</label
                >
                <label class="filmCheck"><input type="checkbox" v-model="cfg.captions" />添加字幕</label>
              </div>
              <template v-if="create && cfg.audio">
                <input
                  hidden
                  ref="soundInput"
                  type="file"
                  accept=".mp3,.wav"
                  multiple
                  @change="upload($event, 'audio')"
                />
                <div v-for="(s, i) in sounds" :key="s.id" class="filmAudio">
                  <small>{{ s.name }}</small>
                  <div class="row">
                    <audio controls :src="s.url"></audio
                    ><button class="icon" aria-label="移除音轨" @click="sounds.splice(i, 1)">
                      <X />
                    </button>
                  </div>
                </div>
                <div class="bar split">
                  <button
                    class="btn small"
                    :disabled="!!busy || sounds.length >= model.sounds"
                    @click="soundInput?.click()"
                  >
                    <AudioLines /> 上传配乐</button
                  ><small
                    >{{ sounds.length }} / {{ model.sounds }} 段 · {{ soundTime.toFixed(1) }} /
                    {{ model.seconds }} 秒</small
                  >
                </div>
                <small
                  >MP3 / WAV 各 ≤15 MB，每段 2–{{
                    model.seconds
                  }}
                  秒。默认使用内置音乐，上传后按顺序播放，多余部分裁切，不足补静音。</small
                >
              </template>
            </div>
          </template>
          <div class="filmCommit">
            <p role="alert" v-if="error" class="danger">{{ error }}</p>
            <button v-if="error && !options" class="btn" @click="initialize">重试</button>
            <small v-if="prompt">{{ prompt }}</small>
            <button class="generate" :disabled="!!prompt || !!busy" @click="submit">
              <Clapperboard />
              {{
                busy ||
                (cloud
                  ? '提交云端任务'
                  : formats.length > 1
                    ? '导出 ' + formats.length + ' 个版本'
                    : merge
                      ? '开始拼接'
                      : edit
                        ? '导出视频'
                        : replica
                          ? '开始复刻'
                          : '生成视频')
              }}
              <span v-if="seconds && options">{{ Number(seconds.toFixed(2)) }} 秒</span>
            </button>
          </div>
        </section>
        <section class="filmPanel filmReview" ref="monitor">
          <template v-if="!history || current">
            <div class="bar split">
              <h3>{{ current ? '成片预览' : '素材预览' }}</h3>
              <button v-if="current" class="textAction" @click="preview()">返回素材</button
              ><small v-else>{{ aspect }} · {{ cfg.quality }}p</small>
            </div>
            <div class="filmMonitor">
              <video
                v-if="current?.url"
                :src="current.url"
                controls
                playsinline
                preload="metadata"
                :key="current.id"
              />
              <p v-else-if="current">{{ current.error || statuses[current.status] }}</p>
              <video
                v-else-if="chosenClip"
                :key="chosenClip.id"
                :src="chosenClip.url"
                controls
                playsinline
                preload="metadata"
              />
              <img v-else-if="previewImage" :src="previewImage.url" :alt="previewImage.name" />
              <div v-else class="filmEmpty">
                <svg width="145" height="108" viewBox="0 0 145 108" fill="none" aria-hidden="true">
                  <g transform="rotate(-9 70 54)">
                    <rect x="14" y="12" width="106" height="70" rx="9" fill="#333537" stroke="#676769" />
                    <path d="M14 26h106M14 70h106" stroke="#55565a" />
                    <path
                      d="M22 19h90M22 76h90"
                      stroke="#979899"
                      stroke-dasharray="6 6"
                      stroke-width="3"
                    />
                  </g>
                  <rect x="33" y="28" rx="8" width="99" height="64" fill="#232427" stroke="#ebebe9" />
                  <path d="M43 45v-7h8m64 0h7v7M43 74v8h8m64 0h7v-8" stroke="#98989b" />
                  <path d="M74 47q0-3 3-1l21 13q2 1-1 3L77 74q-3 2-3-1z" fill="#ff743f" />
                </svg>
                <b>在这里查看{{ merge ? '片段' : '素材' }}和成片</b
                ><small>添加{{ edit || merge || replica ? '视频' : '商品图' }}后即可预览</small>
              </div>
            </div>
            <div class="filmTime">
              <span
                v-for="i in Math.min(
                  50,
                  current ? current.cuts.length + 1 : clips.length || images.length || 1,
                )"
                :key="i"
                :class="{ hot: i === active + 1 }"
              ></span>
            </div>
            <div v-if="current" class="filmMeta">
              <b>{{ current.config.name || tools[current.config.tool] }}</b>
              <small
                >{{ current.width }} × {{ current.height }}　·　{{
                  Number(current.seconds.toFixed(2))
                }}
                秒　·　{{ current.config.audio ? '含音轨' : '静音' }}</small
              >
              <small v-if="current.cuts.length">切点（秒） {{ current.cuts.join(' / ') }}</small>
            </div>
            <small v-else-if="chosenClip || previewImage"
              >仅预览原始素材。画幅、字幕与效果请查看生成后的成片。</small
            >
          </template>
          <div class="bar split filmJobsHead">
            <h3>
              {{ history ? '全部任务' : '最近创作' }} <small>{{ total }} 条</small>
            </h3>
            <button class="textAction" @click="load(offset)"><RefreshCw /> 刷新</button>
          </div>
          <p role="alert" class="danger" v-if="listError">{{ listError }}</p>
          <small v-else-if="!jobs.length">暂无视频任务</small>
          <div
            class="filmJob"
            v-for="job in jobs"
            :key="job.id"
            :class="{ chosen: job.id === selected }"
          >
            <button class="filmInspect" @click="inspect(job.id)">
              <Film /><span class="grow clamp"
                ><b>{{ job.config.name || job.sources[0]?.name || tools[job.config.tool] }}</b>
                <small>{{ tools[job.config.tool] }} · {{ dateLabel(job.created_at) }}</small></span
              >
              <small>{{ statuses[job.status] }}</small>
            </button>
            <div class="bar">
              <small class="grow"
                >{{ job.width }}×{{ job.height }} · {{ Number(job.seconds.toFixed(2)) }} 秒</small
              >
              <RouterLink
                class="textAction"
                v-if="history"
                :to="{ path: '/create/' + job.config.tool, query: { film: job.id } }"
                >继续编辑</RouterLink
              >
              <button v-else class="textAction" :disabled="!!busy" @click="restore(job)">
                {{ pro ? '修改分镜' : '复用参数' }}
              </button>
              <a
                v-if="job.url"
                class="btn small"
                :href="job.url"
                :download="
                  (job.config.name || tools[job.config.tool]) + '-' + job.id.slice(0, 6) + '.mp4'
                "
                ><Download /> 下载</a
              >
            </div>
          </div>
          <div class="bar split" v-if="total > 8">
            <button class="btn small" :disabled="!offset" @click="load(offset - 8)">
              <ChevronLeft /> 上一页</button
            ><small>{{ offset / 8 + 1 }} / {{ Math.ceil(total / 8) }}</small
            ><button class="btn small" :disabled="offset + 8 >= total" @click="load(offset + 8)">
              下一页 <ChevronRight />
            </button>
          </div>
        </section>
      </div>
    </div>
    <AssetChooser
      v-if="chooser"
      :limit="photoLimit - images.length"
      @picked="addImages"
      @close="chooser = false"
    />
  </main>
</template>
