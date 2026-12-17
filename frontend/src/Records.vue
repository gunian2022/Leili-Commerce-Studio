<script setup lang="ts">
import { ref, onBeforeUnmount, watch, computed } from 'vue'
import { useRoute } from 'vue-router'
import { ChevronRight, ChevronLeft, RefreshCw, Archive } from '@lucide/vue'
import History from './History.vue'
import Film from './Film.vue'
import { call, prefix, dateLabel, reason, statuses, type Page } from './api'
import { tools, type VisualJob } from './suite'
const route = useRoute()
const view = computed(() => String(route.query.section || 'studio'))
const visualTools = Object.values(tools).filter(
  (t) => ['图片', '批量生图'].includes(t.group) && !['studio', 'batches'].includes(t.id),
)
const filter = ref({ q: '', tool: '', start: '', end: '' })
const selected = ref<string[]>([])
const archive = computed(
  () =>
    prefix +
    '/visual/export/archive?' +
    new URLSearchParams(selected.value.map((id) => ['ids', id])).toString(),
)
let applied = ''
function find(reset = false) {
  if (reset) filter.value = { q: '', tool: '', start: '', end: '' }
  const { start, end } = filter.value
  if (start && end && start > end) {
    error.value = '开始日期不能晚于结束日期'
    return
  }
  applied = new URLSearchParams(Object.entries(filter.value).filter(([, v]) => !!v)).toString()
  selected.value = []
  load(0)
}
const rows = ref<VisualJob[]>([]),
  page = ref(0),
  total = ref(0),
  error = ref(''),
  busy = ref(false)
let timer: ReturnType<typeof setTimeout>,
  seq = 0
