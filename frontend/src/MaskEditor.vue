<script setup lang="ts">
import { ref, computed } from 'vue'
import { Undo2, Trash2 } from '@lucide/vue'
import type { Stroke } from './suite'
import type { Asset } from './api'
const props = defineProps<{ asset: Asset }>()
const strokes = defineModel<Stroke[]>({ required: true }),
  radius = ref(3),
  zoom = ref(100),
  drawing = ref<number>()
const box = computed(() => [props.asset.width, props.asset.height])
function paint(e: PointerEvent, start = false) {
  if (start) {
    if (strokes.value.length >= 250 || drawing.value != null) return
    ;(e.currentTarget as SVGSVGElement).setPointerCapture(e.pointerId)
    drawing.value = e.pointerId
    strokes.value.push({ points: [], radius: radius.value / 100 })
  }
  if (drawing.value !== e.pointerId) return
  const r = (e.currentTarget as SVGSVGElement).getBoundingClientRect()
  const pts = strokes.value[strokes.value.length - 1].points
  const norm = (v: number) => Math.min(1, Math.max(0, Math.round(v * 10000) / 10000))
  const x = norm((e.clientX - r.left) / r.width),
    y = norm((e.clientY - r.top) / r.height)
  if (pts.length === 0 || Math.hypot(pts[pts.length - 1][0] - x, pts[pts.length - 1][1] - y) > 0.002)
    pts.push([x, y])
}
function line(stroke: Stroke) {
  return stroke.points.map(([x, y]) => x * box.value[0] + ',' + y * box.value[1]).join(' ')
}
</script>
<template>
  <div class="maskEditor">
    <div class="bar">
      <label>画笔 <input type="range" min="0.5" max="15" step=".5" v-model.number="radius" /></label>
      <label
        >缩放
        <select v-model.number="zoom">
          <option v-for="n in [100, 150, 200, 300]" :key="n" :value="n">{{ n }}%</option>
        </select></label
      >
      <button class="btn" @click="strokes.pop()" :disabled="!strokes.length"><Undo2 />撤销</button>
      <button class="icon" aria-label="清空笔迹" @click="strokes = []"><Trash2 /></button>
    </div>
    <div class="maskScroll">
      <svg
        :style="{ width: zoom + '%' }"
        :viewBox="'0 0 ' + box.join(' ')"
        @pointerdown.prevent="paint($event, true)"
        @pointermove.prevent="paint($event)"
        @lostpointercapture="drawing = undefined"
        @pointercancel="drawing = undefined"
        @pointerup="drawing = undefined"
      >
        <image :href="asset.url" :width="asset.width" :height="asset.height" />
        <g opacity="0.62" pointer-events="none">
          <template v-for="(s, i) in strokes" :key="i">
            <circle
              v-if="s.points.length === 1"
              :cx="s.points[0][0] * asset.width"
              :cy="s.points[0][1] * asset.height"
              :r="s.radius * Math.min(...box)"
              fill="#ff591d"
            />
            <polyline
              v-else
              :points="line(s)"
              fill="none"
              stroke="#ff591d"
              stroke-linecap="round"
              stroke-linejoin="round"
              :stroke-width="s.radius * Math.min(...box) * 2"
            />
          </template>
        </g>
      </svg>
    </div>
    <p class="note">用画笔完整覆盖需要消除的区域，橙色为修复范围。</p>
  </div>
</template>
<style scoped>
.maskScroll {
  overflow: auto;
  max-height: 61vh;
  background: #eee;
  border-radius: 10px;
  margin: 12px 0;
}
.maskScroll svg {
  display: block;
  touch-action: none;
  cursor: crosshair;
}
label {
  display: flex;
  align-items: center;
  gap: 8px;
  white-space: nowrap;
}
.maskEditor .bar {
  justify-content: center;
  flex-wrap: wrap;
}
</style>
