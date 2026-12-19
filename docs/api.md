# 接口、菜单与权限

模块 0、1 和 1.5 已在隔离环境验收，模块 2、3 为待实施契约。字段与约束见 [数据模型](schema.md)，验证步骤见 [进度清单](progress.md)。业务接口统一使用 `settings.API_V1_STR`，默认前缀为 `/api/v1`，下表省略此前缀。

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
- 延续模板错误语义。缺少令牌返回 401，无效令牌或角色不足返回 403，令牌关联账号不存在返回 404，账号停用返回 400。[前端全局处理](../frontend/src/main.tsx) 目前遇到 401 或 403 都会清除令牌。目标是在业务接口返回 403 后复核当前用户，身份仍有效则提示无权限并更新菜单，身份失效才返回登录页。复核请求本身不得递归重试。

### 菜单与页面权限矩阵

| 入口 | admin 管理员 | operator 运营 |
| --- | --- | --- |
| Dashboard `/`、Items `/items` | 可见、可访问 | 可见、可访问，条目仅本人 |
| Admin `/admin` | 可见，管理账号与角色 | 隐藏，直接访问重定向至 `/` |
| 商品库 `/products`（模块 1 新增） | 查看、录入、编辑、审核、上下架、删除 | 查看、录入、编辑、上下架，隐藏审核和删除 |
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
| `PUT /products/{id}` | `ProductUpdate` → `ProductPublic` | 非上架状态可编辑 | 同左 |
| `PATCH /products/{id}/status` | `ProductStatusUpdate` → `ProductPublic` | 审核、上架、下架、重新上架 | 上架、下架、重新上架 |
| `DELETE /products/{id}` | UUID → `Message` | 仅非上架状态可物理删除 | 禁止 |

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
| `status` | 可选，精确匹配四种状态之一 |
| `skip`、`limit` | 偏移量默认 0 且非负，每页默认 100，范围 1–100 |

所有条件按 AND 组合。用相同条件分别查询页数据和分页前的总数 `count`，按 `created_at DESC, id DESC` 稳定排序后执行 `offset(skip).limit(limit)`。无匹配时返回 `{"data":[],"count":0}`，翻过末页则 `data` 为空且保留真实总数。

例如 `GET /api/v1/products/?q=马克杯&category=杯具&source_platform=1688&status=pending_review&skip=0&limit=20` 返回符合上述条件的前 20 条和匹配总数。前端将筛选条件和分页参数放入 TanStack Query 的查询键，条件变化时重置 `skip`。以服务端 `count` 翻页，避免像示例 Items 页一样只在首批 100 条上做本地分页。

### 商品状态流转

创建时服务端固定写入 `pending_review`（待审核）。状态接口只接收目标状态，例如 `{"status":"approved"}`。表中前四行是该接口允许的全部流转，最后一行由资料编辑自动触发。

| 当前状态 | 操作 | 结果状态 | 可执行角色 |
| --- | --- | --- | --- |
| `pending_review` 待审核 | 审核通过 | `approved` 已审核 | 仅 admin |
| `approved` 已审核 | 上架 | `listed` 已上架 | admin、operator |
| `listed` 已上架 | 下架 | `delisted` 已下架 | admin、operator |
| `delisted` 已下架 | 原资料未变，重新上架 | `listed` 已上架 | admin、operator |
| `approved` 或 `delisted` | `PUT` 实际改变任一业务字段 | `pending_review` 待复审 | admin、operator |

- 待审核时编辑仍为待审核。资料无实质变化时保留原状态及更新时间。上架中编辑或由管理员删除均返回 409，须先下架。下架后改动资料须再次审核才能上架。
- 重复设置当前状态、跳过审核上架、通过状态接口直接退回待审核等表外流转均返回 409。运营尝试审核或删除返回 403。商品不存在返回 404。非法 UUID、枚举、金额或分页参数等输入错误返回 422。
- 编辑、流转和删除在同一事务内锁定目标行，按数据库最新状态校验，再写入并提交。资料、状态和 `updated_at` 同步更新，失败则回滚。并发重复上架最多成功一次，其余返回 409。前端按角色与当前状态共同显示操作，冲突时刷新详情和列表。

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

## 模块 2、3 的公共接口约定（待实施）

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

运营调用 `POST /api/v1/selection/candidates/33333333-3333-4333-8333-333333333333/import`，无请求体，首次成功返回 200。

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
