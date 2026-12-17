<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { Search, Trash2 } from '@lucide/vue'
import { dateLabel } from './api'
import { filterRecords, statusLabel, type Summary } from './intel'
const props = defineProps<{ tool: string; items: Summary[]; busy: boolean }>()
defineEmits<{ open: [id: string]; remove: [id: string] }>()
const f = reactive({ q: '', platform: '', day: '', mode: '', status: '' })
const page = ref(1)
const results = computed(() => filterRecords(props.items, f))
watch(f, () => (page.value = 1))
watch(results, (list) => (page.value = Math.max(1, Math.min(page.value, Math.ceil(list.length / 12)))))
</script>
<template>
  <section class="flow">
    <div class="ii-filters">
      <label class="row"
        ><Search /><input
          v-model="f.q"
          type="search"
          aria-label="搜索历史"
          placeholder="搜索名称或首条消息"
      /></label>
      <input v-model="f.day" type="date" aria-label="按日期筛选" />
      <select v-if="tool === 'batch-copy'" v-model="f.platform" aria-label="平台">
        <option value="">全部平台</option>
        <option v-for="p in new Set(items.map((r) => r.platform))" :key="p">{{ p }}</option>
      </select>
      <select v-if="tool === 'batch-risk'" v-model="f.mode" aria-label="检测方式">
        <option value="">全部方式</option>
        <option value="image">图片</option>
        <option value="text">文字</option>
      </select>
      <select v-if="tool.startsWith('batch-')" v-model="f.status" aria-label="状态">
        <option value="">全部状态</option>
        <option v-for="(s, key) in statusLabel" :key="key" :value="key">{{ s }}</option>
      </select>
    </div>
    <div v-if="!results.length" class="ii-quiet">
      {{ items.length ? '未找到匹配记录' : '完成后，记录会保存在这里' }}
    </div>
    <div v-for="r in results.slice((page - 1) * 12, page * 12)" :key="r.id" class="ii-record row">
      <button class="grow" :disabled="busy" @click="$emit('open', r.id)">
        <b>{{ r.name }}</b>
        <small
          >{{ dateLabel(r.created_at) }}
          <template v-if="tool.startsWith('batch-')">
            · {{ tool === 'batch-copy' ? r.platform : r.mode === 'text' ? '文字' : '图片' }} ·
            {{ r.total }} 条 · {{ statusLabel[r.status] }}</template
          ><template v-if="['agent', 'chat'].includes(tool)"> · {{ r.total }} 轮</template></small
        >
      </button>
      <button class="icon" :disabled="busy" aria-label="删除记录" @click="$emit('remove', r.id)">
        <Trash2 />
      </button>
    </div>
    <div v-if="results.length > 12" class="row split">
      <button class="btn small" :disabled="page === 1" @click="page--">上一页</button
      ><small>{{ page }} / {{ Math.ceil(results.length / 12) }}</small
      ><button class="btn small" :disabled="page * 12 >= results.length" @click="page++">下一页</button>
    </div>
  </section>
</template>
