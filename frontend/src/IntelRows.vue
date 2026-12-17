<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Download } from '@lucide/vue'
import { saveBlob } from './api'
import { exportTable, type Row } from './intel'
const props = defineProps<{ rows: Row[] }>()
const page = ref(1),
  choice = ref('')
const filtered = computed(() =>
  props.rows.filter((r) =>
    choice.value === 'failed' ? r.error : choice.value === 'hits' ? r.hits.length : true,
  ),
)
watch(choice, () => (page.value = 1))
function download() {
  saveBlob(new Blob([exportTable(props.rows)], { type: 'text/csv;charset=utf-8' }), '磊励-批量结果.csv')
}
</script>
<template>
  <div class="bar">
    <label class="grow"
      ><select v-model="choice" aria-label="筛选行">
        <option value="">全部 {{ rows.length }} 条</option>
        <option value="failed">异常 {{ rows.filter((x) => x.error).length }} 条</option>
        <option value="hits">命中参考词 {{ rows.filter((x) => x.hits.length).length }} 条</option>
      </select></label
    >
    <button class="btn dark" @click="download"><Download />导出全部</button>
  </div>
  <div class="ii-rows">
    <article v-for="r in filtered.slice((page - 1) * 15, page * 15)" :key="r.row">
      <small>第 {{ r.row }} 行　{{ r.sku }}　{{ r.title }}</small>
      <p :class="{ danger: r.error }">{{ r.error || r.text }}</p>
      <b v-if="r.hits.length">命中　{{ r.hits.join('、') }}</b>
    </article>
    <p v-if="!filtered.length" class="ii-quiet">未找到匹配行</p>
  </div>
  <div class="row split" v-if="filtered.length > 15">
    <button class="btn small" :disabled="page === 1" @click="page--">上一页</button
    ><small>{{ page }} / {{ Math.ceil(filtered.length / 15) }}</small
    ><button class="btn small" :disabled="page * 15 >= filtered.length" @click="page++">下一页</button>
  </div>
</template>
