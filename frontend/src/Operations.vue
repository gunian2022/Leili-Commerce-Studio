<script setup lang="ts">
import { computed, ref, onMounted, onBeforeUnmount } from 'vue'
import {
  Copy,
  ArrowLeftRight,
  RefreshCw,
  Search,
  Trash2,
  Download,
  ChevronLeft,
  ChevronRight,
} from '@lucide/vue'
import { tools, icons } from './suite'
import {
  ideas,
  convert,
  packing,
  wordStats,
  change,
  timeAt,
  type Region,
  type Listing,
  type RecordInput,
} from './operations'
import { api, call, json, reason, dateLabel, saveBlob, prefix, type Asset } from './api'
import { useStudio } from './store'
import VisualAssets from './VisualAssets.vue'
import { confirmAction } from './dialogs'
const { tool } = defineProps<{ tool: string }>(),
  meta = tools[tool],
  studio = useStudio()
const error = ref(''),
  busy = ref(false),
  q = ref(''),
  text = ref(''),
  mode = ref('首字母大写'),
  strict = ref(false),
  page = ref(0)
const output = computed(() => convert(text.value, mode.value)),
  stats = computed(() => wordStats(text.value, strict.value))
const count = ref(20),
  length = ref(6),
  first = ref(''),
  type = ref('soft'),
  names = ref<string[]>([])
const unit = ref({ l: 20, w: 12, h: 8, num: 6, weight: 250, price: 29.9, margin: 25, cost: 8 })
const box = computed(() => {
  const a = unit.value
  try {
    return packing(a.l, a.w, a.h, a.num)
  } catch {
    return null
  }
})
const regions = ref<Region[]>([]),
  zone = ref(''),
  date = ref(''),
  now = ref(new Date())
const countries = computed(() =>
  regions.value.filter((r) => JSON.stringify(r).toLowerCase().includes(q.value.trim().toLowerCase())),
)
const clocks = computed(() =>
  regions.value
    .flatMap((r) => r.zones.map((z) => ({ ...z, name: r.name, code: r.code })))
    .filter(
      (z) =>
        (!zone.value || z.tz.startsWith(zone.value + '/')) &&
        JSON.stringify(z).toLowerCase().includes(q.value.trim().toLowerCase()),
    ),
)
const clockList = computed(() =>
  clocks.value
    .slice(page.value * 48, (page.value + 1) * 48)
    .map((z) => ({ ...z, clock: timeAt(date.value ? new Date(date.value) : now.value, z.tz) })),
)
const amount = ref(100),
  from = ref('CNY'),
  to = ref('USD'),
  manual = ref<number | null>(null),
  rates = ref<Record<string, number>>({}),
  stamp = ref('')
const currency = computed(() => [
  ...new Set([
    'CNY',
    'USD',
    'EUR',
    'JPY',
    'HKD',
    'CAD',
    'GBP',
    'AUD',
    'KRW',
    'THB',
    'MXN',
    'IDR',
    'BRL',
    'INR',
    'SGD',
    ...Object.keys(rates.value),
  ]),
])
const rate = computed(() =>
  from.value === to.value ? 1 : manual.value || rates.value[to.value] / rates.value[from.value],
)
let timer: ReturnType<typeof setInterval>
async function guard(work: () => Promise<void>) {
  if (busy.value) return
  error.value = ''
  busy.value = true
  try {
    await work()
  } catch (e) {
    error.value = reason(e)
  } finally {
    busy.value = false
  }
}
async function refreshRate() {
  await guard(async () => {
    const data = await call<{ rates: Record<string, number>; date: string }>('/ops/rates')
    rates.value = data.rates
    stamp.value = data.date
    manual.value = null
  })
}
function swap() {
  const tmp = from.value
  from.value = to.value
  to.value = tmp
  manual.value = manual.value ? 1 / manual.value : null
}
async function copy(s: string) {
  try {
    await navigator.clipboard.writeText(s)
    studio.toast('已复制')
  } catch {
    studio.toast('自动复制失败，请选择结果后复制')
  }
}
function exportText(s: string) {
  saveBlob(new Blob([s], { type: 'text/plain;charset=utf-8' }), meta.title + '.txt')
}
function generate() {
  try {
    names.value = ideas(count.value, length.value, first.value, type.value)
    error.value = ''
  } catch (e) {
    error.value = reason(e)
  }
}
function empty(): RecordInput {
  return {
    asin: '',
    title: '',
    price: 0,
    info: { rank: 0, description: '', asset_id: null, available: true, cart: true, promotion: '' },
  }
}
const form = ref(empty()),
  all = ref<Listing[]>([]),
  assets = ref<Asset[]>([]),
  method = ref('标题'),
  detail = ref(''),
  only = ref(false),
  upload = ref(false)
