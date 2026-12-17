<script setup lang="ts">
import { onMounted, ref } from 'vue'
import {
  ArrowUpRight,
  Check,
  Copy,
  KeyRound,
  Plug,
  Plus,
  RefreshCw,
  ShieldCheck,
  Trash2,
} from '@lucide/vue'
import { reason } from './api'
import { confirmAction } from './dialogs'
import {
  createProvider,
  deleteProvider,
  listProviders,
  testProvider,
  type ProviderInfo,
} from './modelApi'
import { useStudio } from './store'

type Kind = ProviderInfo['kind']
const presets = {
  openai: { title: 'OpenAI 兼容', url: 'https://api.openai.com/v1', model: 'gpt-image-2' },
  gemini: {
    title: 'Gemini 原生',
    url: 'https://generativelanguage.googleapis.com/v1beta',
    model: 'gemini-3.1-flash-image',
  },
}
const studio = useStudio()
const providers = ref<ProviderInfo[]>([])
const kind = ref<Kind>('openai')
const name = ref('')
const model = ref(presets.openai.model)
const baseUrl = ref(presets.openai.url)
const nameField = ref<HTMLInputElement>()
const keyField = ref<HTMLInputElement>()
const loading = ref(true)
const saving = ref(false)
const removing = ref('')
const formError = ref('')
const listError = ref('')
const tests = ref<Record<string, { state: 'pending' | 'failed' | 'succeeded'; message: string }>>({})

async function refresh() {
  loading.value = true
  listError.value = ''
  try {
    providers.value = await listProviders()
  } catch (error) {
    listError.value = reason(error)
  } finally {
    loading.value = false
  }
}
onMounted(refresh)

function clearKey() {
  if (keyField.value) keyField.value.value = ''
}
function preset(next: Kind, source?: ProviderInfo) {
  clearKey()
  formError.value = ''
  kind.value = next
  baseUrl.value = source?.base_url ?? presets[next].url
  model.value = source?.model ?? presets[next].model
  if (source) {
    name.value = ''
    nameField.value?.focus()
    studio.toast('已复制服务地址和模型 ID，请填写新名称与密钥')
  }
}
function videoPreset() {
  preset('gemini')
  model.value = 'gemini-omni-1.2-flash'
  name.value = '视频创作与编辑 · Gemini Omni'
  nameField.value?.focus()
}
async function save() {
  if (!keyField.value || saving.value) return
  formError.value = ''
  const key = keyField.value.value.trim()
  clearKey()
  if (!key || !name.value || !model.value) {
    formError.value = '请填写配置名称、模型 ID 和密钥'
    return
  }
  saving.value = true
  try {
    const provider = await createProvider({
      name: name.value,
      kind: kind.value,
      model: model.value,
      base_url: baseUrl.value,
      api_key: key,
    })
    providers.value.unshift(provider)
    name.value = ''
    studio.toast('已保存模型配置，可在列表中测试连接')
    if (listError.value) await refresh()
  } catch (error) {
    formError.value = reason(error) + '。密钥已清空，请重新填写。'
  } finally {
    saving.value = false
  }
}
async function probe(provider: ProviderInfo) {
  const id = provider.id
  tests.value[id] = { state: 'pending', message: '正在查询模型…' }
  try {
    await testProvider(id)
    tests.value[id] = { state: 'succeeded', message: '模型查询成功，尚未验证实际调用权限' }
  } catch (error) {
    tests.value[id] = { state: 'failed', message: reason(error) }
  }
}
async function remove(provider: ProviderInfo) {
  if (
    !(await confirmAction(
      '尚未读取配置的任务将无法继续。已发出的请求仍可能计费，已生成的文件会保留。',
      '删除「' + provider.name + '」？',
      '删除配置',
    ))
  )
    return
  removing.value = provider.id
  try {
    await deleteProvider(provider.id)
    providers.value = providers.value.filter((item) => item.id !== provider.id)
    delete tests.value[provider.id]
    studio.toast('已删除模型配置')
  } catch (error) {
    studio.report(error)
  } finally {
    removing.value = ''
  }
}
</script>

