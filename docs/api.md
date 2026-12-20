# 接口、菜单与权限

模块 0～5 已在隔离环境验收，模块 6、7 已实现。商品操作切换前后的差异见[商品状态流转](#商品状态流转)。字段与约束见 [数据模型](schema.md)，验证步骤见 [进度清单](progress.md)。业务接口统一使用 `settings.API_V1_STR`，默认前缀为 `/api/v1`，下表省略此前缀。

模块 8、9 已通过第五轮独立验收。接口见[客服接口与权限矩阵](#客服接口与权限矩阵)和[看板接口与权限矩阵](#看板接口与权限矩阵)。[模块 10 · 全局审计日志](#模块-10--全局审计日志)为待确认设计。

## 模板现状

下表保留改造前的模板行为，供迁移时对照。

| 位置 | 当前行为 | 目标设计 |
| --- | --- | --- |
| [models.py](../backend/app/models.py) | `UserBase.is_superuser` 随 `UserPublic` 返回，`UserUpdate` 可写该布尔值 | 统一改为 `role`，仅管理员建号和管理他人时可赋值 |
| [deps.py](../backend/app/api/deps.py) | `get_current_user` 解码 JWT，按 `sub` 查库并校验 `is_active`。`get_current_active_superuser` 再检查布尔值 | 保留 `SessionDep`、`CurrentUser`，在其上定义 `get_current_active_admin`，检查 `role == "admin"` |
| [users.py](../backend/app/api/routes/users.py) | 列表、创建、按 ID 修改和删除依赖超管。按 ID 查询允许本人或超管。`/me` 允许自助管理，超管不能自删。`/signup` 匿名开放 | 管理接口改用 `Depends(get_current_active_admin)`，同步替换函数内的本人及角色判断，移除公开注册 |
| [items.py](../backend/app/api/routes/items.py)、[login.py](../backend/app/api/routes/login.py)、[utils.py](../backend/app/api/routes/utils.py) | 个人条目直接检查布尔值，密码恢复邮件预览和测试邮件依赖超管 | 逐处改用新角色，保留原数据范围及管理员限制 |
| [AppSidebar.tsx](../frontend/src/components/Sidebar/AppSidebar.tsx)、[User.tsx](../frontend/src/components/Sidebar/User.tsx) | 主菜单固定 Dashboard、Items，超管追加 Admin。用户菜单含 User Settings 和退出 | 主菜单追加商品库，Admin 只对 `admin` 可见，设置按角色显示操作 |
| [_layout.tsx](../frontend/src/routes/_layout.tsx)、[admin.tsx](../frontend/src/routes/_layout/admin.tsx)、[useAuth.ts](../frontend/src/hooks/useAuth.ts) | 布局只看本地令牌是否存在。`useAuth` 缓存 `readUserMe()`，管理页 `beforeLoad` 再请求本人并检查 `is_superuser` | 沿用 `GET /users/me` 的 `role` 驱动菜单和路由守卫，后端逐请求鉴权 |

登录仍通过 OAuth2 表单换取令牌，沿用 [现有 JWT](../backend/app/core/security.py) 的 `sub` 和 `exp`。权限以本次查库的角色为准，角色变更或停用在下一次请求生效。前端缓存、请求体及客户端保存的角色均不能授予权限。

## 模块 0 · 角色与安全收口

### 关闭公开注册

1. 移除 **`POST /api/v1/users/signup`** 的 `register_user` 路由和无引用的 `UserRegister`。匿名、管理员和运营均不能通过旧地址建号。移除后 OpenAPI 无此操作，实测应为 404 或 405，用户数不变。`/users/{user_id}` 仍可能匹配路径并产生 405。
2. 移除 [登录页](../frontend/src/routes/login.tsx) 的注册链接、原注册页 `frontend/src/routes/signup.tsx` 及 `useAuth.signUpMutation`。重建路由树和 OpenAPI 客户端，直接访问 `/signup` 不再显示注册表单。保留登录、找回和重置密码。
3. 初始管理员由启动流程创建。生产环境后续建号统一走管理员的 `POST /users/`。另有 [开发专用建号接口](../backend/app/api/routes/private.py) `POST /private/users/`，当前仅 [FASTAPI_ENV 为 development 时挂载](../backend/app/api/main.py)。限隔离开发测试环境使用，只能创建 `operator`。生产部署须验证路由和 OpenAPI 均无此入口。

### 用户及模板接口权限矩阵

以下权限适用于启用账号。公开接口无需登录，其余均要求 Bearer 令牌。商品接口另见下表。

| 方法与路径 | admin 管理员 | operator 运营 |
| --- | --- | --- |
| `POST /login/access-token`、`POST /password-recovery/{email}`、`POST /reset-password/`、`GET /utils/health-check/` | 公开，重置须有效重置令牌 | 同左 |
| `POST /users/signup` | 已移除 | 已移除 |
| `POST /login/test-token`、`GET /users/me` | 本人，返回含 `role` 的 `UserPublic` | 同左 |
| `PATCH /users/me`、`PATCH /users/me/password` | 本人资料、密码 | 同左 |
| `DELETE /users/me` | 禁止 | 允许自删，沿用模板 |
| `GET /users/`、`POST /users/` | 查看用户列表、创建账号并指定角色 | 禁止 |
| `GET /users/{user_id}` | 任意用户 | 仅本人 |
| `PATCH /users/{user_id}`、`DELETE /users/{user_id}` | 仅管理他人，可改角色、启停或删除 | 禁止 |
| `POST /password-recovery-html-content/{email}`、`POST /utils/test-email/` | 允许 | 禁止 |
| `GET /items/`、`GET /items/{id}`、`PUT /items/{id}`、`DELETE /items/{id}` | 全部个人条目 | 仅自己拥有的条目 |
| `POST /items/` | 以本人为所有者创建 | 同左 |

### 账号保护与错误处理

- 个人资料只能改 `email`、`full_name`。自助接口提交 `role`、`is_superuser`、`is_active` 等越界字段返回 422，数据库不变。管理员也通过 `/users/me` 修改本人资料。管理接口禁止针对自身的改删，返回 403。涉及停用、降级、删除的事务须防止并发操作移除最后一名启用的管理员，冲突返回 409。
- 延续模板错误语义。缺少令牌返回 401，无效令牌或角色不足返回 403，令牌关联账号不存在返回 404，账号停用返回 400。[前端全局处理](../frontend/src/lib/session.ts)在业务接口返回 403 后复核当前用户，身份仍有效则提示无权限并更新菜单，身份失效才返回登录页。复核请求本身不得递归重试。

### 菜单与页面权限矩阵

| 入口 | admin 管理员 | operator 运营 |
| --- | --- | --- |
| 经营数据看板 `/`（模块 9）、Items `/items` | 可见、可访问 | 可见、可访问，条目仅本人 |
| Admin `/admin` | 可见，管理账号与角色 | 隐藏，直接访问重定向至 `/` |
| 商品库 `/products`（模块 1 新增） | 查看、录入、编辑、审核、上下架、删除 | 查看、录入、编辑、上下架，隐藏审核和删除 |
| 人工审核 `/reviews`（模块 4） | 查看队列、预警与历史，决定通过或驳回 | 查看队列、预警与历史，从商品库修改并重提，隐藏决策按钮 |
| 自动上架 `/listing`（模块 5） | 查看任务和日志、发起上架、重试 | 查看任务和日志、发起上架、重试 |
| RPA 自动化 `/rpa`（模块 6） | 创建、查看、重试任务，下载报表，管理 RPA Token | 创建、查看、重试任务，下载报表；不能管理 Token |
| 库存 `/inventory`（模块 7） | 查看库存、流水和告警，入库、盘点、设置阈值、确认告警 | 查看库存、流水和告警，入库、盘点、确认告警；不能设置阈值 |
| 订单 `/orders`（模块 7） | 创建、查看、推进、取消订单 | 创建、查看、推进、取消订单 |
| 智能客服 `/support`、知识库 `/support/documents`（模块 8） | 本人会话与提问，管理知识文档 | 本人会话与提问，只读知识文档 |
| [审计日志](#审计日志页面) `/audit-logs`（模块 10 设计） | 可见，查询、详情和导出 | 隐藏，直访回 `/`，接口均为 403 |
| User Settings `/settings` | 个人资料、改密，隐藏自删 | 个人资料、改密、自删 |
| 退出、外观设置 | 可用 | 可用 |
| 注册 `/signup` | 无入口、无表单 | 无入口、无表单 |

- 管理页的 [新增](../frontend/src/components/Admin/AddUser.tsx)、[编辑](../frontend/src/components/Admin/EditUser.tsx) 和 [角色列](../frontend/src/components/Admin/columns.tsx) 改用两种角色及中文标签，新建默认运营。保留隐藏本人管理操作的逻辑。
- 新增用户及 [改密](../frontend/src/components/UserSettings/ChangePassword.tsx) 表单目前直接提交完整表单值，需与编辑用户一致，排除仅用于前端校验的 `confirm_password` 字段。
- [设置页](../frontend/src/routes/_layout/settings.tsx) 目前对三个标签执行 `slice(0, 3)` 仍会显示全部，需按角色明确过滤自删入口。退出或切换账号时清理当前用户及受限数据缓存。

## 模块 1 · 商品库

两种角色共享商品资料（含成本）。**仅管理员可审核和删除商品。** 运营可维护资料并对已审核的商品执行上下架。两种角色都受同一套状态规则约束。

按 [Items 路由](../backend/app/api/routes/items.py) 的组织方式新增 `backend/app/api/routes/products.py`，定义 `APIRouter(prefix="/products", tags=["products"])`，在 [api/main.py](../backend/app/api/main.py) 注册。[app/main.py](../backend/app/main.py) 统一添加版本前缀，并按首个 tag 和函数名生成操作 ID。复用 `SessionDep`、`CurrentUser` 及管理员依赖。

### 商品接口权限矩阵

| 方法与路径 | 请求和成功响应 | admin | operator |
| --- | --- | --- | --- |
| `GET /products/` | 查询参数 → `ProductsPublic` | 全库 | 全库 |
| `GET /products/{id}` | UUID → `ProductPublic` | 允许 | 允许 |
| `POST /products/` | `ProductCreate` → `ProductPublic` | 创建待审核商品 | 同左 |
| `POST /products/generate-image` | `ProductImageRequest` → `ProductImageResponse` | 生成主图 | 同左 |
| `PUT /products/{id}` | `ProductUpdate` → `ProductPublic` | 非上架状态可编辑，受上架任务限制 | 同左 |
| `PATCH /products/{id}/status` | `ProductStatusUpdate` → `ProductPublic` | 模块 4 起仅手动上架、下架 | 同左 |
| `DELETE /products/{id}` | UUID → `Message` | 仅非上架状态可物理删除，受上架任务限制 | 禁止 |

沿用模板成功响应 200。创建及编辑只接收 `name`、`category`、`image_url`、`cost_price`、`sale_price`、`source_platform`。新建除主图外均必填。编辑沿用 `PUT /items/{id}` 的部分更新方式，使用 `model_dump(exclude_unset=True)` 和 `sqlmodel_update`。省略表示保留，仅 `image_url` 可显式传 `null` 清空。拒绝空更新体及越界字段，包括 `id`、`status`、创建或更新时间。金额在前端按十进制字符串传输，响应按 `Decimal` 输出字符串，时间为带时区的 ISO 8601。

例如，运营向 `POST /api/v1/products/` 提交以下内容，服务端返回完整商品，含生成的 UUID、两个时间字段及 `status="pending_review"`。

```json
{
  "name": "白瓷马克杯",
  "category": "杯具",
  "image_url": null,
  "cost_price": "12.50",
  "sale_price": "29.90",
  "source_platform": "1688"
}
```

### 搜索、筛选与分页

| 参数 | 规则 |
| --- | --- |
| `q` | 可选，按名称做大小写不敏感的子串搜索，去首尾空白，空白视为未传，最长 255 字符。`%`、`_` 作为普通字符 |
| `category`、`source_platform` | 可选，去首尾空白后精确匹配，长度同字段限制 |
| `status` | 可选，精确匹配商品状态，模块 4 起支持第五种状态 `rejected` |
| `skip`、`limit` | 偏移量默认 0 且非负，每页默认 100，范围 1–100 |

所有条件按 AND 组合。用相同条件分别查询页数据和分页前的总数 `count`，按 `created_at DESC, id DESC` 稳定排序后执行 `offset(skip).limit(limit)`。无匹配时返回 `{"data":[],"count":0}`，翻过末页则 `data` 为空且保留真实总数。

例如 `GET /api/v1/products/?q=马克杯&category=杯具&source_platform=1688&status=pending_review&skip=0&limit=20` 返回符合上述条件的前 20 条和匹配总数。前端将筛选条件和分页参数放入 TanStack Query 的查询键，条件变化时重置 `skip`。以服务端 `count` 翻页，避免像示例 Items 页一样只在首批 100 条上做本地分页。

### 商品状态流转

**模块 0～3 已验收的规则**允许管理员用 `PATCH /products/{id}/status` 将新商品从 `pending_review` 改为 `approved`。两角色可上架、下架，并可将资料未改的 `delisted` 直接重新上架。已通过或已下架商品实际修改资料后回到待审核。

**模块 4 起采用下表**，自动上架部分在模块 5 启用。只有 `approved` 可以发起手动上架、自动上架或重试。取消 `delisted → listed` 捷径，下架后可原样送审。商品详情、列表、创建、编辑、导入和状态响应的 `ProductPublic` 增加只读正整数 `version`，用于识别过期操作。

| 当前状态 | 操作 | 结果状态 | 可执行角色 |
| --- | --- | --- | --- |
| 新建或候选首次导入 | 自动入队 | `pending_review` 待审核 | admin、operator |
| `pending_review` | 编辑，刷新队列中的版本 | `pending_review` | admin、operator |
| `pending_review` | 专用审核接口通过或驳回 | `approved` 已通过或 `rejected` 已驳回 | 仅 admin |
| `rejected` | `PUT` 保存修改，保留上次驳回原因 | `rejected` | admin、operator |
| `rejected` 已修改或 `delisted` 未改 | 显式提交审核 | `pending_review` | admin、operator |
| `approved` 或 `delisted` | `PUT` 实际改变任一业务字段 | `pending_review` | admin、operator |
| `approved` | 手动上架，或 worker 确认自动上架成功 | `listed` 已上架 | admin、operator 发起 |
| `listed` | 下架 | `delisted` 已下架 | admin、operator |

- `PATCH /products/{id}/status` 只接收目标状态。`{"status":"listed"}` 表示手动登记已上架，`{"status":"delisted"}` 表示登记下架，均返回 200 和更新后的商品。前者不调平台。旧入口提交 `approved` 或 `rejected` 时 operator 返回 403，admin 返回 409 并提示改用审核接口。直设 `pending_review`、重复及跳步均为 409，非法枚举为 422。
- 资料无实质变化时保留原状态、版本及时间。`listed` 禁止编辑、删除。模块 5 有排队、执行中或外部结果待确认的任务时，手动上架、编辑、删除及另建任务均返回 409，详见[上架并发与恢复](schema.md#上架并发与恢复)。运营删除始终返回 403。
- 所有写入口在事务中锁商品行并复核最新状态。资料、状态、版本、`updated_at` 与关联写入一起提交或回滚。前端按角色及状态显示操作，遇到 409 刷新详情及列表。

## 模块 1.5 · 后台 AI 生成商品图

已登录且启用的管理员和运营均可调用 `POST /api/v1/products/generate-image`。请求使用 Bearer 令牌，JSON 只接收以下三个字段。名称和类目去除首尾空白后必填，分别限 255 和 100 个字符。补充描述可省略或为 `null`，最长 1000 个字符。

```json
{
  "name": "白瓷马克杯",
  "category": "杯具",
  "description": "白釉、木柄，浅灰背景，柔和侧光"
}
```

后端向 Gemini 中转服务请求 1:1 商品图，校验返回的 PNG、JPEG 或 WebP 数据，转换为最长边不超过 1600 像素的 WebP。成功返回 200，`image_url` 使用当前请求的协议和主机。以下为本机响应示例。

```json
{
  "image_url": "http://localhost:8000/media/products/9fa35491-2aed-41f8-b19d-92a5291eeda5.webp"
}
```

- `GET /media/products/{image_id}.webp` 可直接预览，无需令牌，不含 API 前缀。文件名使用随机 UUID，不存在的图片返回 404。共享环境请从所有用户都能访问的域名调用生图接口，反向代理应正确转发主机名和协议。
- 生图不创建或修改商品。弹窗回填主图并刷新预览，补充描述不会写入商品。点击「保存」后才提交 `image_url`，实际换图仍遵循[复审规则](#商品状态流转)。失败时保留原图。取消编辑或替换主图不会删除已生成的文件。
- 在根目录 `.env` 设置 `GEMINI_API_BASE_URL`（HTTPS 中转地址，不含 `/v1beta/models/...`）、`GEMINI_API_KEY`、`GEMINI_IMAGE_MODEL`（模型名称）。三项只传给后端，允许留空启动。密钥仅通过 `x-goog-api-key` 请求头发送，上游错误正文不会透传。连接超时为 10 秒，读取超时为 180 秒。
- 文件保存在 `backend/data/product-images/`，Docker 使用命名卷 `product-images` 挂载到 `/app/backend/data/product-images`。重建容器保留图片，备份时需单独备份该卷。

鉴权错误沿用[账号规则](#账号保护与错误处理)。其余错误通过 `detail` 返回。

| HTTP 状态 | 原因 |
| --- | --- |
| 422 | 名称、类目或补充描述不符合要求，或携带了额外字段 |
| 500 | 生成的图片无法保存到磁盘 |
| 502 | 上游连接失败、返回非成功状态或未提供有效图片 |
| 503 | 生图配置缺失或地址不符合要求 |
| 504 | 等待上游超时 |

## 模块 2、3 的公共接口约定

- 两个模块均需启用账号及 Bearer 令牌，沿用[账号错误处理](#账号保护与错误处理)。允许双方的接口使用 `CurrentUser`，管理员专属接口使用 `get_current_active_admin`。页面按角色隐藏操作，后端逐请求鉴权。任务、候选、比价和脱敏日志为团队共享数据。
- 路径中的 ID 均为 UUID。时间使用 UTC ISO 8601，金额和百分数为十进制字符串。除特别说明外成功返回 200。列表沿用[商品分页](#搜索筛选与分页)的 `skip`、`limit`、AND 筛选、`{data, count}` 和默认排序。未声明的写入字段、空 PATCH、非法枚举或参数返回 422。无请求体的操作不接收业务字段。
- 手动选品和刷新比价均返回 **202**，响应含 `run_id` 和 `status="queued"`，表示已持久化。客户端按 ID 轮询，`queued` → `running` → `succeeded` 或 `failed`，比价还可能 `partial`。终态停止轮询并刷新列表或汇总。定时执行由服务端发起，客户端不能指定触发类型、执行人、计数或结果。
- 无权限返回 403，资源不存在或子资源不属于路径中的商品返回 404，状态冲突返回 409，例如 `{"detail":"该任务已有未结束的执行"}`。已受理的上游错误通过执行记录的 `error` 返回，保留可操作的原因，不返回密钥、请求头或上游原文。

## 模块 2 · 自动选品

### 选品接口与权限

| 方法与路径 | 输入与成功响应 | admin | operator |
| --- | --- | --- | --- |
| `GET /selection/tasks/` | 可按 `enabled`、`provider` 筛选 → 任务列表 | 查看 | 查看 |
| `POST /selection/tasks/` | 任务配置 → 完整任务 | 创建 | 禁止 |
| `PATCH /selection/tasks/{task_id}` | 部分配置 → 完整任务 | 编辑、启停 | 禁止 |
| `POST /selection/tasks/{task_id}/runs` | 无请求体 → 202，执行 ID | 手动触发 | 手动触发 |
| `GET /selection/runs/` | 可按 `task_id`、`trigger`、`status` 筛选 → 执行日志列表 | 查看 | 查看 |
| `GET /selection/runs/{run_id}` | 无请求体 → 单次执行日志 | 查看 | 查看 |
| `GET /selection/candidates/` | 筛选及分页 → 候选列表 | 查看 | 查看 |
| `POST /selection/candidates/{candidate_id}/import` | 无请求体 → `ProductPublic` | 导入 | 导入 |

### 选品数据源

内部采集器统一实现 `fetch_hot(category, limit) -> list[HotItem]`，按热销度从高到低返回至多 `limit` 条。由任务的 `provider` 选择注册的实现。平台代码首批支持 `taobao`、`pinduoduo`、`jd`、`1688`，采集器负责把平台别名映射到统一代码。外部商品标识 `external_id` 可空，最多 128 字符。其余六个业务字段按 `ProductCreate` 校验，商品标题映射为 `name`。缺失成本或售价不得以 0 补齐。

| 实现 | 调用与失败约定 |
| --- | --- |
| `mock` | 本地默认，读取固定有序样本，先按类目精确筛选再截取。无需网络、凭证或随机数。测试可替换样本和时钟、注入超时。 |
| `real` | 由后端适配已授权数据源。首个 HTTP 适配器向配置的 HTTPS 服务发起 `GET /hot-products?category=杯具&limit=20`，类目为空时省略。响应为下列 `{data}`，适配器提取数组。 |

采集服务地址与凭证仅在服务端配置，任务请求不接受任意 URL 或密钥。单次请求超时 10 秒。缺少配置、超时、非成功响应、超量或外层格式错误均将本次执行标为失败，不切换为模拟数据。单条无效计入 `invalid_count` 并继续，全无效时失败。演示使用隔离库，避免模拟商品参与业务库去重。

以下同时作为本地「杯具」样本和 HTTP 适配器的响应示例。两条记录同名同类目，空候选库首次抓取新增一条、跳过一条。

```json
{
  "data": [
    {"source_platform":"1688","external_id":"cup-001","name":"白瓷马克杯","category":"杯具","image_url":null,"cost_price":"12.50","sale_price":"29.90"},
    {"source_platform":"jd","external_id":"jd-002","name":" 白瓷马克杯 ","category":"杯具","image_url":null,"cost_price":"13.00","sale_price":"30.00"}
  ]
}
```

### 配置与执行示例

管理员向 `POST /api/v1/selection/tasks/` 提交配置。仅 `name` 必填，去首尾空白后 1–100 字符。`provider`、`fetch_limit`、`enabled` 默认值如下。`category` 可空，非空时 1–100 字符。`fetch_limit` 为 1–100。省略或清空 `interval_minutes` 时仅手动，设为 1–10080 的整数时同时支持定时。

```json
{
  "name": "杯具热销榜",
  "provider": "mock",
  "category": "杯具",
  "fetch_limit": 20,
  "enabled": true,
  "interval_minutes": 60
}
```

返回 200，任务列表也使用同一对象。

```json
{
  "id": "11111111-1111-4111-8111-111111111111",
  "name": "杯具热销榜",
  "provider": "mock",
  "category": "杯具",
  "fetch_limit": 20,
  "enabled": true,
  "interval_minutes": 60,
  "next_run_at": "2026-12-20T09:00:00Z",
  "created_by": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
  "created_at": "2026-12-20T08:00:00Z",
  "updated_at": "2026-12-20T08:00:00Z"
}
```

`PATCH /selection/tasks/{task_id}` 仅接收上述六个配置字段，省略保留，仅类目与间隔可传 `null`。如 `{"enabled":false}` 停用后 `next_run_at` 为 `null`。停用或已有在途执行时手动触发返回 409。手动执行不改变下次定时时间，已提交的执行使用提交时配置。定时调度与漏跑处理见[执行记录](schema.md#选品任务与执行记录)。

运营调用 `POST /api/v1/selection/tasks/11111111-1111-4111-8111-111111111111/runs`，无请求体，返回 202。

```json
{"run_id":"22222222-2222-4222-8222-222222222222","status":"queued"}
```

`GET /api/v1/selection/runs/22222222-2222-4222-8222-222222222222` 完成后返回如下对象。定时执行时 `trigger` 为 `scheduled`、`requested_by` 为空、`scheduled_for` 为原定触发时间。尚未发生的时间点为 `null`。

```json
{
  "id": "22222222-2222-4222-8222-222222222222",
  "task_id": "11111111-1111-4111-8111-111111111111",
  "trigger": "manual",
  "requested_by": "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
  "scheduled_for": null,
  "provider": "mock",
  "category": "杯具",
  "fetch_limit": 20,
  "status": "succeeded",
  "created_at": "2026-12-20T08:05:00Z",
  "started_at": "2026-12-20T08:05:01Z",
  "finished_at": "2026-12-20T08:05:02Z",
  "fetched_count": 2,
  "inserted_count": 1,
  "duplicate_count": 1,
  "invalid_count": 0,
  "error": null
}
```

### 查询与一键导入示例

`GET /api/v1/selection/candidates/?category=杯具&imported=false&skip=0&limit=20` 返回未导入候选。`q`、`category`、`source_platform` 与商品库筛选规则相同。`imported` 为可选布尔值，省略时返回全部。可按 `task_id`、`first_run_id` 筛选首次收录的任务及批次。重复抓取不会把候选划到新批次。

```json
{
  "data": [{
    "id": "33333333-3333-4333-8333-333333333333",
    "first_run_id": "22222222-2222-4222-8222-222222222222",
    "source_platform": "1688",
    "external_id": "cup-001",
    "name": "白瓷马克杯",
    "category": "杯具",
    "image_url": null,
    "cost_price": "12.50",
    "sale_price": "29.90",
    "created_at": "2026-12-20T08:05:02Z",
    "imported": false,
    "imported_at": null,
    "imported_by": null,
    "product_id": null
  }],
  "count": 1
}
```

运营调用 `POST /api/v1/selection/candidates/33333333-3333-4333-8333-333333333333/import`，无请求体，首次成功返回 200。下例为模块 2 的响应，模块 4 起首次导入还返回 `"version": 1` 并同步创建待审项。

```json
{
  "id": "44444444-4444-4444-8444-444444444444",
  "name": "白瓷马克杯",
  "category": "杯具",
  "image_url": null,
  "cost_price": "12.50",
  "sale_price": "29.90",
  "source_platform": "1688",
  "status": "pending_review",
  "created_at": "2026-12-20T08:10:00Z",
  "updated_at": "2026-12-20T08:10:00Z"
}
```

- 导入后 `imported=true`，`product_id` 对应返回的商品 ID。重复或并发导入返回同一商品当前资料，不重置状态。首次导入遇到正式库同名同类目，或已导入商品被物理删除，返回 409。详见[去重与事务规则](schema.md#候选与去重)。
- 导入不接受改价、指定商品或状态。后续编辑、审核、上下架和删除仍走[商品状态流转](#商品状态流转)，仅管理员可审核、删除，运营导入不获得额外权限。

## 模块 3 · 自动比价

### 比价接口与权限

以下路径均接在 `/api/v1/products/{product_id}/comparison` 后。示例使用上文导入的商品 `44444444-4444-4444-8444-444444444444`。商品处于任一合法状态时都可比价，操作不改商品资料或审核状态。

| 方法与相对路径 | 输入与成功响应 | admin | operator |
| --- | --- | --- | --- |
| `GET /targets` | 可按 `platform`、`enabled` 筛选 → 目标列表 | 查看 | 查看 |
| `POST /targets` | 平台及 SKU → 比价目标 | 添加 | 禁止 |
| `PATCH /targets/{target_id}` | `{"enabled":false}` 或 `{"enabled":true}` → 比价目标 | 启停 | 禁止 |
| `POST /refresh` | 无请求体 → 202，执行 ID | 手动刷新 | 手动刷新 |
| `GET /runs/{run_id}` | 无请求体 → 执行状态、计数、失败原因 | 查看 | 查看 |
| `GET /` | 无请求体 → 当前售价、汇总、标记和本批明细 | 查看 | 查看 |
| `GET /history` | 按目标、平台、来源、结果和时间筛选 → 历史列表 | 查看 | 查看 |

### 绑定竞品与刷新示例

管理员确认同款同规格后调用 `POST /products/{product_id}/comparison/targets`。仅接收 `platform`（`taobao` 淘宝、`pinduoduo` 拼多多、`jd` 京东、`1688`）和 `external_sku`（去首尾空白后 1–128 字符，保留前导零及大小写）。

```json
{"platform":"taobao","external_sku":"tb-cup-1"}
```

返回 200，列表和启停响应使用同一对象。

```json
{
  "id": "55555555-5555-4555-8555-555555555555",
  "product_id": "44444444-4444-4444-8444-444444444444",
  "platform": "taobao",
  "external_sku": "tb-cup-1",
  "enabled": true,
  "created_at": "2026-12-20T08:15:00Z",
  "updated_at": "2026-12-20T08:15:00Z"
}
```

同一商品重复绑定相同平台和 SKU 返回 409，已停用的目标可重新启用。改绑时停用旧目标并新增，旧历史保留。有在途刷新时增改目标或重复刷新返回 409，没有启用目标时刷新也返回 409。

后台按服务端配置选择 `mock` 或 `real` 报价器，统一调用 `get_quote(platform, external_sku)`。本地模拟按平台、SKU 和轮次读取固定样本。真实实现仅调用已配置的授权服务，单次超时 10 秒，不自动切换为模拟报价。两种来源分别计算参考价和当前汇总。客户端不能指定采集地址、报价或预警标记。

报价器返回下列结构，示例假设商品库结算币种为人民币。以管理员核准的 SKU 确定规格。平台或 SKU 不符、上游报告规格变更、币种不符、无有效单件价、缺配置或请求失败均记为该目标失败。

```json
{"platform":"taobao","external_sku":"tb-cup-1","currency":"CNY","unit_price":"24.90"}
```

再绑定京东 `jd-cup-2` 后，运营调用 `POST /api/v1/products/44444444-4444-4444-8444-444444444444/comparison/refresh`，无请求体，返回 202。

```json
{"run_id":"77777777-7777-4777-8777-777777777777","status":"queued"}
```

轮询 `GET /products/{product_id}/comparison/runs/77777777-7777-4777-8777-777777777777`，成功后返回如下记录。

```json
{
  "id": "77777777-7777-4777-8777-777777777777",
  "product_id": "44444444-4444-4444-8444-444444444444",
  "provider": "mock",
  "requested_by": "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
  "status": "succeeded",
  "sale_price_at_run": "29.90",
  "target_count": 2,
  "quoted_count": 2,
  "failed_count": 0,
  "created_at": "2026-12-20T08:20:00Z",
  "started_at": "2026-12-20T08:20:01Z",
  "finished_at": "2026-12-20T08:20:03Z",
  "error": null
}
```

### 比价汇总与价格历史

`GET /api/v1/products/44444444-4444-4444-8444-444444444444/comparison/` 返回当前来源最近结束的批次及仍启用目标的结果。每个目标显示自己的平台和 SKU，同平台可有多条。

```json
{
  "product_id": "44444444-4444-4444-8444-444444444444",
  "sale_price": "29.90",
  "provider": "mock",
  "run_id": "77777777-7777-4777-8777-777777777777",
  "run_status": "succeeded",
  "refreshed_at": "2026-12-20T08:20:03Z",
  "active_run_id": null,
  "min_price": "24.90",
  "max_price": "32.00",
  "price_diff": "5.00",
  "price_diff_pct": "20.08",
  "low_price_alert": true,
  "has_anomaly": false,
  "quotes": [
    {
      "target_id": "55555555-5555-4555-8555-555555555555",
      "platform": "taobao", "external_sku": "tb-cup-1",
      "checked_at": "2026-12-20T08:20:02Z",
      "price": "24.90", "reference_price": null, "state": "ok", "error": null
    },
    {
      "target_id": "66666666-6666-4666-8666-666666666666",
      "platform": "jd", "external_sku": "jd-cup-2",
      "checked_at": "2026-12-20T08:20:03Z",
      "price": "32.00", "reference_price": null, "state": "ok", "error": null
    }
  ]
}
```

- 仅 `ok` 报价参与统计。示例中我方比最低价贵 `29.90 − 24.90 = 5.00`，价差比例为 `5.00 / 24.90 × 100% ≈ 20.08%`。响应不带百分号。未舍入比例达到 10% 时显示竞品低价预警，负差表示我方更便宜。
- 同一目标相对上次正常价涨跌达到 50% 时保留报价并标为 `anomaly`，汇总显示 `has_anomaly=true`。单项失败返回 `state="failed"`、`price=null` 和脱敏 `error`。异常价计入已取得报价数。部分失败仅统计本批其余正常价，全部失败不沿用旧价。详见[汇总与预警口径](schema.md#汇总与预警口径)。
- 无正常报价时 `min_price`、`max_price`、`price_diff`、`price_diff_pct` 均为 `null`，`low_price_alert=false`。从未完成刷新时返回 200，`run_id`、`run_status`、`refreshed_at` 为 `null`，`quotes=[]`，`has_anomaly=false`。刷新期间 `active_run_id` 指向在途执行，沿用上次批次报价，始终按当前我方售价重算价差、比例和低价预警。
- 整批超时等原因导致快照回滚时，`run_status="failed"`、`quotes=[]`。用 `run_id` 查询执行详情获取原因，历史列表仅含已提交的单目标结果。

`GET /products/{product_id}/comparison/history?platform=taobao&provider=mock&from=2026-12-20T00:00:00Z&to=2026-12-21T00:00:00Z&limit=20` 按 `checked_at` 左闭右开筛选，起止须带时区且起点早于终点。也可按 `target_id`、`run_id`、`state` 筛选。各条件可省略，默认含所有来源、停用目标和失败记录，按 `checked_at DESC, id DESC` 分页。历史保留刷新时的我方售价。

```json
{
  "data": [{
    "id": "88888888-8888-4888-8888-888888888888",
    "run_id": "77777777-7777-4777-8777-777777777777",
    "target_id": "55555555-5555-4555-8555-555555555555",
    "provider": "mock",
    "platform": "taobao",
    "external_sku": "tb-cup-1",
    "checked_at": "2026-12-20T08:20:02Z",
    "sale_price_at_run": "29.90",
    "price": "24.90",
    "reference_price": null,
    "state": "ok",
    "error": null
  }],
  "count": 1
}
```

## 模块 4 · 人工审核闭环

模块 4、5 沿用[登录与账号规则](#账号保护与错误处理)和[商品分页](#搜索筛选与分页)。路径 ID 为 UUID，时间为 UTC ISO 8601，金额和百分数为十进制字符串。列表返回 `{data, count}`，按表中条件组合筛选。未特别注明时成功为 200。角色不足 403，资源不存在 404，状态、版本或并发冲突 409，缺失必填值、格式错误、越界字段 422。

### 审核接口与权限

沿用管理员具备运营权限的约定。**只有 admin 可以决定通过或驳回**，后端依赖 `get_current_active_admin`。operator 负责修改、重提和后续上架操作。两角色均能查看共享商品的待审信息、驳回原因和审核历史。

| 方法与路径 | 输入与成功响应 | admin | operator |
| --- | --- | --- | --- |
| `GET /reviews/queue/` | `product_id`、`q`、`category`、`source_platform` 可选 → 待审列表，含当前比价汇总 | 查看 | 查看 |
| `GET /products/{product_id}/reviews/` | 可按 `decision` 筛选 → 审核记录列表 | 查看 | 查看 |
| `POST /products/{product_id}/reviews/` | 待审项、版本、决定和意见 → 最新状态、版本及审核记录 | 通过、驳回 | 禁止 |
| `PUT /products/{id}` | 现有六字段部分更新 → `ProductPublic` | 保存修改 | 保存修改 |
| `POST /products/{product_id}/submit-review` | `expected_version` → 状态、版本及新待审项 ID | 重提、下架后送审 | 重提、下架后送审 |

### 待审队列与比价预警

`GET /api/v1/reviews/queue/?category=杯具&limit=20` 按 `submitted_at ASC, queue_id ASC` 排序。以模块 2 首次导入的商品和模块 3 的首轮报价为例，返回 200。

```json
{
  "data": [{
    "queue_id": "90000000-0000-4000-8000-000000000001",
    "product_id": "44444444-4444-4444-8444-444444444444",
    "product_version": 1,
    "name": "白瓷马克杯",
    "sale_price": "29.90",
    "submitted_by": "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
    "submitted_at": "2026-12-20T08:10:00Z",
    "comparison": {
      "provider": "mock",
      "run_id": "77777777-7777-4777-8777-777777777777",
      "run_status": "succeeded",
      "refreshed_at": "2026-12-20T08:20:03Z",
      "active_run_id": null,
      "min_price": "24.90",
      "max_price": "32.00",
      "price_diff": "5.00",
      "price_diff_pct": "20.08",
      "low_price_alert": true,
      "has_anomaly": false
    }
  }],
  "count": 1
}
```

审核页显示当前售价、竞品区间、带符号差额与比例、低价预警、异常标记、来源及刷新时间。按页批量读取[当前比价汇总](#比价汇总与价格历史)，沿用未舍入的 10% 低价与 50% 波动阈值。刷新中提示在途状态，无正常报价显示「暂无有效报价」，不可把缺价解释为价格正常。预警只辅助决策。展开时读取 `GET /products/{id}` 和 `GET /products/{id}/comparison/` 查看资料及逐项报价，商品版本与队列不一致时刷新后再审核。

### 驳回、修改与重新提交

1. 管理员调用 `POST /products/44444444-4444-4444-8444-444444444444/reviews/`。`queue_id` 和正整数 `expected_version` 取自待审项。`decision` 仅允许 `approved`、`rejected`。`comment` 是通过意见或驳回原因，去首尾空白后 1～500 字符。通过时可省略或传 `null`，驳回时缺失、`null` 或纯空白均返回 422。禁止提交审核人、时间或商品状态。

```json
{
  "queue_id": "90000000-0000-4000-8000-000000000001",
  "expected_version": 1,
  "decision": "rejected",
  "comment": "售价高于最低竞品价 20.08%，请核对后调整。"
}
```

返回 200，`review.product_version` 对应审核前的版本。`GET /products/{product_id}/reviews/?decision=rejected` 的 `data` 使用相同的 `review` 对象，按 `reviewed_at DESC, id DESC` 排序。商品详情在被驳回时显示最新原因。账号删除后 `reviewed_by` 可空，`reviewer_ref` 保留原审核人 ID。历史查询按 `product_ref` 匹配原商品 UUID，商品已删除仍可查看记录，商品与历史均不存在才返回 404。

```json
{
  "product_id": "44444444-4444-4444-8444-444444444444",
  "status": "rejected",
  "version": 2,
  "review": {
    "id": "91000000-0000-4000-8000-000000000001",
    "queue_id": "90000000-0000-4000-8000-000000000001",
    "product_version": 1,
    "submitted_by": "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
    "submitted_at": "2026-12-20T08:10:00Z",
    "reviewed_by": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
    "reviewer_ref": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
    "reviewed_at": "2026-12-20T08:25:00Z",
    "decision": "rejected",
    "comment": "售价高于最低竞品价 20.08%，请核对后调整。"
  }
}
```

2. 运营调用 `PUT /products/{id}`，提交 `{"sale_price":"26.90"}`。返回的商品仍为 `rejected`，`version=3`。确认修改后调用 `POST /products/{product_id}/submit-review`，请求体为 `{"expected_version":3}`。服务端核对最新资料与驳回时快照，未修改或改回原值返回 409。`delisted` 可原样送审。重复提交和其他状态均返回 409。

```json
{
  "product_id": "44444444-4444-4444-8444-444444444444",
  "status": "pending_review",
  "version": 4,
  "queue_id": "90000000-0000-4000-8000-000000000002"
}
```

3. 新待审项按 26.90 重算，价差 2.00、比例 8.03%，低价预警解除。管理员再次调用 `POST /products/{product_id}/reviews/`。

```json
{
  "queue_id": "90000000-0000-4000-8000-000000000002",
  "expected_version": 4,
  "decision": "approved",
  "comment": "已核对同规格报价，同意上架。"
}
```

返回同结构的 200，`status="approved"`、`version=5`，新记录的 `decision="approved"`、`product_version=4`。队列移除该商品，历史保留两次决定。旧页面决定、重复审核、待审项与商品不符均返回 409，例如 `{"detail":"待审资料已变化或已处理，请刷新审核队列"}`，不追加记录。

## 模块 5 · 自动上架与失败重试

### 上架接口与权限

| 方法与路径 | 输入与成功响应 | admin | operator |
| --- | --- | --- | --- |
| `PATCH /products/{id}/status` | `{"status":"listed"}` → 200，商品 | 手动上架 | 手动上架 |
| `POST /listing/tasks/` | 请求幂等键、商品 ID 数组、目标平台 → 202，批次和逐件回执 | 单条、批量 | 单条、批量 |
| `GET /listing/tasks/` | 可按 `batch_id`、`product_id`、`platform`、`provider`、`status` 筛选 → 任务列表 | 查看 | 查看 |
| `GET /listing/tasks/{task_id}` | 无请求体 → 任务与最新执行结果 | 查看 | 查看 |
| `GET /listing/tasks/{task_id}/attempts` | 分页 → 历次执行日志 | 查看 | 查看 |
| `POST /listing/tasks/{task_id}/retry` | 最近失败序号 → 202，同一任务的新尝试 | 一键重试 | 一键重试 |

以上写入口均须商品为 `approved`。商品仍在排队或执行时保留 `approved`，页面结合任务状态禁用重复操作。只有 worker 可写执行结果、外部 ID 和链接。手动登记上下架仍走[商品状态接口](#商品状态流转)，不创建自动任务。

### 单条与批量提交

`POST /api/v1/listing/tasks/` 必带 `Idempotency-Key` 请求头，值为客户端为本次提交生成的 UUID。请求体只含必填的 `platform`（目标平台，与商品来源独立）和 `product_ids`（1～100 个不重复的 UUID）。仅支持 `taobao`、`pinduoduo`、`jd`、`1688`。省略头、空数组、重复 ID、超限、非法平台或传入 `provider`、账号、上游地址等返回 422。

单条提交使用 `Idempotency-Key: c0000000-0000-4000-8000-000000000001`。

```json
{"platform":"jd","product_ids":["44444444-4444-4444-8444-444444444444"]}
```

提交成功返回 202，`batch_id` 等于请求头的 UUID。回执中的 `queued` 表示首次入队，实时状态以任务查询为准。

```json
{
  "batch_id": "c0000000-0000-4000-8000-000000000001",
  "platform": "jd",
  "provider": "mock",
  "tasks": [{
    "task_id": "d0000000-0000-4000-8000-000000000001",
    "product_id": "44444444-4444-4444-8444-444444444444",
    "attempt_no": 1,
    "status": "queued"
  }]
}
```

批量示例使用另两件已通过的商品，`Idempotency-Key: c0000000-0000-4000-8000-000000000002`。

```json
{
  "platform": "taobao",
  "product_ids": ["44444444-4444-4444-8444-444444444445", "44444444-4444-4444-8444-444444444446"]
}
```

返回 202，同一批次下的两件商品各有独立的 `task_id`。

```json
{
  "batch_id": "c0000000-0000-4000-8000-000000000002",
  "platform": "taobao",
  "provider": "mock",
  "tasks": [
    {"task_id":"d0000000-0000-4000-8000-000000000002","product_id":"44444444-4444-4444-8444-444444444445","attempt_no":1,"status":"queued"},
    {"task_id":"d0000000-0000-4000-8000-000000000003","product_id":"44444444-4444-4444-8444-444444444446","attempt_no":1,"status":"queued"}
  ]
}
```

- **整批受理，逐件执行**。按商品 UUID 升序返回。任一商品不存在返回 404，任一非 `approved`、有互斥任务或同版本同平台已有任务返回 409，整批不写入。受理后某件失败不会回滚其他商品。按 `GET /listing/tasks/?batch_id=c0000000-0000-4000-8000-000000000002` 跟踪整批。
- 网络重发须复用原请求键。同一用户、同一平台和同一商品集合（忽略顺序）返回原 202 回执，即使已经执行完也不再入队。复用键更换参数或用户返回 409。不同键重复提交同版本同平台也返回 409，失败任务走重试接口。

### 任务、执行日志与一键重试

轮询 `GET /listing/tasks/d0000000-0000-4000-8000-000000000001`，`queued → running → succeeded / failed`。终态停止轮询并刷新商品、任务和日志。列表使用相同对象，按 `created_at DESC, id DESC` 分页。示例向模拟适配器注入首次明确失败，查询返回 200。

```json
{
  "id": "d0000000-0000-4000-8000-000000000001",
  "batch_id": "c0000000-0000-4000-8000-000000000001",
  "product_id": "44444444-4444-4444-8444-444444444444",
  "product_ref": "44444444-4444-4444-8444-444444444444",
  "approved_version": 5,
  "platform": "jd",
  "provider": "mock",
  "requested_by": "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
  "created_at": "2026-12-20T08:40:00Z",
  "attempt_no": 1,
  "status": "failed",
  "queued_at": "2026-12-20T08:40:00Z",
  "started_at": "2026-12-20T08:40:01Z",
  "finished_at": "2026-12-20T08:40:02Z",
  "error_code": "PLATFORM_REJECTED",
  "error_message": "平台暂时拒绝发布，已确认未创建商品，可重试。",
  "outcome_unknown": false,
  "external_product_id": null,
  "external_url": null
}
```

运营点击「重试」，调用 `POST /listing/tasks/d0000000-0000-4000-8000-000000000001/retry`，请求体为 `{"failed_attempt_no":1}`。该正整数取自失败任务的 `attempt_no`，重试不带新批次键，不可改变平台和资料。返回 202。

```json
{"task_id":"d0000000-0000-4000-8000-000000000001","attempt_no":2,"status":"queued"}
```

仅当前失败序号可重试。双击、旧序号、非失败任务、其他任务占用、商品已删除或审批版本失效均返回 409，例如 `{"detail":"任务已重试或商品审批版本已变化，请刷新"}`。任务 ID 不存在返回 404。第二次成功后，详情中以下字段发生变化，商品同步变为 `listed`、`version=6`。

```json
{
  "attempt_no": 2,
  "status": "succeeded",
  "queued_at": "2026-12-20T08:41:00Z",
  "started_at": "2026-12-20T08:41:01Z",
  "finished_at": "2026-12-20T08:41:02Z",
  "error_code": null,
  "error_message": null,
  "external_product_id": "mock-jd-44444444-4444-4444-8444-444444444444",
  "external_url": "https://mock.example.invalid/jd/44444444-4444-4444-8444-444444444444"
}
```

`GET /listing/tasks/d0000000-0000-4000-8000-000000000001/attempts` 按 `attempt_no DESC` 返回每次执行人、起止时间和结果。尚未发生的时间点为 `null`。商品物理删除后，任务的 `product_id` 为 `null`，按原 `product_ref` 匹配商品筛选，仍可查历史。

```json
{
  "data": [
    {
      "attempt_no": 2, "requested_by": "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
      "queued_at": "2026-12-20T08:41:00Z", "started_at": "2026-12-20T08:41:01Z",
      "finished_at": "2026-12-20T08:41:02Z", "status": "succeeded",
      "error_code": null, "error_message": null, "outcome_unknown": false
    },
    {
      "attempt_no": 1, "requested_by": "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
      "queued_at": "2026-12-20T08:40:00Z", "started_at": "2026-12-20T08:40:01Z",
      "finished_at": "2026-12-20T08:40:02Z", "status": "failed",
      "error_code": "PLATFORM_REJECTED", "error_message": "平台暂时拒绝发布，已确认未创建商品，可重试。",
      "outcome_unknown": false
    }
  ],
  "count": 2
}
```

### 上架适配器

worker 按任务冻结的 `(provider, platform)` 选择实现。内部 `publish(payload, merchant_sku, idempotency_key)` 返回 `{external_product_id, external_url}`，`lookup(idempotency_key)` 区分已发布、确认未发布、结果仍未知。`merchant_sku` 使用稳定的原商品 UUID，同平台重新发布时应更新或恢复原外部商品。`idempotency_key` 使用任务 UUID，整批请求键和尝试序号均不用于平台去重。

| 实现 | 行为 |
| --- | --- |
| `mock`（首版默认） | 离线、无凭证，固定返回 `mock-{platform}-{product_ref}` 和 `https://mock.example.invalid/{platform}/{product_ref}`。页面明确标注模拟结果。测试可按任务、尝试序号注入明确失败、超时、成功后丢响应及查单结果，默认成功，不用随机数。 |
| `real`（扩展口） | 仅注册经授权、支持幂等发布和查单的平台实现，约定按商家 SKU 复用外部商品。地址及凭证仅由 worker 配置，单次请求超时 10 秒。未接入或缺配置时显式失败，禁止回落到模拟发布。启用前须明确远端下架确认流程，本期手动下架只登记本地状态。 |

执行错误通过任务和日志返回。错误信息保留失败阶段与可操作原因，不回传凭证、请求头、上游原文或堆栈。

| 错误码 | 含义与处理 |
| --- | --- |
| `PLATFORM_REJECTED`、`ADAPTER_UNAVAILABLE`、`PRODUCT_CHANGED` | 分别为平台明确拒绝、发布前配置不可用、发出前商品版本或状态已变。仅确认未发布且无未决结果时可用，`outcome_unknown=false`。重试仍须满足原审批版本等条件。 |
| `PLATFORM_TIMEOUT`、`WORKER_TIMEOUT`、`RESULT_UNKNOWN` | 分别为平台调用超时、worker 超时、无法确认结果或安全写回。`outcome_unknown=true`，页面提示「重试将先核对平台结果」。禁止另建任务、手动上架、编辑或删除。查单失败仍保持待确认，详见[恢复规则](schema.md#上架并发与恢复)。 |

## 模块 6 · 影刀 RPA 自动化对接

RPA 管理接口仍使用用户 Bearer JWT，并按下表检查 `admin` 或 `operator`。影刀客户端接口使用独立的 RPA Token 和 HMAC 签名，不能使用登录 JWT，也不能用客户端提交的角色字段获得管理权限。异步创建和重试返回 202，任务完成后通过任务查询取得终态。

### RPA 接口与权限矩阵

| 方法与路径 | 输入与成功响应 | admin | operator |
| --- | --- | --- | --- |
| `GET /rpa/tokens` | 按 `skip`、`limit` 分页 → 200，`{data,count}`，仅含 Token 元数据，不返回明文或哈希 | 查看 | 禁止 |
| `POST /rpa/tokens` | 可选 `scopes`、`expires_at`、`rotate_token_id` → 201，返回元数据和仅展示一次的明文 `token` | 创建、轮换 | 禁止 |
| `DELETE /rpa/tokens/{token_id}` | 撤销 Token → 204 | 允许 | 禁止 |
| `POST /rpa/tasks` | `listing_form` 或 `report_export` 载荷 → 202，任务摘要 | 允许 | 允许 |
| `GET /rpa/tasks` | 按场景、provider、status、时间分页 → `{data,count}` | 查看 | 查看 |
| `GET /rpa/tasks/{task_id}` | 任务、当前尝试、结果和错误 → 200 | 查看 | 查看 |
| `GET /rpa/tasks/{task_id}/logs` | 所有尝试，按序号倒序 → `{data,count}` | 查看 | 查看 |
| `POST /rpa/tasks/{task_id}/retry` | `failed_attempt_no` → 202，新尝试入队 | 允许 | 允许 |
| `GET /rpa/tasks/{task_id}/download` | 成功报表的文件流，`Content-Disposition` 由服务端生成 | 下载 | 下载 |
| `POST /rpa/client/tasks/pull` | RPA Token、签名、`limit`、`executor_id` → 200，已派发任务 | 不适用，需 RPA Token | 不适用，需 RPA Token |
| `POST /rpa/client/tasks/{task_id}/callback` | RPA Token、签名、回执 → 200，当前任务摘要 | 不适用，需 RPA Token | 不适用，需 RPA Token |

`GET /rpa/tokens` 按创建时间倒序返回元数据，每项包含 `token_id`、`scopes`、`active`、`expires_at`、`created_by`、`created_at` 和 `last_used_at`。

创建 Token 时，`scopes` 可选 `pull`、`callback` 或两者，默认授予两者。`expires_at` 须为带时区的未来时间，省略或传 `null` 表示不过期。轮换时将旧 Token 的 `token_id` 传给 `rotate_token_id`，签发新 Token 的同时撤销旧 Token。省略 `scopes` 或 `expires_at` 时分别沿用旧值，显式传 `"expires_at": null` 可取消过期时间。旧 Token 已过期时，省略 `expires_at` 返回 422。

列表与详情中的 `error_detail` 只返回脱敏原因。下载接口只接受任务 ID，服务端从 `export_file_path` 拼接并规范化 `RPA_EXPORT_ROOT` 下的路径，不接受文件路径、URL 或文件名参数。匿名访问管理接口返回 401，角色不足返回 403，状态或尝试冲突返回 409，非法载荷返回 422。

### 标准化任务载荷与创建示例

`listing_form` 载荷冻结商品版本和无 API 后台需要的标准字段。创建时服务端按商品 UUID 升序锁定商品，要求每件商品仍为 `approved` 且 `product_version` 等于当前 `products.version`，随后才把标准字段写入冻结载荷，不能绕过模块 4 的审核状态机。`products` 中每项包含 `product_id`、`product_version`、`name`、`category`、`image_url`、`sale_price`，还可包含目标平台要求的非敏感扩展字段。成本、登录凭证和用户 JWT 永远不进入载荷。

```http
POST /api/v1/rpa/tasks
Authorization: Bearer <user-jwt>
Idempotency-Key: 9a000000-0000-4000-8000-000000000001
Content-Type: application/json

{"scenario":"listing_form","provider":"mock","payload":
 {"schema_version":1,"platform":"jd","products":[
  {"product_id":"44444444-4444-4444-8444-444444444444","product_version":5,
   "name":"保温杯","category":"杯具","image_url":"https://img.example.invalid/cup.webp","sale_price":"29.90"}]}}
```

```json
{"id":"9b000000-0000-4000-8000-000000000001","scenario":"listing_form",
 "provider":"mock","status":"queued","attempt_no":1,"max_retries":2,
 "created_at":"2026-12-20T08:40:00Z"}
```

`report_export` 只接受服务端支持的 `report_type`、过滤器和 `format`。首版格式为 `csv` 或 `xlsx`，日期过滤器使用 UTC 的 `YYYY-MM-DD`，导出读取任务创建时冻结的筛选条件，不接受任意 SQL、模板路径或输出路径。

```json
{"scenario":"report_export","provider":"mock","payload":
 {"report_type":"sales","format":"csv",
  "filters":{"from":"2026-12-01","to":"2026-12-20"}}}
```

### 影刀拉取、回执和重试示例

客户端每个请求都带 `Authorization: Bearer <RPA_TOKEN>`、`X-RPA-Timestamp`、`X-RPA-Nonce` 和 `X-RPA-Signature`。签名原文为 `METHOD + "\n" + PATH + "\n" + timestamp + "\n" + nonce + "\n" + SHA256(raw_body)`，使用 RPA Token 作为 HMAC-SHA256 密钥。服务端先用请求中的原始 Token 计算 `token_hash` 查行，再仅在内存中用该原始 Token 验签，数据库仍只保存哈希且不记录 Token。服务端只接受时间窗内且 nonce 未使用过的签名，校验成功后才写入 nonce。Token 还必须通过作用域、启用状态和过期时间检查。任何登录 JWT、过期签名、重复 nonce 或签名不匹配均返回 401，重复同内容的 `callback_id` 返回原 200，换内容返回 409。

影刀拉取任务：

```http
POST /api/v1/rpa/client/tasks/pull
Authorization: Bearer <rpa-token>
X-RPA-Timestamp: 1797756000
X-RPA-Nonce: 8d000000-0000-4000-8000-000000000001
X-RPA-Signature: <hmac-sha256>
Content-Type: application/json

{"limit":10,"executor_id":"yingdao-local-01"}
```

服务端只从 `provider=yingdao` 的队列中事务性锁定 `queued` 任务并返回，任务已经变为 `dispatched`，每项包含 `task_id`、`attempt_no`、`scenario`、`payload`、`lease_until` 和回调地址。重复拉取不会重复领取同一任务，租约过期先记录 `failed/RPA_LEASE_TIMEOUT`，不能直接把旧任务重新置回队列。

影刀先回报运行中，再回报终态。`started_at`、`finished_at`、`duration_ms` 由服务端校验并以服务端时间为准。

```json
{"callback_id":"8e000000-0000-4000-8000-000000000001","attempt_no":1,
 "status":"running","executor_id":"yingdao-local-01"}
```

```json
{"callback_id":"8f000000-0000-4000-8000-000000000001","attempt_no":1,
 "status":"succeeded","result":{"submitted_count":1},
 "duration_ms":4200}
```

报表成功回执还包含 `export_file_path`，例如 `rpa/2026/12/20/9b000000.csv`，响应中的下载地址由服务端生成。失败回执示例为 `{"status":"failed","error_code":"RPA_FORM_VALIDATION_FAILED","error_detail":"字段校验失败"}`。服务端只接受当前尝试和合法状态，旧尝试、已结束任务和迟到回调不覆盖结果。

失败任务可由任一业务角色调用：

```http
POST /api/v1/rpa/tasks/9b000000-0000-4000-8000-000000000001/retry
Authorization: Bearer <user-jwt>
Content-Type: application/json

{"failed_attempt_no":1}
```

返回 `202` 和 `{"task_id":"...","attempt_no":2,"status":"queued"}`。只能重试当前失败序号，已达到首轮加 `max_retries` 的尝试总数、任务仍在运行、已经成功或有活动租约时返回 409。重试沿用原场景、provider 和冻结载荷，新增执行日志，不修改历史日志。

`RPA_EXECUTOR=mock` 时，模拟执行器无需联网或真实影刀，使用固定的 CSV/XLSX 样本和固定 listing 回执。测试可以按任务注入失败、延迟、回调重放和租约超时。无论手选 `yingdao` 还是跟随服务端默认使用影刀，都需要有效的 `RPA_CLIENT_URL` 和覆盖 `pull`、`callback` 两个作用域的有效 Token（可分别签发）。配置不完整时，Worker 将排队中的影刀任务标记为 `failed`，任务和执行日志保留 `RPA_CONFIG_MISSING` 及原因，不自动降级为 mock。补齐配置后可按原规则重试。

## 模块 7 · 订单与库存管理

模块 7 的库存和订单写接口要求用户 JWT。两种角色均可执行日常运营操作，管理员额外负责低库存阈值设置，RPA Token 仍按模块 6 的权限管理。所有库存数量、订单金额、流水前后值和状态时间均由服务端计算，客户端提交这些字段会返回 422。订单只允许 `listed` 商品，订单没有删除接口，商品只要存在任何订单明细历史就返回 409 拒绝物理删除。

### 库存接口与权限矩阵

| 方法与路径 | 输入与成功响应 | admin | operator |
| --- | --- | --- | --- |
| `GET /inventory/stocks` | 按商品、`low_stock=true`、分页查询 → `{data,count}` | 查看 | 查看 |
| `GET /inventory/stocks/{product_id}` | 当前库存、阈值、低库存标记和活动告警 → 200 | 查看 | 查看 |
| `GET /inventory/logs` | 按商品、订单、流水类型、时间分页 → `{data,count}` | 查看 | 查看 |
| `POST /inventory/stocks/{product_id}/inbound` | `Idempotency-Key` + `{quantity,note?}` → 200，库存和流水 | 入库 | 入库 |
| `POST /inventory/stocks/{product_id}/count` | `Idempotency-Key` + `{counted_stock,note?}` → 200，库存和流水 | 盘点调整 | 盘点调整 |
| `PATCH /inventory/stocks/{product_id}/threshold` | `{threshold}` → 200，库存和告警状态 | 设置 | 禁止，403 |
| `GET /inventory/alerts` | 按 `status`、商品、时间分页 → `{data,count}` | 查看 | 查看 |
| `POST /inventory/alerts/{alert_id}/acknowledge` | 无请求体 → 200，已确认告警 | 确认 | 确认 |

入库数量为正整数，盘点值为非负整数。相同幂等键和相同参数重放返回首次结果，不重复写流水。盘点值等于当前库存时返回 200 但不制造零变动流水。库存低于阈值的边界使用严格的 `<`，阈值为 0 时不产生告警；库存恢复到阈值或以上时自动解决活动告警，下一次跌破再生成新事件。

入库示例：

```http
POST /api/v1/inventory/stocks/44444444-4444-4444-8444-444444444444/inbound
Authorization: Bearer <user-jwt>
Idempotency-Key: 7a000000-0000-4000-8000-000000000001
Content-Type: application/json

{"quantity":50,"note":"供应商到货"}
```

```json
{"product_id":"44444444-4444-4444-8444-444444444444",
 "available_stock":50,"low_stock_threshold":10,"low_stock":false,
 "inventory_log":{"kind":"inbound","delta":50,"quantity_before":0,"quantity_after":50},
 "alert":null}
```

管理员设置阈值使用独立接口，库存字段和告警字段仍由服务端计算：

```http
PATCH /api/v1/inventory/stocks/44444444-4444-4444-8444-444444444444/threshold
Authorization: Bearer <admin-jwt>
Content-Type: application/json

{"threshold":60}
```

```json
{"product_id":"44444444-4444-4444-8444-444444444444",
 "available_stock":50,"low_stock_threshold":60,"low_stock":true,
 "alert":{"status":"open","stock_at_trigger":50,"threshold":60}}
```

### 订单接口与权限矩阵

| 方法与路径 | 输入与成功响应 | admin | operator |
| --- | --- | --- | --- |
| `POST /orders` | `Idempotency-Key` + 来源和商品数量 → 201，冻结明细和扣减流水 | 创建 | 创建 |
| `GET /orders` | 按状态、来源、时间分页 → `{data,count}` | 查看 | 查看 |
| `GET /orders/{order_id}` | 订单、明细、库存流水摘要 → 200 | 查看 | 查看 |
| `PATCH /orders/{order_id}/status` | `{status,expected_status?}` → 200 | 推进合法状态 | 推进合法状态 |
| `POST /orders/{order_id}/cancel` | 可重复调用 → 200，订单和回滚结果 | 取消 | 取消 |

创建请求只提交 `source`、可选 `external_order_id` 和 `items:[{product_id,quantity}]`。`source=manual` 时外部单号为空，`source=external_sync` 时必须提供外部单号，`(source, external_order_id)` 唯一防止模拟外部同步重复扣库存。请求可以带多个商品，但同一商品 ID 应在客户端合并，服务端发现重复 ID 返回 422。`Idempotency-Key` 换参数、换用户或换外部单号返回 409，完全相同的重放返回原订单。

```http
POST /api/v1/orders
Authorization: Bearer <user-jwt>
Idempotency-Key: 6a000000-0000-4000-8000-000000000001
Content-Type: application/json

{"source":"manual","items":[
 {"product_id":"44444444-4444-4444-8444-444444444444","quantity":2}]}
```

服务端从商品行读取当前售价和名称，原子扣减库存并返回冻结快照，金额以十进制字符串表示：

```json
{"id":"6b000000-0000-4000-8000-000000000001","order_no":"SO202612200001",
 "source":"manual","status":"pending","total_amount":"59.80","version":1,
 "items":[{"product_id":"44444444-4444-4444-8444-444444444444",
   "product_name":"保温杯","unit_price":"29.90","quantity":2,"line_total":"59.80"}],
 "inventory_logs":[{"kind":"order_created","delta":-2,
   "quantity_before":50,"quantity_after":48}],
 "created_at":"2026-12-20T08:50:00Z"}
```

状态接口只允许 `pending → paid → shipped → completed`。取消使用专用接口，只允许 `pending` 或 `paid`，`shipped`、`completed` 和跳步状态返回 409。可传 `expected_status` 或读取 `version` 做乐观并发检查，过期版本返回 409。取消成功会按原数量逐商品回滚库存并写 `order_canceled` 流水；并发或重复取消只返回首个取消结果，不会重复加库存。库存不足、商品不是 `listed`、商品不存在或任一商品扣减失败均返回 409/404，整笔事务不留下部分订单或扣减。

```http
PATCH /api/v1/orders/6b000000-0000-4000-8000-000000000001/status
Authorization: Bearer <user-jwt>
Content-Type: application/json

{"status":"paid","expected_version":1}
```

```json
{"id":"6b000000-0000-4000-8000-000000000001","status":"paid",
 "version":2,"paid_at":"2026-12-20T08:55:00Z"}
```

```http
POST /api/v1/orders/6b000000-0000-4000-8000-000000000001/cancel
Authorization: Bearer <user-jwt>
```

```json
{"id":"6b000000-0000-4000-8000-000000000001","status":"canceled",
 "version":3,"canceled_at":"2026-12-20T08:56:00Z",
 "inventory_logs":[{"kind":"order_canceled","delta":2,
   "quantity_before":48,"quantity_after":50}]}
```

模拟外部同步仍使用相同的订单创建契约，`source=external_sync` 配合固定样本和 `external_order_id`，不访问真实平台。外部同步重试命中唯一键时返回原订单，缺货或校验失败按普通 409/422 处理，不另建库存扣减逻辑。所有订单、流水和告警查询遵循统一的 401、403、404、409、422 错误语义。

```json
{"source":"external_sync","external_order_id":"mock-20261220-0007",
 "items":[{"product_id":"44444444-4444-4444-8444-444444444444","quantity":1}]}
```

## 模块 8 · AI 智能客服（RAG 知识库问答）

模块 8、9 使用 `/api/v1` 前缀、启用账号的 Bearer JWT 和[现有鉴权错误](#账号保护与错误处理)。缺令牌 401，角色不足 403。路径 ID 为 UUID，时间为 UTC ISO 8601。列表沿用[分页约定](#搜索筛选与分页)，`skip=0`、`limit=100`，返回 `{data,count}`，`count` 为分页前匹配总数。非法参数、空白必填文本、未声明的请求字段返回 422。资源不存在返回 404。

### 客服接口与权限矩阵

| 方法与路径 | 输入与成功响应 | admin | operator |
| --- | --- | --- | --- |
| `GET /support/documents` | 可选 `kind`、`q` 和分页 → 200，文档摘要列表 | 查看 | 查看 |
| `GET /support/documents/{document_id}` | 无请求体 → 200，文档全文 | 查看 | 查看 |
| `POST /support/documents` | `kind, title, body` → 201，文档全文及分块数 | 创建 | 禁止 |
| `PATCH /support/documents/{document_id}` | `expected_version` 和部分资料 → 200，更新后的全文及分块数 | 编辑 | 禁止 |
| `DELETE /support/documents/{document_id}` | 查询参数 `expected_version` → 204，无响应体 | 删除 | 禁止 |
| `POST /support/sessions` | `title` → 201，会话 | 为本人创建 | 同左 |
| `GET /support/sessions` | 分页 → 200，会话列表 | 仅本人 | 仅本人 |
| `GET /support/sessions/{session_id}/messages` | 分页 → 200，消息列表及历史引用 | 仅本人 | 仅本人 |
| `POST /support/sessions/{session_id}/messages` | `Idempotency-Key`、`question`、可选 `product_id` → 200，一问一答 | 仅本人 | 仅本人 |

文档管理写入用 `get_current_active_admin`，其余接口用 `CurrentUser`。两角色读写他人会话统一返回 404。前端 `/support` 仅显示本人会话，`/support/documents` 对运营只读。管理员也只能查看本人的对话。

### 知识库管理示例

管理员调用 `POST /api/v1/support/documents`。`kind` 限 `policy` 或 `faq`。标题 1～200 字符，正文 1～20000 字符，按[分块规则](schema.md#知识文档与分块)保存纯文本。示例政策只用于隔离测试。

```json
{
  "kind": "policy",
  "title": "发货时间",
  "body": "普通订单付款后 48 小时内发货。预售商品按商品页标注的日期发货。"
}
```

返回 201。详情和修改接口沿用同一结构，`chunk_count` 按当前版本实际分块数计算。

```json
{
  "id": "81000000-0000-4000-8000-000000000001",
  "kind": "policy",
  "title": "发货时间",
  "body": "普通订单付款后 48 小时内发货。预售商品按商品页标注的日期发货。",
  "version": 1,
  "chunk_count": 1,
  "created_by": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
  "updated_by": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
  "created_at": "2026-12-20T09:00:00Z",
  "updated_at": "2026-12-20T09:00:00Z"
}
```

- `GET /support/documents?kind=policy&q=发货&limit=20` 按类型精确、标题或正文包含查询词筛选，`q` 沿用商品搜索的字面子串规则。每项为上述对象去掉 `body`。文档和会话均按 `updated_at DESC, id DESC` 排序。
- `PATCH /support/documents/{document_id}` 例如 `{"expected_version":1,"title":"订单发货时间"}`。除必填正整数版本外，至少提供 `kind / title / body` 之一，省略保留，禁止 `null`。实际变更后返回 `version=2` 和新块数，无变化返回原文档。编辑成功时新版本已可检索。
- `DELETE /support/documents/{document_id}?expected_version=2` 同步删除文档与分块。编辑或删除时版本过期返回 409，例如 `{"detail":"文档已更新，请刷新后重试"}`。不提供直接写块或指定索引内容的接口。

### 创建会话与历史消息

`POST /api/v1/support/sessions` 只接收 `{"title":"订单咨询"}`，标题去首尾空白后 1～100 字符。归属由登录账号决定。返回 201，`GET /support/sessions` 的 `data` 使用相同对象。

```json
{
  "id": "82000000-0000-4000-8000-000000000001",
  "title": "订单咨询",
  "last_turn": 0,
  "created_at": "2026-12-20T09:01:00Z",
  "updated_at": "2026-12-20T09:01:00Z"
}
```

`GET /support/sessions/{session_id}/messages?skip=0&limit=20` 按 `turn_no ASC`、同轮先 `user` 后 `assistant` 排序，`data` 每项是下例中的单条消息，`count` 按消息行计。新会话返回 `{"data":[],"count":0}`。历史引用展示回答时快照和时间，查实时资料须发起新问题。

### 客服模型配置

后端从项目根目录 `.env` 读取以下配置，Compose 仅向 API 服务传递客服模型配置。前端只显示服务端记录的模式标识 `provider`，它不代表本轮实际发起了外部调用。用户请求不能指定模型、凭证、提示词、角色、回答、引用或命中状态。

| 配置项 | 契约 |
| --- | --- |
| `SUPPORT_LLM_PROVIDER` | `mock`（默认）或 `openai`。mock 离线按稳定排序选择足以覆盖问题的证据，仍查询真实库并执行全部校验，不需要网络、密钥或下载模型 |
| `SUPPORT_LLM_BASE_URL` | 兼容服务的 HTTPS 基址，包含版本段（如 `https://llm.example.invalid/v1`），不含 `/chat/completions` |
| `SUPPORT_LLM_API_KEY` | 只通过上游 `Authorization: Bearer <key>` 发送 |
| `SUPPORT_LLM_MODEL` | 上游模型名，由服务端指定 |

- `openai` 模式向 `{BASE_URL}/chat/completions` 发非流式 `POST`，传 `model`、`messages`、`stream=false`。系统消息限定只选择证据，用户消息只含脱敏后的当前问题与带编号候选。禁止发送用户令牌、成本、完整对话或无关业务资料。解析 `choices[0].message.content` 中的 JSON，例如 `{"evidence_ids":["E1"]}`。服务端按[防幻觉规则](schema.md#提问事务与防幻觉)重建答案与引用，模型无权写业务数据。
- 幂等重放和无依据直接转人工均跳过上游配置检查。仅在需要调用 `openai` 时校验基址、密钥和模型名，缺配置或地址非法返回 503。连接失败、非成功响应或外层协议损坏返回 502，超过 15 秒总时限返回 504。错误只返回脱敏 `detail`，如 `{"detail":"客服模型响应超时，请稍后重试"}`。不切换 mock，不记录密钥、请求头或上游原文，未提交时可用原键重试。
- 成功取得模型输出但选择了不存在的编号、夹带编造内容、拒答或不能证明结论，按业务转人工处理。检索依据不足时直接转人工，两者均为 200，持久化一轮。

### 提问与引用示例

`question` 必填，去首尾空白后 1～1000 字符。`product_id` 可省略或为 `null`，提供时限定商品 UUID。每个新问题使用新的 UUID 请求头 `Idempotency-Key`，缺失或格式错误返回 422。返回 `{question,answer}`，分别是落库后的两条消息。以下第一轮基于上文刚创建、尚未编辑的文档。

```http
POST /api/v1/support/sessions/82000000-0000-4000-8000-000000000001/messages
Authorization: Bearer <user-jwt>
Idempotency-Key: 83000000-0000-4000-8000-000000000001
Content-Type: application/json

{"question":"普通订单发货时间？"}
```

```json
{
  "question": {
    "id": "84000000-0000-4000-8000-000000000001",
    "turn_no": 1, "role": "user", "content": "普通订单发货时间？",
    "product_id": null, "provider": null, "outcome": null, "citations": [],
    "created_at": "2026-12-20T09:02:00Z"
  },
  "answer": {
    "id": "84000000-0000-4000-8000-000000000002",
    "turn_no": 1, "role": "assistant",
    "content": "普通订单付款后 48 小时内发货。预售商品按商品页标注的日期发货。",
    "product_id": null, "provider": "mock", "outcome": "answered",
    "citations": [{
      "source_type": "policy", "title": "发货时间",
      "document_id": "81000000-0000-4000-8000-000000000001",
      "document_version": 1, "chunk_id": "85000000-0000-4000-8000-000000000001",
      "snippet": "普通订单付款后 48 小时内发货。预售商品按商品页标注的日期发货。"
    }],
    "created_at": "2026-12-20T09:02:01Z"
  }
}
```

第二轮以新键提交 `{"question":"这件商品的售价和可售库存是多少？","product_id":"44000000-0000-4000-8000-000000000008"}`。以下仅展示响应的 `answer` 对象。`answer.product_id` 固定为空，实际命中的商品 ID 位于引用中。商品片段由后台按命中时的原字段生成，金额单位沿用商品库。

```json
{
  "id": "84000000-0000-4000-8000-000000000004",
  "turn_no": 2, "role": "assistant", "content": "白瓷马克杯售价 26.90，可售库存 12 件，状态已上架。",
  "product_id": null, "provider": "mock", "outcome": "answered",
  "citations": [{
    "source_type": "product", "title": "白瓷马克杯",
    "product_id": "44000000-0000-4000-8000-000000000008",
    "version": 6, "stock_updated_at": "2026-12-20T09:02:15Z",
    "snippet": "name=白瓷马克杯，category=杯具，sale_price=26.90，available_stock=12，status=listed"
  }],
  "created_at": "2026-12-20T09:03:00Z"
}
```

第三轮以新键提交 `{"question":"拆封后能无条件退货吗？"}`。库中只有发货规则，无退货依据。响应的 `answer` 如下。

```json
{
  "id": "84000000-0000-4000-8000-000000000006",
  "turn_no": 3, "role": "assistant",
  "content": "知识库未覆盖，建议转人工客服",
  "product_id": null, "provider": "mock", "outcome": "handoff",
  "citations": [], "created_at": "2026-12-20T09:04:00Z"
}
```

- 每个回答必返 `citations`。`answered` 返回 1～5 项实际采用的证据，`source_type=faq` 的字段与 `policy` 相同。`handoff` 只返回上述固定文案和空数组。商品不存在、同名歧义、仅部分问题有依据或引用失效，均不得补造价格、库存或售后规则。
- 同会话用相同请求键重发相同问题及商品限定时，返回原 200，消息 ID、轮次、引用和时间均不变。同键换内容或并发时其他提问已先提交返回 409。客户端先刷新历史再决定是否续问。不同会话的请求键彼此独立。

## 模块 9 · 经营数据看板

### 看板接口与权限矩阵

首页 `/` 沿用现有登录守卫。管理员和运营查看相同的团队汇总，仅提供以下只读接口。两者都不返回提问原文、引用片段、用户身份、成本或上游凭证。

| 方法与路径 | 输入与成功响应 | admin | operator |
| --- | --- | --- | --- |
| `GET /dashboard/summary` | 无参数 → 200，全库当前汇总 | 查看 | 查看 |
| `GET /dashboard/order-trend` | 可选 `days=7` 或 `days=30` → 200，按日订单量和有效 GMV | 查看 | 查看 |

每次请求从数据库[实时聚合](schema.md#实时汇总口径)，`as_of` 为本次快照时间。两次请求可能读取不同快照。`days` 只影响趋势，不改变汇总。下列示例假定同一时刻的隔离库中只有 5 笔订单，不能用作接口默认值或故障回退。数据库查询失败返回 5xx 和脱敏 `detail`，页面显示加载失败并可重试。

### 经营汇总示例

```http
GET /api/v1/dashboard/summary
Authorization: Bearer <user-jwt>
```

```json
{
  "as_of": "2026-12-20T10:00:00Z",
  "products_by_status": {
    "pending_review": 2, "approved": 1, "rejected": 0, "listed": 3, "delisted": 1
  },
  "comparison_provider": "mock",
  "comparison_alert_count": 1,
  "order_count": 5,
  "effective_gmv": "100.00",
  "low_stock_alert_count": 2,
  "listing": {"succeeded": 2, "failed": 1, "success_rate_pct": "66.67"},
  "rpa": {"succeeded": 1, "failed": 1, "success_rate_pct": "50.00"},
  "support": {
    "question_count": 3, "answered_count": 2, "handoff_count": 1,
    "hit_rate_pct": "66.67", "handoff_rate_pct": "33.33"
  }
}
```

- `comparison_alert_count` 为当前比价来源触发竞品低价预警的商品数。`low_stock_alert_count` 包括已确认但尚未解决的低库存告警。
- `order_count` 含待付款和已取消订单。`effective_gmv` 仅合计当前已付款、已发货和已完成的订单总额，金额与商品库同币种。
- 两类任务各以当前成功数除以成功与失败数之和。`hit_rate_pct`、`handoff_rate_pct` 分别为有据回答数、建议转人工数占全部已提交提问的百分比。`*_pct` 使用两位小数字符串，前端另加百分号。分母为 0 时返回 `null`，显示「—」。空库仍返回全部字段，各计数为 0、金额为 `"0.00"`。

### 订单趋势示例

```http
GET /api/v1/dashboard/order-trend?days=7
Authorization: Bearer <user-jwt>
```

`days` 默认为 7，仅允许整数 7 或 30，其他值如 `days=14` 返回 422。近 30 天请求为 `GET /api/v1/dashboard/order-trend?days=30`。响应固定包含 7 或 30 个 UTC 自然日，含今天，按下单日升序。`start_date` 包含在内，今天截至 `as_of`（不含该时刻），`date` 直接用作横轴，不再按浏览器时区换日。

```json
{
  "as_of": "2026-12-20T10:00:00Z",
  "timezone": "UTC",
  "days": 7,
  "start_date": "2026-12-14",
  "data": [
    {"date": "2026-12-14", "order_count": 2, "effective_gmv": "59.80"},
    {"date": "2026-12-15", "order_count": 0, "effective_gmv": "0.00"},
    {"date": "2026-12-16", "order_count": 1, "effective_gmv": "26.90"},
    {"date": "2026-12-17", "order_count": 0, "effective_gmv": "0.00"},
    {"date": "2026-12-18", "order_count": 0, "effective_gmv": "0.00"},
    {"date": "2026-12-19", "order_count": 1, "effective_gmv": "0.00"},
    {"date": "2026-12-20", "order_count": 1, "effective_gmv": "13.30"}
  ]
}
```

示例中 14 日一笔已付款、一笔待付款，16 日一笔已发货，19 日一笔已取消，20 日一笔已完成。19 日有单无有效销售额，15 日则无订单。若 14 日的已付款订单之后取消，重查时 14 日仍有 2 单，销售额变为 `"0.00"`，全库有效 GMV 变为 `"40.20"`。

## 模块 10 · 全局审计日志

**待确认的接口契约。** [审计表与索引](schema.md#审计表与索引)、[动作码及资源类型](schema.md#审计事件字典)和[写入规则](schema.md#统一写入与安全边界)由服务端统一维护。日志覆盖两种业务角色、匿名安全事件和后台执行者。管理员可查全站。运营没有查询权限，包括本人的记录。

### 审计接口与权限

下表使用完整路径，不带尾斜杠。在 [API 路由汇总](../backend/app/api/main.py) 下注册 `/audit-logs`，沿用 [CurrentAdmin](../backend/app/api/deps.py) 及 `get_current_active_admin`。两个操作独立鉴权，每次按库中有效角色判定，先校验权限再查日志、计数或生成文件。新路由建议放在 `backend/app/api/routes/audit_logs.py`，统一标签 `audit-logs`。OpenAPI 声明 Bearer 认证、列表的 JSON 模型、导出的 `text/csv` 二进制响应及两者的 JSON 错误，供现有生成客户端使用。

| 方法与路径 | admin | operator | 未带令牌 |
| --- | --- | --- | --- |
| `GET /api/v1/audit-logs` | 200，`AuditLogsPublic` | 403 | 401 |
| `GET /api/v1/audit-logs/export` | 200，CSV 附件 | 403 | 401 |

**只开放上述两项读取操作。** 无外部追加、编辑、删除、清空或单独的详情接口。列表行已含安全详情。所有响应设置 `Cache-Control: private, no-store`。应用、代理与错误监控均不记录原始查询串、鉴权头和导出内容。

| 情形 | 响应及留痕 |
| --- | --- |
| 缺少令牌、无效令牌、已删号、账号停用 | 分别沿用 401、403、404、400 及已有 `detail`。未建立有效身份时操作者三项均为空 |
| 运营或已降权的管理员使用旧 JWT | 两接口均为 403，返回 `{"detail":"The user doesn't have enough privileges"}`。即使筛选无效也先拒绝权限。不得返回记录、匹配数、文件名或下载地址 |
| 管理员传请求体、未知参数、重复单值、非法日期或越界参数 | 422。仅返回参数位置和受控原因，例如 `{"detail":"start_date 不能晚于 end_date"}`。不得回显输入值或向浏览器发送 CSV |
| 已授权请求的查询、文件生成或导出留痕失败 | 503，返回 `{"detail":"审计服务暂不可用，请稍后重试"}`。禁止返回空列表或不完整的下载文件 |

前两类拒绝按[安全事件规则](schema.md#关键写入点与对账)每次请求记录一条 `auth.access_denied`。`operation` 仅取 `audit_list` 或 `audit_export`。缺令牌、无效或已删号、停用、越权依次使用 `MISSING_AUTH`、`INVALID_AUTH`、`INACTIVE`、`FORBIDDEN`。拒绝事件写入失败时保留原鉴权错误并告警。

### 审计筛选与分页

两个接口复用 `AuditLogFilters` 和同一个构造查询条件的函数。导出只接受前六项，列表在同一查询模型中再合入 [PageParams](../backend/app/api/automation.py) 的 `skip` 和 `limit`。按原查询参数的多值形式检查重复项，再做类型校验，避免框架静默保留末值。六项均可省略，按 AND 组合。文本去首尾空白，纯空白按省略处理。所有值使用绑定参数。

| 参数 | 规则 |
| --- | --- |
| `action` | 最多 64 字符，精确匹配完整动作码，如 `order.cancel`，不做前缀匹配 |
| `resource_type` | 最多 32 字符，精确匹配主对象类型，如 `order` 或 `kb_document`。两项枚举均来自事件字典，未知值 422，合法但不匹配的组合返回空集 |
| `actor_email` | 最多 255 字符，按 `lower(actor_email) = lower(:actor_email)` 精确匹配历史快照。空身份不命中，地址中的 `+` 在 URL 中编码为 `%2B` |
| `start_date` | UTC 自然日 `YYYY-MM-DD`，含当日零点。省略则无下界 |
| `end_date` | 同格式，含整个结束日。用 `created_at < 结束日次日 00:00:00Z`，省略则无上界。同一天合法，起日晚于止日、无效日期或上界溢出为 422 |
| `keyword` | 1～100 字符，大小写不敏感的字面子串，在 `summary` 或 `resource_id` 的标准 UUID 文本中命中任一项。对 LIKE 的 `%`、`_` 与转义符本身转义。不搜索详情、请求原文或已删除对象的现表数据 |
| `skip`、`limit` | 仅列表支持。整数偏移默认 0 且非负，每页默认 100，范围 1～100。导出带任一分页参数返回 422 |

按 `created_at DESC, id DESC` 排序。沿用[看板的只读快照](../backend/app/dashboard.py#L73-L84)做法，在取得身份快照后结束鉴权事务，再开启 `REPEATABLE READ READ ONLY` 事务。列表的总数与该页共享快照。`count` 为分页前总数。无匹配返回 `{"data":[],"count":0}`，越过末页仅 `data` 为空。每次请求都读新快照，持续写入时翻页或另一次导出的边界可能移动。

例如管理员查询某位运营在同一 UTC 日取消的一笔订单。以下列表和导出使用相同的六项筛选。

```http
GET /api/v1/audit-logs?action=order.cancel&resource_type=order&actor_email=ops%40example.com&start_date=2026-12-20&end_date=2026-12-20&keyword=6b000000&skip=0&limit=20
```

```json
{
  "data": [{
    "id": "aa000000-0000-4000-8000-000000000001",
    "actor_id": "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
    "actor_email": "ops@example.com",
    "actor_role": "operator",
    "action": "order.cancel",
    "resource_type": "order",
    "resource_id": "6b000000-0000-4000-8000-000000000001",
    "summary": "取消订单，退回 2 件",
    "detail_json": {
      "source": "user",
      "order_source": "manual",
      "from_status": "paid",
      "to_status": "canceled",
      "total_quantity": 2,
      "version": 3
    },
    "ip_address": "192.0.2.10",
    "created_at": "2026-12-20T08:56:00Z"
  }],
  "count": 1
}
```

`data` 每项为 `AuditLogPublic`，固定返回上述 11 项。时间为带 `Z` 的 UTC ISO 8601，ID 和 IP 为字符串，详情为对象，可空项显式返回 `null`。登录失败示例使用 `action=auth.login_failure`、`resource_type=auth`、`detail_json={"source":"anonymous","reason_code":"LOGIN_REJECTED"}`，三个操作者字段及 `resource_id` 均为 `null`。

### 审计日志导出

```http
GET /api/v1/audit-logs/export?action=order.cancel&resource_type=order&actor_email=ops%40example.com&start_date=2026-12-20&end_date=2026-12-20&keyword=6b000000
```

1. **相同筛选，全量导出。** 在本次只读快照内按列表相同顺序，用服务端游标分批读出全部匹配行，禁止套用当前页、默认 100 行或静默截断。分批编码到受限的临时文件，禁止把大结果一次性装入内存。关闭游标和读事务后再传输，成功、异常、取消或断连均关闭并清理临时文件。文件不放静态目录或公共报表卷，不返回可复用 URL。
2. **固定格式。** `Content-Type: text/csv; charset=utf-8`，`Content-Disposition: attachment; filename="audit-logs-20261220T090000Z.csv"`，文件名由服务端按生成时 UTC 时间构造。UTF-8 BOM、逗号分隔、CRLF 换行，首行按下列顺序。空集只写 BOM 和表头，可空值写空单元格，`detail_json` 先转紧凑单行 JSON，时间、ID 和 IP 与列表一致。

```csv
id,actor_id,actor_email,actor_role,action,resource_type,resource_id,summary,detail_json,ip_address,created_at
```

3. **逐单元格阻断公式。** 在值格式化之后、CSV 编码之前对每一列检查。原值以制表符、CR、LF 起始，或跳过前导空白、控制字符、BOM 及零宽格式字符后首字符为 `=`、`+`、`-`、`@` 任一时，在**原值最前**加 ASCII 单引号 `'`。例如 `=1+1` 输出为 `'=1+1`，`+ops@example.com` 输出为 `'+ops@example.com`。不改变库内值或列表响应。固定表头按上例输出。数据行由标准 CSV writer 为所有字段加双引号，内层双引号加倍，正确处理逗号和换行。仅做 CSV 引号包裹无法阻止公式执行。
4. **复核并留痕。** 生成完毕后，在发送响应头前开启新的短写事务。重新校验令牌有效期，按用户 ID 从数据库重新读取当前账号并加行锁至事务结束，校验启用状态和角色，禁止沿用 ORM 缓存。失权时丢弃文件并按[权限约定](#审计接口与权限)返回鉴权错误。通过时追加 `audit_log.export` 并提交，`detail_json` 只含 `source=user` 和 `row_count`。行数不含表头，空集记 0。该动作表示服务端生成文件，无法证明浏览器保存成功。记录不在本次快照中，下一次查询可见。生成或留痕失败返回 503。传输中断由客户端提示重试，不改写已有记录。

**联调示例。** 对上例订单，无并发写时列表 `count=1`，CSV 表头后只有一行，与列表首项 ID 相同。若某条件命中 101 行，`skip=100&limit=20` 的末页显示 1 行，去掉分页的导出须返回 101 行。把分页参数原样传给导出则为 422。

### 审计日志页面

- **入口与权限。** 在 [AppSidebar](../frontend/src/components/Sidebar/AppSidebar.tsx) 的管理员分支中增加「审计日志」`/audit-logs`。复用 [布局](../frontend/src/routes/_layout.tsx) 的 `/users/me` 实时检查和 [Admin 路由](../frontend/src/routes/_layout/admin.tsx) 的 `beforeLoad`，未登录回 `/login`，运营直访重定向 `/`，不预取列表。运营直接请求列表或导出，后端均返回 403。
- **筛选与翻页。** 从 OpenAPI 枚举生成动作和资源类型选项，下拉框显示中文标签及稳定代码，另有操作者邮箱、UTC 起止日期、摘要或资源 ID 关键词、查询和重置。校验日期，应用、重置或变更每页条数时回到第 1 页。TanStack Query 键包含当前用户 ID、已应用的六项筛选、`skip`、`limit`。显式传 `skip=(页码−1)×limit`，页面默认每页 20 条，支持 20、50、100，按服务端 `count` 翻页。区分加载、空集和失败重试，窄屏可横向查看。
- **列表与详情。** 列出 UTC 时间、操作者邮箱和角色、动作、资源类型及 ID、摘要、IP 与「详情」。匿名或自动执行按 `source` 标注，空值显示「—」。弹窗展示该行完整日志 ID、可复制的资源 UUID、操作者快照和格式化后的 `detail_json`，便于按同一资源回查。所有字段只作转义文本，支持键盘关闭和焦点返回。无编辑、删除、清空入口。
- **一键导出 CSV。** 按钮标注「导出 CSV」，旁注「全部匹配项」，使用列表已应用的六项条件，去掉分页。草稿未应用时提示先查询或重置。导出仅由点击触发，禁用预取、自动重试和重复点击。用现有带 Bearer 的客户端以 Blob 接收，先核验成功状态和 CSV 类型。JSON 错误即使按 Blob 返回也要解析并走统一错误处理。禁止把错误页当附件或把令牌放进 URL。下载后释放对象 URL。
- **权限变化。** 沿用 [session.ts](../frontend/src/lib/session.ts) 的 403 复核机制。列表和导出均传递取消信号。复核期间隐藏受限数据并停止下载，复核失败保留重试入口。退出、切号、被降权或身份失效时取消在途请求，销毁详情与下载对象，移除审计查询缓存并阻止迟到响应渲染或触发下载。有效运营回首页，身份失效回登录页。不得把数据、邮箱和搜索词持久化到浏览器存储。
