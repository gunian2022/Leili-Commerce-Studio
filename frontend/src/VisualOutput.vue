<script setup lang="ts">
import { ref } from 'vue'
import { ElDialog } from 'element-plus'
import { Archive, Download, RefreshCw, Images } from '@lucide/vue'
import { prefix, statuses, reason, dateLabel } from './api'
import ReuseOutputs from './ReuseOutputs.vue'
import { saveResults } from './reuse'
import { useStudio } from './store'
import { tools, type Picture, type VisualJob } from './suite'
const props = defineProps<{ job: VisualJob }>()
defineEmits<{ dismiss: []; reload: [] }>()
const selected = ref<Picture>(),
  saving = ref(false),
  studio = useStudio()
async function save(p: Picture) {
  if (saving.value) return
  saving.value = true
  try {
    const [result] = await saveResults('visual', props.job.id, [p.id])
    studio.toast(result.name.endsWith('.jpg') ? '超过 10 MiB，已存入白底 JPEG 副本' : '已保存到资源池')
  } catch (e) {
    studio.toast(reason(e))
  } finally {
    saving.value = false
  }
}
function link(p: Picture) {
  return p.name.replace(/\.png$/i, '') + '.png'
}
</script>
<template>
  <div class="voutput">
    <div class="row split">
      <h2>{{ tools[props.job.tool].title }} · {{ statuses[job.status] }}</h2>
      <button class="icon" title="刷新" @click="$emit('reload')"><RefreshCw /></button>
    </div>
    <p class="note">
      {{ dateLabel(job.created_at) }}　·　{{ job.completed }} / {{ job.total }} 张　·　{{
        job.config.model === 'cloud' ? '云端模型' : '本地处理'
      }}
    </p>
    <progress
      v-if="['queued', 'running'].includes(job.status)"
      :max="job.total"
      :value="job.completed"
    ></progress>
    <p class="danger" v-if="job.error" role="alert">{{ job.error }}</p>
    <div class="bar">
      <button class="btn" @click="$emit('dismiss')">返回编辑</button>
      <ReuseOutputs
        v-if="job.completed"
        :key="job.id"
        source="visual"
        :job-id="job.id"
        :outputs="job.outputs"
      />
      <a
        class="btn dark"
        v-if="job.completed && ['failed', 'succeeded'].includes(job.status)"
        :href="prefix + '/visual/' + job.id + '/archive'"
        download
        ><Archive />打包下载</a
      >
    </div>
    <div class="voutputs" :class="{ alone: job.outputs.length === 1 }">
      <article v-for="p in job.outputs" :key="p.id">
        <button :aria-label="'预览 ' + p.name" class="vresult" @click="selected = p">
          <img :src="p.url" loading="lazy" :alt="p.name" />
        </button>
        <div class="row">
          <div class="grow">
            <b>{{ p.name }}</b><small>{{ p.width }} × {{ p.height }}</small>
          </div>
          <button
            class="icon"
            aria-label="存入资源池"
            title="存入资源池"
            :disabled="saving"
            @click="save(p)"
          >
            <Images />
          </button>
          <a class="icon" :download="link(p)" :href="p.url" aria-label="下载成品"><Download /></a>
        </div>
      </article>
    </div>
    <ElDialog
      v-if="selected"
      :model-value="true"
      width="860px"
      :title="selected.name"
      @close="selected = undefined"
      ><img class="zoom" :src="selected.url" :alt="selected.name" /><template #footer
        ><a class="btn dark" :href="selected.url" :download="link(selected)">下载原图</a></template
      ></ElDialog
    >
  </div>
</template>