const list = computed(() =>
  tool === 'similar'
    ? all.value
    : all.value.filter(
        (p) =>
          (p.asin + p.title).toLowerCase().includes(q.value.toLowerCase()) &&
          (!only.value || (!!p.previous && change(p) !== '无变化')),
      ),
)
const selected = computed(() => all.value.find((p) => p.id === detail.value))
async function load() {
  all.value = await call<Listing[]>('/ops/products')
  page.value = 0
}
function clear() {
  assets.value = []
  form.value = empty()
}
async function edit(p: Listing) {
  await guard(async () => {
    const asset = p.info.asset_id ? await api.asset(p.info.asset_id) : null
    assets.value = asset ? [asset] : []
    form.value = { asin: p.asin, title: p.title, price: p.price, info: { ...p.info } }
    document.querySelector('.opPage')?.scrollTo(0, 0)
  })
}
async function submit() {
  await guard(async () => {
    if (tool === 'monitor') {
      await call(
        '/ops/products',
        json({ ...form.value, info: { ...form.value.info, asset_id: assets.value[0]?.id || null } }),
      )
      clear()
      q.value = ''
      only.value = false
      await load()
      studio.toast('已保存竞品快照')
    } else {
      const data =
        method.value === '图片'
          ? { asset_id: assets.value[0]?.id }
          : method.value === '标题'
            ? { title: q.value.trim() }
            : { asin: q.value.trim() }
      all.value = await call<Listing[]>('/ops/similar', json(data))
      page.value = 0
    }
  })
}
async function remove(p: Listing) {
  if (await confirmAction('将删除本账户下该商品的全部历史快照。', '确认删除', '删除'))
    await guard(async () => {
      await call('/ops/products/' + p.id, { method: 'DELETE' })
      await load()
    })
}
onMounted(() => {
  if (['zones', 'countries'].includes(tool))
    guard(async () => {
      regions.value = await call<Region[]>('/ops/regions')
    })
  if (tool === 'zones') timer = setInterval(() => (now.value = new Date()), 15000)
  if (tool === 'monitor') guard(load)
  if (tool === 'naming') generate()
})
onBeforeUnmount(() => clearInterval(timer))
</script>
<template>
  <section class="pageScroll opPage">
    <header>
      <component :is="icons[meta.icon]" />
      <div>
        <h1>{{ meta.title }}</h1>
        <p>{{ meta.description }}</p>
      </div>
    </header>
    <p class="danger" v-if="error" role="alert">{{ error }}</p>
    <article v-if="tool === 'zones' || tool === 'countries'">
      <div class="bar">
        <input
          type="search"
          v-model="q"
          :placeholder="tool === 'zones' ? '搜索国家、城市或时区' : '搜索国家、语言或代码'"
          @input="page = 0"
        />
        <template v-if="tool === 'zones'"
          ><select v-model="zone" aria-label="选择大洲" @change="page = 0">
            <option value="">所有地区</option>
            <option
              v-for="(n, k) in {
                Asia: '亚洲',
                Europe: '欧洲',
                America: '美洲',
                Africa: '非洲',
                Pacific: '太平洋',
                Australia: '澳大利亚',
                Atlantic: '大西洋',
                Indian: '印度洋',
                Antarctica: '南极洲',
              }"
              :key="k"
              :value="k"
            >
              {{ n }}
            </option>
          </select>
          <label>本地时间<input aria-label="本地时间" type="datetime-local" v-model="date" /></label>
          <button class="btn" @click="date = ''">回到现在</button></template
        >
      </div>
      <template v-if="tool === 'zones'"
        ><p class="note">
          以当前设备时区 {{ Intl.DateTimeFormat().resolvedOptions().timeZone }} 为基准。共
          {{ clocks.length }} 个匹配。
        </p>
        <div class="clockGrid">
          <div v-for="z in clockList" :key="z.code + z.tz">
            <b>{{ z.name }} · {{ z.city }}</b
            ><strong>{{ z.clock }}</strong
            ><small>{{ z.tz }}</small>
          </div>
        </div>
        <div v-if="clocks.length > 48" class="row">
          <button class="icon" :disabled="page === 0" aria-label="上一页" @click="page--">
            <ChevronLeft />
          </button>
          {{ page + 1 }} / {{ Math.ceil(clocks.length / 48) }}
          <button
            class="icon"
            :disabled="(page + 1) * 48 >= clocks.length"
            aria-label="下一页"
            @click="page++"
          >
            <ChevronRight />
          </button></div
      ></template>
      <template v-else
        ><p>共 {{ countries.length }} 个地区</p>
        <div class="opline" v-for="r in countries.slice(page * 24, page * 24 + 24)" :key="r.code">
          <b>{{ r.code }}　{{ r.name }}</b
          ><span>{{
            r.languages.map((l) => l.name + ' (' + l.code + ')').join('、') || '无语言记录'
          }}</span
          ><button class="icon" aria-label="复制代码" @click="copy(r.code)"><Copy /></button>
        </div>
        <div class="row">
          <button class="icon" :disabled="!page" aria-label="上一页" @click="page--">
            <ChevronLeft /></button
          >{{ page + 1
          }}<button
            class="icon"
            :disabled="(page + 1) * 24 >= countries.length"
            aria-label="下一页"
            @click="page++"
          >
            <ChevronRight />
          </button></div
      ></template>
    </article>
    <div class="opPair" v-else-if="tool === 'casing' || tool === 'words'">
      <article>
        <h2>输入文本</h2>
        <select v-if="tool === 'casing'" v-model="mode" aria-label="转换方式">
          <option v-for="n in ['全大写', '全小写', '首字母大写', '句首大写']" :key="n">{{ n }}</option>
        </select>
        <label v-else class="row"><input type="checkbox" v-model="strict" />区分大小写</label>
        <textarea
          rows="12"
          :maxlength="tool === 'casing' ? 10000 : 5000"
          placeholder="粘贴商品描述、标题或关键词…"
          v-model="text"
        ></textarea>
        <div class="row split">
          <small>{{ text.length }} / {{ tool === 'casing' ? 10000 : 5000 }}</small
          ><button @click="text = ''">清空</button>
        </div>
      </article>
      <article v-if="tool === 'casing'">
        <h2>转换结果</h2>
        <textarea rows="12" readonly :value="output" aria-label="转换结果"></textarea
        ><button class="btn dark" @click="copy(output)" :disabled="!output"><Copy />复制结果</button>
      </article>
      <article v-else>
        <h2>高频词</h2>
        <p>{{ stats.characters }} 字符　{{ stats.count }} 单词　{{ stats.sentences }} 句</p>
        <div class="row split" v-for="[word, n] in stats.top.slice(0, 100)" :key="word">
          <span>{{ word }}</span><progress :value="n" :max="stats.top[0][1]"></progress><b>{{ n }}</b>
        </div>
        <button
          class="btn dark"
          :disabled="!stats.count"
          @click="exportText(stats.top.map((row) => row.join('　')).join('\n'))"
        >
          <Download />导出全部词频
        </button>
      </article>
    </div>
    <article v-else-if="tool === 'rates'">
      <div class="row split">
        <h2>货币换算</h2>
        <button class="btn" :disabled="busy" @click="refreshRate">
          <RefreshCw />{{ busy ? '获取中…' : '获取参考汇率' }}
        </button>
      </div>
      <div class="bar">
        <select v-model="from" aria-label="原币种" @change="manual = null">
          <option v-for="c in currency" :key="c">{{ c }}</option></select
        ><button class="icon" aria-label="交换币种" @click="swap"><ArrowLeftRight /></button
        ><select v-model="to" aria-label="目标币种" @change="manual = null">
          <option v-for="c in currency" :key="c">{{ c }}</option>
        </select>
      </div>
      <div class="opPair">
        <label>金额（{{ from }}）<input type="number" v-model.number="amount" /></label
        ><label
          >手动汇率（每 1 {{ from }} 兑换的 {{ to }}）<input
            type="number"
            min="0"
            step="any"
            v-model.number="manual"
            placeholder="留空时使用已获取的参考值"
        /></label>
      </div>
      <strong>{{
        rate > 0 && Number.isFinite(rate * amount)
          ? (amount * rate).toFixed(4) + ' ' + to
          : '请获取或输入有效汇率'
      }}</strong>
      <p class="note">
        {{
          manual
            ? '手动汇率'
            : stamp
              ? '欧洲央行 · ' + stamp
              : '数据源为欧洲央行，点击后从服务器获取，缓存一小时。'
        }}　仅用于估算。
      </p>
    </article>
    <div class="opPair" v-else-if="tool === 'package'">
      <article>
        <h2>商品单元</h2>
        <div class="opPair">
          <label
            v-for="(n, k) in {
              l: '长 cm',
              w: '宽 cm',
              h: '高 cm',
              num: '装箱数量',
              weight: '单件重量 g',
              price: '单件售价 USD',
              margin: '目标净利润率 %',
              cost: '其他成本 USD / 件',
            }"
            :key="k"
            >{{ n }}<input type="number" v-model.number="unit[k]" min="0" step="any"
          /></label>
        </div>
      </article>
      <article>
        <h2>建议摆放</h2>
        <template v-if="box"
          ><strong>{{ [box.a, box.b, box.c].map((n) => +n.toFixed(2)).join(' × ') }} cm</strong>
          <div
            class="opDiagram"
            :style="{ gridTemplateColumns: 'repeat(' + Math.min(box.x, 32) + ',1fr)' }"
          >
            <i v-for="n in Math.min(box.x, 32) * Math.min(box.y, 16)" :key="n"></i>
          </div>
          <p>
            每层 {{ box.x }} × {{ box.y }}，共 {{ box.z }} 层　·　{{
              (box.volume / 1000).toFixed(2)
            }}
            L　·　{{ ((unit.weight * unit.num) / 1000).toFixed(2) }} kg
          </p>
          <p>
            允许的单件采购成本上限 $ {{ (unit.price * (1 - unit.margin / 100) - unit.cost).toFixed(2) }}
          </p>
          <small>按同向长方体排列，不含包装余量。俯视示意最多显示 32 × 16 格。</small></template
        >
        <p v-else>请输入正数尺寸与 1–1000 的整数装箱量。</p>
      </article>
    </div>
    <article v-else-if="tool === 'naming'">
      <div class="bar">
        <label>数量<input type="number" min="1" max="1000" v-model.number="count" /></label>
        <label>长度<input type="number" min="2" max="8" v-model.number="length" /></label>
        <label>首字母<input type="text" v-model="first" maxlength="1" placeholder="不限" /></label>
        <label
          >类型<select v-model="type">
            <option value="soft">辅音与元音</option>
            <option value="mixed">字母组合</option>
            <option value="tech">字母数字</option>
          </select></label
        >
        <button class="btn dark" @click="generate">生成名称</button>
      </div>
      <small>随机候选仅供灵感，使用前需核验近似商标及权利状态。点击单项可复制。</small>
      <div class="nameGroup">
        <button v-for="n in names" :key="n" class="btn" @click="copy(n)">{{ n }}</button>
      </div>
      <button class="btn" @click="exportText(names.join('\n'))"><Download />导出名称</button>
    </article>
    <template v-else>
      <p class="note">
        数据来自当前账户录入的美国站商品快照。每次更新保留最近 30
        条。相似度使用标题与图像色块比较。<RouterLink
          class="textAction"
          :to="tool === 'similar' ? '/competitor-monitor' : { name: 'similar' }"
          >{{ tool === 'similar' ? '管理竞品库' : '找相似产品' }}</RouterLink
        >
      </p>
      <article>
        <form @submit.prevent="submit">
          <template v-if="tool === 'monitor'"
            ><div class="opPair">
              <label
                >商品 ASIN<input
                  type="text"
                  maxlength="10"
                  required
                  pattern="[a-zA-Z0-9]{10}"
                  placeholder="10 位字母或数字"
                  v-model.trim="form.asin"
              /></label>
              <label>标题<input type="text" required maxlength="500" v-model="form.title" /></label>
              <label
                >价格 USD<input required type="number" step=".01" min="0" v-model.number="form.price"
              /></label>
              <label>类目排名<input type="number" min="0" v-model.number="form.info.rank" /></label>
              <label>促销<input type="text" maxlength="120" v-model="form.info.promotion" /></label>
              <div class="row">
                <label class="row"><input type="checkbox" v-model="form.info.available" />可售</label
                ><label class="row"><input type="checkbox" v-model="form.info.cart" />有购物车</label>
              </div>
              <label>描述<textarea maxlength="5000" v-model="form.info.description"></textarea></label>
              <VisualAssets
                title="商品图片（选填）"
                :limit="1"
                v-model="assets"
                v-model:busy="upload"
              /></div
          ></template>
          <template v-else
            ><div class="bar">
              <select v-model="method" aria-label="查找方式">
                <option>标题</option>
                <option>ASIN</option>
                <option>图片</option></select
              ><input
                v-if="method !== '图片'"
                type="search"
                required
                v-model="q"
                :placeholder="'请输入' + method"
              />
            </div>
            <VisualAssets
              v-if="method === '图片'"
              title="参考图片"
              :limit="1"
              v-model="assets"
              v-model:busy="upload"
          /></template>
          <div class="bar">
            <button class="btn dark" :disabled="busy || upload">
              <Search v-if="tool === 'similar'" />{{
                tool === 'monitor' ? '记录快照' : '查找相似产品'
              }}</button
            ><button type="button" v-if="tool === 'monitor'" @click="clear">重置</button>
          </div>
        </form>
      </article>
      <article>
        <div class="bar">
          <b>{{ list.length }} 条结果</b
          ><template v-if="tool === 'monitor'"
            ><input
              type="search"
              v-model="q"
              placeholder="根据 ASIN、标题筛选"
              @input="page = 0"
            /><label class="row"
              ><input type="checkbox" v-model="only" @change="page = 0" />仅看变动</label
            ></template
          >
        </div>
        <div v-for="p in list.slice(page * 12, page * 12 + 12)" :key="p.id">
          <div class="bar listing">
            <img
              v-if="p.info.asset_id"
              :src="prefix + '/assets/' + p.info.asset_id + '/file'"
              :alt="p.title"
            />
            <div class="grow">
              <b>{{ p.title }}</b>
              <p>
                {{ p.asin }}　·　$ {{ p.price }}　·　排名 {{ p.info.rank || '待填' }}　{{
                  p.info.promotion
                }}
              </p>
              <small>{{ p.score != null ? '相似度 ' + p.score + '%' : change(p) }}</small>
            </div>
            <button class="btn" @click="detail = detail === p.id ? '' : p.id">历史</button
            ><template v-if="tool === 'monitor'"
              ><button class="btn" @click="edit(p)">更新</button
              ><button class="icon" aria-label="移除" @click="remove(p)"><Trash2 /></button
            ></template>
          </div>
          <div v-if="selected?.id === p.id">
            <p v-for="s in p.samples" :key="s.date">
              {{ dateLabel(s.date) }}　$ {{ s.price }}　排名 {{ s.rank }}　{{
                s.available ? '可售' : '缺货'
              }}　{{ s.cart ? '有购物车' : '无购物车' }}　{{ s.promotion }}
            </p>
          </div>
        </div>
        <div class="row" v-if="list.length > 12">
          <button class="icon" :disabled="!page" aria-label="上一页" @click="page--">
            <ChevronLeft /></button
          >{{ page + 1
          }}<button
            class="icon"
            aria-label="下一页"
            :disabled="(page + 1) * 12 >= list.length"
            @click="page++"
          >
            <ChevronRight />
          </button>
        </div></article
    ></template>
  </section>
