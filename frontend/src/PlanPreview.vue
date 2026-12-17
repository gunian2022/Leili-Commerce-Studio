<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ElDialog } from 'element-plus'
import { PanelsTopLeft } from '@lucide/vue'
import { api, reason } from './api'
import { makePlan, type Estimate } from './plan'
import { useStudio } from './store'
const studio = useStudio()
const open = ref(false),
  busy = ref(false),
  variants = ref(1),
  error = ref('')
const checked = ref<string[]>([]),
  estimate = ref<Estimate>()
const profiles = computed(() => studio.caps?.profiles || [])
const selected = computed(() => profiles.value.filter((p) => checked.value.includes(p.id)))
const labels: Record<string, string> = {
  tt_photo: 'TikTok 图文',
  ig_carousel: 'Instagram 轮播',
  fb_feed: 'Facebook 动态',
  tt_video: 'TikTok 视频',
  ig_reels: 'Instagram Reels',
  fb_reels: 'Facebook Reels',
}
watch(
  [selected, variants, open, () => studio.draft],
  () => {
    error.value = ''
    estimate.value = undefined
  },
  { deep: true },
)
function show() {
  if (!checked.value.length) checked.value = profiles.value.map((p) => p.id)
  open.value = true
}
async function run() {
  error.value = ''
  busy.value = true
  estimate.value = undefined
  try {
    estimate.value = await api.plan(makePlan(studio.draft, selected.value, variants.value))
  } catch (e) {
    error.value = reason(e)
  } finally {
    busy.value = false
  }
}
</script>
<template>
  <button class="textAction" @click="show" :disabled="!profiles.length || studio.uploading">
    <PanelsTopLeft />多平台预估
  </button>
  <ElDialog v-if="open" :model-value="true" title="多平台交付预估" width="525px" @close="open = false">
    <p class="note">
      按当前商品、{{ studio.draft.brand.country }}和{{ studio.draft.brand.language }}计算。A+
      单独交付，不计入平台图集。此操作只保存计划，不生成、不发布、不扣费。
    </p>
    <div class="placementList">
      <label class="row" v-for="p in profiles" :key="p.id">
        <input v-model="checked" type="checkbox" :disabled="busy" :value="p.id" />
        <b class="grow">{{ labels[p.id] || p.platform + ' ' + p.placement }}</b>
        <small
          >{{ p.width }} × {{ p.height
          }}{{ p.duration_sec ? ' · ' + p.duration_sec + ' 秒' : '' }}</small
        >
        <b v-if="estimate && checked.includes(p.id)">× {{ estimate.by_profile[p.id] }}</b>
      </label>
    </div>
    <label class="row" v-if="selected.some((p) => p.kind === 'video')"
      >每个视频版位的版本数<select class="variantSelect" v-model.number="variants" :disabled="busy">
        <option v-for="n in 4" :key="n">{{ n }}</option>
      </select></label
    >
    <p class="danger" role="alert" v-if="error">{{ error }}</p>
    <div role="status" v-if="estimate" class="estimate">
      <b>预计交付 {{ estimate.images }} 张图片，{{ estimate.videos }} 条视频</b>
      <p class="danger" v-for="item in estimate.blocked" :key="item.kind">
        {{ item.reason }}，请补全后重新预估。
      </p>
      <small>计划编号　{{ estimate.plan_id }}</small>
    </div>
    <template #footer
      ><button class="btn" @click="open = false">关闭</button
      ><button class="btn dark" @click="run" :disabled="busy || !checked.length">
        {{ busy ? '计算中…' : '预估交付量' }}
      </button></template
    >
  </ElDialog>
</template>
<style scoped>
.placementList {
  display: grid;
  margin: 14px 0;
  gap: 5px;
}
.placementList label {
  cursor: pointer;
  font-size: 13px;
  min-height: 40px;
  border-bottom: 1px solid var(--line);
}
.placementList label small {
  font-size: 11px;
}
select.variantSelect {
  max-width: 80px;
  margin: 0 0 0 auto;
}
.estimate {
  margin-top: 14px;
  padding: 12px;
  border-radius: 8px;
  background: #f6f6f7;
  overflow-wrap: anywhere;
}
.estimate small {
  display: block;
  margin-top: 6px;
}
</style>