async function load(n = page.value) {
  clearTimeout(timer)
  const id = ++seq
  if (view.value !== 'visual') return
  busy.value = true
  try {
    const data = await call<Page<VisualJob>>('/visual?limit=12&offset=' + n * 12 + '&' + applied)
    if (seq !== id) return
    page.value = n
    error.value = ''
    rows.value = data.items
    total.value = data.total
    if (rows.value.some((r) => ['running', 'queued'].includes(r.status)))
      timer = setTimeout(() => load(), 2700)
  } catch (e) {
    if (id === seq) error.value = reason(e)
  } finally {
    if (id === seq) busy.value = false
  }
}
watch(view, () => load(0), { immediate: true })
onBeforeUnmount(() => {
  seq++
  clearTimeout(timer)
})
</script>
<template>
  <nav class="recordTabs">
    <RouterLink
      v-for="(n, k) in { studio: '电商套图', visual: '图片工具', film: '视频创作' }"
      :key="k"
      :class="{ picked: view === k }"
      :to="{ name: 'history', query: { section: k } }"
      >{{ n }}</RouterLink><RouterLink to="/batches?view=history">批次记录</RouterLink>
  </nav>
  <Film v-if="view === 'film'" tool="history" />
  <section class="library pageScroll" v-else-if="view === 'visual'">
    <div class="row split">
      <h1>图片记录 · {{ total }}</h1>
      <span class="grow"></span>
      <a v-if="selected.length" class="btn dark" :href="archive" download
        ><Archive />下载 {{ selected.length }} 项</a
      >
      <button class="btn" @click="load()" :disabled="busy"><RefreshCw />刷新</button>
    </div>
    <form class="recordFilter" @submit.prevent="find()">
      <select aria-label="工具筛选" v-model="filter.tool">
        <option value="">全部图片工具</option>
        <option v-for="t in visualTools" :key="t.id" :value="t.id">{{ t.title }}</option>
      </select>
      <input
        type="search"
        aria-label="搜索图片任务"
        placeholder="搜索商品描述、提示词"
        maxlength="200"
        v-model.trim="filter.q"
      />
      <input type="date" aria-label="开始日期" v-model="filter.start" /><span>至</span>
      <input type="date" aria-label="结束日期" v-model="filter.end" />
      <button class="btn dark">查询</button>
      <button type="button" class="btn" @click="find(true)">重置</button>
    </form>
    <small>按北京时间筛选，最多可选 20 个任务合并下载。</small>
    <p class="danger" v-if="error">{{ error }}</p>
    <div class="visualRecords">
      <article v-for="r in rows" :key="r.id" class="row">
        <input
          type="checkbox"
          :aria-label="'选择' + tools[r.tool].title + '任务'"
          :value="r.id"
          v-model="selected"
          :disabled="
            !r.completed ||
            !['succeeded', 'failed'].includes(r.status) ||
            (selected.length >= 20 && !selected.includes(r.id))
          "
        />
        <RouterLink class="row grow" :to="{ name: r.tool, query: { visual: r.id } }">
          <img
            v-if="r.outputs.length || r.config.assets.length"
            :alt="tools[r.tool].title"
            :src="r.outputs[0]?.url || prefix + '/assets/' + r.config.assets[0] + '/file'" />
          <div class="grow">
            <b>{{ tools[r.tool].title }}</b>
            <p>{{ r.config.description || r.config.prompt || r.outputs[0]?.name }}</p>
            <small
              >{{ dateLabel(r.created_at) }} · {{ statuses[r.status] }} · {{ r.completed }} /
              {{ r.total }} 张</small
            >
          </div>
          <ChevronRight
        /></RouterLink>
        <a
          class="btn"
          title="打包下载"
          v-if="r.completed && ['succeeded', 'failed'].includes(r.status)"
          :href="prefix + '/visual/' + r.id + '/archive'"
          download
          ><Archive
        /></a>
      </article>
    </div>
    <div class="empty" v-if="!rows.length && !busy && !error">
      暂无图片工具记录<RouterLink to="/create/goods-image" class="btn dark">开始图片创作</RouterLink>
    </div>
    <div class="pager" v-if="total > 12">
      <button aria-label="上一页" :disabled="busy || page === 0" @click="load(page - 1)">
        <ChevronLeft /></button
      >{{ page + 1
      }}<button aria-label="下一页" :disabled="busy || total <= (page + 1) * 12" @click="load(page + 1)">
        <ChevronRight />
      </button>
    </div>
  </section>
  <History v-else />
</template>
<style scoped>
.recordTabs {
  display: flex;
  flex: none;
  align-items: center;
  gap: 20px;
  padding: 0 4%;
  background: white;
  border-bottom: 1px solid var(--line);
  overflow: auto;
}
.recordTabs a {
  padding: 15px 0 13px;
  white-space: nowrap;
  border-bottom: 2px solid transparent;
  font-weight: 500;
  font-size: 13px;
}
.recordTabs a.picked {
  border-color: var(--accent);
  color: var(--deep);
}
.visualRecords {
  margin-top: 22px;
}
.recordFilter {
  display: flex;
  gap: 8px;
  align-items: center;
  flex-wrap: wrap;
  margin: 16px 0 8px;
}
.recordFilter select,
.recordFilter input {
  width: auto;
  max-width: 100%;
  flex: 1 1 135px;
}
.recordFilter input[type='search'] {
  flex: 2 1 185px;
}
.visualRecords .grow {
  min-width: 0;
}
@media (max-width: 650px) {
  .visualRecords img {
    display: none;
  }
  .visualRecords article {
    gap: 5px;
    padding: 10px;
  }
  .visualRecords article a {
    gap: 4px;
  }
}
.visualRecords article {
  background: white;
  border: 1px solid var(--line);
  border-radius: 10px;
  padding: 14px;
  margin-bottom: 10px;
}
.visualRecords article a {
  gap: 16px;
}
.visualRecords img {
  width: 68px;
  height: 68px;
  object-fit: contain;
  border-radius: 6px;
}
.visualRecords p {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
</style>
