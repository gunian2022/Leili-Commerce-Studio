<script setup lang="ts">
import { computed, ref } from 'vue'
import { Star, Search, ArrowUpRight, Copy, Download, Check } from '@lucide/vue'
import { useStudio } from './store'
import { filterTools, groups, tools, icons } from './suite'
import { tile } from './cases'
import { prefix, saveBlob } from './api'
const props = defineProps<{ tool: string }>(),
  studio = useStudio()
const term = ref(''),
  group = ref('全部工具'),
  selected = ref('goods-image'),
  title = ref('邀请你一起创作'),
  favorites = ref<string[]>([])
const key = 'leili:tools:' + studio.caps?.draft_scope
try {
  const items = JSON.parse(localStorage.getItem(key) || '[]')
  if (Array.isArray(items))
    favorites.value = items.filter((id) => typeof id === 'string' && Object.hasOwn(tools, id))
} catch {
  favorites.value = []
}
function favorite(id: string) {
  favorites.value = favorites.value.includes(id)
    ? favorites.value.filter((v) => v !== id)
    : [...favorites.value, id]
  try {
    localStorage.setItem(key, JSON.stringify(favorites.value))
  } catch {
    studio.toast('无法保存到浏览器，收藏仅在本页生效')
  }
}
const matches = computed(() =>
  filterTools(term.value).filter(
    (t) =>
      group.value === '全部工具' ||
      group.value === t.group ||
      (group.value === '我的收藏' && favorites.value.includes(t.id)),
  ),
)
const url = computed(
  () => location.origin + import.meta.env.BASE_URL + tools[selected.value].path.slice(1),
)
const qr = computed(() => prefix + '/ops/invite?url=' + encodeURIComponent(url.value))
const copied = ref(false)
async function share() {
  try {
    await navigator.clipboard.writeText(url.value)
    copied.value = true
    studio.toast('已复制工作台链接')
  } catch {
    studio.toast('请手动复制下方链接')
  }
}
async function download() {
  try {
    const image = new Image()
    image.src = qr.value
    await image.decode()
    const canvas = document.createElement('canvas')
    canvas.width = 1080
    canvas.height = 1350
    const ctx = canvas.getContext('2d')!
    ctx.fillStyle = '#202124'
    ctx.fillRect(0, 0, 1080, 1350)
    ctx.fillStyle = '#ff7745'
    ctx.fillRect(0, 0, 1080, 23)
    ctx.textAlign = 'center'
    ctx.font = 'bold 52px Microsoft YaHei'
    ctx.fillText('磊励创作', 540, 155)
    ctx.fillStyle = '#fff'
    ctx.font = 'bold 76px Microsoft YaHei'
    ctx.fillText(title.value, 540, 363, 952)
    ctx.font = '40px Microsoft YaHei'
    ctx.fillText(tools[selected.value].title, 540, 464)
    ctx.imageSmoothingEnabled = false
    ctx.drawImage(image, 240, 564, 600, 600)
    ctx.fillText('扫码打开工作台', 540, 1250)
    canvas.toBlob((b) => {
      if (b) saveBlob(b, '磊励创作邀请卡.png')
    })
  } catch {
    studio.toast('暂时无法创建海报，请检查本地服务')
  }
}
const cards = [
  ['studio', 0],
  ['clothing-image-set', 6],
  ['product-scene-swap', 1],
  ['video-creation', 2],
] as const
</script>
<template>
  <section class="hubPage pageScroll">
    <div v-if="props.tool === 'home'" class="hubInner">
      <div class="row split hubLead">
        <div>
          <h1>创作工作台</h1>
          <p>从一张商品图开始，制作图片、视频和上架文案。</p>
        </div>
        <div class="row hubSearch">
          <Search /><input type="search" v-model="term" placeholder="查找工具" aria-label="首页搜索" />
        </div>
      </div>
      <div class="spotlight" v-if="!term">
        <RouterLink v-for="[id, index] in cards" :key="id" :to="tools[id].path" :style="tile(index, 1)"
          ><span>{{ tools[id].title }}<ArrowUpRight /></span
        ></RouterLink>
      </div>
      <div class="filters">
        <button
          v-for="g in ['全部工具', '我的收藏', ...groups]"
          :key="g"
          :aria-pressed="g === group"
          @click="group = g"
        >
          {{ g }}
        </button>
      </div>
      <div class="hubGrid">
        <article v-for="t in matches" :key="t.id">
          <RouterLink :to="t.path"
            ><component :is="icons[t.icon]" />
            <div>
              <b>{{ t.title }}</b>
              <p>{{ t.description }}</p>
            </div></RouterLink
          >
          <button
            :aria-label="'收藏' + t.title"
            :aria-pressed="favorites.includes(t.id)"
            @click="favorite(t.id)"
          >
            <Star />
          </button>
        </article>
      </div>
      <p v-if="!matches.length" class="empty">
        {{ group === '我的收藏' ? '点击工具旁的星标加入收藏' : '没有匹配的工具' }}
      </p>
    </div>
    <div v-else class="hubInner infoPage">
      <h1>{{ tools[props.tool].title }}</h1>
      <div v-if="props.tool === 'activity'" class="shareArea">
        <div class="sharePoster">
          <strong>磊励创作</strong>
          <h2>{{ title }}</h2>
          <b>{{ tools[selected].title }}</b><img :src="qr" alt="工作台入口二维码" />
        </div>
        <div class="flow">
          <h2>制作工作台邀请卡</h2>
          <label>邀请语<input type="text" maxlength="24" v-model="title" /></label
          ><label
            >打开的工具<select v-model="selected" @change="copied = false">
              <option
                v-for="t in filterTools('').filter((t) => t.id !== 'activity')"
                :key="t.id"
                :value="t.id"
              >
                {{ t.title }}
              </option>
            </select></label
          ><input aria-label="工作台链接" type="text" readonly :value="url" />
          <p>
            链接只含所选工具的入口。在本机模式下，链接和二维码仅能在运行工作台的设备上打开。当前版本不发放现金或积分。
          </p>
          <div class="bar">
            <button class="btn" @click="share"><Check v-if="copied" /><Copy v-else />复制链接</button
            ><button class="btn dark" @click="download"><Download />下载邀请卡</button>
          </div>
        </div>
      </div>
      <template v-else-if="props.tool === 'announcements'"
        ><h2>创作工具集已上线</h2>
        <p>增加独立的服装拍摄、图片处理、视频剪辑及多语言工具。按 Ctrl K 可搜索所有入口。</p>
        <RouterLink class="textAction" to="/create/clothing-image-set">试用服装套图 →</RouterLink>
        <h2>多平台批量生产</h2>
        <p>支持导入 CSV、XLSX 和多张商品图。可先用两款示例商品试跑图片和短视频。</p>
        <RouterLink class="textAction" to="/batches">进入批量生产 →</RouterLink></template
      >
      <template v-else-if="props.tool === 'privacy'"
        ><h2>本地存储</h2>
        <p>
          本机部署默认共用一个工作空间。本服务保留原图、视频、模型配置、创作任务和生成结果。浏览器保存部分编辑草稿、收藏及服装组合。资源移出后，原文件仍可能用于历史任务。
        </p>
        <h2>外部服务</h2>
        <p>
          选择云端模型并确认后，所选服务会收到请求所需的素材、描述和配置信息。测试连接也会发送模型凭据。请使用可信服务、限定权限并确认资料可外发。
        </p>
        <p>
          汇率查询向欧洲央行获取公开数据。邀请卡由本地生成。保存的模型密钥由服务器加密，禁止共享数据目录或直接向公众暴露本地端口。
        </p></template
      >
      <template v-else
        ><h2>素材和使用权限</h2>
        <p>
          只使用有权处理的商品、人物、品牌和音视频素材。复刻前请先确认原作许可，发布前核对价格、产品信息、平台要求与肖像授权。
        </p>
        <h2>模型调用与结果核查</h2>
        <p>
          外部服务可能按请求计费，请核对服务地址和用量，异常后先查服务记录。风险筛查结果仅展示参考库线索。当前工作空间不含外部平台发布、真实活动结算和企业登录。
        </p></template
      >
      <div class="bar foot">
        <RouterLink to="/home">返回首页</RouterLink><RouterLink to="/terms-user">使用说明</RouterLink
        ><RouterLink to="/terms-privacy">隐私说明</RouterLink>
      </div>
    </div>
  </section>
