# 模块 0、1 和 1.5 进度清单

模块 0、1 和 1.5 已完成前端适配和隔离环境联调。模块 1.5 复用现有商品主图字段，无需新增数据库迁移。业务库的历史账号核查和模块 0、1 迁移仍需按 [数据模型与迁移方案](schema.md) 和 [接口与权限矩阵](api.md) 完成。

### 前端验证记录

- TypeScript 类型检查、Biome 检查及 Vite 生产构建通过。构建时用 `--outDir dist` 将产物写入 `frontend/dist/`。
- Windows 本机 Chrome、开发模式 FastAPI、隔离 PostgreSQL 19 和 Mailpit 环境中，Playwright **64 项通过**。其中[商品库测试](../frontend/tests/products.spec.ts)通过实际接口验证双角色流转、复审、101 条数据分页及 409 冲突处理。[角色变更测试](../frontend/tests/role-change.spec.ts)模拟 403 和身份复核响应，另用模拟 503 验证列表重试。
- [本地脚本](../frontend/scripts/generate_images.py)已生成登录配图、占位图和三张示例图。商品弹窗已接入独立的[后台生图接口](api.md#模块-15--后台-ai-生成商品图)。

### 后端验证记录

- 模块 0 和 1 的 Docker Compose 和 Windows 本机 pytest 基线均为 **119 项通过**。模块 1.5 的回归结果见下文。Docker 命令和示例运营账号的创建方式见 [后端说明](../backend/README.md#roles-and-products)。
- 在隔离库执行 `fe56fa70289e → bcc6a107aa29 → e604155d1b6e`，使用 `pg_dump` 与 `pg_restore` 验证合成数据可恢复，再回退至旧版并重新升级。`alembic check` 未发现模型差异。商品表降级会删除商品数据。

## 模块 0 · 角色与安全收口

### 后端与迁移

- [x] 核对 `models.py`、`api/deps.py`、`api/routes/users.py`、初始化流程和前端菜单，记录 [现有权限判断](api.md#模板现状)。
- [x] 写明 `is_superuser` 到 `role` 的映射、升级回退顺序、注册关闭范围和两种角色的权限。
- [ ] 清点历史注册账号和启用管理员，停用未授权账号，完成备份及停写安排。
- [x] 修改用户模型和请求、响应模型，追加角色 revision。校验回填后再移除旧列，初始化首个账号时显式指定 `admin`。
- [x] 复用 `CurrentUser` 实现管理员依赖，更新用户、Items、密码恢复邮件预览和测试邮件鉴权。保护个人资料字段、本人账号及最后一名启用管理员。
- [x] 移除 `POST /api/v1/users/signup`，保留管理员建号。确认 `/private/users/` 仅在开发配置下挂载，且只能创建运营。

### 前端

- [x] 删除登录页注册链接、注册页和 `signUpMutation`。用 TanStack Router 插件重建路由树，按 [现有脚本](../scripts/generate-client.sh) 的步骤从开发环境 OpenAPI 重建客户端，检查移除的操作和新增的角色类型。
- [x] 同步侧栏、`/admin` 路由守卫、用户增改表单、角色列及个人设置。新用户默认运营，管理员看不到自删操作。新增用户和改密时排除 `confirm_password`。
- [x] 区分有效会话的权限不足与登录失效，切换账号时清理用户及受限数据缓存。

### 验收

- [x] 在隔离测试库演练空库启动、带数据升级和降级。核对启用与停用用户、两类角色、原 UUID 和 Items 归属。仅空库引导创建管理员，修改管理员邮箱后重启不重建旧账号，也不提升已有同邮箱账号权限。
- [x] 使用生产路由配置检查 OpenAPI 和 TestClient 请求。旧注册入口返回 404 或 405，开发建号接口未挂载，两者均不新增用户。
- [x] 管理员可创建运营、调整他人角色及停用账号。运营请求管理接口返回 403，个人资料提交角色返回 422 且不改变权限。
- [x] 验证角色变化后旧令牌下次请求使用新权限，停用后受保护请求被拒。验证管理员不能自删、并发变更不会清空启用管理员，运营仅能操作自己的 Items。
- [x] 更新 [后端路由测试](../backend/tests/api/routes/) 和 [用户 CRUD 测试](../backend/tests/crud/test_user.py)，运行登录、改密、用户管理、个人设置和 Items 后端回归测试。
- [x] 确认登录页无注册链接，直访 `/signup` 无注册表单。运营看不到 Admin，直访 `/admin` 回到首页。
- [x] 将 [注册测试](../frontend/tests/sign-up.spec.ts) 改为关闭断言，[重置密码测试](../frontend/tests/reset-password.spec.ts) 改用测试夹具建号。运行登录、改密、用户管理、个人设置和 Items 前端回归测试。

## 模块 1 · 商品库前后端与验收

### 后端

- [x] 定义 `products` 字段、金额精度、[商品接口](api.md#商品接口权限矩阵)、搜索筛选及 [状态流转](api.md#商品状态流转)。
- [x] 实现 SQLModel 表及输入输出模型，在角色 revision 后追加商品表、约束和索引。验证升级及备份后的降级演练不影响原有用户和个人条目。
- [x] 注册 `/products` 路由，完成创建、列表、详情、部分更新和删除。实现同条件计数、稳定排序和服务端分页。
- [x] 独立实现状态接口，事务内校验角色和当前状态。资料变更触发复审，状态和更新时间同步提交。
- [x] 在 [测试夹具](../backend/tests/conftest.py) 中创建并清理临时数据库，使用 pytest 和 TestClient 覆盖两种角色及匿名请求。

### 前端

- [x] 从 OpenAPI 重新生成客户端并核对 `ProductsService`。新增 `/products` 页面和侧栏入口，保留原有 `/items`。
- [x] 实现列表、详情、主图预览、新增和编辑表单，展示成本、售价、类目、来源、状态与时间。校验金额和主图地址，支持清空图片。
- [x] 接入名称搜索、类目、来源平台、状态筛选及服务端分页。条件变化时回到首页，覆盖加载、无结果和请求失败提示。
- [x] 按角色及状态显示审核、上下架和删除操作。删除前确认，编辑引发复审时提示用户，写入成功或状态冲突后刷新相关数据。

### 验收

- [x] 运营录入 → 管理员看到待审核商品并通过 → 运营上架、下架 → 原资料直接重新上架。验证双方看到相同数据、时间戳正确，删除个人账号不删除商品。
- [x] 分别修改已审核、已下架商品，均回到待审核，重新审核前上架返回 409。已上架时编辑和管理员删除均返回 409，下架后管理员可删除，删除后查详情返回 404。
- [x] 验证缺令牌 401、运营审核或删除 403、重复或跳步流转 409、非法金额及普通更新夹带状态 422。并发上架只成功一次，失败请求不改数据。
- [x] 准备 101 条匹配数据，核对名称与三项筛选组合、翻页无重复遗漏、`count` 不随页码变化、无结果和越过末页的不同响应。
- [x] Playwright 用两种角色走完商品录入、审核、上下架、复审及删除流程，核对按钮与接口权限一致。运行前端构建及端到端回归，结果见上方验证记录。

## 模块 1.5 · 后台 AI 生成商品图

- [x] [Compose](../compose.yml) 仅向后端透传三项可选配置，提供[空占位符](../.env.example)，使用独立的 `product-images` 数据卷。已通过 `docker compose config --quiet`。
- [x] 在[商品接口](../backend/app/api/routes/products.py)复用登录鉴权，[生图服务](../backend/app/product_images.py)兼容 `inlineData` 和 `inline_data`。校验并保存图片后返回可直接预览的绝对地址。
- [x] 重建 OpenAPI 客户端，在[新增和编辑弹窗](../frontend/src/components/Products/ProductForm.tsx)接入补充描述、生成等待、预览回填和错误提示。
- [x] Windows 本机和 Docker 临时容器全量 pytest 均为 **134 项通过**，含原有 119 项和[新增 15 项](../backend/tests/api/routes/test_product_images.py)。测试使用隔离 PostgreSQL 数据库，覆盖未登录、双角色生图、参数校验、缺配置、拒绝明文 HTTP、网络异常、超时和静态图片读取。Docker 镜像构建通过，测试容器中三项 Gemini 配置均留空。
- [x] TypeScript、改动文件的 Biome 检查和 Vite 生产构建通过。Chrome 下 Playwright 登录准备及[商品库 5 项测试](../frontend/tests/products.spec.ts)通过，验证等待时禁止重复提交、成功后换图保存并触发复审、失败保留原图。
- [x] 另用 Chrome 从新增商品弹窗请求真实后端，仅模拟 Gemini 上游。确认 WebP 文件能在弹窗预览，保存并刷新列表后仍可加载。所有测试均未使用真实生图额度。

### 本机试用

已有模块 1 数据库的环境可在项目根目录执行以下命令。它会重新构建包含前端的后端镜像并载入 `.env`。首次部署请先按[后端说明](../backend/README.md#roles-and-products)完成数据库准备。

```sh
docker compose up -d --build --wait backend
```

从 [商品库](http://localhost:8000/products) 登录，新增商品或编辑未上架商品。填写名称和类目，可选填补充描述，点击「AI 生成商品图」。确认预览后点「保存」。真实请求会使用已配置的 Gemini 额度。
