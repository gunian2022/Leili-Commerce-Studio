<script setup lang="ts">
import { ref, computed, nextTick, watch } from 'vue'
import { ElDialog } from 'element-plus'
import {
  ImagePlus,
  FolderOpen,
  ChevronLeft,
  X,
  BookOpen,
  AtSign,
  LoaderCircle,
  CopyPlus,
} from '@lucide/vue'
import { useStudio } from './store'
import { usePanel } from './dialogs'
import Writer from './Writer.vue'
import { normalizeRefs, reorder, removeAt } from './editor'
const store = useStudio(),
  panel = usePanel(),
  d = computed(() => store.draft)
const file = ref<HTMLInputElement>(),
  drag = ref(false),
  moving = ref(-1),
  editor = ref<HTMLTextAreaElement>()
const mention = ref(-1),
  suggestion = ref(''),
  guide = ref(['', '', '', ''])
const limits = [400, 100, 100, 2000]
async function upload(files?: FileList | null) {
  if (files?.length) await store.upload(Array.from(files))
  if (file.value) file.value.value = ''
}
function drop(event: DragEvent) {
  drag.value = false
  upload(event.dataTransfer?.files)
}
function moved(i: number) {
  if (moving.value >= 0) reorder(d.value, moving.value, i)
  moving.value = -1
}
function onInput() {
  const box = editor.value!
  mention.value = box.value[box.selectionStart - 1] === '@' ? box.selectionStart - 1 : -1
}
function insert(i: number) {
  const box = editor.value!
  const pos = mention.value >= 0 ? mention.value : box.selectionStart
  const len = d.value.description[pos] === '@' ? 1 : 0
  if (d.value.description.length + 4 - len > 2600) {
    store.toast('产品信息字数已达上限')
    return
  }
  box.setRangeText('@图' + (i + 1) + ' ', pos, pos + len, 'end')
  d.value.description = box.value
  mention.value = -1
  box.focus()
}
function openRefs() {
  mention.value = mention.value === -1 ? editor.value?.selectionStart || 0 : -1
}
watch(
  () => d.value.asset_ids.join(','),
  () => {
    mention.value = -1
    suggestion.value = ''
  },
)
function fill(text: string, append: boolean) {
  const value = [append ? d.value.description : '', text].filter(Boolean).join('\n')
  if (value.length > 2600) {
    store.toast('合并后超过 2600 字，请先删减内容')
    return
  }
  d.value.description = value
  panel.value = null
  suggestion.value = ''
  nextTick(() => editor.value?.focus())
}
const guideText = computed(() =>
  guide.value
    .map((v, i) => (v.trim() ? ['产品名称', '品牌', '目标受众', '核心卖点'][i] + '　' + v.trim() : ''))
    .filter(Boolean)
    .join('\n'),
)
</script>
<template>
  <section class="section uploadBlock">
    <div class="row split">
      <h3>产品图片 <span class="required">*</span></h3>
      <small>{{ d.asset_ids.length }} / 9</small>
    </div>
    <div v-if="d.asset_ids.length" class="thumbGrid">
      <div
        draggable="true"
        v-for="(id, i) in d.asset_ids"
        :key="id"
        class="thumb"
        @dragstart="moving = i"
        @dragend="moving = -1"
        @dragover.prevent
        @drop.prevent="moved(i)"
      >
        <img v-if="store.assets[id]" :src="store.assets[id].url" :alt="store.assets[id].name" /><span
          v-else
          >未找到</span
        >
        <b>{{ i + 1 }}</b><button class="del" :aria-label="'移除图片' + (i + 1)" @click="removeAt(d, i)">
          <X />
        </button>
        <button v-if="i" class="move" :aria-label="'前移图片' + (i + 1)" @click="reorder(d, i, i - 1)">
          <ChevronLeft />
        </button>
      </div>
    </div>
    <input
      ref="file"
      type="file"
      multiple
      accept="image/jpeg,image/png,image/webp"
      hidden
      @change="upload(file?.files)"
    />
    <div
      v-if="d.asset_ids.length < 9"
      class="drop"
      :class="{ drag, compact: d.asset_ids.length }"
      @dragover.prevent="drag = true"
      @dragleave="drag = false"
      @drop.prevent="drop"
    >
      <button class="dropTarget" @click="file?.click()" :disabled="store.uploading">
        <span v-if="!d.asset_ids.length" class="uploadIcon"
          ><ImagePlus v-if="!store.uploading" /><LoaderCircle class="spin" v-else /></span
        >{{ store.uploading ? '上传中…' : d.asset_ids.length ? '继续添加' : '点击或拖拽上传产品图' }}
      </button>
      <div class="row">
        <button class="btn small" @click="file?.click()" :disabled="store.uploading">本地上传</button
        ><button class="btn small" @click="panel = 'pool'" :disabled="store.uploading">
          <FolderOpen />资源池选择
        </button>
      </div>
    </div>
    <p v-if="d.description.includes('@已移除')" class="danger">
      原图已移除，请修改产品信息里的 @已移除 标记。
    </p>
    <p class="micro">
      {{
        d.asset_ids.length
          ? '拖动或点击箭头排序，靠前的图片优先使用'
          : '支持 JPG、PNG、WebP，单张不超过 10 MB'
      }}
    </p>
  </section>
  <section class="section">
    <div class="row split">
      <h3>产品信息</h3>
      <Writer
        :ids="d.asset_ids"
        :description="normalizeRefs(d).description"
        @apply="suggestion = $event"
      />
    </div>
    <div class="editor">
      <textarea
        ref="editor"
        v-model="d.description"
        rows="3"
        maxlength="2600"
        aria-label="产品信息"
        placeholder="描述商品名称、品牌和卖点，输入 @ 可引用已上传的图片"
        @input="onInput"
        @keydown.esc="mention = -1"
        @click="mention = -1"
      ></textarea>
      <div class="row">
        <button class="textAction" @click="panel = 'guide'"><BookOpen />输入指引</button
        ><button class="icon" aria-label="引用图片" :disabled="!d.asset_ids.length" @click="openRefs">
          <AtSign /></button
        ><span class="grow"></span><small>{{ d.description.length }} / 2600</small>
      </div>
      <div v-if="mention >= 0 && d.asset_ids.length" class="refs">
        <button v-for="(id, i) in d.asset_ids" :key="id" @click="insert(i)">
          <img :src="store.assets[id]?.url" alt="" />图{{ i + 1 }}
        </button>
      </div>
    </div>
  </section>
  <ElDialog
    v-if="panel === 'guide'"
    :model-value="true"
    title="输入指引"
    width="490px"
    @close="panel = null"
  >
    <div class="flow">
      <label v-for="(name, i) in ['产品名称', '品牌', '目标受众', '核心卖点']" :key="i"
        >{{ name }}<input v-if="i < 3" v-model="guide[i]" :maxlength="limits[i]" /><textarea
          v-else
          v-model="guide[i]"
          rows="4"
          :maxlength="limits[i]"
        ></textarea
        ><small>{{ guide[i].length }} / {{ limits[i] }}</small></label
      >
      <details v-if="guideText">
        <summary>预览合并文案</summary>
        <p style="white-space: pre-wrap; overflow-wrap: anywhere">
          {{ [d.description, guideText].filter(Boolean).join('\n') }}
        </p>
      </details>
      <p v-if="guideText" class="note">
        合并后共 {{ d.description.length + guideText.length + (d.description ? 1 : 0) }} / 2600 字
      </p>
    </div>
    <template #footer
      ><button class="btn" @click="panel = null">取消</button
      ><button class="btn dark" @click="fill(guideText, true)" :disabled="!guideText">
        <CopyPlus />添加到产品信息
      </button></template
    >
  </ElDialog>
  <ElDialog
    v-if="suggestion"
    :model-value="true"
    title="文案建议"
    width="490px"
    @close="suggestion = ''"
  >
    <p class="note">请确认文案中的商品信息，尤其是材质、规格和性能。</p>
    <textarea aria-label="文案建议" v-model="suggestion" maxlength="2600" rows="6"></textarea>
    <template #footer
      ><button class="btn" @click="fill(suggestion, true)">追加</button
      ><button class="btn dark" @click="fill(suggestion, false)">替换原文</button></template
    >
  </ElDialog>
</template>
