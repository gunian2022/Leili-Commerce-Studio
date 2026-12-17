<script setup lang="ts">
import { computed, ref, onUnmounted } from 'vue'
import { fresh, fingerprint } from './editor'
import {
  ChevronLeft,
  ChevronRight,
  ArrowRight,
  WandSparkles,
  ArrowUpRight,
  Maximize2,
} from '@lucide/vue'
import { ElDialog } from 'element-plus'
import { useStudio } from './store'
import { cases, tile, sampleFile } from './cases'
import { confirmAction } from './dialogs'
const store = useStudio(),
  item = computed(() => cases[store.preview]),
  detail = ref(false),
  zoom = ref(false),
  busy = ref(false)
const emit = defineEmits<{ start: []; browse: [] }>()
let closed = false
onUnmounted(() => {
  closed = true
})
function select(index: number) {
  if (busy.value) return
  store.preview = (index + cases.length) % cases.length
  detail.value = false
  emit('browse')
}
async function use() {
  if (busy.value || store.uploading || store.busy) return
  const original = fingerprint(store.draft)
  if (
    original !== fingerprint(fresh()) &&
    !(await confirmAction(
      '将替换当前表单中的产品图片、文案和设置，原有素材仍在资源池中。',
      '应用案例设置',
      '应用',
    ))
  )
    return
  busy.value = true
  try {
    const f = await sampleFile(store.preview)
    const [a] = await store.upload([f], false)
    if (!a || closed) return
    if (original !== fingerprint(store.draft)) {
      store.toast('编辑内容已变化，未覆盖草稿。案例原图已存入资源池。')
      return
    }
    store.reset()
    store.add([a])
    store.draft.description = item.value.desc
    store.draft.brand.color = item.value.color
    store.draft.settings.counts = { white: 1, scene: 1, detail: 1 }
    store.toast('已载入案例原图与 3 张套图设置，可调整后生成')
    emit('start')
  } catch (e) {
    store.report(e)
  } finally {
    busy.value = false
  }
}
</script>
<template>
  <div class="examples">
    <div class="row titleRow">
      <h2>效果示例</h2>
      <span class="grow"></span>
      <div class="segments mini">
        <button :aria-pressed="!detail" @click="detail = false">场景图</button
        ><button :aria-pressed="detail" @click="detail = true">细节图</button>
      </div>
    </div>
    <article class="caseHero">
      <div class="compare">
        <div class="before">
          <span class="photoTag">产品原图</span>
          <div
            role="img"
            :aria-label="item.name + '原图'"
            :style="tile(store.preview, 0)"
            class="sourceTile"
          ></div>
        </div>
        <div class="bridge"><ArrowRight /></div>
        <button
          class="after"
          aria-label="放大效果示例"
          @click="zoom = true"
          :style="tile(store.preview, detail ? 2 : 1)"
        >
          <span class="photoTag">创意效果</span><span class="expand"><Maximize2 /></span>
        </button>
      </div>
      <div class="caseSummary row">
        <div class="caseName">
          <h3>{{ item.name }}</h3>
          <small>{{ item.mood }}　/　1:1　/　2K</small>
        </div>
        <span class="grow"></span>
        <button class="btn dark" @click="use" :disabled="store.uploading || busy">
          <WandSparkles />一键做同款
        </button>
      </div>
    </article>
    <div class="row titleRow galleryHeading">
      <h2>灵感案例</h2>
      <span class="grow"></span
      ><small class="index">{{ String(store.preview + 1).padStart(2, '0') }}　/　06</small
      ><button aria-label="上一个案例" class="icon bordered" @click="select(store.preview - 1)">
        <ChevronLeft /></button
      ><button aria-label="下一个案例" class="icon bordered" @click="select(store.preview + 1)">
        <ChevronRight />
      </button>
    </div>
    <div class="caseGrid">
      <button
        v-for="(c, i) in cases"
        :key="c.name"
        :aria-pressed="store.preview === i"
        @click="select(i)"
      >
        <span class="caseTile" :style="tile(i, 1)"
          ><span class="caseLink"><ArrowUpRight /></span></span
        ><b>{{ c.name }}</b
        ><small>{{ c.category }} · {{ c.mood }}</small>
      </button>
    </div>
  </div>
  <ElDialog
    v-if="zoom"
    :model-value="true"
    :title="item.name + ' · 效果示例'"
    width="600px"
    @close="zoom = false"
    ><div class="enlarged" :style="tile(store.preview, detail ? 2 : 1)"></div
  ></ElDialog>
</template>
