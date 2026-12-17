# 磊励创作接入 customer-service

目标工程 `F:\Projects\customer-service`。本阶段只读核对其入口与约定，未修改主站、账号、会话、凭据或业务库。本文描述后续集成步骤。主站已有 Vue 3、Pinia 与根路由，入口见 `frontend/src/main.ts` 和 `frontend/src/router/routes`。`frontend/src/api/http.ts` 的 `requestJson` 保留非 2xx JSON。`backend/server.mjs` 有现有服务与会话边界，接入前按目标项目最新 AGENTS.md 再确认。

## 一、推荐先做同域独立子路径

1. 主站增加受功能开关和员工权限约束的导航，打开 `/studio/create/product-image-set`。独立 HTML 入口避免工作台样式重置影响现有客服和 ERP 界面。产品文案保持“磊励创作”。
2. 在本工程根目录使用独立输出目录构建测试版本，避免覆盖本地启动器默认 `dist`。

~~~powershell
$env:LEILI_WEB_BASE='/studio/'
try {
  Push-Location frontend
  ./node_modules/.bin/vue-tsc.cmd --noEmit
  if ($LASTEXITCODE) { throw '前端类型检查失败' }
  ./node_modules/.bin/vite.cmd build --outDir ../.runtime/studio-dist
  if ($LASTEXITCODE) { throw '子路径构建失败' }
} finally {
  Pop-Location
  Remove-Item Env:LEILI_WEB_BASE -ErrorAction SilentlyContinue
}
~~~

3. 将构建目录部署到同源的 `/studio/`，静态资源保留该前缀。只对 `/studio/create/product-image-set`、`/studio/resources`、`/studio/my-creations`、`/studio/models`、`/studio/batches` 等已知前端路由做 `/studio/index.html` 回退。API、失败的文件请求及客服主站其他地址不得落入该回退。
4. 网关把 `/api/media/v1/*` 交给主站鉴权层，校验会话与权限，再转给独立媒体 API，原样保留路径、内容类型、HTTP 状态、`Idempotency-Key` 和二进制流。图片标签和 ZIP 都依赖同源登录态，不能只在 JSON 请求拦截器里添加身份。不要透传浏览器提供的用户或租户头。上传入口需容纳 10 MiB 文件与 multipart 开销。
5. 若后期选择同一 Vue 实例，先把 `frontend/src/style.css` 的 `:root`、`body`、通用元素和弹窗样式限制到工作台容器，处理挂到 body 的对话框。把 `routes.ts` 的业务路由挂为子路由并给名称加前缀，同步调整跳转，复用主站 Pinia 和 router，保留 `App.vue` 中的对话框和初始化逻辑。不要再次调用 `createApp` 或注册本项目的全局兜底路由。

## 二、服务端登录边界

**上线前必须替换本地身份依赖。** 单机模式把允许的回环请求映射为同一个 `local` 账户。即使 API 只监听 127.0.0.1，前置代理也可能让所有人共享此身份。禁止直接将本地启动器反代给多名用户。

建议由主站提供内部会话校验，或在主站完成会话校验后为内部请求签发短时凭证。这里没有假设主站已有 JWT。若使用签名凭证，双方须约定签发方、受众、到期时间、重放处理、密钥轮换和租户标识；媒体进程只允许可信网关访问。对媒体上传、生成、帮写、删除、下载等分别授权，Cookie 写操作沿用主站 CSRF 机制。接入失败必须拒绝访问，不能退回单机模式。

以下为**装配示意**。`verify_media_session` 和 `principal` 由未来的客服鉴权适配器提供，尚无可直接运行的主站调用。

~~~python
from fastapi import HTTPException, Request
from app.main import create_app
from app.auth import account

app = create_app()

async def verified_account(request: Request) -> str:
    principal = await verify_media_session(request)
    if principal is None:
        raise HTTPException(401, "请重新登录")
    if not principal.may_use_media(request.method, request.url.path):
        raise HTTPException(403, "缺少创作权限")
    return principal.media_owner_key

app.dependency_overrides[account] = verified_account
~~~

- `media_owner_key` 为服务端分配的稳定、不重用、1–128 字符的租户与员工组合标识。当前表按 owner 隔离。同租户多人共享资源、团队角色与审计需要另设策略和权限表。不要把员工姓名、手机或品牌名称用作主键。
- `/capabilities` 返回 `draft_scope` 作为浏览器缓存分区标识。它不具有授权能力。客户端确认工作空间后才读取对应的 `sessionStorage`。主站登出、切账号、切租户时须销毁旧页面或强制重新加载，清除本源 `leili:v2:` 前缀草稿和待提交记录，避免共享设备残留。服务端始终独立校验素材、预设、计划、成品和 ZIP 所有权。
- 保留 `frontend/src/api.ts` 的二进制下载、超时、JSON 错误和幂等逻辑。若统一使用主站 `requestJson`，单独保留 multipart、原图链接与 ZIP 的处理。不要自动重放可能付费的云端请求。

## 三、部署与回退

当前工作空间从空库启动。若计划导入早期试验库，先在副本上用当前 `Create` 校验所有历史配置，尤其是对比图缺少产品信息、`@图٢` 等非半角或全角的编号。当前详情和列表会重新验证配置，不兼容的数据可能导致该页读取失败。确保编号仍对应原图后再迁移，无法确认的记录应隔离核查。

