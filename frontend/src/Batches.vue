<script setup lang="ts">
import { computed, onMounted, onBeforeUnmount, ref, watch, shallowRef } from 'vue'
import { useRoute, useRouter, onBeforeRouteLeave } from 'vue-router'
import { ElDialog } from 'element-plus'
import {
  FileSpreadsheet,
  Download,
  ArrowRight,
  ChevronLeft,
  ChevronRight,
  FolderOpen,
  Images,
  ImagePlay,
  Check,
  Minus,
  Plus,
  TriangleAlert,
  Film,
  Layers3,
  ListChecks,
  History,
  LoaderCircle,
  RotateCcw,
  Music2,
} from '@lucide/vue'
import { useStudio } from './store'
import { kinds, clone, type Kind } from './editor'
import { prefix, reason } from './api'
import { listProviders, type ProviderInfo } from './modelApi'
import { cases, sampleFile } from './cases'
import { confirmAction } from './dialogs'
import {
  batches,
  bindingsFor,
  createLine,
  importRows,
  makeInput,
  placements,
  totals,
  uploadSet,
  type Quote,
  type Report,
  type Options,
} from './batch'
import BatchHistory from './BatchHistory.vue'
import { films } from './film'
import './batch.css'

const route = useRoute(),
  router = useRouter(),
  studio = useStudio()
const history = computed(() => route.query.view === 'history' || typeof route.query.id === 'string')
const sheet = ref<HTMLInputElement>(),
  photos = ref<HTMLInputElement>()
const table = shallowRef<File>(),
  files = shallowRef<File[]>([]),
  report = shallowRef<Report>()
const known = new Map<File, string>()
const videoId = ref(''),
  videoPrompt = ref(''),
  authorizeVideo = ref(false)
const videoProviders = ref<ProviderInfo[]>([])
const providers = ref<ProviderInfo[]>([]),
  model = ref('local')
const checked = ref<string[]>(['tt_photo', 'ig_carousel', 'fb_feed'])
const title = ref('商品素材 · ' + new Date().toLocaleDateString('zh-CN')),
  variants = ref(1),
  music = ref(true)
const counts = ref<Options['counts']>({ scene: 1 })
const page = ref(0),
  busy = ref(''),
  error = ref(''),
  quote = ref<Quote>(),
  submitting = ref(false)
