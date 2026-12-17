<script setup lang="ts">
import { computed } from 'vue'
import { Minus, Plus, LayoutGrid, Check } from '@lucide/vue'
import { useStudio } from './store'
import {
  modules,
  ratios,
  kinds,
  types,
  modes,
  changeAType,
  type Kind,
  type AType,
  type Aplus,
} from './editor'
import { usePanel, confirmAction } from './dialogs'
const panel = usePanel(),
  studio = useStudio()
const settings = computed(() => studio.draft.settings),
  a = computed(() => settings.value.aplus)
const sizes = { normal: '970 × 600', premium: '1464 × 600', mobile: '600 × 450' }
const layouts = ['智能布局', '左右分栏', '上下分栏', '局部标注']
function toggle(k: Kind) {
  const s = settings.value
  if (s.counts[k]) {
    delete s.counts[k]
    delete s.layouts[k]
  } else s.counts[k] = 1
}
function change(k: Kind, d: number) {
  settings.value.counts[k] = (settings.value.counts[k] || 1) + d
}
function shape(r: string) {
  const [w, h] = r.split(':').map(Number)
  const scale = 18 / Math.max(w, h)
  return { width: w * scale + 'px', height: h * scale + 'px' }
}
async function mode(m: Aplus['mode']) {
  if (a.value.mode === m) return
  if (
    a.value.types.length &&
    !(await confirmAction(
      '切换后将清空「' + modes[a.value.mode] + '」的 A+ 设置，其他图片设置保留。',
      '切换版式',
      '确认切换',
    ))
  )
    return
  settings.value.aplus = { mode: m, types: [], modules: [], counts: {} }
}
function changeNumber(t: AType, d: number) {
  a.value.counts[t] = (a.value.counts[t] || 1) + d
}
</script>
<template>
  <section class="section">
    <div class="row split">
      <h3>图片设置</h3>
      <button class="textAction" @click="panel = 'templates'"><LayoutGrid />应用组合模板</button>
    </div>
    <div class="typeList">
      <div v-for="(name, k) in kinds" :key="k" class="typeItem" :class="{ enabled: settings.counts[k] }">
        <div class="row split">
          <label
            ><input type="checkbox" :checked="!!settings.counts[k]" @change="toggle(k)" />{{
              name
            }}</label
          >
          <div class="step">
            <button
              :aria-label="'减少' + name"
              :disabled="(settings.counts[k] || 1) <= 1"
              @click="change(k, -1)"
            >
              <Minus /></button
            >{{ settings.counts[k] || 1
            }}<button
              :aria-label="'增加' + name"
              :disabled="!settings.counts[k] || settings.counts[k] === 4"
              @click="change(k, 1)"
            >
              <Plus />
            </button>
          </div>
        </div>
        <select
          v-if="settings.counts[k] && ['feature', 'comparison'].includes(k)"
          :aria-label="name + '模板'"
          :value="settings.layouts[k] || layouts[0]"
          @change="settings.layouts[k] = ($event.target as HTMLSelectElement).value"
        >
          <option v-for="v in layouts" :key="v">{{ v }}</option>
        </select>
        <label v-if="settings.counts[k] && k === 'size'">
          <textarea
            v-model="studio.draft.dimensions"
            maxlength="200"
            rows="2"
            placeholder="商品尺寸，例如 30 × 20 × 10 cm，支持分行填写"
            aria-label="商品尺寸"
          ></textarea
          ><small>{{ studio.draft.dimensions.length }} / 200</small></label
        >
      </div>
    </div>
    <h4>分辨率</h4>
    <div class="segments">
      <button
        v-for="q in ['1K', '2K', '4K'] as const"
        :key="q"
        :aria-pressed="settings.quality === q"
        @click="settings.quality = q"
      >
        {{ q }}
      </button>
    </div>
    <h4>生图比例</h4>
    <div class="ratioGrid">
      <button
        v-for="r in ratios"
        :key="r"
        :aria-pressed="settings.ratio === r"
        @click="settings.ratio = r"
      >
        <i :style="shape(r)"></i>{{ r }}
      </button>
    </div>
  </section>
  <section class="section">
    <h3>A+ 详情图</h3>
    <div class="segments">
      <button v-for="(name, m) in modes" :key="m" :aria-pressed="a.mode === m" @click="mode(m)">
        {{ name }}
      </button>
    </div>
    <template v-for="(name, t) in types" :key="t">
      <div
        class="row aType"
        v-if="
          t === 'normal' || (t === 'premium' && a.mode !== 'old') || (t === 'mobile' && a.mode === 'new')
        "
      >
        <label class="grow"
          ><input
            type="checkbox"
            :disabled="t === 'mobile' && !a.types.includes('premium')"
            :checked="a.types.includes(t)"
            @change="changeAType(a, t)"
          />{{ name }}{{ a.mode === 'old' ? '（裁剪版）' : '' }}</label
        >
        <small v-if="a.mode === 'new'">{{ sizes[t] }} px</small>
        <div v-else class="step">
          <button
            :aria-label="'减少' + name"
            :disabled="!a.types.includes(t) || (a.counts[t] || 1) <= 1"
            @click="changeNumber(t, -1)"
          >
            <Minus /></button
          >{{ a.counts[t] || 1
          }}<button
            :aria-label="'增加' + name"
            :disabled="!a.types.includes(t) || a.counts[t] >= 4"
            @click="changeNumber(t, 1)"
          >
            <Plus />
          </button>
        </div></div
    ></template>
    <template v-if="a.mode === 'new' && a.types.length"
      ><h4>内容模块</h4>
      <div class="moduleGrid">
        <label v-for="m in modules" :key="m"
          ><input v-model="a.modules" type="checkbox" :value="m" /><Check
            v-if="a.modules.includes(m)"
          />{{ m }}</label
        >
      </div></template
    >
  </section>
</template>
