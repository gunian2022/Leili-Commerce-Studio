<script setup lang="ts">
import { computed, ref, onMounted } from 'vue'
import { ElDialog } from 'element-plus'
import { Star, Plus, Trash2, LayoutGrid, Bookmark } from '@lucide/vue'
import { api, type Preset, reason } from './api'
import { settingsSchema, type Settings, kinds, countOutputs, clone, modes } from './editor'
import { useStudio } from './store'
import { askName, confirmAction } from './dialogs'
const emit = defineEmits<{ close: [] }>(),
  studio = useStudio()
const templates = ref<Preset<Settings>[]>([]),
  filter = ref(0),
  selectedId = ref(''),
  error = ref(''),
  busy = ref(false)
const list = computed(() =>
  templates.value.filter((p) =>
    filter.value === 0 ? p.official : filter.value === 1 ? !p.official : p.favorite,
  ),
)
const selected = computed(() => list.value.find((p) => p.id === selectedId.value) || list.value[0])
const config = computed(() => selected.value?.config)
async function refresh() {
  try {
    templates.value = (await api.templates.list()).map((p) => ({
      ...p,
      config: settingsSchema.parse(p.config),
    }))
  } catch (e) {
    error.value = reason(e)
  }
}
onMounted(refresh)
async function save(id?: string) {
  if (!countOutputs(studio.draft.settings)) {
    error.value = '先在编辑器中勾选至少一种图。'
    return
  }
  const name = await askName(
    id ? '用当前设置更新组合模板' : '将当前图片设置存为模板',
    id ? selected.value?.name : '',
  )
  if (!name) return
  error.value = ''
  busy.value = true
  try {
    const p = await api.templates.save(name, studio.draft.settings, id)
    await refresh()
    filter.value = 1
    selectedId.value = p.id
    studio.toast('组合模板已保存')
  } catch (e) {
    error.value = reason(e)
  } finally {
    busy.value = false
  }
}
async function toggle(p: Preset<Settings>) {
  try {
    const updated = await api.favorite(p.id, !p.favorite)
    p.favorite = updated.favorite
  } catch (e) {
    error.value = reason(e)
  }
}
async function remove(p: Preset<Settings>) {
  if (!(await confirmAction('已使用此模板的历史创作不受影响。', '删除模板？', '删除'))) return
  try {
    await api.templates.remove(p.id)
    await refresh()
  } catch (e) {
    error.value = reason(e)
  }
}
function apply() {
  if (config.value) {
    studio.draft.settings = clone(config.value)
    emit('close')
    studio.toast('组合模板已应用到当前套图')
  }
}
</script>
<template>
  <ElDialog :model-value="true" title="组合模板" width="760px" @close="emit('close')">
    <div class="bar">
      <div class="tabs">
        <button
          v-for="(label, i) in ['官方推荐', '我的', '收藏']"
          :key="i"
          :class="{ chosen: filter === i }"
          @click="filter = i"
        >
          {{ label }}
        </button>
      </div>
      <span class="grow"></span
      ><button class="btn" @click="save()" :disabled="busy"><Plus />新建组合模板</button>
    </div>
    <p class="note">
      模板保存图种、数量、分辨率、比例和 A+ 设置。应用后保留当前产品图、文案与品牌风格。
    </p>
    <p v-if="error" class="danger">{{ error }}</p>
    <div class="templateBody" v-if="selected && config">
      <div class="presetList">
        <div class="preset" v-for="p in list" :key="p.id" :class="{ picked: selected.id === p.id }">
          <button class="presetUse" @click="selectedId = p.id">
            <LayoutGrid /><span
              ><b>{{ p.name }}</b
              ><small
                >{{ countOutputs(p.config) }} 张 · {{ p.config.quality }} · {{ p.config.ratio }}</small
              ></span
            >
          </button>
          <button class="icon" :aria-label="p.favorite ? '取消收藏' : '收藏模板'" @click="toggle(p)">
            <Star :class="{ gold: p.favorite }" />
          </button>
        </div>
      </div>
      <div class="templatePreview">
        <h3>{{ selected.name }}</h3>
        <div class="row split" v-for="(n, key) in config.counts" :key="key">
          <span>{{ kinds[key] }}</span><b>× {{ n }}</b>
        </div>
        <p v-if="config.aplus.types.length">
          A+ {{ modes[config.aplus.mode] }} · {{ config.aplus.types.length }} 种规格
        </p>
        <p>共 {{ countOutputs(config) }} 张 · {{ config.quality }} · {{ config.ratio }}</p>
      </div>
    </div>
    <div v-else class="empty"><Bookmark />暂无组合模板</div>
    <template #footer
      ><div class="bar">
        <template v-if="selected && !selected.official"
          ><button class="icon" aria-label="删除模板" @click="remove(selected)"><Trash2 /></button
          ><button class="btn" :disabled="busy" @click="save(selected.id)">
            用当前设置更新
          </button></template
        ><span class="grow"></span><button class="btn" @click="emit('close')">取消</button
        ><button class="btn dark" :disabled="!selected" @click="apply">应用模板</button>
      </div></template
    >
  </ElDialog>
</template>
