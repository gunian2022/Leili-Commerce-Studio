<script setup lang="ts">
import { computed, ref, nextTick, watch, onMounted } from 'vue'
import { receivePrompt } from './handoff'
import { useRoute, useRouter } from 'vue-router'
import { listProviders, type ProviderInfo } from './modelApi'
import {
  RotateCcw,
  ChevronRight,
  Sparkles,
  Layers3,
  LoaderCircle,
  ChevronDown,
  Palette,
  ArrowUp,
} from '@lucide/vue'
import { useStudio } from './store'
import { confirmAction, usePanel } from './dialogs'
import { confirmMedia } from './mediaConsent'
import ProductInput from './ProductInput.vue'
import SettingsPanel from './SettingsPanel.vue'
import Showcase from './Showcase.vue'
import Results from './Results.vue'
import PlanPreview from './PlanPreview.vue'
const studio = useStudio(),
  panel = usePanel(),
  d = computed(() => studio.draft)
const left = ref<HTMLElement>(),
  right = ref<HTMLElement>(),
  tab = ref('edit')
const route = useRoute(),
  router = useRouter()
const models = ref<ProviderInfo[]>([])
onMounted(async () => {
  const value = receivePrompt(route, studio.caps?.draft_scope)
  if (
    typeof value === 'string' &&
    value &&
    (!d.value.description || (await confirmAction('使用助手提供的创作要求替换当前商品描述？')))
  ) {
    d.value.description = value.slice(0, 2600)
    await router.replace({ name: 'studio' })
  }
})
const loadingModels = ref(true)
onMounted(async () => {
  try {
    models.value = await listProviders('image')
  } catch (e) {
    studio.report(e)
  } finally {
    loadingModels.value = false
  }
})
const selectedModel = computed({
  get: () => (d.value.model === 'local' ? 'local' : d.value.provider_id || 'cloud'),
  set: (value: string) => {
    d.value.model = value === 'local' ? 'local' : 'cloud'
    if (value === 'local' || value === 'cloud') delete d.value.provider_id
    else d.value.provider_id = value
  },
})
const provider = computed(() => models.value.find((m) => m.id === selectedModel.value))
const modelLabel = computed(() =>
  selectedModel.value === 'local'
    ? '本地智能排版'
    : selectedModel.value === 'cloud'
      ? '服务器默认模型'
      : provider.value?.name || (loadingModels.value ? '正在加载模型…' : '请重新选择模型'),
)
function scroll() {
  right.value?.scrollTo(0, 0)
}
function edit() {
  tab.value = 'edit'
  left.value?.scrollTo(0, 0)
  scroll()
}
async function reset() {
  if (
    await confirmAction(
      '当前表单会恢复为默认设置，已保存的素材和创作记录不受影响。',
      '重置套图设置',
      '重置',
    )
  ) {
    studio.reset()
    left.value?.scrollTo(0, 0)
  }
}
async function submit() {
  let revision: number | undefined
  if (!studio.resumable && d.value.model === 'cloud') {
    const target = provider.value
    if (d.value.provider_id && !target) {
      studio.toast(
        loadingModels.value ? '正在加载模型，请稍后再试' : '无法获取所选模型，请刷新页面或重新选择模型',
      )
      return
    }
    const snapshot = JSON.stringify(d.value)
    try {
      revision = await confirmMedia(
        'image',
        target?.id,
        studio.count,
        '将发送所选图片、文案、尺寸与品牌设置',
      )
      if (revision === undefined) return
      if (snapshot !== JSON.stringify(d.value)) return studio.toast('商品或模型发生变化，请重新核对')
    } catch (e) {
      studio.report(e)
      return
    }
  }
  if (await studio.generate(revision)) {
    tab.value = 'preview'
    await nextTick()
    scroll()
  }
}
watch(() => studio.active?.id, scroll)
</script>
<template>
  <div class="studio">
    <div class="mobileTabs segments">
      <button :aria-pressed="tab === 'edit'" @click="tab = 'edit'">套图设置</button
      ><button :aria-pressed="tab === 'preview'" @click="tab = 'preview'">
        {{ studio.active ? '创作结果' : '效果示例' }}
      </button>
    </div>
    <section class="builder" :class="{ mobileHide: tab !== 'edit' }">
      <div class="intro row split">
        <h1>电商套图</h1>
        <div class="grow"></div>
        <PlanPreview /><button
          class="textAction muted"
          @click="reset"
          :disabled="studio.uploading || studio.busy"
        >
          <RotateCcw />重置
        </button>
      </div>
      <div class="formScroll" ref="left">
        <ProductInput />
        <section class="section compactSettings">
          <div class="modelRow row">
            <span class="controlIcon"><Layers3 /></span>
            <div class="grow">
              <h3>生成模型</h3>
              <small>{{ modelLabel }}</small><select
                class="modelSelect"
                aria-label="生成模型"
                v-model="selectedModel"
              >
                <option value="local">本地智能排版</option>
                <option value="cloud" :disabled="!studio.caps?.cloud">
                  服务器默认模型{{ studio.caps?.cloud ? '' : '（未配置）' }}
                </option>
                <option v-for="m in models" :key="m.id" :value="m.id">
                  {{ m.name }} · {{ m.model }}
                </option>
              </select>
            </div>
            <ChevronDown />
          </div>
          <p class="micro modelNote">
            <RouterLink class="configLink" :to="{ name: 'models' }">配置 API</RouterLink>
            {{
              d.model === 'local'
                ? '使用原图合成排版，不生成案例中的实景背景。'
                : '将发送图片与描述至云端模型，每张图单独生成。'
            }}
          </p>
          <button class="row brandRow" @click="panel = 'styles'">
            <span
              class="controlIcon"
              :class="{ auto: d.brand.color === 'auto' }"
              :style="{ backgroundColor: d.brand.color }"
              ><Palette
            /></span>
            <span class="grow"
              ><b>品牌风格</b
              ><small
                >{{ d.brand.platform }} · {{ d.brand.country }} · {{ d.brand.language }} ·
                {{ d.brand.font }}</small
              ></span
            ><ChevronRight />
          </button>
        </section>
        <SettingsPanel />
        <button class="textAction muted toTop" @click="left?.scrollTo(0, 0)"><ArrowUp />返回顶部</button>
      </div>
      <div class="submitBar">
        <button
          class="generate"
          @click="submit"
          :disabled="studio.busy || studio.duplicate || studio.uploading || !!studio.connection"
        >
          <LoaderCircle class="spin" v-if="studio.busy" /><Sparkles v-else />{{
            studio.busy
              ? '提交中…'
              : studio.duplicate
                ? '生成中…'
                : studio.resumable
                  ? '查看已提交任务'
                  : '开始生成'
          }}<span>{{ studio.count }} 张</span>
        </button>
      </div>
    </section>
    <main ref="right" class="right pageScroll" :class="{ mobileHide: tab !== 'preview' }">
      <Results
        v-if="studio.active"
        :job="studio.active"
        :key="studio.active.id"
        @update="studio.setJob"
        @close="studio.setJob()"
        @edit="edit"
      />
      <Showcase v-else @browse="scroll" @start="edit" />
    </main>
  </div>
</template>