</template>
<style scoped>
.opPage {
  padding: clamp(18px, 3vw, 50px);
  background: #f6f6f7;
  overflow-wrap: anywhere;
}
header,
.opPage > article,
.opPage > .opPair,
.opPage > p {
  max-width: 1120px;
  margin: 0 auto 20px;
}
header {
  display: flex;
  gap: 14px;
  align-items: center;
}
header svg.lucide {
  background: #ffe6d9;
  color: #b43b0d;
  width: 48px;
  height: 48px;
  padding: 11px;
  border-radius: 14px;
}
p {
  font-size: 13px;
  color: #676971;
  line-height: 1.8;
}
.danger {
  color: #af3814;
}
article,
form {
  display: flex;
  flex-direction: column;
  gap: 16px;
  min-width: 0;
}
article {
  padding: clamp(16px, 2vw, 30px);
  border-radius: 15px;
  background: white;
  border: 1px solid var(--line);
}
.opPair {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 18px;
}
.bar {
  flex-wrap: wrap;
  gap: 10px;
}
.bar > input,
.bar > select,
.bar > label {
  width: auto;
  flex: 1;
  min-width: 110px;
}
.bar > label {
  display: flex;
  align-items: center;
  gap: 8px;
  white-space: nowrap;
}
label {
  font-size: 13px;
}
input[type='number'],
input[type='datetime-local'],
input[type='search'] {
  border: 1px solid var(--line);
  padding: 9px 12px;
  width: 100%;
  border-radius: 8px;
  background: white;
}
label:not(.row) input,
label select,
label textarea {
  margin-top: 7px;
  display: block;
  width: 100%;
}
.clockGrid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(195px, 1fr));
  gap: 14px;
}
.clockGrid div {
  border-radius: 10px;
  background: #f7f7f8;
  padding: 16px;
}
strong {
  font-size: 22px;
  display: block;
  margin: 8px 0;
  color: var(--deep);
}
.clockGrid strong {
  font-size: 16px;
}
.opline {
  display: grid;
  align-items: center;
  grid-template-columns: 1fr 2fr auto;
  gap: 12px;
  padding-bottom: 12px;
  border-bottom: 1px solid var(--line);
}
.opDiagram {
  display: grid;
  gap: 3px;
}
.opDiagram i {
  height: 32px;
  border: 1px solid #ea9d65;
  background: #ffdfc5;
  border-radius: 5px;
}
.nameGroup {
  display: flex;
  flex-wrap: wrap;
  gap: 9px;
  max-height: 42vh;
  overflow: auto;
}
.listing {
  border-top: 1px solid var(--line);
  padding-top: 12px;
}
.listing img {
  width: 60px;
  height: 60px;
  object-fit: contain;
}
.listing .grow {
  max-width: 100%;
}
@media (max-width: 760px) {
  .opPair {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
