<script setup lang="ts">
import { ref, computed, onMounted, onBeforeUnmount, watch, nextTick } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  Menu,
  Search,
  SwatchBook,
  LayoutGrid,
  ChevronsLeft,
  ChevronsRight,
  HelpCircle,
  Ticket,
  Bell,
  Settings2,
  Images,
  History,
  Star,
  X,
  Command,
} from '@lucide/vue'
import { ElDialog } from 'element-plus'
import { usePanel } from './dialogs'
import catalog from './catalog.json'
import { tools, sections, icons, filterTools } from './suite'
import './shell.css'
import Tickets from './Tickets.vue'
const feedback = ref(false)
const route = useRoute(),
  router = useRouter(),
  panel = usePanel()
const logo = import.meta.env.BASE_URL + 'mark.svg'
const open = ref(false),
  search = ref(false),
  query = ref(''),
  compact = ref(false),
  input = ref<HTMLInputElement>()
const tool = computed(() => tools[String(route.name)] || tools.studio)
const tab = computed(() =>
  sections.includes(tool.value.group) || ['assets', 'history', 'models'].includes(tool.value.id)
    ? '视觉创作'
    : tool.value.group === '工作空间'
      ? tool.value.title
      : tool.value.group,
)
const records = computed(() => {
  const { id, group } = tool.value
  if (group === '视频') return '/my-creations?section=film'
  if (id === 'batches') return '/batches?view=history'
  if (group === '批量生图' || (group === '图片' && id !== 'studio'))
    return '/my-creations?section=visual'
  return '/my-creations'
})
const tabs = [
  ['首页', 'home'],
  ['活动', 'activity'],
  ['视觉创作', 'studio'],
  ['智能助手', 'agent'],
  ['智能文案', 'copy'],
  ['智能风控', 'trademark'],
  ['运营提效', 'zones'],
]
const groups = computed(() => (tab.value === '视觉创作' ? sections : [tab.value]))
const menu = computed(
  () => !['首页', '活动', '更新公告', '使用说明', '隐私说明', '智能助手'].includes(tab.value),
)
const matches = computed(() => filterTools(query.value))
function showSearch() {
  query.value = ''
  search.value = true
  open.value = false
  nextTick(() => input.value?.focus())
}
function showPanel(id: 'styles' | 'templates') {
  panel.value = id
  open.value = false
}
function showFeedback() {
  open.value = false
  feedback.value = true
}
function jump(id: string) {
  search.value = false
  open.value = false
  router.push({ name: id })
}
function hotkey(e: KeyboardEvent) {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
    e.preventDefault()
    showSearch()
  }
  if (e.key === 'Escape') open.value = false
}
watch(
  () => route.fullPath,
  () => {
    open.value = false
    search.value = false
    feedback.value = false
    document.title = '磊励创作 · ' + tool.value.title
    nextTick(() =>
      document.querySelector('.suiteRail .router-link-active')?.scrollIntoView({ block: 'nearest' }),
    )
  },
  { immediate: true },
)
onMounted(() => window.addEventListener('keydown', hotkey))
onBeforeUnmount(() => window.removeEventListener('keydown', hotkey))
</script>
<template>
  <header class="suiteHead">
    <button class="icon mobileMenu" aria-label="工具菜单" @click="open = !open"><Menu /></button>
    <RouterLink class="identity" to="/home"><img :src="logo" alt="" />磊励创作</RouterLink>
    <nav aria-label="主导航">
      <RouterLink
        v-for="[name, id] in tabs"
        :key="id"
        :to="{ name: id }"
        :class="{ now: tab === name }"
        >{{ name === '智能助手' ? '磊励 Agent' : name }}</RouterLink
      >
    </nav>
    <span class="grow"></span>
    <button class="finder" @click="showSearch" aria-label="搜索工具">
      <Search /><span>搜索工具</span><kbd>Ctrl K</kbd>
    </button>
    <RouterLink class="icon" :to="{ name: 'announcements' }" aria-label="更新公告"><Bell /></RouterLink>
    <button class="icon desktopHelp" title="我的工单" aria-label="我的工单" @click="feedback = true">
      <Ticket />
    </button>
    <button class="icon desktopHelp" title="使用帮助" aria-label="使用帮助" @click="panel = 'help'">
      <HelpCircle />
    </button>
    <RouterLink class="suiteAvatar" :to="{ name: 'models' }" aria-label="模型配置" title="模型配置"
      ><Settings2
    /></RouterLink>
  </header>
  <div class="suiteBody" :class="{ tucked: compact }">
    <button class="railShade" v-if="open" @click="open = false" aria-label="关闭工具菜单"></button>
    <aside v-if="menu || open" class="suiteRail" :class="{ expanded: open }">
      <div class="mobileLinks">
        <b>工作台</b><button aria-label="关闭" @click="open = false"><X /></button>
      </div>
      <nav class="railList" aria-label="创作工具">
        <template
          v-for="g in open
            ? ['图片', '视频', '批量生图', '智能助手', '智能文案', '智能风控', '运营提效']
            : groups"
          :key="g"
        >
          <h4>{{ g }}</h4>
          <RouterLink
            v-for="t in catalog.filter((c) => c.group === g)"
            :key="t.id"
            :title="t.title"
            :to="t.path"
            @click="open = false"
            ><component :is="icons[t.icon]" /><span>{{ t.title }}</span
            ><i v-if="['clothing-image-set', 'batch-image-cutout'].includes(t.id)">NEW</i></RouterLink
          >
        </template>
        <h4>素材管理</h4>
        <RouterLink to="/resources" title="资源池"><Images /><span>资源池</span></RouterLink>
        <button @click="showPanel('styles')" title="品牌风格">
          <SwatchBook /><span>品牌风格</span>
        </button>
        <button @click="showPanel('templates')" title="组合模板">
          <LayoutGrid /><span>组合模板</span>
        </button>
        <RouterLink to="/models" title="模型配置"><Settings2 /><span>模型配置</span></RouterLink>
        <RouterLink v-if="open" to="/home"><Star />全部工具</RouterLink>
        <button v-if="open" @click="showFeedback"><Ticket />我的工单</button>
      </nav>
      <div class="railFoot">
        <RouterLink :to="records" title="创作记录"><History /><span>创作记录</span></RouterLink>
        <button
          class="icon"
          :aria-label="compact ? '展开工具栏' : '收起工具栏'"
          @click="compact = !compact"
        >
          <ChevronsRight v-if="compact" /><ChevronsLeft v-else />
        </button>
      </div>
    </aside>
    <main class="suiteMain"><slot /></main>
  </div>
  <Tickets v-if="feedback" :tool="tool.id" @close="feedback = false" />
  <ElDialog
    v-if="search"
    :model-value="true"
    width="610px"
    title="搜索工作台"
    @opened="input?.focus()"
    @close="search = false"
  >
    <div class="row findInput">
      <Command /><input
        ref="input"
        v-model="query"
        placeholder="查找工具、功能或关键词"
        aria-label="查找工具"
        @keydown.enter="!$event.isComposing && matches.length && jump(matches[0].id)"
      />
    </div>
    <div class="findResults">
      <button v-for="t in matches" :key="t.id" @click="jump(t.id)">
        <component :is="icons[t.icon]" /><b>{{ t.title }}</b
        ><span>{{ t.description }}</span
        ><small>{{ t.group }}</small>
      </button>
      <p v-if="!matches.length">没有符合条件的工具</p>
    </div></ElDialog
  >
</template>