<template>
  <section class="library pageScroll">
    <div class="models">
      <div class="libTitle bar split">
        <div>
          <h1>模型配置</h1>
          <p>分别配置图片、视频、文本或多模态模型。请在名称中标明用途，并在对应工具内选择兼容的模型。</p>
        </div>
        <div class="bar">
          <RouterLink class="btn" to="/dispatch">生产调度与预算 <ArrowUpRight /></RouterLink>
          <RouterLink class="btn dark" :to="{ name: 'batches' }">批量生产 <ArrowUpRight /></RouterLink>
        </div>
      </div>
      <div class="modelGrid">
        <form class="card flow" autocomplete="off" @submit.prevent="save">
          <h2 class="row"><KeyRound />添加模型</h2>
          <div class="tabs" role="group" aria-label="接口类型">
            <button
              v-for="(item, k) in presets"
              :key="k"
              type="button"
              :aria-pressed="kind === k"
              :class="{ chosen: kind === k }"
              :disabled="saving"
              @click="k !== kind && preset(k)"
            >
              <Check v-if="kind === k" />{{ item.title }}
            </button>
          </div>
          <button type="button" class="textAction" :disabled="saving" @click="videoPreset">
            <Plus /> 填入 Gemini Omni 视频配置
          </button>
          <label
            >配置名称
            <input
              ref="nameField"
              v-model.trim="name"
              :disabled="saving"
              maxlength="40"
              required
              placeholder="例如，商品主图 · 海外店铺"
            />
          </label>
          <label
            >模型 ID
            <input
              v-model.trim="model"
              :disabled="saving"
              required
              maxlength="128"
              spellcheck="false"
              autocapitalize="off"
              :placeholder="presets[kind].model"
            />
          </label>
          <label
            >API 基础地址
            <input
              v-model.trim="baseUrl"
              :disabled="saving"
              required
              type="url"
              maxlength="512"
              spellcheck="false"
              autocapitalize="off"
              :placeholder="presets[kind].url"
              @input="clearKey"
            />
            <small>仅支持 HTTPS。自定义网关须由管理员加入白名单。</small>
          </label>
          <label
            >API 密钥
            <input
              ref="keyField"
              :disabled="saving"
              type="password"
              required
              maxlength="2048"
              autocomplete="new-password"
              placeholder="粘贴此服务专用的 API Key"
            />
          </label>
          <small class="row security"
            ><ShieldCheck />服务器加密保存密钥，保存后无法查看。更换服务或密钥时，请添加新配置。</small
          >
          <div v-if="formError" role="alert" class="danger">{{ formError }}</div>
          <button class="btn dark" :disabled="saving || loading || !!removing" type="submit">
            <Plus />{{ saving ? '保存中…' : '保存配置' }}
          </button>
        </form>
        <section class="card">
          <div class="row split">
            <h2>
              已添加的模型 <span v-if="!loading && !listError">{{ providers.length }}</span>
            </h2>
            <button
              class="icon"
              aria-label="刷新模型列表"
              title="刷新模型列表"
              :disabled="loading || saving || !!removing"
              @click="refresh"
            >
              <RefreshCw />
            </button>
          </div>
          <p class="note">
            测试连接只查询模型信息。实际调用时会发送所选素材、提示词或文本，服务商可能收费。
          </p>
          <div v-if="listError" role="alert" class="danger">
            {{ listError }} <button class="btn small" @click="refresh">重试</button>
          </div>
          <div v-else-if="loading" class="empty" role="status">正在加载模型…</div>
          <div v-else-if="!providers.length" class="empty">
            <Plug />
            <h3>还没有添加模型</h3>
            <small>保存配置后，可在这里测试连接。<br />本地排版无需密钥。</small>
          </div>
          <article v-for="item in providers" v-else :key="item.id">
            <div class="bar split">
              <h3>{{ item.name }}</h3>
              <span class="protocol">{{ presets[item.kind].title }}</span>
            </div>
            <p>{{ item.model }}</p>
            <small>{{ item.base_url }}</small>
            <div class="bar actions">
              <button
                class="btn small"
                :disabled="tests[item.id]?.state === 'pending' || removing === item.id"
                @click="probe(item)"
              >
                <Plug />{{ tests[item.id]?.state === 'pending' ? '测试中…' : '测试连接' }}
              </button>
              <button
                class="btn small"
                :disabled="saving || removing === item.id"
                @click="preset(item.kind, item)"
              >
                <Copy />复制配置
              </button>
              <span class="grow"></span>
              <button
                class="icon remove"
                :aria-label="'删除配置 ' + item.name"
                title="删除配置"
                :disabled="!!removing || saving || tests[item.id]?.state === 'pending'"
                @click="remove(item)"
              >
                <Trash2 />
              </button>
            </div>
            <small v-if="tests[item.id]" role="status" class="test" :class="tests[item.id].state">{{
              tests[item.id].message
            }}</small>
          </article>
        </section>
      </div>
    </div>
  </section>
</template>

<style scoped>
.models {
  max-width: 1160px;
  margin: 0 auto;
}
.modelGrid {
  display: grid;
  grid-template-columns: minmax(340px, 0.84fr) minmax(0, 1.16fr);
  gap: 22px;
  align-items: start;
}
.card {
  min-width: 0;
  padding: 23px;
  background: white;
  border: 1px solid var(--line);
  border-radius: 14px;
}
h2 {
  font-size: 17px;
}
h2 span {
  color: var(--muted);
  font-size: 14px;
  margin-left: 5px;
}
h2 svg {
  color: var(--deep);
}
.tabs {
  flex-wrap: nowrap;
  background: var(--soft);
  padding: 4px;
}
.tabs button {
  flex: 1;
}
label {
  font-size: 13px;
}
label small {
  text-align: left;
  margin-top: 6px;
}
.security {
  align-items: flex-start;
  font-size: 12px;
  line-height: 1.7;
}
.security svg {
  margin-top: 2px;
}
.empty {
  padding: 20px;
  gap: 10px;
}
.empty svg {
  color: var(--muted);
  margin-bottom: 6px;
}
.note {
  margin: 8px 0 15px;
  font-size: 13px;
}
article {
  padding: 18px 0;
  border-top: 1px solid var(--line);
  overflow-wrap: anywhere;
}
article:last-child {
  padding-bottom: 0;
}
h3 {
  font-size: 15px;
}
article p {
  margin: 6px 0 2px;
  font-size: 13px;
}
.protocol {
  font-size: 12px;
  border-radius: 6px;
  padding: 4px 9px;
  color: var(--deep);
  background: var(--tint);
}
.actions {
  margin-top: 13px;
}
.remove:hover:not(:disabled) {
  color: #b33d23;
  background: var(--tint);
}
.test {
  margin-top: 8px;
}
.test.succeeded {
  color: #1f6845;
}
.test.failed {
  color: #ac3222;
}
@media (max-width: 850px) {
  .modelGrid {
    grid-template-columns: minmax(0, 1fr);
    gap: 16px;
  }
  .card {
    padding: 17px;
  }
  .tabs button {
    padding: 8px 4px;
  }
}
</style>
