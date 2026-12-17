<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { ElDialog } from 'element-plus'
import { Check, ChevronLeft, ChevronRight, Search } from '@lucide/vue'
import { api, reason, type Asset } from './api'
const props = defineProps<{ limit: number }>()
const emit = defineEmits<{ picked: [assets: Asset[]]; close: [] }>()
const q = ref(''),
  selected = ref<Asset[]>([]),
  offset = ref(0),
  total = ref(0),
  items = ref<Asset[]>([]),
  error = ref(''),
  busy = ref(false)
async function load(n = 0) {
  busy.value = true
  error.value = ''
  try {
    const res = await api.assets(q.value, n)
    offset.value = n
    total.value = res.total
    items.value = res.items
  } catch (e) {
    error.value = reason(e)
  } finally {
    busy.value = false
  }
}
const chosen = (a: Asset) => selected.value.findIndex((x) => x.id === a.id)
function toggle(a: Asset) {
  const i = chosen(a)
  if (i >= 0) selected.value.splice(i, 1)
  else if (props.limit === 1) selected.value = [a]
  else if (selected.value.length < props.limit) selected.value.push(a)
}
function done() {
  emit('picked', selected.value)
  emit('close')
}
onMounted(() => load())
</script>
<template>
  <ElDialog :model-value="true" title="从资源池选择" width="870px" append-to-body @close="emit('close')">
    <form class="row" @submit.prevent="load()">
      <input
        v-model.trim="q"
        type="search"
        placeholder="按图片名称搜索"
        aria-label="按图片名称搜索"
        maxlength="200"
      /><button :disabled="busy" class="btn"><Search />搜索</button>
    </form>
    <p v-if="error" role="alert" class="danger">{{ error }}</p>
    <div v-if="!items.length" class="empty">{{ busy ? '读取中…' : '没有匹配素材，可先从本地上传' }}</div>
    <div class="chooserGrid">
      <button
        v-for="a in items"
        :key="a.id"
        :aria-pressed="chosen(a) >= 0"
        @click="toggle(a)"
        :disabled="limit > 1 && selected.length >= limit && chosen(a) < 0"
      >
        <img :src="a.url" :alt="a.name" loading="lazy" /><span>{{ a.name }}</span
        ><b v-if="chosen(a) >= 0"><Check />{{ chosen(a) + 1 }}</b>
      </button>
    </div>
    <template #footer
      ><div class="row">
        <button class="icon" aria-label="上一页" :disabled="busy || !offset" @click="load(offset - 24)">
          <ChevronLeft /></button
        >{{ offset / 24 + 1
        }}<button
          class="icon"
          aria-label="下一页"
          :disabled="busy || offset + 24 >= total"
          @click="load(offset + 24)"
        >
          <ChevronRight /></button
        ><span class="grow"></span><button class="btn" @click="emit('close')">取消</button
        ><button class="btn dark" :disabled="!selected.length" @click="done">
          使用 {{ selected.length }} / {{ limit }} 张
        </button>
      </div></template
    >
  </ElDialog>
</template>
<style scoped>
.chooserGrid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(126px, 1fr));
  gap: 12px;
  overflow: auto;
  max-height: 54vh;
  margin-top: 16px;
}
.chooserGrid button {
  display: block;
  text-align: left;
  position: relative;
  overflow: hidden;
  border-radius: 10px;
  border: 2px solid var(--line);
}
.chooserGrid button[aria-pressed='true'] {
  border-color: var(--accent);
}
.chooserGrid img {
  width: 100%;
  aspect-ratio: 1;
  object-fit: contain;
  display: block;
}
.chooserGrid span {
  display: block;
  overflow: hidden;
  text-overflow: ellipsis;
  padding: 7px;
  font-size: 12px;
}
.chooserGrid b {
  position: absolute;
  top: 5px;
  right: 5px;
  background: var(--ink);
  color: white;
  padding: 3px 6px;
  display: flex;
  border-radius: 6px;
}
</style>
