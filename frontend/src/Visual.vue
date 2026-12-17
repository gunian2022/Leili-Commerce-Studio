<script setup lang="ts">
import { ref, computed, onMounted, onBeforeUnmount, watch } from 'vue'
import { receivePrompt } from './handoff'
import { useRoute, useRouter } from 'vue-router'
import {
  RotateCcw,
  ArrowRight,
  Sparkles,
  Palette,
  ChevronRight,
  ChevronLeft,
  LoaderCircle,
  Plus,
  Minus,
  Images,
  History,
  WandSparkles,
  Bookmark,
} from '@lucide/vue'
import { api, call, json, reason, type Asset } from './api'
import { clone, ratios, invalidReferences, relinkReferences } from './editor'
import { confirmAction, usePanel, askName } from './dialogs'
import { confirmMedia } from './mediaConsent'
import { listProviders, type ProviderInfo } from './modelApi'
import { useStudio } from './store'
import { langs } from './plan'
import { cases, tile, sampleFile } from './cases'
import {
  adjust,
  fitKinds,
  initial,
  bodyOptions,
  amount,
  tools,
  type VisualBody,
  type VisualJob,
  type Recipe,
} from './suite'
import VisualBrief from './VisualBrief.vue'
import Writer from './Writer.vue'
import VisualAssets from './VisualAssets.vue'
import MaskEditor from './MaskEditor.vue'
import VisualOutput from './VisualOutput.vue'
const { tool } = defineProps<{ tool: string }>()
const route = useRoute(),
  router = useRouter(),
  studio = useStudio(),
  panel = usePanel()
const clothing = tool === 'clothing-image-set',
  swap = tool === 'product-scene-swap',
  poster = tool === 'marketing-poster',
  free = tool === 'goods-image',
  erase = tool === 'ai-eraser',
  retouch = tool === 'product-retouching',
  cut = tool === 'batch-image-cutout',
  translate = tool.endsWith('translation'),
  batch = tool.startsWith('batch-')
const localOnly = erase || retouch || cut
const max = batch ? 100 : swap ? 4 : free || poster || clothing ? 9 : 1
const state = ref(initial()),
  assets = ref<Asset[]>([]),
  refs = ref<Asset[]>([]),
  desc = ref(''),
  prompt = ref(''),
  model = ref(translate ? '' : 'local'),
  quality = ref('1K'),
  ratio = ref(swap || localOnly || translate ? 'auto' : clothing ? '3:4' : poster ? '4:5' : '1:1'),
  count = ref(1)
const table = ref<InstanceType<typeof VisualAssets>>(),
  available = ref<ProviderInfo[]>([]),
  busy = ref(false),
  error = ref(''),
  job = ref<VisualJob>(),
  preview = ref(false),
  authorized = ref(false),
  size = ref(0),
  original = ref(false),
  right = ref<HTMLElement>()
const selected = computed(() => available.value.find((p) => p.id === model.value))
const total = computed(() =>
  amount(tool, assets.value.length, refs.value.length, count.value, state.value),
)
const presets = clothing ? [6, 7, 8] : [0, 1, 2, 3, 4, 5]
const sample = computed(() => presets[size.value]),
  meta = tools[tool]
const cloud = computed(() => model.value !== 'local')
const languageOptions = [...new Set([...Object.values(langs), '繁体中文', '俄语', '荷兰语', '波兰语'])]
const labels = computed(() =>
  cloud.value ? fitKinds : { ...fitKinds, model: refs.value.length ? '模特对照' : '服装展示' },
)
const active = computed(() => job.value && ['queued', 'running'].includes(job.value.status))
const caps = computed(() => studio.caps)
const templateKey = 'leili:clothes:' + studio.caps?.draft_scope
const saved = ref<Record<string, Partial<Recipe>>>({})
const descLimit = poster || free ? 5000 : 2600
const inputTitle = clothing
  ? '服装多角度图片'
  : swap
    ? '我的商品图'
    : translate
      ? '待翻译图片'
      : free
        ? '参考图片（选填）'
        : localOnly
          ? '待处理图片'
          : '商品图片'