| 环节 | 验收及回退 |
| --- | --- |
| 存储 | 为媒体服务建独立 PostgreSQL 库和私有文件卷。API、Worker 路径一致，打包时保留 `examples/profiles.json`。先用合成素材测试。无现成业务表变更，正式升级前补结构迁移和恢复演练 |
| 任务 | 小流量先使用进程内套图和批量队列。接 Redis 时单独隔离 broker，先验证启动、崩溃恢复、重复投递与限流，再扩 Worker。多机须先部署共享存储或实现对象存储适配 |
| 权限 | A 上传后，B 读取元数据、原图、更新模板、套用资产、查计划、下单及下载混合 ZIP 都应被拒。模拟过期会话、伪造身份头、失效凭证、关停账号及同标签账号切换 |
| 灰度 | 先限定测试员工和合成数据，验证页面刷新、路由回退、二进制附件、超时重试、无权限与跨域行为。再开真实商品和云端，先配预算、配额、审核、保留期与删除机制 |
| 回退 | 关主站入口和新任务，保留查询与下载。等待在途任务或人工核对云端状态，停调度和 Worker，恢复上版静态包及网关路由。保留媒体库、私有文件和审计记录，避免重新建单 |

只有完成联调、权限验收、限额与容量测试后才适合多人生产。二期已支持本地批量交付，主站仍需单独控制权限与灰度范围。

## 四、二期接入检查

- 代理须保留批次详情的查询参数、视频请求的 `Range` 和响应的 `206`、`Content-Range`、`Accept-Ranges` 及 `Content-Disposition`。对媒体、压缩包和模型配置禁用跨账户共享缓存。日志应屏蔽请求正文、凭据、内部令牌和多媒体内容。
- 为模型配置增删、模型探测、表格导入、预检、批次下单、暂停、恢复、取消和交付物访问逐项授权。批次下单按账户和计划去重。审批时核对计划指纹和最大调用数，服务器限额应在下单时原子预留。当前只确认次数，不含金额预算或企业审批。
- API 和工作进程要使用相同私有存储、模型主密钥、可信域名清单及可用字体。将 `MEDIA_PROVIDER_KEY` 放入受控密钥服务。创建、查询、删除模型及故障处理见[模型配置](AI模型配置.md)。
- 按[批量生产与接口](二期批量生产与接口.md)执行双账户及断电演练。下线时先关闭新提交与恢复入口，核对所有运行中及暂停批次，再关闭进程。回退后不得把未核对的付费任务重新投递。

## 五、全站工作台接入补充

1. 当前工作台入口推荐 `/studio/home`。部署脚本读取 `frontend/src/catalog.json` 中 46 个 `path`，逐条拼接 `/studio` 注册 HTML 回退，覆盖公告、条款、运营和工具深链接。构建产物内的 `mark.svg`、`collection.png`、`showcase.png`、`fashion.png` 随静态目录一并发布。独立启动器还会从工程目录读取 catalog 及 `examples/profiles.json`。
2. 将 `/api/media/v1/visual`、`/films`、`/intel`、`/ops` 及各自子路径纳入同一身份校验。按账户隔离原片、图片成品、转存、工单、竞品快照、聊天历史、初筛报告和下载。跨域或共享缓存不能绕开授权。网关需保留多个同名的 `ids` 查询参数，供图片多选导出使用。
3. 上传限制按路由设定。仅 `POST /api/media/v1/films/upload` 允许 101 MiB 请求体，包含最大 100 MiB 视频和 multipart 开销。其余请求上限为 10 MiB 加 256 KiB。转发时保留正确的 Content-Length，并对文件体、图片像素、并发转码、请求数量和租户磁盘容量分别限额。下载支持 Range 和流式 ZIP。
4. 云端图片、视频、OCR 和文案权限分别控制。计费前校验实际目标配置及预算，不能只依赖前端确认框。代理与监控不采集密钥、上传文件、原始提示词、商品资料、风控词表和工单内容。文案与 OCR 为同步请求，配置网关超时时应考虑供应商耗时。长视频提交后轮询任务，超时不得自动重放付费请求。
5. 图片成品转存时，资源池与原任务可以共享同一个不可变 PNG。删除素材当前只在资源池隐藏。若实现物理清理，须检查所有原任务、视频、批次与素材记录的引用。大于 10 MiB 的成品转存时使用单独的白底 JPEG 副本。
6. 现有「我的工单」只在工作空间保存并可导出，不会向主站发送消息。未来同步时以工单 ID 去重，记录外部工单 ID 和状态映射。接入主站账号后应在注销或切换租户时销毁页面实例并清空上一账户的临时状态。不要直接将当前本地服务开放到公网。

## 第四阶段接入

注册 `/studio/dispatch`，代理 `/api/media/v1/dispatch` 和 `/dispatch/estimate`，保留 `Idempotency-Key` 与 `X-Dispatch-Revision`。读取策略与写入策略必须绑定当前登录主体，主站侧另行授予修改预算、配置密钥与选择外发目标的权限。请勿信任前端提交的账户名称。云端生成流量不经主站浏览器代理中转。

发布前先迁移四张调度表，统一执行器的数据库、文件路径、密钥和模型域名白名单。测试低额度限流、并发修改策略、失败后恢复与同一账号跨进程预算。详见[调度与成本](第四阶段生产调度与成本控制.md)和[并发调度](批量并发调度.md)。本次仅验证独立工程及子目录构建，未修改客服主站。
