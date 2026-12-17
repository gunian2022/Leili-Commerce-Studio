<script setup lang="ts">
import { ref, onMounted } from 'vue'
import { ElDialog } from 'element-plus'
import { Check, Bookmark, Trash2, SwatchBook, Pencil } from '@lucide/vue'
import { api, type Preset, reason } from './api'
import { clone, brandSchema, type Brand } from './editor'
import { askName, confirmAction } from './dialogs'
import { useStudio } from './store'
const emit = defineEmits<{ close: [] }>(),
  studio = useStudio()
const brand = ref(clone(studio.draft.brand)),
  library = ref<Preset<Brand>[]>([]),
  error = ref(''),
  busy = ref(false)
const tab = ref('settings'),
  editing = ref('')
const colors = ['auto', '#f46733', '#e9a740', '#98454d', '#254b40', '#235c9a', '#28272b']
import { langs } from './plan'
const platforms = [
  'Amazon',
  'AliExpress',
  'OZON',
  'Walmart',
  'TEMU',
  'Allegro',
  'TikTok',
  'Instagram',
  'Facebook',
  'Mercado Libre',
  'Shopee',
  'eBay',
  'Wayfair',
  'Wildberries',
  'Yandex',
  '淘宝',
  '京东',
  '拼多多',
]
async function refresh() {
  try {
    library.value = await api.styles.list()
  } catch (e) {
    error.value = reason(e)
  }
}
onMounted(refresh)
async function save(id?: string) {
  const name = await askName(
    id ? '更新风格' : '存入风格库',
    library.value.find((p) => p.id === id)?.name,
  )
  if (!name) return
  busy.value = true
  error.value = ''
  try {
    const p = await api.styles.save(name, brand.value, id)
    editing.value = p.id
    await refresh()
    tab.value = 'list'
    studio.toast('风格已保存')
  } catch (e) {
    error.value = reason(e)
  } finally {
    busy.value = false
  }
}
function use(p: Preset<Brand>) {
  try {
    brand.value = brandSchema.parse(p.config)
    editing.value = p.id
    tab.value = 'settings'
  } catch {
    error.value = '风格数据不兼容'
  }
}
function apply() {
  studio.draft.brand = clone(brand.value)
  emit('close')
  studio.toast('品牌风格已应用')
}
async function remove(id: string) {
  if (!(await confirmAction('已生成的创作不受影响。', '删除这项风格？', '删除'))) return
  try {
    await api.styles.remove(id)
    if (editing.value === id) editing.value = ''
    await refresh()
  } catch (e) {
    error.value = reason(e)
  }
}
</script>
<template>
  <ElDialog
    :model-value="true"
    width="540px"
    title="品牌风格"
    :close-on-click-modal="false"
    @close="emit('close')"
  >
    <div class="tabs">
      <button :class="{ chosen: tab === 'settings' }" @click="tab = 'settings'">风格设置</button
      ><button :class="{ chosen: tab === 'list' }" @click="tab = 'list'">
        风格库 · {{ library.length }}
      </button>
    </div>
    <p v-if="error" class="danger">{{ error }}</p>
    <div class="flow" v-if="tab === 'settings'">
      <div>
        <b>品牌主色</b>
        <div class="row swatches">
          <button
            v-for="c in colors"
            :key="c"
            :title="c === 'auto' ? '智能主色' : c"
            :aria-label="c === 'auto' ? '智能主色' : c"
            :class="{ auto: c === 'auto', on: c === brand.color }"
            :style="{ backgroundColor: c }"
            @click="brand.color = c"
          >
            <Check v-if="brand.color === c" />
          </button>
          <label class="customColor"
            ><input
              aria-label="自定义色值"
              type="color"
              :value="brand.color === 'auto' ? '#ff692e' : brand.color"
              @input="brand.color = ($event.target as HTMLInputElement).value" /><Pencil
          /></label>
          <small>{{ brand.color === 'auto' ? '智能主色' : brand.color }}</small>
        </div>
      </div>
      <label
        >字体风格<select v-model="brand.font">
          <option v-for="f in ['智能字体', '现代黑体', '经典宋体', '优雅衬线', '简约无衬线']" :key="f">
            {{ f }}
          </option>
        </select></label
      >
      <div class="three">
        <label
          >目标平台<select v-model="brand.platform">
            <option v-for="p in platforms" :key="p">{{ p }}</option>
          </select></label
        >
        <label
          >国家 / 地区<select v-model="brand.country" @change="brand.language = langs[brand.country]">
            <option v-for="c in Object.keys(langs)" :key="c">{{ c }}</option>
          </select></label
        >
        <label
          >画面语种<select v-model="brand.language">
            <option v-for="l in new Set(Object.values(langs))" :key="l">{{ l }}</option>
          </select></label
        >
      </div>
      <small>更改国家或地区会自动匹配画面语种，之后可手动调整。</small>
      <label
        >自定义设置<textarea
          v-model="brand.notes"
          maxlength="500"
          rows="4"
          placeholder="例如，使用暖色自然光，保留包装上的原始文字"
        ></textarea
        ><small>{{ brand.notes.length }} / 500</small></label
      >
    </div>
    <div v-else class="presetList">
      <div class="empty" v-if="!library.length"><SwatchBook />暂无保存的风格</div>
      <div class="preset" v-for="p in library" :key="p.id">
        <button class="presetUse" @click="use(p)">
          <span
            class="colorBox"
            :class="{ auto: p.config.color === 'auto' }"
            :style="{ backgroundColor: p.config.color }"
          ></span
          ><span
            ><b>{{ p.name }}</b
            ><small
              >{{ p.config.platform }} · {{ p.config.country }} · {{ p.config.language }}</small
            ></span
          ></button
        ><button class="icon" aria-label="删除风格" @click="remove(p.id)"><Trash2 /></button>
      </div>
    </div>
    <template #footer
      ><div class="bar" v-if="tab === 'settings'">
        <button class="btn" :disabled="busy" @click="save()"><Bookmark />存入风格库</button
        ><button v-if="editing" class="btn" :disabled="busy" @click="save(editing)">更新风格</button
        ><span class="grow"></span><button class="btn dark" @click="apply">应用风格</button>
      </div>
      <button v-else class="btn" @click="tab = 'settings'">返回设置</button></template
    >
  </ElDialog>
</template>
