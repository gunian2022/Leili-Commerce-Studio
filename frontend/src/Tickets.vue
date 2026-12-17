<script setup lang="ts">
import { ref, onMounted } from 'vue'
import { ElDialog } from 'element-plus'
import { ChevronLeft, ChevronRight, Download } from '@lucide/vue'
import { call, json, reason, dateLabel, saveBlob, type Page } from './api'
import { tools } from './suite'
type Ticket = {
  id: string
  category: string
  tool: string
  title: string
  detail: string
  resolved: boolean
  created_at: string
}
const props = defineProps<{ tool: string }>()
defineEmits<{ close: [] }>()
const rows = ref<Ticket[]>([]),
  filter = ref(''),
  title = ref(''),
  detail = ref(''),
  category = ref('问题反馈')
const busy = ref(false),
  error = ref(''),
  total = ref(0),
  offset = ref(0)
async function fetchRows(n = 0): Promise<void> {
  const res = await call<Page<Ticket>>(
    '/ops/tickets?offset=' + n + (filter.value ? '&resolved=' + filter.value : ''),
  )
  if (!res.items.length && n > 0) return fetchRows(0)
  rows.value = res.items
  total.value = res.total
  offset.value = n
}
async function run(action: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    await action()
  } catch (e) {
    error.value = reason(e)
  } finally {
    busy.value = false
  }
}
function save() {
  run(async () => {
    await call(
      '/ops/tickets',
      json({
        title: title.value.trim(),
        detail: detail.value.trim(),
        category: category.value,
        tool: props.tool,
      }),
    )
    title.value = detail.value = filter.value = ''
    await fetchRows()
  })
}
function toggle(ticket: Ticket) {
  run(async () => {
    await call('/ops/tickets/' + ticket.id, json({ resolved: !ticket.resolved }, 'PATCH'))
    await fetchRows(offset.value)
  })
}
function download(ticket: Ticket) {
  const text = [
    '磊励创作 · ' + ticket.category,
    '编号 ' + ticket.id,
    tools[ticket.tool]?.title || ticket.tool,
    dateLabel(ticket.created_at),
    ticket.resolved ? '已解决' : '待处理',
    '',
    ticket.title,
    ticket.detail,
  ].join('\n')
  saveBlob(
    new Blob([text], { type: 'text/plain;charset=utf-8' }),
    '工单-' + ticket.id.slice(0, 8) + '.txt',
  )
}
onMounted(() => run(() => fetchRows()))
</script>
<template>
  <ElDialog
    :model-value="true"
    title="我的工单"
    width="670px"
    append-to-body
    :close-on-click-modal="false"
    @close="$emit('close')"
  >
    <div class="tickets">
      <p class="note">工单仅保存在当前工作空间，可导出后交给支持人员。请勿填写密钥或隐私信息。</p>
      <form class="flow" @submit.prevent="save">
        <div class="bar">
          <b>{{ tools[tool].title }}</b><span class="grow"></span
          ><select aria-label="工单类型" v-model="category" :disabled="busy">
            <option>问题反馈</option>
            <option>功能建议</option>
            <option>使用咨询</option>
          </select>
        </div>
        <input
          required
          :disabled="busy"
          v-model="title"
          maxlength="80"
          placeholder="简述问题或建议"
          aria-label="工单标题"
        />
        <textarea
          required
          :disabled="busy"
          v-model="detail"
          rows="3"
          maxlength="3000"
          placeholder="操作步骤、出现的情况和预期结果"
          aria-label="工单内容"
        ></textarea>
        <div class="bar">
          <span class="note">{{ detail.length }} / 3000</span><span class="grow"></span
          ><button class="btn dark" :disabled="!title.trim() || !detail.trim() || busy">保存工单</button>
        </div>
      </form>
      <p class="danger" v-if="error" role="alert">{{ error }}</p>
      <div class="bar">
        <b>历史记录 · {{ total }}</b
        ><span class="grow"></span>
        <select v-model="filter" aria-label="状态" :disabled="busy" @change="run(() => fetchRows())">
          <option value="">全部状态</option>
          <option value="false">待处理</option>
          <option value="true">已解决</option>
        </select>
      </div>
      <p v-if="!rows.length" class="note">{{ busy ? '读取中…' : '当前没有工单' }}</p>
      <details v-for="ticket in rows" :key="ticket.id">
        <summary>{{ ticket.resolved ? '已解决' : '待处理' }} · {{ ticket.title }}</summary>
        <small
          >{{ tools[ticket.tool]?.title || ticket.tool }} · {{ ticket.category }} ·
          {{ dateLabel(ticket.created_at) }}</small
        >
        <p>{{ ticket.detail }}</p>
        <div class="bar">
          <button class="btn small" @click="download(ticket)"><Download />导出文本</button>
          <button class="textAction" :disabled="busy" @click="toggle(ticket)">
            {{ ticket.resolved ? '重新打开' : '标记已解决' }}
          </button>
        </div>
      </details>
      <div class="pager" v-if="total > 10">
        <button
          :disabled="busy || offset === 0"
          @click="run(() => fetchRows(offset - 10))"
          aria-label="上一页"
        >
          <ChevronLeft />
        </button>
        {{ offset / 10 + 1 }}
        <button
          :disabled="busy || offset + 10 >= total"
          @click="run(() => fetchRows(offset + 10))"
          aria-label="下一页"
        >
          <ChevronRight />
        </button>
      </div>
    </div>
  </ElDialog>
</template>
<style scoped>
.tickets {
  display: grid;
  gap: 12px;
}
.tickets select {
  width: auto;
}
form,
details {
  padding: 14px;
  border: 1px solid var(--line);
  border-radius: 12px;
  overflow-wrap: anywhere;
}
details p {
  white-space: pre-wrap;
  margin: 10px 0;
}
summary {
  cursor: pointer;
  font-weight: 600;
}
</style>