const queryText = receivePrompt(route, studio.caps?.draft_scope)
if (free) prompt.value = queryText
else desc.value = queryText
const adjustmentStyle = computed(() =>
  retouch && !original.value
    ? {
        filter:
          'brightness(' +
          (100 + state.value.brightness) +
          '%) contrast(' +
          (100 + state.value.contrast) +
          '%) saturate(' +
          (100 + state.value.saturation) +
          '%)',
      }
    : {},
)
let timeout: ReturnType<typeof setTimeout>,
  revision = 0,
  closed = false,
  previous = '',
  key = ''
function move(n: number) {
  size.value = (size.value + n + presets.length) % presets.length
}
function toggle(k: string) {
  if (state.value.counts[k]) delete state.value.counts[k]
  else state.value.counts[k] = 1
}
function applyPreset(n: string) {
  if (n === '基础上新') state.value.counts = { model: 1, scene: 1, feature: 1 }
  else if (n === '穿搭种草') state.value.counts = { model: 2, social: 2 }
  else if (n === '商品详情') state.value.counts = { scene: 1, feature: 2, size: 1 }
  else if (Object.hasOwn(saved.value, n)) Object.assign(state.value, clone(saved.value[n]))
}
async function saveTemplate() {
  const name = await askName('保存服装组合')
  if (!name) return
  if (['基础上新', '穿搭种草', '商品详情', '__proto__', 'constructor'].includes(name))
    return studio.toast('请换一个名称')
  if (Object.hasOwn(saved.value, name) && !(await confirmAction('覆盖同名服装组合？'))) return
  const { counts, template, style, aplus } = state.value
  saved.value[name] = clone({ counts, template, style, aplus })
  try {
    localStorage.setItem(templateKey, JSON.stringify(saved.value))
    studio.toast('已保存至本浏览器')
  } catch {
    studio.toast('浏览器存储不可用')
  }
}
function clearJob() {
  revision++
  clearTimeout(timeout)
  job.value = undefined
  preview.value = false
  error.value = ''
  if (route.query.visual) router.replace({ name: tool })
}
async function reset() {
  if (
    (assets.value.length || desc.value || prompt.value) &&
    !(await confirmAction('清空当前工具表单？已上传的素材和创作记录仍会保留。'))
  )
    return
  clearJob()
  assets.value = []
  refs.value = []
  desc.value = prompt.value = ''
  state.value = initial()
  model.value = translate ? '' : 'local'
  count.value = 1
  authorized.value = false
  quality.value = '1K'
  ratio.value = swap || localOnly || translate ? 'auto' : clothing ? '3:4' : poster ? '4:5' : '1:1'
}
async function refresh() {
  try {
    const data = await listProviders('image')
    if (!closed) available.value = data
  } catch (e) {
    error.value = reason(e)
  }
}
function paste(e: ClipboardEvent) {
  if ((e.target as Element)?.closest('input,textarea,[contenteditable],.el-dialog')) return
  const data = Array.from(e.clipboardData?.files || []).filter((f) => f.type.startsWith('image/'))
  if (data.length) {
    e.preventDefault()
    table.value?.add(data)
  }
}
async function example(i = sample.value) {
  if (busy.value) return
  if (
    (assets.value.length || desc.value || prompt.value) &&
    !(await confirmAction('替换本页图片和文案，保留原有资源及记录？'))
  )
    return
  busy.value = true
  error.value = ''
  try {
    const source = await api.upload(await sampleFile(i))
    refs.value = swap || clothing ? [await api.upload(await sampleFile(i, 1))] : []
    assets.value = [source]
    authorized.value = false
    desc.value = cases[i].desc
    prompt.value = free
      ? cases[i].desc
      : swap
        ? '保留商品主体，参考背景、色调与光影。'
        : poster
          ? cases[i].name
          : ''
    size.value = presets.indexOf(i)
    if (cut || swap) state.value.white_key = i === 0
    preview.value = erase
    studio.toast('已载入示例，可调整参数后生成')
  } catch (e) {
    error.value = reason(e)
  } finally {
    busy.value = false
  }
}
async function applyText(text: string) {
  if (
    desc.value &&
    !text.startsWith(desc.value) &&
    !(await confirmAction(text, '用以下内容替换当前商品资料？', '替换'))
  )
    return
  desc.value = text
}
async function load(id: string, restore = false, attempt = 0) {
  const v = ++revision
  clearTimeout(timeout)
  try {
    const data = await call<VisualJob>('/visual/' + id)
    if (closed || v !== revision || data.tool !== tool) return
    job.value = data
    error.value = ''
    if (restore) {
      const c = data.config
      const all: Asset[] = []
      const ids = [...c.assets, ...c.references]
      for (let offset = 0; offset < ids.length; offset += 6) {
        if (closed || v !== revision) return
        all.push(...(await Promise.all(ids.slice(offset, offset + 6).map((id) => api.asset(id)))))
      }
      if (closed || v !== revision) return
      assets.value = all.slice(0, c.assets.length)
      refs.value = all.slice(c.assets.length)
      desc.value = c.description
      prompt.value = c.prompt
      count.value = c.count
      quality.value = c.quality
      ratio.value = c.ratio
      model.value = c.provider_id || c.model
      if (JSON.stringify(c.brand) !== JSON.stringify(studio.draft.brand))
        studio.toast('历史作品已恢复，继续创作将使用当前品牌风格')
      state.value = { ...initial(), ...c.options }
    }
    if (active.value) timeout = setTimeout(() => load(id), 1700)
  } catch (e) {
    if (v !== revision || closed) return
    error.value = reason(e)
    if (active.value && !restore && attempt < 3)
      timeout = setTimeout(() => load(id, false, attempt + 1), 2500 * (attempt + 1))
  }
}
async function submit() {
  if (busy.value || active.value) return
  error.value = ''
  if (!assets.value.length && !free) return fail('请先上传图片或从资源池选择')
  if (free && !assets.value.length && !prompt.value.trim()) return fail('请填写创作提示词或选择参考图')
  if (
    !localOnly &&
    !translate &&
    invalidReferences(
      desc.value + '\n' + prompt.value,
      assets.value.map((a) => a.id),
    )
  )
    return fail('请修正失效的图片引用')
  if (swap && !refs.value.length) return fail('请添加参考图片')
  if ((swap || (clothing && refs.value.length)) && !authorized.value)
    return fail('请确认拥有素材使用授权')
  if (clothing && state.value.counts.size && !state.value.dimensions.trim())
    return fail('请先填写尺码信息')
  if (erase && !state.value.strokes.length) {
    preview.value = true
    return fail('请先在画布上涂抹要消除的区域')
  }
  if (!total.value) return fail(translate ? '请选择目标语言' : '请选择图种和数量')
  if (cloud.value && !selected.value && !(model.value === 'cloud' && caps.value?.cloud))
    return fail('请先配置并选择支持图片生成的模型')
  const body: VisualBody = clone({
    tool,
    assets: assets.value.map((a) => a.id),
    references: refs.value.map((a) => a.id),
    model: cloud.value ? 'cloud' : 'local',
    provider_id: selected.value?.id,
    prompt: prompt.value,
    description: desc.value,
    brand: studio.draft.brand,
    ratio: ratio.value,
    quality: quality.value,
    count: count.value,
    options: bodyOptions(tool, state.value),
  })
  const fingerprint = JSON.stringify(body)
  busy.value = true
  try {
    let revision: number | undefined
    if (cloud.value) {
      revision = await confirmMedia(
        'image',
        selected.value?.id,
        total.value,
        '将发送图片、描述和品牌信息',
      )
      if (revision === undefined || closed) return
    }
    if (previous !== fingerprint) {
      previous = fingerprint
      key = crypto.randomUUID()
    }
    const result = await call<VisualJob>('/visual', json(body, 'POST', key, revision))
    key = previous = ''
    if (closed) return
    job.value = result
    preview.value = true
    right.value?.scrollTo(0, 0)
    await router.replace({ name: tool, query: { visual: result.id } })
    if (!closed) await load(result.id)
  } catch (e) {
    fail(reason(e))
  } finally {
    busy.value = false
  }
}
function fail(msg: string) {
  error.value = msg
  studio.toast(msg)
}
watch(
  () => assets.value.map((a) => a.id),
  (after, before) => {
    if (!localOnly && !translate && before.length && !busy.value) {
      desc.value = relinkReferences(desc.value, before, after)
      prompt.value = relinkReferences(prompt.value, before, after)
    }
    if (erase && (!busy.value || !job.value)) state.value.strokes = []
    authorized.value = false
  },
)
watch(
  () => refs.value.map((a) => a.id).join(','),
  () => {
    authorized.value = false
  },
)
onMounted(async () => {
  window.addEventListener('paste', paste)
  window.addEventListener('focus', refresh)
  try {
    saved.value = JSON.parse(localStorage.getItem(templateKey) || '{}')
  } catch {
    saved.value = {}
  }
  if (!localOnly) refresh()
  if (typeof route.query.visual === 'string' && /^[a-f0-9]{32}$/.test(route.query.visual)) {
    preview.value = true
    busy.value = true
    try {
      await load(route.query.visual, true)
    } finally {
      busy.value = false
    }
  }
})
onBeforeUnmount(() => {
  closed = true
  clearTimeout(timeout)
  window.removeEventListener('paste', paste)
  window.removeEventListener('focus', refresh)
})
</script>
<template>
  <div class="visualPage">
    <div class="vtabs segments">
      <button :aria-pressed="!preview" @click="preview = false">{{ meta.title }}</button><button
        :aria-pressed="preview"
        @click="preview = true"
      >
        {{ job ? '查看成品' : erase ? '涂抹画布' : '效果预览' }}
      </button>
    </div>
    <section class="vbuild" :class="{ vhide: preview }">
      <div class="vhead row split">
        <h1>{{ meta.title }}</h1>
        <button class="textAction muted" :disabled="busy" @click="reset"><RotateCcw />重置</button>
      </div>
      <div class="vform">
        <VisualAssets
          ref="table"
          v-model="assets"
          v-model:busy="busy"
          :title="inputTitle"
          :limit="max"
          :required="!free"
        />
        <VisualAssets
          v-if="swap || clothing"
          v-model="refs"
          v-model:busy="busy"
          :title="clothing ? '参考模特（选填）' : '参考图片'"
          :required="swap"
          :limit="swap ? 8 : 1"
        />
        <label class="vcheck" v-if="swap || (clothing && refs.length)"
          ><input type="checkbox" v-model="authorized" />我有权使用所选商品图及参考素材</label
        >
        <template v-if="!localOnly && !translate">
          <div class="row split">
            <b>{{ free ? '创作提示词' : clothing ? '服装信息' : '商品信息' }}</b><Writer
              v-if="!free"
              :ids="assets.map((a) => a.id)"
              :description="desc"
              :disabled="busy"
              @apply="applyText"
            />
          </div>
          <VisualBrief
            v-if="free"
            v-model="prompt"
            :free="true"
            :clothing="false"
            :assets="assets"
            :limit="descLimit"
          />
          <VisualBrief
            v-else
            v-model="desc"
            :free="false"
            :clothing="clothing"
            :assets="assets"
            :limit="descLimit"
          />
          <label v-if="swap || poster || clothing"
            >{{ poster ? '海报标题' : swap ? '复刻要求' : '拍摄要求'
            }}<textarea
              v-model="prompt"
              :maxlength="descLimit"
              rows="2"
              :placeholder="poster ? '输入主标题' : '补充画面要求（选填）'"
            ></textarea>
          </label>
          <template v-if="swap"
            ><b>参考强度</b>
            <div class="vchips">
              <button
                v-for="(n, k) in { weak: '弱', medium: '中', strong: '强', exact: '完全参考' }"
                :key="k"
                :aria-pressed="state.strength === k"
                @click="state.strength = k"
              >
                {{ n }}
              </button>
            </div></template
          >
          <template v-if="poster"
            ><label
              >促销类型<select v-model="state.promotion">
                <option
                  v-for="p in ['新品上市', '节日特惠', '限时折扣', '满减活动', '清仓促销', '品牌推广']"
                  :key="p"
                >
                  {{ p }}
                </option>
              </select></label
            >
            <div class="vpair">
              <label
                >活动价格<input
                  type="text"
                  v-model.trim="state.price"
                  inputmode="decimal"
                  placeholder="选填" /></label
              ><label
                >币种<select v-model="state.currency">
                  <option
                    v-for="s in ['USD', 'CNY', 'GBP', 'EUR', 'JPY', 'CAD', 'THB', 'MXN', 'HKD', 'IDR']"
                    :key="s"
                  >
                    {{ s }}
                  </option>
                </select></label
              >
            </div>
            <label>截止日期<input type="date" v-model="state.deadline" /></label
          ></template>
        </template>
        <template v-if="retouch"
          ><label v-for="(name, k) in adjust" :key="k"
            >{{ name }}　{{ state[k]
            }}<input type="range" min="-100" max="100" v-model.number="state[k]" /></label
          ><small>预览反映明暗和色彩变化，锐化请查看生成的原图。</small></template
        >
        <template v-if="erase"
          ><p class="note">在画布上涂抹需要消除的物体。放大画面后可精细调整，原图会保留。</p>
          <button class="btn vpaint" v-if="assets.length" @click="preview = true">打开涂抹画布</button
          ><button v-if="job" class="btn" @click="clearJob">重新涂抹</button></template
        >
        <template v-if="cut || (swap && !cloud)">
          <label class="vcheck"><input v-model="state.white_key" type="checkbox" />去除镂空处白底</label>
          <small v-if="state.white_key"
            >适合白底耳机、提手等有镂空的彩色商品。白色商品或浅色印花请关闭。</small
          >
        </template>
        <template v-if="cut"
          ><b>背景设置</b>
          <div class="vchips">
            <button
              v-for="(v, k) in { transparent: '透明', white: '白色' }"
              :key="k"
              :aria-pressed="state.background === k"
              @click="state.background = k"
            >
              {{ v }}</button><button
              :aria-pressed="state.background.startsWith('#')"
              @click="state.background = '#eee9df'"
            >
              自定义
            </button>
            <input
              type="color"
              v-if="state.background.startsWith('#')"
              v-model="state.background"
              aria-label="自定义底色"
            />
          </div>
          <label
            >输出尺寸<select v-model="state.size">
              <option value="original">原图尺寸</option>
              <option v-for="n in ['1601', '2000', '4096']" :key="n" :value="n">
                {{ n }} × {{ n }}
              </option>
            </select></label
          ><small>本地前景分割适合主体清楚、背景对比明显的商品图。</small></template
        >
        <template v-if="translate"
          ><label
            >原图语言<select v-model="state.source">
              <option>自动识别</option>
              <option v-for="n in languageOptions" :key="n">{{ n }}</option>
            </select></label
          ><b>目标语言 · 已选 {{ state.targets.length }}</b>
          <div class="vlangs">
            <label v-for="n in languageOptions" :key="n"
              ><input
                type="checkbox"
                :value="n"
                v-model="state.targets"
                :disabled="state.targets.length >= 20 && !state.targets.includes(n)"
              />{{ n }}</label
            >
          </div>
          <small>由图片模型重绘图中文字。请核对译文、数字及品牌名称。</small></template
        >
        <template v-if="!localOnly">
          <div class="row split">
            <b>选用模型</b
            ><RouterLink class="textAction" to="/models" target="_blank" rel="noopener"
              >配置 API</RouterLink
            >
          </div>
          <select v-model="model" aria-label="选用模型">
            <option v-if="!translate" value="local">本地处理 · 无云端调用</option>
            <option v-else value="" disabled>请选择图片模型</option>
            <option v-if="caps?.cloud" value="cloud">服务器默认模型</option>
            <option v-for="m in available" :value="m.id" :key="m.id">
              {{ m.name }} · {{ m.model }}
            </option>
          </select>
          <small v-if="!cloud">{{
            clothing
              ? '本地展示原图，添加参考模特后可生成对照图。AI 试穿、拍摄风格与指定版式需选择云端模型。'
              : swap
                ? '本地将商品与参考背景合成，云端可按要求重绘。'
                : free
                  ? '本地使用文字海报或原图排版，想生成全新画面请选择生图模型。'
                  : '本地按输入标题和活动信息排版。'
          }}</small>
          <p v-else-if="!model" class="note">请添加支持图片编辑的模型，返回后可在这里选择。</p>
          <button class="row brandRow" @click="panel = 'styles'">
            <span
              class="controlIcon"
              :class="{ auto: studio.draft.brand.color === 'auto' }"
              :style="{ backgroundColor: studio.draft.brand.color }"
              ><Palette /></span
            ><span class="grow"
              ><b>品牌风格</b
              ><small
                >{{ studio.draft.brand.platform }} · {{ studio.draft.brand.country }} ·
                {{ studio.draft.brand.language }}</small
              ></span
            ><ChevronRight />
          </button>
        </template>
        <template v-if="clothing">
          <div class="row split">
            <b>服装组合模板</b
            ><button class="textAction" @click="saveTemplate"><Bookmark />存为模板</button>
          </div>
          <div class="vchips">
            <button
              v-for="n in ['基础上新', '穿搭种草', '商品详情', ...Object.keys(saved)]"
              :key="n"
              @click="applyPreset(n)"
            >
              {{ n }}
            </button>
          </div>
          <div v-if="cloud" class="vpair">
            <label
              >拍摄风格<select v-model="state.style">
                <option
                  v-for="n in ['自然光棚拍', '极简街拍', '复古胶片', '度假穿搭', '都市通勤', '户外运动']"
                  :key="n"
                >
                  {{ n }}
                </option>
              </select></label
            ><label
              >内容版式<select v-model="state.template">
                <option>智能推荐</option>
                <option>杂志大片</option>
                <option>穿搭笔记</option>
                <option>材质特写</option>
              </select></label
            >
          </div>
          <b>图片设置</b>
          <div class="vcounts">
            <div v-for="(label, k) in labels" :key="k" class="row split">
              <label
                ><input type="checkbox" :checked="!!state.counts[k]" @change="toggle(String(k))" />{{
                  label
                }}</label
              >
              <div class="step">
                <button
                  :aria-label="'减少' + label"
                  :disabled="!state.counts[k] || state.counts[k] === 1"
                  @click="state.counts[k]--"
                >
                  <Minus /></button
                >{{ state.counts[k] || 0
                }}<button
                  :aria-label="'增加' + label"
                  :disabled="!state.counts[k] || state.counts[k] >= 4"
                  @click="state.counts[k]++"
                >
                  <Plus />
                </button>
              </div>
            </div>
          </div>
          <label v-if="state.counts.size"
            >尺码信息<textarea
              rows="3"
              maxlength="500"
              v-model="state.dimensions"
              placeholder="按尺码列出肩宽、胸围、衣长等真实数据"
            ></textarea>
          </label>
          <label
            >A+ 详情<select v-model="state.aplus">
              <option value="none">不生成</option>
              <option value="single">单图</option>
              <option value="long">长图</option>
            </select></label
          >
        </template>
        <template v-if="!localOnly && !translate">
          <div class="vpair">
            <label
              >画布比例<select v-model="ratio">
                <option value="auto">跟随原图</option>
                <option v-for="r in ratios" :key="r">{{ r }}</option>
              </select></label
            ><label
              >分辨率<select v-model="quality">
                <option>1K</option>
                <option>2K</option>
                <option>4K</option>
              </select></label
            >
          </div>
          <template v-if="!clothing"
            ><b>{{ swap ? '每张参考图生成数量' : '生成数量' }}</b>
            <div class="vchips">
              <button v-for="n in 4" :key="n" :aria-pressed="count === n" @click="count = n">
                {{ n }} 张
              </button>
            </div></template
          >
        </template>
        <p v-if="error" class="danger" role="alert">{{ error }}</p>
      </div>
      <div class="vfooter">
        <button class="generate" :disabled="!!busy || !!active" @click="submit">
          <LoaderCircle v-if="busy || active" class="spin" /><Sparkles v-else />{{
            busy
              ? '处理中…'
              : active
                ? '生成中'
                : erase
                  ? '消除选区'
                  : cut
                    ? '开始抠图'
                    : translate
                      ? '开始翻译'
                      : '开始生成'
          }}<span>{{ total }} 张</span>
        </button>
      </div>
    </section>
    <section ref="right" class="vstage pageScroll" :class="{ vhide: !preview }">
      <VisualOutput v-if="job" :job="job" @dismiss="clearJob" @reload="load(job.id)" />
      <template v-else-if="assets.length">
        <div class="row split">
          <h2>{{ erase ? '涂抹画布' : retouch ? '精修预览' : '已选素材' }}</h2>
          <button v-if="retouch" class="btn" @click="original = !original">
            {{ original ? '预览调整' : '对比原图' }}</button><small v-else>{{ assets.length }} 张</small>
        </div>
        <MaskEditor v-if="erase" :asset="assets[0]" v-model="state.strokes" />
        <div v-else class="vselected" :class="{ single: assets.length + refs.length === 1 }">
          <figure v-for="(a, i) in [...assets, ...refs]" :key="i">
            <img :src="a.url" :alt="a.name" :style="adjustmentStyle" loading="lazy" />
            <figcaption>
              {{ i >= assets.length ? (clothing ? '参考模特' : '参考图') : '原图 ' + (i + 1) }} ·
              {{ a.width }} × {{ a.height }}
            </figcaption>
          </figure>
        </div>
        <button class="btn dark vpaint" @click="preview = false">返回设置</button>
      </template>
      <template v-else>
        <div class="vshow">
          <div class="row split">
            <h2>
              {{
                clothing
                  ? '一款服装，三种展示视角'
                  : swap
                    ? '参考画面，换上自己的商品'
                    : meta.description
              }}
            </h2>
            <div class="row">
              <button class="icon" aria-label="上一个案例" @click="move(-1)"><ChevronLeft /></button
              >{{ size + 1 }} / {{ presets.length
              }}<button aria-label="下一个案例" class="icon" @click="move(1)"><ChevronRight /></button>
            </div>
          </div>
          <div class="vtrip">
            <div class="vsample" :style="tile(sample, 0)"><span>原图</span></div>
            <ArrowRight />
            <div class="vsample" :style="tile(sample, 1)">
              <span>{{ swap ? '参考场景' : clothing ? '穿搭示例' : '场景示例' }}</span>
            </div>
            <div class="vsample" :style="tile(sample, 2)">
              <span>{{ clothing ? '面料细节' : '创意示例' }}</span>
            </div>
          </div>
          <div class="row split">
            <div>
              <b>{{ cases[sample].name }}</b><small
                >案例仅展示创意方向，实际效果取决于素材和模型。</small
              >
            </div>
            <button class="btn dark" :disabled="busy" @click="example()">
              <WandSparkles />一键做同款
            </button>
          </div>
        </div>
        <div class="row split vlabel">
          <h2>灵感案例</h2>
          <RouterLink to="/my-creations?section=visual" class="textAction muted"
            ><History />创作记录</RouterLink
          >
        </div>
        <div class="vgallery">
          <button v-for="i in presets" :key="i" :disabled="busy" @click="example(i)">
            <div :style="tile(i, 1)"></div>
            <b>{{ cases[i].mood }}</b><small><Images /> {{ cases[i].name }}</small>
          </button>
        </div>
      </template>
    </section>
  </div>
</template>
