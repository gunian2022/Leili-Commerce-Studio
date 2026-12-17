<script setup lang="ts">
import { ref, onMounted, onBeforeUnmount } from 'vue'
import { useRouter } from 'vue-router'
import { Search, Download, History, ChevronLeft, ChevronRight, RefreshCw } from '@lucide/vue'
import { api, statuses, dateLabel, type Job } from './api'
import { useStudio } from './store'
import Results from './Results.vue'
const page = ref<HTMLElement>()
const studio = useStudio(),
  router = useRouter()
const q = ref(''),
  start = ref(''),
  end = ref(''),
  jobs = ref<Job[]>([]),
  total = ref(0),
  offset = ref(0),
  loading = ref(false),
  selected = ref<string[]>([]),
  detail = ref<Job>()
let timer: ReturnType<typeof setTimeout>,
  seq = 0
async function load(at = 0) {
  if (start.value && end.value && start.value > end.value) {
    studio.toast('开始日期不能晚于结束日期')
    return
  }
  const version = ++seq
  clearTimeout(timer)
  loading.value = true
  const params: Record<string, string> = { offset: String(at), limit: '20' }
  if (q.value.trim()) params.q = q.value.trim()
  if (start.value) params.start = start.value
  if (end.value) params.end = end.value
  try {
    const data = await api.jobs(params)
    if (version !== seq) return
    jobs.value = data.items
    total.value = data.total
    offset.value = at
    if (jobs.value.some((j) => ['queued', 'running'].includes(j.status)))
      timer = setTimeout(() => load(at), 3000)
  } catch (e) {
    studio.report(e)
  } finally {
    if (version === seq) loading.value = false
  }
}
onMounted(() => load())
onBeforeUnmount(() => {
  seq++
  clearTimeout(timer)
})
function clear() {
  q.value = ''
  start.value = ''
  end.value = ''
  selected.value = []
  load()
}
function open(j: Job) {
  detail.value = j
  seq++
  clearTimeout(timer)
  page.value?.scrollTo(0, 0)
}
function back() {
  detail.value = undefined
  load(offset.value)
}
function toStudio() {
  studio.setJob()
  router.push({ name: 'studio' })
}
</script>
<template>
  <section ref="page" class="library pageScroll">
    <Results
      v-if="detail"
      :job="detail"
      history
      @close="back"
      @edit="toStudio"
      @update="detail = $event"
    />
    <template v-else>
      <div class="libTitle row split">
        <div>
          <h1>套图记录</h1>
          <p>按北京时间筛选任务，可复用配置或打包下载已完成的套图。</p>
        </div>
        <button
          class="btn dark"
          :disabled="!selected.length || studio.downloadBusy"
          @click="studio.download(selected)"
        >
          <Download />多任务下载（{{ selected.length }}）
        </button>
      </div>
      <div class="bar">
        <b>套图筛选</b>
        <span class="grow"></span>
        <form class="search" @submit.prevent="load()">
          <Search /><input
            type="search"
            maxlength="200"
            placeholder="搜索产品信息"
            aria-label="搜索产品信息"
            v-model="q"
          />
        </form>
        <input type="date" aria-label="开始日期" v-model="start" /><span>至</span
        ><input type="date" aria-label="结束日期" v-model="end" /><button class="btn" @click="load()">
          查询</button
        ><button class="icon" title="重置筛选" aria-label="重置筛选" @click="clear">
          <RefreshCw />
        </button>
      </div>
      <template v-if="!detail">
        <div class="jobList" v-if="jobs.length">
          <article v-for="j in jobs" :key="j.id" class="row">
            <input
              type="checkbox"
              v-model="selected"
              :value="j.id"
              :disabled="j.status !== 'succeeded'"
              aria-label="选择任务"
            />
            <button class="row grow jobLink" @click="open(j)">
              <img
                :alt="j.config.brand.platform"
                :src="j.outputs[0]?.url || '/api/media/v1/assets/' + j.config.asset_ids[0] + '/file'"
              />
              <span class="grow clamp"
                ><b>{{ j.config.description || '电商套图 · ' + j.config.brand.platform }}</b
                ><small
                  >{{ dateLabel(j.created_at) }}　·　{{ j.config.brand.platform }} /
                  {{ j.config.brand.language }}　·　{{ j.config.settings.ratio }}　·　{{
                    j.total
                  }}
                  张</small
                ></span
              >
              <span class="state" :class="j.status">{{ statuses[j.status] }}</span><ChevronRight />
            </button>
          </article>
        </div>
        <div class="empty" v-else>
          <History />
          <h3>{{ loading ? '正在加载…' : '没有匹配的创作记录' }}</h3>
          <RouterLink class="btn" :to="{ name: 'studio' }">前往电商套图</RouterLink>
        </div>
        <div class="pager">
          <small>共 {{ total }} 条记录</small><span class="grow"></span
          ><button
            class="icon"
            :disabled="offset === 0 || loading"
            aria-label="上一页"
            @click="load(offset - 20)"
          >
            <ChevronLeft /></button
          >{{ offset / 20 + 1
          }}<button
            class="icon"
            :disabled="offset + 20 >= total || loading"
            aria-label="下一页"
            @click="load(offset + 20)"
          >
            <ChevronRight />
          </button>
        </div>
      </template>
    </template>
  </section>
</template>
