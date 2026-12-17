<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, shallowRef } from 'vue'
import {
  Activity,
  ArrowDown,
  ArrowUp,
  ArrowUpRight,
  Check,
  CircleAlert,
  GitBranch,
  History,
  Image as ImageIcon,
  Plus,
  RefreshCw,
  SlidersHorizontal,
  Trash2,
  Video,
  Wallet,
  X,
} from '@lucide/vue'
import { reason } from './api'
import { films, moveItem } from './film'
import { listProviders } from './modelApi'
import { useStudio } from './store'
import {
  budgetFor,
  eventPrice,
  formatMoney,
  maxDaily,
  maxPrice,
  modelsFor,
  parseMinor,
  useDispatch,
  type Destination,
} from './dispatchApi'
import './dispatch.css'

const studio = useStudio()
const {
  live,
  draft,
  approved,
  dirty,
  stale,
  saving,
  refreshing,
  saveError,
  refreshError,
  reset,
  refresh,
  save,
  available,
} = useDispatch()
const models = shallowRef<Destination[]>([])
const modelError = ref('')
const loadingModels = ref(true)
const selected = ref('')
const lookup = computed(() => new Map(models.value.map((m) => [m.id, m])))
const unused = computed(() => available(models.value))
const needsConsent = computed(() => draft.value?.routes.some((r) => r.fallback_ids.length))
const daily = computed(() => parseMinor(draft.value?.daily ?? '', maxDaily))
const priced = computed(
  () =>
    new Set(draft.value?.routes.filter((r) => parseMinor(r.price, maxPrice)).map((r) => r.provider_id)),
)
const missing = computed(() => models.value.filter((m) => !priced.value.has(m.id)).length)
const metrics = computed(() => live.value?.metrics)
const budget = computed(() => live.value && budgetFor(live.value))
const states = {
  started: '调用中',
  success: '成功',
  uncertain: '待核对',
  rejected: '已拒绝',
  blocked: '已拦截',
}
const kinds = { image: '图片', video: '视频' }
const filter = ref('全部')
const events = computed(() =>
  live.value?.events.filter(
    (e) =>
      filter.value === '全部' ||
      (filter.value === '已切换' ? e.switched : ['uncertain', 'rejected', 'blocked'].includes(e.state)),
  ),
)
function money(amount: number) {
  return live.value && formatMoney(amount, live.value.policy.currency)
}

async function loadModels() {
  loadingModels.value = true
  modelError.value = ''
  try {
    const [providers, options] = await Promise.all([listProviders(), films.options()])
    models.value = modelsFor(providers, options.cloud, !!studio.caps?.cloud)
    if (!lookup.value.has(selected.value)) selected.value = ''
  } catch (error) {
    modelError.value = reason(error)
  } finally {
    loadingModels.value = false
  }
}

function reload() {
  void refresh()
  void loadModels()
}
let timer: ReturnType<typeof setInterval>
onMounted(() => {
  reload()
  timer = setInterval(() => {
    if (!document.hidden) void refresh()
  }, 5000)
})
onBeforeUnmount(() => clearInterval(timer))

function addRule() {
  const model = unused.value.find((m) => m.id === selected.value)
  if (!model || !draft.value) return
  draft.value.routes.push({ provider_id: model.id, kind: model.kind, price: '0.00', fallback_ids: [] })
  selected.value = ''
}
function addFallback(ids: string[], event: Event) {
  const select = event.target as HTMLSelectElement
  if (select.value) ids.push(select.value)
  select.value = ''
}
async function submit() {
  if (loadingModels.value || modelError.value || (needsConsent.value && !approved.value)) return
  if (await save(models.value)) studio.toast('生产调度已保存')
}
</script>