</template>
<style scoped>
.hubPage {
  background: #f6f6f7;
}
.hubInner {
  margin: 0 auto;
  max-width: 1480px;
  padding: clamp(18px, 3vw, 56px) 5% 70px;
}
.hubLead {
  flex-wrap: wrap;
  gap: 14px;
}
.hubLead h1 {
  font-size: 25px;
}
.hubLead p,
p {
  color: #676b72;
  margin-top: 5px;
}
.hubSearch {
  border-radius: 10px;
  background: white;
  border: 1px solid var(--line);
  padding: 11px 15px;
  min-width: 240px;
}
.hubSearch input {
  width: 100%;
  outline: none;
  border: none;
  background: white;
}
.hubSearch:focus-within {
  border-color: var(--accent);
}
.spotlight {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 15px;
  margin: 25px 0;
}
.spotlight a {
  position: relative;
  aspect-ratio: 1.22;
  overflow: hidden;
  border-radius: 14px;
  display: flex;
  align-items: end;
}
.spotlight span {
  padding: 30% 16px 16px;
  background: linear-gradient(transparent, #151314ac);
  width: 100%;
  font-weight: 600;
  color: #fff;
  font-size: 17px;
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.spotlight a:hover span {
  color: #ffc5a2;
}
.filters {
  display: flex;
  gap: 5px;
  flex-wrap: wrap;
  margin: 22px 0 16px;
}
.filters button {
  padding: 8px 14px;
  border-radius: 9px;
  font-size: 13px;
}
.filters button:hover {
  background: #eee;
}
.filters button[aria-pressed='true'] {
  background: #202124;
  color: white;
}
.hubGrid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(min(278px, 100%), 1fr));
  gap: 13px;
}
.hubGrid article {
  display: flex;
  border: 1px solid var(--line);
  border-radius: 12px;
  background: #fff;
  overflow: hidden;
}
.hubGrid article:hover {
  border-color: #e6bda6;
}
.hubGrid a {
  flex: 1;
  display: flex;
  align-items: center;
  gap: 13px;
  padding: 19px 0 19px 17px;
}
.hubGrid a svg {
  color: #ce4d1b;
  background: var(--tint);
  width: 39px;
  height: 39px;
  padding: 10px;
  border-radius: 11px;
}
.hubGrid p {
  font-size: 12px;
}
.hubGrid button {
  align-self: start;
  width: 40px;
  height: 42px;
  color: #a3a4aa;
}
.hubGrid button[aria-pressed='true'] svg {
  color: #d05423;
  fill: #ffbf87;
}
.infoPage {
  max-width: 930px;
  margin: 4vh auto;
  border: 1px solid var(--line);
  background: #fff;
  border-radius: 16px;
  line-height: 1.95;
}
.infoPage h2 {
  margin-top: 20px;
}
.foot {
  margin-top: 27px;
  gap: 20px;
  color: var(--deep);
}
.shareArea {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 30px;
  margin-top: 22px;
}
.sharePoster {
  text-align: center;
  overflow-wrap: anywhere;
  border-radius: 16px;
  background: #1e1e22;
  color: #fff;
  padding: 30px;
}
.sharePoster strong {
  color: #ff8857;
}
.sharePoster img {
  display: block;
  width: 65%;
  margin: 22px auto;
}
@media (max-width: 710px) {
  .spotlight {
    grid-template-columns: 1fr 1fr;
    gap: 10px;
  }
  .shareArea {
    grid-template-columns: 1fr;
  }
  .spotlight span {
    font-size: 14px;
  }
  .filters button {
    padding: 6px 9px;
  }
  .hubSearch {
    width: 100%;
  }
}
</style>
