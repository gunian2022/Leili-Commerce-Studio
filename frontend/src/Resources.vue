<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import {
  Upload,
  Trash2,
  Search,
  Check,
  Images,
  ChevronRight,
  ChevronLeft,
  Plus,
  Copy,
} from '@lucide/vue'
import { api, type Asset } from './api'
import { useStudio } from './store'
import { confirmAction } from './dialogs'
const props = defineProps<{ selecting?: boolean }>(),
  emit = defineEmits<{ done: [] }>(),
  store = useStudio(),
  router = useRouter()
const q = ref(''),
  offset = ref(0),
  total = ref(0),
  items = ref<Asset[]>([]),
  loading = ref(false),
  files = ref<HTMLInputElement>()
const selected = ref<Asset[]>([])
const manualId = ref('')
let request = 0
async function load(start = 0) {
  const seq = ++request
  loading.value = true
  try {
    const data = await api.assets(q.value.trim(), start)
    if (seq !== request) return
    if (!data.items.length && start > 0) return await load(0)
    offset.value = start
    total.value = data.total
    items.value = data.items
  } catch (e) {
    store.report(e)
  } finally {
    if (seq === request) loading.value = false
  }
}
onMounted(() => load())
async function copyId(id: string) {
  try {
    await navigator.clipboard.writeText(id)
    manualId.value = ''
    store.toast('已复制资源 ID，可粘贴到表格的图片列')
  } catch {
    manualId.value = id
  }
}
function selectId(event: Event) {
  if (event.currentTarget instanceof HTMLTextAreaElement) event.currentTarget.select()
}
function toggle(a: Asset) {
  if (store.draft.asset_ids.includes(a.id)) {
    store.toast('此图已在当前套图内')
    return
  }
  const i = selected.value.findIndex((x) => x.id === a.id)
  if (i !== -1) selected.value.splice(i, 1)
  else if (selected.value.length + store.draft.asset_ids.length < 9) selected.value.push(a)
  else store.toast('每套最多使用 9 张图片')
}
async function remove(a: Asset) {
  if (!(await confirmAction('移出后不再显示在资源池，历史创作仍可读取原图。', '移出资源池', '移出')))
    return
  try {
    await api.removeAsset(a.id)
    selected.value = selected.value.filter((x) => x.id !== a.id)
    await load(offset.value)
  } catch (e) {
    store.report(e)
  }
}
async function upload() {
  if (!files.value?.files) return
  const batch = Array.from(files.value.files)
  files.value.value = ''
  const list = await store.upload(batch, false)
  if (list.length && files.value) {
    q.value = ''
    await load()
  }
}
function apply() {
  store.add(selected.value)
  emit('done')
  router.push({ name: 'studio' })
}
</script>
<template>
  <section :class="selecting ? 'picker' : 'library pageScroll'">
    <div class="libTitle" v-if="!selecting">
      <div>
        <h1>资源池</h1>
        <p>管理上传的商品素材，选择图片加入当前套图。</p>
      </div>
    </div>
    <div class="bar">
      <form class="search" @submit.prevent="load()">
        <Search /><input
          v-model="q"
          aria-label="搜索图片名称"
          placeholder="搜索图片名称"
          maxlength="200"
          type="search"
          @search="!q && load()"
        /><button>搜索</button>
      </form>
      <span class="grow"></span
      ><input
        ref="files"
        type="file"
        hidden
        multiple
        accept="image/jpeg,image/png,image/webp"
        @change="upload"
      />
      <button class="btn dark" :disabled="store.uploading" @click="files?.click()">
        <Upload />{{ store.uploading ? '上传中' : '上传素材' }}
      </button>
    </div>
    <div class="assetGrid" v-if="items.length">
      <article v-for="a in items" :key="a.id" class="assetCard">
        <button
          class="selectImage"
          :class="{ selected: selected.some((x) => x.id === a.id) }"
          :aria-pressed="selected.some((x) => x.id === a.id)"
          @click="toggle(a)"
        >
          <img loading="lazy" :src="a.url" :alt="a.name" /><span
            v-if="store.draft.asset_ids.includes(a.id)"
            class="used"
            >已使用</span
          ><span class="checkBall" v-else><Check v-if="selected.some((x) => x.id === a.id)" /></span>
        </button>
        <div class="row">
          <div class="grow clamp">
            <b :title="a.name">{{ a.name }}</b><small>{{ a.width }} × {{ a.height }}</small>
          </div>
          <button class="icon" :aria-label="'移出 ' + a.name" @click="remove(a)"><Trash2 /></button>
        </div>
        <button
          type="button"
          class="textAction copyId"
          :aria-label="'复制资源 ID · ' + a.name"
          @click="copyId(a.id)"
        >
          <Copy />复制资源 ID
        </button>
        <div v-if="manualId === a.id" class="manualId">
          <small role="status">无法自动复制，请手动复制下方 ID</small>
          <textarea
            readonly
            rows="3"
            :aria-label="a.name + ' 的资源 ID'"
            :value="a.id"
            @focus="selectId"
            @click="selectId"
          ></textarea>
        </div>
      </article>
    </div>
    <div v-else class="empty">
      <Images />
      <h3>{{ loading ? '加载中…' : q ? '没有匹配的素材' : '资源池还没有图片' }}</h3>
      <span>支持 JPG、PNG、WebP，每张不超过 10 MB</span>
    </div>
    <div class="pager">
      <small>共 {{ total }} 张</small
      ><button
        class="icon"
        aria-label="上一页"
        :disabled="offset === 0 || loading"
        @click="load(offset - 24)"
      >
        <ChevronLeft /></button
      >{{ offset / 24 + 1
      }}<button
        class="icon"
        aria-label="下一页"
        :disabled="offset + 24 >= total || loading"
        @click="load(offset + 24)"
      >
        <ChevronRight />
      </button>
      <span class="grow"></span><button v-if="selecting" class="btn" @click="emit('done')">取消</button
      ><button class="btn accent" @click="apply" :disabled="!selected.length">
        <Plus />加入套图 ({{ selected.length }})
      </button>
    </div>
  </section>
</template>

<style scoped>
.copyId {
  width: 100%;
  min-height: 38px;
  border-top: 1px solid var(--line);
}
.manualId {
  padding: 0 8px 10px;
}
.manualId textarea {
  margin-top: 5px;
  padding: 6px;
  font: 12px/1.5 monospace;
  overflow-wrap: anywhere;
  user-select: text;
}
</style>