<template>
  <section class="dispatch pageScroll">
    <div class="dispatchBody">
      <header class="bar split libTitle">
        <div>
          <h1>生产调度</h1>
          <p>管理本账号的批量生产并发、云端图片与视频调用和每日预算。</p>
        </div>
        <div class="bar">
          <button class="btn" :disabled="saving || refreshing || loadingModels" @click="reload">
            <RefreshCw aria-hidden="true" />{{ loadingModels ? '刷新中…' : '刷新' }}
          </button>
          <RouterLink class="btn dark" to="/batches"
            >批量生产<ArrowUpRight aria-hidden="true"
          /></RouterLink>
        </div>
      </header>

      <div v-if="refreshError" class="dispatchWarning" role="alert">
        {{ live ? '刷新失败，当前显示上次获取的数据。' : '未能载入调度信息。' }}{{ refreshError }}
      </div>
      <p v-if="!live && !refreshError" role="status" class="dispatchEmpty">正在读取生产调度…</p>

      <template v-if="live && metrics && budget && draft">
        <div class="dispatchGrid">
          <section class="dispatchCard dispatchStats">
            <div class="bar split">
              <h2 class="row"><Activity aria-hidden="true" />生产概况</h2>
              <small>{{ refreshError ? '暂未更新' : '每 5 秒刷新' }}</small>
            </div>
            <dl>
              <div>
                <dt>排队 SKU</dt>
                <dd>{{ metrics.queued }}</dd>
              </div>
              <div>
                <dt>生产中 SKU</dt>
                <dd>{{ metrics.running }}</dd>
              </div>
              <div>
                <dt>失败 SKU</dt>
                <dd :class="{ dispatchError: metrics.failed }">{{ metrics.failed }}</dd>
              </div>
              <div>
                <dt>云端并发</dt>
                <dd>
                  {{ metrics.active_cloud }}<span> / {{ live.policy.cloud_limit }}</span>
                </dd>
              </div>
            </dl>
            <div class="bar split dispatchTotals">
              <span
                >今日调用 <b>{{ metrics.calls }}</b></span
              >
              <span
                >重试 <b>{{ metrics.retried }}</b></span
              >
              <span
                >切换 <b>{{ metrics.switched }}</b></span
              >
              <span
                >拦截 <b>{{ metrics.blocked }}</b></span
              >
              <span
                >未标价 <b>{{ metrics.unpriced }}</b></span
              >
            </div>
          </section>
          <section class="dispatchCard dispatchBudget">
            <div class="bar split">
              <h2 class="row"><Wallet aria-hidden="true" />今日预算占用</h2>
              <small>{{ metrics.day }} UTC</small>
            </div>
            <div class="bar">
              <strong>{{ money(budget.used) }}</strong>
              <span>{{
                live.policy.daily_minor ? '/ ' + money(live.policy.daily_minor) : '未设上限'
              }}</span>
            </div>
            <progress
              v-if="live.policy.daily_minor"
              aria-label="今日预算占用"
              :value="budget.used"
              :max="live.policy.daily_minor"
            />
            <div class="bar">
              <span>预估费用 {{ money(metrics.charged_minor) }}</span>
              <span>预留 {{ money(metrics.held_minor) }}</span>
              <span v-if="budget.remaining !== null">{{
                budget.remaining ? '剩余 ' + money(budget.remaining) : '预算已用尽'
              }}</span>
            </div>
            <small v-if="metrics.unpriced"
              >未含 {{ metrics.unpriced }} 次未标价调用，实际费用请核对服务商账单。</small
            >
          </section>
        </div>

        <form @submit.prevent="submit">
          <fieldset class="dispatchGrid dispatchSettings" :disabled="saving" aria-label="调度策略">
            <section class="dispatchCard">
              <h2 class="row"><SlidersHorizontal aria-hidden="true" />并发与重试</h2>
              <div class="dispatchFields">
                <label
                  >商品并发
                  <select v-model="draft.workers">
                    <option v-for="n in 16" :key="n" :value="n">{{ n }} 个 SKU</option>
                  </select>
                </label>
                <label
                  >云端并发上限
                  <select v-model="draft.cloud_limit">
                    <option v-for="n in 8" :key="n" :value="n">{{ n }} 个请求</option>
                  </select>
                </label>
              </div>
              <p>
                每个服务进程最多同时处理 {{ metrics.worker_cap }} 个商品。图片和视频共用云端并发额度。
              </p>
              <label
                >最多重试
                <select v-model="draft.retries">
                  <option :value="0">不重试，不切换模型</option>
                  <option v-for="n in 3" :key="n" :value="n">
                    {{ n }} 次（含首次共 {{ n + 1 }} 次）
                  </option>
                </select>
              </label>
              <p>
                仅在确认可重试时依次切换备用模型，用完后在最后一个模型重试。结果不明时停止，请核对服务商记录。
              </p>
              <h2 class="row dispatchDivider"><Wallet aria-hidden="true" />每日预算</h2>
              <div class="dispatchFields">
                <label
                  >币种
                  <select v-model="draft.currency" :disabled="metrics.calls > 0">
                    <option value="CNY">人民币 CNY</option>
                    <option value="USD">美元 USD</option>
                  </select>
                </label>
                <label
                  >日上限（{{ draft.currency }}）
                  <input
                    v-model="draft.daily"
                    inputmode="decimal"
                    :aria-invalid="daily === null"
                    required
                  />
                </label>
              </div>
              <small v-if="daily === null" class="dispatchError"
                >请输入 0 至 100 亿之间的金额，最多两位小数。</small
              >
              <p>
                填 0 不限额。按每次请求的预估单价控制预算，实际收费以服务商账单为准。每天 UTC 零点重置。
              </p>
              <small
                v-if="metrics.calls && live.policy.currency !== draft.currency"
                class="dispatchError"
              >
                今日已有调用，币种已锁定。
                <button type="button" class="textAction" @click="draft.currency = live.policy.currency">
                  恢复 {{ live.policy.currency }}
                </button>
              </small>
              <small v-else-if="metrics.calls">今日已有调用，次日才能更改币种。</small>
              <small v-else-if="live.policy.currency !== draft.currency" class="dispatchError"
                >切换币种不会换算金额，请核对预算和单价。</small
              >
            </section>

            <section class="dispatchCard dispatchModels">
              <div class="bar split">
                <h2 class="row"><GitBranch aria-hidden="true" />单价与备用模型</h2>
                <RouterLink class="textAction" to="/models"
                  >模型配置<ArrowUpRight aria-hidden="true"
                /></RouterLink>
              </div>
              <p>为主模型和备用模型分别添加规则。每次请求使用所调用模型的单价，填 0 表示未标价。</p>
              <div v-if="modelError" class="dispatchWarning" role="alert">
                模型列表加载失败。{{ modelError }}
                <button type="button" class="textAction" @click="loadModels">重试</button>
              </div>
              <small v-else-if="loadingModels" role="status">正在加载可用模型…</small>
              <template v-else>
                <div v-if="daily && missing" class="dispatchWarning">
                  <CircleAlert aria-hidden="true" />启用预算后，{{ missing }}
                  个未标价模型的调用将被拦截。
                </div>
                <div v-if="unused.length" class="row dispatchAdd">
                  <select v-model="selected" aria-label="选择要配置的模型">
                    <option disabled value="">选择要配置的模型</option>
                    <option v-for="m in unused" :value="m.id" :key="m.id">
                      {{ kinds[m.kind] }} · {{ m.name }}（{{ m.detail }}）
                    </option>
                  </select>
                  <button type="button" class="btn" :disabled="!selected" @click="addRule">
                    <Plus aria-hidden="true" />添加规则
                  </button>
                </div>
                <div v-if="!draft.routes.length" class="dispatchEmpty">
                  <GitBranch aria-hidden="true" />
                  <h3>{{ models.length ? '还没有模型规则' : '还没有可用的图片或视频模型' }}</h3>
                  <p>
                    {{
                      models.length
                        ? '选择模型并添加规则，即可填写单价和设置切换顺序。'
                        : '请先在模型配置中添加服务。视频仅支持官方 Gemini Omni 接口。'
                    }}
                  </p>
                  <RouterLink v-if="!models.length" class="btn" to="/models"
                    ><Plus aria-hidden="true" />添加模型</RouterLink
                  >
                </div>
                <article
                  v-for="(route, index) in draft.routes"
                  :key="route.provider_id"
                  class="dispatchRule"
                >
                  <div class="dispatchRuleHead">
                    <div>
                      <h3 class="row">
                        <component :is="route.kind === 'image' ? ImageIcon : Video" aria-hidden="true" />
                        {{ kinds[route.kind] }} ·
                        {{ lookup.get(route.provider_id)?.name || '模型不可用' }}
                      </h3>
                      <small>{{ lookup.get(route.provider_id)?.detail || route.provider_id }}</small>
                    </div>
                    <label
                      >单价（{{ draft.currency }}/次）
                      <input
                        v-model="route.price"
                        :aria-label="
                          (lookup.get(route.provider_id)?.name || route.provider_id) +
                          ' 单价（' +
                          draft.currency +
                          '/次）'
                        "
                        inputmode="decimal"
                        required
                        :aria-invalid="parseMinor(route.price, maxPrice) === null"
                      />
                    </label>
                    <button
                      type="button"
                      class="icon"
                      :aria-label="
                        '移除规则 ' + (lookup.get(route.provider_id)?.name || route.provider_id)
                      "
                      title="移除规则"
                      @click="draft.routes.splice(index, 1)"
                    >
                      <Trash2 aria-hidden="true" />
                    </button>
                  </div>
                  <small class="dispatchError" v-if="parseMinor(route.price, maxPrice) === null"
                    >单价须在 0 至 100 万之间，最多两位小数。</small
                  >
                  <small class="dispatchError" v-else-if="daily && !priced.has(route.provider_id)"
                    >未标价，启用预算后将被拦截。</small
                  >
                  <div v-for="(id, i) in route.fallback_ids" :key="id" class="dispatchFallback">
                    <div>
                      <b>备用 {{ i + 1 }} · {{ lookup.get(id)?.name || '模型不可用' }}</b>
                      <small>{{ lookup.get(id)?.detail || id }}</small>
                      <small v-if="i >= draft.retries" class="dispatchError"
                        >重试次数不足，当前不会使用</small
                      >
                      <small v-else-if="daily && !priced.has(id)" class="dispatchError"
                        >请为此备用模型添加单价，避免调用被拦截。</small
                      >
                    </div>
                    <div class="row">
                      <button
                        type="button"
                        class="icon"
                        :disabled="i === 0"
                        :aria-label="'上移备用模型 ' + (i + 1)"
                        @click="moveItem(route.fallback_ids, i, i - 1)"
                      >
                        <ArrowUp aria-hidden="true" />
                      </button>
                      <button
                        type="button"
                        class="icon"
                        :disabled="i === route.fallback_ids.length - 1"
                        :aria-label="'下移备用模型 ' + (i + 1)"
                        @click="moveItem(route.fallback_ids, i, i + 1)"
                      >
                        <ArrowDown aria-hidden="true" />
                      </button>
                      <button
                        type="button"
                        class="icon"
                        :aria-label="'删除备用模型 ' + (i + 1)"
                        @click="route.fallback_ids.splice(i, 1)"
                      >
                        <X aria-hidden="true" />
                      </button>
                    </div>
                  </div>
                  <select
                    v-if="available(models, route).length"
                    :aria-label="
                      '为' + (lookup.get(route.provider_id)?.name || route.provider_id) + '添加备用模型'
                    "
                    class="dispatchPicker"
                    @change="addFallback(route.fallback_ids, $event)"
                  >
                    <option value="">添加备用模型（{{ route.fallback_ids.length }}/3）</option>
                    <option v-for="m in available(models, route)" :key="m.id" :value="m.id">
                      {{ m.name }}（{{ m.detail }}）
                    </option>
                  </select>
                  <small v-else-if="!route.fallback_ids.length"
                    >暂无同类备用模型，可前往模型配置添加。</small
                  >
                </article>
                <label v-if="needsConsent && dirty" class="dispatchConsent">
                  <input type="checkbox" v-model="approved" required />
                  <span
                    >我同意在新任务重试时，按以上顺序自动向备用模型发送素材和提示词。接收方可能变化，并可能产生额外费用。</span
                  >
                </label>
              </template>
            </section>
          </fieldset>

          <div class="dispatchSave bar split" :class="{ pendingChanges: dirty || stale }">
            <span v-if="stale" class="dispatchError" role="alert"
              >其他页面已修改策略。请核对草稿后载入最新设置。</span
            >
            <span v-else-if="saveError" role="alert" class="dispatchError">{{ saveError }}</span>
            <span v-else role="status">
              {{
                dirty
                  ? needsConsent && !approved
                    ? '请先确认备用模型的发送授权'
                    : '有未保存的修改'
                  : '当前策略已生效'
              }}
            </span>
            <div class="bar">
              <button v-if="dirty || stale" type="button" class="btn" :disabled="saving" @click="reset">
                {{ stale ? '放弃草稿并载入' : '撤销修改' }}
              </button>
              <button
                type="submit"
                class="btn dark"
                :disabled="
                  !dirty ||
                  saving ||
                  stale ||
                  loadingModels ||
                  !!modelError ||
                  (needsConsent && !approved)
                "
              >
                <Check aria-hidden="true" />{{ saving ? '正在保存…' : '保存策略' }}
              </button>
            </div>
          </div>
        </form>

        <section class="dispatchCard dispatchEvents">
          <div class="bar split">
            <h2 class="row"><History aria-hidden="true" />今日调用记录</h2>
            <div class="row" role="group" aria-label="筛选调用记录">
              <button
                v-for="name in ['全部', '已切换', '异常']"
                :key="name"
                :aria-pressed="filter === name"
                @click="filter = name"
              >
                {{ name }}
              </button>
            </div>
          </div>
          <p>按 UTC 时间显示最近 50 次尝试。已拒绝和已拦截的请求不占预算，待核对的请求按单价计入。</p>
          <div v-if="!events?.length" class="dispatchEmpty">
            {{ live.events.length ? '没有符合筛选条件的调用' : '今日暂无云端图片或视频调用' }}
          </div>
          <div v-else>
            <article class="dispatchEvent" v-for="item in events" :key="item.id">
              <time :datetime="item.created_at">{{ item.created_at.slice(11, 19) }}</time>
              <div>
                <b
                  >{{ kinds[item.kind] }} ·
                  {{ lookup.get(item.provider_id)?.name || item.provider_id }}</b
                >
                <small>{{ item.task }}</small>
              </div>
              <div>第 {{ item.attempt }} 次 <small v-if="item.switched">已切换模型</small></div>
              <div>
                <b :class="item.state">{{ states[item.state] }}</b><small>{{ item.reason }}</small>
              </div>
              <span>{{ eventPrice(item, live.policy.currency) }}</span>
            </article>
          </div>
        </section>
      </template>
    </div>
  </section>
</template>