const profiles = computed(() => studio.caps?.profiles || [])
const selected = computed(() => profiles.value.filter((p) => checked.value.includes(p.id)))
const withImage = computed(() => selected.value.some((p) => p.kind === 'image'))
const withVideo = computed(() => selected.value.some((p) => p.kind === 'video'))
const options = computed<Options>(() => ({
  title: title.value,
  model: model.value,
  videoId: videoId.value,
  videoPrompt: videoPrompt.value,
  authorizeVideo: authorizeVideo.value,
  counts: counts.value,
  variants: variants.value,
  music: music.value,
  brand: studio.draft.brand,
}))
const items = computed(() => report.value?.items || [])
const estimate = computed(() => totals(items.value, selected.value, options.value))
const currentProvider = computed(() => providers.value.find((p) => p.id === model.value))
watch(
  [videoId, videoPrompt, report, checked],
  () => {
    authorizeVideo.value = false
  },
  { deep: true },
)
const money = (amount: number, currency: string) => currency + ' ' + (amount / 100).toFixed(2)
const canPlan = computed(
  () => !busy.value && !!items.value.length && !report.value?.errors.length && !!selected.value.length,
)
const tableHost = ref<HTMLElement>()
let version = 0
async function refreshModels() {
  const token = ++version
  try {
    const [latest, options] = await Promise.all([listProviders(), films.options()])
    if (token !== version) return
    providers.value = latest.filter((m) => m.model !== options.cloud.model)
    videoProviders.value = latest.filter(
      (m) => m.kind === 'gemini' && m.base_url === options.cloud.url && m.model === options.cloud.model,
    )
    if (
      videoId.value &&
      !videoProviders.value.some((m) => m.id === videoId.value) &&
      !submitting.value
    ) {
      videoId.value = ''
      studio.toast('原视频模型已删除，请重新选择')
    }
    if (!['local', 'cloud'].includes(model.value) && !currentProvider.value && !submitting.value) {
      model.value = 'local'
      studio.toast('原模型已删除，请重新选择生图模型')
    }
  } catch (e) {
    studio.report(e)
  }
}
onMounted(() => {
  refreshModels()
  window.addEventListener('focus', refreshModels)
})
onBeforeUnmount(() => {
  version++
  window.removeEventListener('focus', refreshModels)
})
onBeforeRouteLeave(
  async () =>
    !busy.value &&
    !submitting.value &&
    (!report.value ||
      (await confirmAction(
        '离开后需要重新导入未提交的表格，已上传的商品图仍保留在资源池。',
        '离开批量生产',
        '继续离开',
      ))),
)
watch(
  [report, checked, options],
  () => {
    quote.value = undefined
    error.value = ''
  },
  { deep: true },
)
function choose(fileset: File[]) {
  if (!fileset.length || busy.value) return
  try {
    const tables = fileset.filter((f) => /\.(csv|xlsx)$/i.test(f.name))
    if (tables.length > 1) throw new Error('请每次选择一份表格')
    if (tables[0]?.size > 5 * 1024 ** 2) throw new Error('表格不能超过 5 MiB')
    const images = bindingsFor(fileset.filter((f) => !tables.includes(f)))
    if (tables.length) table.value = tables[0]
    if (images.length) {
      files.value = images
      known.clear()
    }
    report.value = undefined
    error.value = ''
  } catch (e) {
    error.value = reason(e)
  }
}
function pick(input?: HTMLInputElement) {
  if (input?.files) choose(Array.from(input.files))
  if (input) input.value = ''
}
function clear() {
  table.value = undefined
  files.value = []
  report.value = undefined
  known.clear()
  error.value = ''
  page.value = 0
}
async function loadFile() {
  if (!table.value || busy.value) return
  busy.value = '正在核对素材'
  error.value = ''
  try {
    const map = await uploadSet(
      files.value,
      known,
      (n) => (busy.value = '正在上传 ' + n + ' / ' + files.value.length),
    )
    busy.value = '正在校验表格'
    report.value = await importRows(table.value, map)
    page.value = 0
  } catch (e) {
    error.value = reason(e)
  } finally {
    busy.value = ''
  }
}
async function example() {
  if (busy.value) return
  clear()
  busy.value = '准备示例'
  try {
    const data = await Promise.all([0, 1].map((i) => sampleFile(i)))
    const text = [
      'sku,name,assets,targets,dimensions,facts',
      ...data.map((f, i) =>
        [
          'DEMO-0' + (i + 1),
          cases[i].name,
          f.name,
          'US/en-US',
          '',
          i ? 'Amber fragrance' : 'Over-ear headphones',
        ].join(','),
      ),
    ].join('\n')
    files.value = data
    table.value = new File([text], '双商品示例.csv')
  } catch (e) {
    error.value = reason(e)
  } finally {
    busy.value = ''
  }
  await loadFile()
}
function current() {
  clear()
  try {
    const line = createLine(studio.draft, 'SKU-' + studio.draft.asset_ids[0].slice(0, 6))
    report.value = { rows: 1, items: [line], errors: [] }
    counts.value = clone(studio.draft.settings.counts)
  } catch (e) {
    error.value = reason(e)
  }
}
function change(k: Kind, step: number) {
  const value = (counts.value[k] || 0) + step
  if (!value) delete counts.value[k]
  else counts.value[k] = value
}
async function preview() {
  if (!canPlan.value) return
  error.value = ''
  busy.value = '校验中'
  try {
    const body = makeInput(items.value, selected.value, options.value)
    const snapshot = JSON.stringify(body)
    const result = await batches.preview(body)
    if (snapshot !== JSON.stringify(makeInput(items.value, selected.value, options.value)))
      throw new Error('设置已变化，请重新预检')
    quote.value = result
  } catch (e) {
    error.value = reason(e)
  } finally {
    busy.value = ''
  }
}
async function submit() {
  if (submitting.value || !quote.value?.executable) return
  submitting.value = true
  try {
    const result = await batches.launch(quote.value)
    clear()
    quote.value = undefined
    await router.push({ name: 'batches', query: { id: result.id } })
    tableHost.value?.scrollTo(0, 0)
  } catch (e) {
    studio.report(e)
  } finally {
    submitting.value = false
  }
}
function tab(list: boolean) {
  router.push({ name: 'batches', query: list ? { view: 'history' } : {} })
  tableHost.value?.scrollTo(0, 0)
}
</script>
<template>
  <section class="pageScroll batchPage" ref="tableHost">
    <div class="batchShell">
      <header class="batchHeading">
        <div>
          <h1>批量生产</h1>
          <p>
            导入商品，按平台版位批量生成图片与短视频。
            <RouterLink to="/dispatch" target="_blank" rel="noopener" class="textAction"
              >生产调度与预算 ↗</RouterLink
            >
          </p>
        </div>
        <div class="segments mini">
          <button :aria-pressed="!history" @click="tab(false)"><Layers3 />新建批次</button
          ><button :aria-pressed="history" @click="tab(true)"><History />批次记录</button>
        </div>
      </header>
      <BatchHistory v-if="history" :key="String(route.query.id || 'list')" @new="tab(false)" />
      <div v-else class="batchColumns">
        <div class="batchLeft">
          <section class="batchCard">
            <div class="batchTitle">
              <span>01</span>
              <h2>导入商品</h2>
              <a class="textAction" :href="prefix + '/imports/template'" download
                ><Download />下载 CSV 模板</a
              >
            </div>
            <div
              class="importZone"
              @dragover.prevent
              @drop.prevent="choose(Array.from($event.dataTransfer?.files || []))"
            >
              <span class="sheetIcon"><FileSpreadsheet /></span>
              <h3>{{ table?.name || (report ? '已载入当前商品' : '拖入 SKU 表格和商品图') }}</h3>
              <p>支持 CSV、XLSX，最多 5000 行。图片按文件名或资源 ID 匹配。</p>
              <div class="importActions">
                <button class="btn dark" :disabled="!!busy" @click="sheet?.click()">
                  <FolderOpen />{{ table ? '更换表格' : '选择表格' }}
                </button>
                <button class="btn" :disabled="!!busy" @click="photos?.click()">
                  <Images />{{ files.length ? '已选 ' + files.length + ' 张图片' : '选择商品图' }}
                </button>
                <button class="btn accent" v-if="table" :disabled="!!busy" @click="loadFile">
                  {{ busy || '校验导入' }}
                </button>
              </div>
              <input ref="sheet" type="file" hidden accept=".csv,.xlsx" @change="pick(sheet)" />
              <input
                ref="photos"
                type="file"
                hidden
                multiple
                accept="image/png,image/jpeg,image/webp"
                @change="pick(photos)"
              />
            </div>
            <div class="batchLinks">
              <button class="textAction" @click="example" :disabled="!!busy">
                <ImagePlay />载入两款示例
              </button>
              <button
                class="textAction"
                @click="current"
                :disabled="!!busy || !studio.draft.asset_ids.length"
              >
                使用当前套图商品
              </button>
              <button
                v-if="table || report || files.length"
                :disabled="!!busy"
                class="textAction muted"
                @click="clear"
              >
                <RotateCcw />清空
              </button>
            </div>
            <details v-if="!report" class="batchInfo">
              <summary>如何填写 SKU 表格？</summary>
              <p>
                必填 sku 和 assets。每个 SKU 独占一行，图片名需与资源池或本次选择的图片一致。多张用 |
                分隔。已选文件在校验时上传至资源池。
              </p>
              <p>
                可填 name、targets、dimensions、facts。市场示例为
                US/en-US|JP/ja-JP，未填默认美国英语。请把带前导零的 SKU 设为文本。
              </p>
            </details>
            <div v-if="report" class="skuReport">
              <div class="bar">
                <b>{{ items.length }} / {{ report.rows }} 个 SKU 通过</b
                ><small>{{ estimate.targets }} 个商品投放目标</small>
              </div>
              <div v-if="report.errors.length" role="alert" class="batchWarning">
                <strong>有 {{ report.errors.length }} 行需修正，请修改表格后重新导入</strong>
                <p v-for="e in report.errors" :key="e.row">
                  第 {{ e.row }} 行　{{ e.sku }}　{{ e.reason }}
                </p>
              </div>
              <div
                v-for="product in items.slice(page * 5, page * 5 + 5)"
                :key="product.product_version"
                class="skuRow"
              >
                <img
                  :src="prefix + '/assets/' + product.ordered_assets[0] + '/file'"
                  :alt="product.name"
                />
                <span
                  ><b>{{ product.name }}</b
                  ><small>{{ product.product_version }}</small></span
                >
                <small>{{ product.ordered_assets.length }} 张原图</small>
                <span>{{ product.targets.map((t) => t.market + ' / ' + t.locale).join('、') }}</span>
              </div>
              <div class="bar" v-if="items.length > 5">
                <button class="icon" :disabled="!page" @click="page--" aria-label="商品上一页">
                  <ChevronLeft /></button
                >{{ page + 1 }} / {{ Math.ceil(items.length / 5)
                }}<button
                  class="icon"
                  :disabled="(page + 1) * 5 >= items.length"
                  @click="page++"
                  aria-label="商品下一页"
                >
                  <ChevronRight />
                </button>
              </div>
            </div>
          </section>
          <section class="batchCard">
            <div class="batchTitle">
              <span>02</span>
              <h2>平台与版位</h2>
              <button
                class="textAction"
                @click="checked = checked.length === profiles.length ? [] : profiles.map((p) => p.id)"
              >
                {{ checked.length === profiles.length ? '取消全选' : '全选版位' }}
              </button>
            </div>
            <div class="platformRows">
              <div
                v-for="(name, platform) in {
                  tiktok: 'TikTok',
                  instagram: 'Instagram',
                  facebook: 'Facebook',
                }"
                :key="platform"
                class="platformRow"
              >
                <b
                  ><span :class="['platformMark', platform]">{{
                    platform === 'tiktok' ? 'T' : platform === 'instagram' ? 'I' : 'f'
                  }}</span
                  >{{ name }}</b
                >
                <label
                  v-for="p in profiles.filter((p) => p.platform === platform)"
                  :key="p.id"
                  :class="{ picked: checked.includes(p.id) }"
                >
                  <input
                    type="checkbox"
                    v-model="checked"
                    :value="p.id"
                    :aria-label="placements[p.id]"
                  />
                  <span
                    >{{ placements[p.id].split(' ')[1]
                    }}<small
                      >{{ p.width }} × {{ p.height }}{{ p.duration_sec ? ' · 15 秒' : '' }}</small
                    ></span
                  >
                </label>
              </div>
            </div>
            <p class="micro">图集按单张 JPEG 交付，视频采用 9∶16 竖屏 MP4。仅生成文件，不发布。</p>
          </section>
        </div>
        <aside class="batchCard productionOptions">
          <div class="batchTitle">
            <span>03</span>
            <h2>生产设置</h2>
          </div>
          <label>批次名称<input type="text" maxlength="60" v-model="title" /></label>
          <div class="row split">
            <b>生图模型</b
            ><RouterLink class="textAction" :to="{ name: 'models' }" target="_blank" rel="noopener"
              >配置 API</RouterLink
            >
          </div>
          <select
            v-model="model"
            aria-label="生图模型"
            :disabled="!!(withVideo && videoId && !withImage)"
          >
            <option value="local">本地智能排版</option>
            <option v-if="studio.caps?.cloud" value="cloud">服务器默认模型</option>
            <option v-for="m in providers" :key="m.id" :value="m.id">
              {{ m.name }} · {{ m.model }}
            </option>
          </select>
          <p class="micro">沿用当前品牌配色和字体，目标市场由表格指定。可通过顶部品牌风格调整。</p>
          <div v-if="withImage" class="batchGroup">
            <div class="row split">
              <b>每个图片版位的图种</b
              ><button class="textAction" @click="counts = clone(studio.draft.settings.counts)">
                沿用套图设置
              </button>
            </div>
            <div class="quantityList">
              <div
                class="quantityBox"
                v-for="(name, k) in kinds"
                :key="k"
                :class="{ picked: counts[k] }"
              >
                <button
                  class="kindToggle"
                  @click="counts[k] ? delete counts[k] : change(k, 1)"
                  :aria-pressed="!!counts[k]"
                >
                  <Check v-if="counts[k]" />{{ name }}
                </button>
                <div class="step">
                  <button :aria-label="'减少' + name" @click="change(k, -1)" :disabled="!counts[k]">
                    <Minus /></button
                  >{{ counts[k] || 0
                  }}<button
                    :aria-label="'增加' + name"
                    @click="change(k, 1)"
                    :disabled="counts[k] === 4"
                  >
                    <Plus />
                  </button>
                </div>
              </div>
            </div>
          </div>
          <div v-if="withVideo" class="batchGroup">
            <label
              >视频生成方式
              <select v-model="videoId">
                <option value="">本地剪辑 · 商品图转视频</option>
                <option v-if="!videoProviders.length" disabled value="unavailable">
                  AI 图生视频 · 请先配置 Gemini Omni
                </option>
                <option v-for="m in videoProviders" :key="m.id" :value="m.id">
                  AI 视频 · {{ m.name }} · {{ m.model }}
                </option>
              </select>
            </label>
            <p v-if="!videoProviders.length" class="micro">
              需要真实图生视频时，请在
              <RouterLink to="/models" class="textAction" target="_blank" rel="noopener"
                >模型配置</RouterLink
              >
              添加 Gemini Omni 视频预设。返回此页后自动刷新。
            </p>
            <template v-if="videoId">
              <label
                >镜头要求
                <textarea
                  rows="3"
                  maxlength="600"
                  v-model="videoPrompt"
                  placeholder="可选。例如缓慢推进，从整体切到材质细节"
                />
              </label>
              <p class="micro">
                每条独立请求 15 秒竖屏视频。只选视频时会跳过生图。每款商品最多使用前 6 张图片。
              </p>
              <label class="row sound"
                ><input v-model="authorizeVideo" type="checkbox" />我有权向所选 Google
                模型发送商品图、SKU、名称、卖点、尺寸、市场语言和镜头要求，同意可能产生的费用。</label
              >
            </template>
            <div class="row split">
              <b>每个视频版位的版本数</b>
              <div class="step">
                <button aria-label="减少视频版本" @click="variants--" :disabled="variants <= 1">
                  <Minus /></button
                >{{ variants
                }}<button aria-label="增加视频版本" @click="variants++" :disabled="variants >= 4">
                  <Plus />
                </button>
              </div>
            </div>
            <label class="row sound"
              ><input v-model="music" type="checkbox" /><Music2 />{{
                videoId ? '保留模型原声' : '合成配乐'
              }}</label
            >
            <p v-if="!videoId" class="micro">
              用商品原图与生成图剪辑 15 秒展示视频。视频单独出片时，云端模式会为每个商品目标生成 1
              张主视觉并存入资源池。字幕沿用表格原文。
            </p>
          </div>
          <div class="productionTotal">
            <div>
              <Images />图片 <b>{{ estimate.images }}</b> 张
            </div>
            <div>
              <Film />视频 <b>{{ estimate.videos }}</b> 条
            </div>
          </div>
          <div v-if="error" class="danger" role="alert">{{ error }}</div>
          <button class="generate" :disabled="!canPlan" @click="preview">
            <LoaderCircle v-if="busy" class="spin" /><ListChecks v-else />{{ busy || '预检并确认'
            }}<ArrowRight />
          </button>
          <p v-if="!canPlan && !busy" class="micro">
            {{
              !items.length
                ? '请导入商品或载入示例'
                : report?.errors.length
                  ? '请先修正错误行'
                  : '请至少选择一个版位'
            }}
          </p>
        </aside>
      </div>
    </div>
    <ElDialog
      v-if="quote"
      :model-value="true"
      :close-on-click-modal="false"
      :close-on-press-escape="!submitting"
      :show-close="!submitting"
      title="确认批量生产"
      width="505px"
      @close="quote = undefined"
    >
      <p>
        <b>{{ title }}</b>　{{ quote.sku_count }} 个 SKU，{{ quote.sku_targets }} 个商品投放目标
      </p>
      <div v-for="p in selected" :key="p.id" class="confirmRow">
        <span>{{ placements[p.id] }}</span><small>{{ p.width }} × {{ p.height }}</small
        ><b>{{ quote.by_profile[p.id] }} {{ p.kind === 'image' ? '张' : '条' }}</b>
      </div>
      <div class="batchWarning" v-if="quote.blocked.length">
        <b><TriangleAlert /> 请先修正以下问题</b>
        <p v-for="e in quote.blocked" :key="e.row + e.kind">
          {{ e.row ? '商品 ' + e.row + ' · ' : '' }}{{ e.reason }}
        </p>
      </div>
      <div class="batchWarning" v-else-if="quote.quote">
        <b>云端生图 {{ quote.quote.image_calls }} 次 · AI 视频 {{ quote.quote.video_calls }} 次</b>
        <p v-for="dest in quote.quote.destinations" :key="dest.kind + dest.name">
          {{ dest.kind === 'video' ? '视频' : '图片' }}{{ dest.fallback ? '备用' : '主模型' }} ·
          {{ dest.name }} {{ dest.model }} {{ dest.url }}
        </p>
        <p>
          将按所选用途发送素材和商品信息，生图包含品牌设置。包含安全重试最多请求
          {{ quote.quote.max_attempts }} 次，结果未知时不会重发。
        </p>
        <p>
          {{
            quote.quote.upper_minor === null
              ? '模型单价未配齐，无法估算费用。'
              : '按已配置单价最高预估 ' + money(quote.quote.upper_minor, quote.quote.currency) + '。'
          }}{{
            quote.quote.remaining_minor !== null
              ? '今日预算剩余 ' + money(quote.quote.remaining_minor, quote.quote.currency) + '。'
              : ''
          }}实际费用以服务商账单为准。
        </p>
      </div>
      <p class="note" v-else>
        本机生成，无外部模型调用。预计交付 {{ quote.images }} 张图片、{{ quote.videos }} 条视频。
      </p>
      <template #footer
        ><button class="btn" :disabled="submitting" @click="quote = undefined">返回修改</button
        ><button class="btn dark" :disabled="!quote.executable || submitting" @click="submit">
          {{ submitting ? '提交中…' : quote.cloud_calls ? '确认调用并生产' : '开始生产' }}
        </button></template
      >
    </ElDialog>
  </section>
</template>
