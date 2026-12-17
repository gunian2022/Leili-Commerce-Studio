<script setup lang="ts">
import { onMounted, watch } from 'vue'
import { X, RefreshCw, FolderOpen } from '@lucide/vue'
import Shell from './Shell.vue'
import { ElDialog } from 'element-plus'
import { useRoute } from 'vue-router'
import { useStudio } from './store'
import { providePanel } from './dialogs'
import Resources from './Resources.vue'
import Brands from './Brands.vue'
import Templates from './Templates.vue'
const store = useStudio(),
  route = useRoute(),
  panel = providePanel()
onMounted(store.init)
watch(
  () => route.name,
  () => {
    panel.value = null
    store.error = ''
  },
)
</script>
<template>
  <div class="workspace">
    <div v-if="store.connection" role="alert" class="banner">
      {{ store.connection }}<button @click="store.init()"><RefreshCw />重新连接</button>
    </div>
    <Shell
      ><div v-if="store.ready" v-show="!store.restoring" style="display: contents">
        <RouterView :key="String(route.name)" /></div
    ></Shell>
    <div class="loading" v-if="!store.connection && (!store.ready || store.restoring)">
      正在恢复草稿…
    </div>
    <div class="toasts" aria-live="polite">
      <div v-if="store.notice" class="toast">{{ store.notice }}</div>
      <div v-if="store.error" class="toast fail" role="alert">
        {{ store.error
        }}<button class="icon" aria-label="关闭错误" @click="store.error = ''"><X /></button>
      </div>
    </div>
    <ElDialog
      v-if="panel === 'pool'"
      :model-value="true"
      width="920px"
      title="从资源池选择"
      @close="panel = null"
      ><Resources selecting @done="panel = null"
    /></ElDialog>
    <Brands v-if="panel === 'styles'" @close="panel = null" />
    <Templates v-if="panel === 'templates'" @close="panel = null" />
    <ElDialog
      v-if="panel === 'help'"
      :model-value="true"
      title="磊励创作使用帮助"
      width="500px"
      @close="panel = null"
    >
      <div v-if="route.name === 'models'" class="flow helpText">
        <b>添加模型</b>
        <p>
          选择与供应商匹配的协议，填写模型
          ID、基础地址和专用密钥。请勿将密钥填入配置名称或地址。自定义网关需要服务端允许该域名。
        </p>
        <b>确认服务</b>
        <p>
          「测试连接」仅查询模型。请在套图或批量生产中选择已保存的模型，先用一张图验证权限、画面和计费。更换服务时可复制配置并填写新密钥。文本、图片识别和生成请分别选用支持对应用途的模型。云视频创作与编辑使用
          Gemini 官方 v1beta 地址和 gemini-omni-1.2-flash。
        </p>
      </div>
      <div v-else-if="route.name === 'batches'" class="flow helpText">
        <b>01　导入商品</b>
        <p>
          下载 CSV 模板，按图片名或资源 ID
          填写表格，选择表格与商品图后点击「校验导入」。也可以直接载入两款示例。
        </p>
        <b>02　核对生产数量</b>
        <p>
          按平台选择图片和视频，确认图种与版本数。本地排版不调用模型。选择云端后请核对目的地址和调用量，服务商可能收费。
        </p>
        <b>03　查看交付</b>
        <p>
          提交后可在批次记录查看成品和失败原因。视频由商品原图与成图剪辑，字幕沿用表格原文。大批次需分包下载。
        </p>
      </div>
      <div v-else-if="route.name !== 'studio'" class="flow helpText">
        <b>创作工作台</b>
        <p>
          从左侧工具栏切换功能，也可按 Ctrl K
          搜索。保存原图后，可在资源池复用。套图、图片、视频和批次的成品可从创作记录查看。
        </p>
        <p>云端创作前到模型配置添加对应协议和用途的模型。发送前请核对授权、接收方和用量。</p>
        <RouterLink class="btn" to="/terms-user" @click="panel = null">查看使用说明</RouterLink>
      </div>
      <div v-else class="flow helpText">
        <b>01　准备产品图</b>
        <p>
          上传 JPG、PNG 或 WebP 图片，也可以从资源池选图。拖动图片或点左箭头调整优先级。输入 @
          引用对应图片。
        </p>
        <b>02　配置套图</b>
        <p>填写商品信息，选择品牌风格和图种。可以把当前图种、数量、比例和 A+ 设置保存为组合模板。</p>
        <b>03　生成与导出</b>
        <p>
          本地排版使用原图与固定版式合成，不会生成新的实景。配置云端模型后可选择 AI
          编辑。案例用于展示创意方向，实际输出随素材、模型和设置变化。
        </p>
        <p>当前标签页自动保留草稿，提交后可到创作记录查看和打包下载。</p>
        <button class="btn" @click="panel = 'pool'"><FolderOpen />打开资源池</button>
      </div></ElDialog
    >
  </div>
</template>
