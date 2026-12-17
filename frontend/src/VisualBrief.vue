<script setup lang="ts">
import { ref, computed, watch, nextTick } from 'vue'
import { AtSign, BookOpen } from '@lucide/vue'
import { ElDialog } from 'element-plus'
import type { Asset } from './api'
import { useStudio } from './store'
const props = defineProps<{ assets: Asset[]; limit: number; free: boolean; clothing: boolean }>()
const text = defineModel<string>({ required: true })
const studio = useStudio()
const field = ref<HTMLTextAreaElement>()
const guide = ref(false)
const at = ref(-1)
const fields = computed(() =>
  props.clothing
    ? ['服装名称', '面料与颜色', '版型与适穿人群', '搭配建议与卖点']
    : ['产品名称', '品牌与配色', '目标人群', '主要卖点与使用场景'],
)
const facts = ref(['', '', '', ''])
const addition = computed(() =>
  facts.value
    .map((f, i) => (f.trim() ? fields.value[i] + ' · ' + f.trim() : ''))
    .filter(Boolean)
    .join('\n'),
)
const preview = computed(() => [text.value, addition.value].filter(Boolean).join('\n'))
function applyGuide() {
  if (preview.value.length > props.limit || !addition.value) return
  text.value = preview.value
  facts.value = ['', '', '', '']
  guide.value = false
}
function detect() {
  const el = field.value!
  at.value = el.value[el.selectionStart - 1] === '@' ? el.selectionStart - 1 : -1
}
function insert(i: number) {
  const el = field.value!
  const point = at.value < 0 ? el.selectionStart : at.value
  const end = at.value < 0 ? el.selectionEnd : point + Number(el.value[point] === '@')
  if (text.value.length + 4 - (end - point) > props.limit) return studio.toast('已达字数上限')
  el.setRangeText('@图' + (i + 1) + ' ', point, end, 'end')
  text.value = el.value
  at.value = -1
  nextTick(() => el.focus())
}
watch(
  () => props.assets,
  () => (at.value = -1),
)
</script>
<template>
  <div class="editor brief">
    <textarea
      ref="field"
      :aria-label="free ? '创作提示词' : '商品资料'"
      v-model="text"
      :maxlength="limit"
      :rows="free ? 5 : 4"
      :placeholder="
        free
          ? '描述画面、主体、构图与光线，可输入 @ 引用图片…'
          : clothing
            ? '填写面料、版型、穿搭与卖点，输入 @ 引用服装图…'
            : '描述商品、卖点与使用场景，输入 @ 引用图片…'
      "
      @input="detect"
      @click="detect"
      @keydown.esc="at = -1"
    ></textarea>
    <div class="row">
      <button class="textAction" type="button" @click="guide = true"><BookOpen />输入指引</button>
      <button
        class="icon"
        type="button"
        :disabled="!assets.length"
        aria-label="引用图片"
        @click="at = at >= 0 ? -1 : field?.selectionStart || 0"
      >
        <AtSign />
      </button>
      <span class="grow"></span><small>{{ text.length }} / {{ limit }}</small>
    </div>
    <div class="refs" v-if="at >= 0 && assets.length">
      <button v-for="(asset, i) in assets" :key="asset.id" type="button" @click="insert(i)">
        <img :src="asset.url" alt="" />图{{ i + 1 }}
      </button>
    </div>
  </div>
  <ElDialog
    v-if="guide"
    :model-value="true"
    title="输入指引"
    width="500px"
    append-to-body
    @close="guide = false"
  >
    <div class="flow">
      <label v-for="(label, i) in fields" :key="label"
        >{{ label }}
        <input v-if="i < 3" v-model="facts[i]" maxlength="240" />
        <textarea v-else v-model="facts[i]" rows="4" maxlength="2000"></textarea>
      </label>
      <details v-if="addition">
        <summary>合并预览</summary>
        <p style="white-space: pre-wrap; overflow-wrap: anywhere">{{ preview }}</p>
      </details>
      <small :class="{ danger: preview.length > limit }"
        >合并后共 {{ preview.length }} / {{ limit }} 字</small
      >
    </div>
    <template #footer
      ><button class="btn" @click="guide = false">取消</button
      ><button class="btn dark" :disabled="!addition || preview.length > limit" @click="applyGuide">
        追加到正文
      </button></template
    >
  </ElDialog>
</template>
<style scoped>
.brief {
  margin-top: -6px;
}
.brief textarea {
  display: block;
  width: 100%;
}
</style>
