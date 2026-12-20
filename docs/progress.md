# 模块 0 至 10 进度清单

**模块 0～10 已全部交付。** 以 `50f9706` 为基线，[679 项 pytest](#模块-10-后端实测) 和 [106 项 Playwright](#模块-10-前端实测) 共 785 项全部通过。[静态资源 P1 已关闭](#静态资源双路径复验)。下文保留各阶段的原始基线、方案及测试记录。

| 最终验收项 | 关闭依据 |
| --- | --- |
| P0-01 应用凭据与端口 | 本机独立轮换签名密钥和初始管理员口令，同步已有账号的 Argon2id 哈希。重建 API 与 worker 后，管理员登录、令牌校验和健康检查通过。开发后端仅发布到 `127.0.0.1:8000`。 |
| P1-01 交付文档 | [README](../README.md) 和[三分钟演示](demo-script.md)已同步审计页面、CSV 导出、静态资源复验和全量测试结果。 |
| P1-02 Watch 排除 | [后端同步规则](../compose.override.yml)显式排除 `app/frontend`。Windows 下跳过 `app` 目录整体复制，保留普通子文件同步，详见[隔离复验](#静态资源双路径复验)。 |
| P1-03 前端行尾 | [Git 属性](../.gitattributes)规定 `frontend/src` 与 `frontend/tests` 使用 LF，直接执行 `biome check src tests` 通过。 |

[模块 8 · AI 智能客服](#智能客服开发顺序)和[模块 9 · 经营数据看板](#看板开发顺序)已完成[后端隔离库验证](#模块-89-后端验证)和[前端联调](#模块-89-前端验证)。当前 Alembic head 为 `a71c6d5f6cbe`。

[模块 4 · 人工审核闭环](#模块-4--人工审核闭环)和[模块 5 · 自动上架与失败重试](#模块-5--自动上架与失败重试)已完成前后端联调和隔离库双角色验收。本次未迁移业务库。模块 0～5 的勾选项保留当时的验收结果，模块 6、7 已完成前后端联调和隔离库双角色回归，结果见[前端验证记录](#模块-67)。影刀使用模拟执行器，真实客户端联调仍待完成。按[新版状态机](api.md#商品状态流转)，审核决定统一在人工审核页提交，下架后须重新送审并通过才能再上架。

模块 0、1 和 1.5 已完成前端适配和隔离环境联调。模块 1.5 复用现有商品主图字段，无需新增数据库迁移。业务库的历史账号核查和模块 0、1 迁移仍需按 [数据模型与迁移方案](schema.md) 和 [接口与权限矩阵](api.md) 完成。

[自动选品](#模块-2--自动选品)和[自动比价](#模块-3--自动比价)已完成前后端联调和隔离库验收。两页沿用登录守卫，根据当前账号的角色显示可用操作。本次未迁移业务库。

### 前端验证记录

> 下方历次 `--outDir dist` 仅为历史测试记录。整站构建应使用默认输出目录 `backend/app/frontend/`。构建路径保护已生效，见[静态资源双路径复验](#静态资源双路径复验)。

#### 模块 8、9 前端验证

- 对照本地 FastAPI 源码导出的 OpenAPI 和运行中的 `/api/v1/openapi.json`，路径和模型定义一致。重建 `SupportService`、`DashboardService`、类型及路由树。RPA 与看板的 `Summary` 同名，原 RPA 页面及测试仅调整类型导入。
- [知识库管理](../frontend/src/routes/_layout/support_.documents.tsx)支持按类型、标题或正文查询、分页、查看全文、版本和分块数。仅管理员可新增、编辑和删除，写入时校验版本，遇到编辑冲突保留草稿。[知识库测试](../frontend/tests/documents.spec.ts)覆盖双角色权限、401 字符分块、版本冲突和窄屏分页。
- [AI 智能客服](../frontend/src/routes/_layout/support.tsx)沿用登录守卫和账号清理逻辑。两种角色只能访问本人会话，可新建、切换、翻页和按商品提问。[会话测试](../frontend/tests/support.spec.ts)覆盖同浏览器切换账号、问答顺序、来源删除及改价后的历史引用、模拟标识、转人工、回执丢失后同键重发和 409 后刷新历史。
- [经营数据看板](../frontend/src/routes/_layout/index.tsx)读取团队汇总和订单趋势。按 UTC 下单日展示订单量、有效销售额，切换近 7 天或近 30 天只刷新趋势。[看板测试](../frontend/tests/dashboard.spec.ts)核对双角色真实接口、零值与不可计算的比率、单独重试、缺日和跨时区日期。仅测试用例为边界条件和错误响应提供受控数据。
- TypeScript 6.0.3（含测试）、Biome 2.6.9 Lint 和按 LF、CRLF 分组的 `biome check` 通过。当时在 `frontend/` 覆盖 Vite 8.3.8 输出至 `frontend/dist/`，未更新本机 FastAPI 托管目录，见 [P1](#静态资源-p1-关闭方案)。已在 1366 和 390 像素宽度检查三个页面。
- 使用本机 Chrome 和 Playwright 1.65.1 运行[全量隔离回归](../frontend/scripts/isolated_playwright.py)，**100 项通过，0 失败，0 跳过**，含登录准备和模块 8、9 新增的 10 项。临时 PostgreSQL 18 升级至 `a71c6d5f6cbe`，客服使用 `SUPPORT_LLM_PROVIDER=mock` 和实际检索服务。未调用外部模型。补充联调在另一临时库完成一笔订单和两轮提问，核对汇总、7 天和 30 天趋势中的有效 GMV 均为 59.80 元，命中率与转人工率各为 50.00%。回归结束后已核实临时 PostgreSQL、Mailpit 容器以及登录态、报告、导出文件和截图均已清理。

#### 本机查看模块 8、9

只读检查本机数据库版本为 `a71c6d5f6cbe`。本次前端联调未迁移业务库。其他环境若版本较旧，先按[迁移与回退](schema.md#模块-89-的迁移与回退)完成备份、停写及升级。API 与 worker 共用包含前端的镜像，在项目根目录执行以下命令。

```sh
docker compose up -d --build --wait backend worker
```

登录后打开[经营数据看板](http://localhost:8000/)、[AI 智能客服](http://localhost:8000/support)或[知识库管理](http://localhost:8000/support/documents)。客服默认 `mock` 模式使用真实知识库和商品资料，不调用外部模型。

#### 模块 6、7

- 从本地开发模式 FastAPI 重新生成 `RpaService`、`InventoryService`、`OrdersService`、相关类型及路由树。与运行中的 `/api/v1/openapi.json` 对照，模块 6、7 的 21 条路径、24 个操作和 41 个关联模型定义一致，其中影刀客户端的拉取与回执接口仅用于契约比对。原 Items 与自动选品仅适配同名类型的引用。
- [影刀 RPA 测试](../frontend/tests/rpa.spec.ts)覆盖管理员签发、轮换、撤销、过期时间和作用域校验、一次性明文展示及权限降级。运营提交审核通过的商品，模拟执行器首次拒绝，重试成功后核对两条执行记录。两种角色分别下载并检查 CSV 和 XLSX 文件。通过受控响应验证派发、运行、终态停止轮询及重试上限。
- [库存测试](../frontend/tests/inventory.spec.ts)验证管理员阈值、运营入库与盘点、低库存筛选、确认告警、恢复至阈值自动解决、流水和回执丢失后的幂等重发。[订单测试](../frontend/tests/orders.spec.ts)验证仅选已上架商品、缺货不扣库存、订单状态流转、手动与模拟外部订单、待付款和已付款订单取消。逐商品核对退回数量、库存和流水，并检查下架后删除有订单历史的商品时的 409 提示。
- TypeScript 6.0.3 类型检查（含测试）、Biome 2.6.9 Lint 和按 LF、CRLF 分组的 `biome check` 均通过。在 `frontend/` 运行 `npm run build -- --outDir dist` 完成生产构建。使用演示数据检查了 1366 和 390 像素宽度下的三个列表页面。
- 本机 Chrome 全量 Playwright 1.65.1 回归 **89 项通过，0 失败，0 跳过**，含登录准备和 10 项新增回归。按[隔离回归命令](#本机验证模块-45)运行，临时库升级至 `4a76912d1202`。脚本仅在测试 worker 内让名称以 `E2E影刀重试-` 开头的首件商品第一次填表失败。使用 `RPA_EXECUTOR=mock`，导出目录位于临时目录。回归后已确认临时 PostgreSQL、Mailpit 容器和包含登录态、测试报告及报表的临时目录移除。未迁移业务库，未连接真实影刀客户端。

#### 本机查看模块 6、7

确认数据库已升级至 `4a76912d1202`。旧库请先按[后端部署说明](../backend/README.md#rpa-orders-and-inventory)停写、备份并完成迁移。API 和 worker 共用包含前端的镜像，在项目根目录执行以下命令。

```sh
docker compose up -d --build --wait backend worker
```

登录后打开[影刀 RPA](http://localhost:8000/rpa)、[库存管理](http://localhost:8000/inventory)或[订单管理](http://localhost:8000/orders)。默认模拟执行器使用离线报表样例。已有商品默认库存为 0，下单前须先上架并入库或盘点。

#### 模块 4、5

- 从本地开发模式 FastAPI 的 OpenAPI 重新生成 `ReviewsService`、`ListingService`、商品版本与状态类型，并重建路由树。两个新页面都沿用登录守卫。管理员和运营均可查看队列、比价预警及审核历史，仅管理员可以通过或驳回。
- [人工审核测试](../frontend/tests/reviews.spec.ts)覆盖队列筛选与分页、过期版本、价差比例从 20.08% 降到 8.03% 后解除预警、驳回暂存与重提、还原原值被拒、删除后按原商品 ID 查历史。[商品库](../frontend/tests/products.spec.ts)、[权限变化](../frontend/tests/role-change.spec.ts)和[选品导入](../frontend/tests/selection.spec.ts)用例已切换至新版审核流程。
- [自动上架测试](../frontend/tests/listing.spec.ts)使用实际 API 与离线 worker 验证单件、批量、首次拒绝后重试、两次执行日志和平台结果。模拟回执丢失后以原请求键重发。另用受控响应验证排队、执行、成功后停止轮询，以及结果待确认时禁止重复操作。
- TypeScript 6.0.3（含测试）、Biome 2.6.9 全量源码与测试 Lint 和格式检查、Vite 8.3.8 生产构建通过。Windows 工作区按文件原有的 LF、CRLF 分组执行 `biome check`。在 `frontend/` 执行 `npm run build -- --outDir dist`，构建产物保存在 `frontend/dist/`。
- Windows 本机 Chrome 与 Playwright 1.65.1 [全量隔离回归](#本机验证模块-45)共 **79 项通过，0 失败，0 跳过**，含登录准备和 8 项新增审核、上架测试。临时库升级至 `33d5ee994f09`。回归结束后已核实测试数据库和邮箱容器移除，临时登录态及报告随测试目录清理。未调用真实上架平台。

#### 模块 0～3 历史记录

- Node.js 24.15.0、TypeScript 6.0.3、Biome 2.6.9、Vite 8.3.8。已从开发模式 FastAPI 的 OpenAPI 定义生成 `SelectionService`、`ComparisonService` 和类型。含测试的类型检查、源码和测试的 Lint、改动文件的 Biome 检查及生产构建均通过。Windows 工作区的部分旧文件使用 CRLF，统一为 LF 的临时副本通过全量 Biome 检查。构建用 `npm run build -- --outDir dist` 将产物写入 `frontend/dist/`。
- Windows 本机 Chrome 159.0.8154.108、Playwright 1.65.1、开发模式 FastAPI、独立 worker、临时 PostgreSQL 18.7 和 Mailpit 环境中，**70 项通过，0 失败，0 跳过**，含登录准备。回归覆盖登录、[权限变更](../frontend/tests/role-change.spec.ts)、[商品审核与复审、AI 生图回填、101 条分页和 409 冲突](../frontend/tests/products.spec.ts)。AI 生图使用模拟响应。
- [选品测试](../frontend/tests/selection.spec.ts)和[比价测试](../frontend/tests/comparison.spec.ts)共新增 5 项。3 项通过实际 API 和离线采集器验证双角色流程，另 2 项模拟候选分页及导入冲突、整批失败及预警舍入边界。未调用外部平台。
- 复测时将 API 和 worker 指向同一个一次性空库，升级至 `b268672fd01a`，初始化管理员，启动 Mailpit 和 `mock` 报价器，再为 Playwright 设置 `PLAYWRIGHT_ISOLATED_DB=1`。未设置时跳过上述 3 项实际采集测试。任务和候选没有删除接口，样本会跨任务去重，每轮完成后销毁测试库和临时邮箱。
- [本地脚本](../frontend/scripts/generate_images.py)已生成登录配图、占位图和三张示例图。商品弹窗已接入独立的[后台生图接口](api.md#模块-15--后台-ai-生成商品图)。

### 后端验证记录

- 模块 0 和 1 的 Docker Compose 和 Windows 本机 pytest 基线均为 **119 项通过**。模块 1.5 的回归结果见下文。Docker 命令和示例运营账号的创建方式见 [后端说明](../backend/README.md#roles-and-products)。
- 在隔离库执行 `fe56fa70289e → bcc6a107aa29 → e604155d1b6e`，使用 `pg_dump` 与 `pg_restore` 验证合成数据可恢复，再回退至旧版并重新升级。`alembic check` 未发现模型差异。商品表降级会删除商品数据。
- 模块 2、3 在 Windows 本机和 Docker 临时容器中分别通过 **250 项 pytest**，原有 140 项，新增 110 项。新增测试包括[选品](../backend/tests/api/routes/test_selection.py) 31 项、[比价](../backend/tests/api/routes/test_comparison.py) 28 项、[数据源](../backend/tests/test_providers.py) 42 项、[执行器](../backend/tests/test_worker.py) 6 项及[迁移](../backend/tests/test_automation_migrations.py) 3 项。两次均有 AnyIO 使用旧 pytest 接口、开发数据库使用默认密码的警告。真实适配器使用模拟 HTTP 响应验证，未调用外部服务。
- PostgreSQL 18.7 隔离空库及合成数据恢复库均通过 `e604155d1b6e → de35d9679019 → b268672fd01a` 升级、逐版回退及重新升级，`alembic check` 无差异。用 `pg_dump` 和 `pg_restore` 分别验证商品版本与新版备份，核对用户、Items、原有与导入商品、候选关联及价格历史。退至商品版本会移除七张新表和查重索引，保留正式商品。
- Windows 使用 Python 3.14.4、pytest 9.2.0、SQLModel 0.0.50 和 Alembic 1.20.1。Ruff 0.17.6 检查与格式校验、mypy 2.4.1、`uv lock --check` 及 `docker compose config --quiet` 通过。Docker 临时库验证了定时单轮领取与持续执行手动任务。[后端说明](../backend/README.md#selection-and-price-comparison)提供迁移、配置和启动命令。

- 模块 4、5 在 Windows 本机及 Docker Compose 临时容器中各有 **319 项 pytest 通过，0 失败，0 跳过**。保留原有 252 项，新增 67 项，包括[审核](../backend/tests/api/routes/test_reviews.py) 22 项、[商品](../backend/tests/api/routes/test_products.py) 2 项、[上架接口](../backend/tests/api/routes/test_listing.py) 23 项、[上架执行和恢复](../backend/tests/test_listing_worker.py) 17 项及[迁移](../backend/tests/test_review_listing_migrations.py) 3 项。两次均有 AnyIO 的 pytest 接口弃用警告及开发库默认口令警告。
- PostgreSQL 18.7 隔离空库与合成恢复库完成 `b268672fd01a → b6e22dc37710 → 33d5ee994f09` 升级、逐版降级和再次升级。单一 head，`alembic check` 无差异。通过 `pg_dump` 和 `pg_restore` 核对两个版本的数据，验证恢复历史后重新审核成功、幂等键保留、旧失败任务无法重试。未修改业务库。
- 独立 worker 进程在 `--once` 和持续运行模式下均处理了选品、比价、上架三类任务。仅使用离线样本和测试替身。真实上架保留授权适配器注册接口，未接入平台时明确失败。Ruff 检查及格式、mypy、ty、`uv lock --check` 和当前及示例 Compose 配置校验通过。部署和回退见[后端说明](../backend/README.md#reviews-and-automated-listing)。

- 模块 6、7 在 Windows 本机和 Docker Linux 容器分别运行全量 pytest，均为 **380 项通过，0 失败，0 跳过**。原有 319 项，新增 [RPA 接口](../backend/tests/api/routes/test_rpa.py) 与 [worker](../backend/tests/test_rpa_worker.py) 共 25 项、[库存](../backend/tests/api/routes/test_inventory.py) 和 [订单](../backend/tests/api/routes/test_orders.py) 共 32 项、[迁移](../backend/tests/test_rpa_inventory_migrations.py) 4 项。两次各有一条 AnyIO 关于 pytest 10 的弃用警告。使用同一份后端源码、独立临时库、离线影刀和模拟外部订单，未调用真实平台。
- PostgreSQL 18.7 空库和含模块 0～5 合成数据的 `pg_restore` 恢复库均完成 `33d5ee994f09 → ff925444a3fc → 4a76912d1202` 升级、逆序降级和再升级。单一 head，`alembic check` 无模型差异。验证在途或结果未确认的影刀任务、未撤销 Token、未完成订单和活动告警会阻止降级。恢复新版数据库和匹配的 XLSX 备份后，核对入库 5、扣减 2、取消退回 2，三笔流水净额与库存均为 5，告警已解决，回执和文件均保留。
- Ruff 检查和格式、mypy、ty、`uv lock --check`、当前与示例环境的 Compose 校验通过。测试只使用本次生成的临时数据库，未迁移业务库。部署、签名配置、共享报表卷和回退见 [后端说明](../backend/README.md#rpa-orders-and-inventory)。

#### 模块 8、9 后端验证

- Windows 本机 Python 3.14.4、pytest 9.2.0、SQLModel 0.0.50、Alembic 1.20.1。后端全量 **425 项通过，0 失败，0 跳过**。本次收集原有 382 项，新增 43 项，包括[知识库管理](../backend/tests/api/routes/test_support.py) 6 项、[检索](../backend/tests/test_retrieval.py) 5 项、[会话](../backend/tests/api/routes/test_support_sessions.py) 7 项、[模型适配](../backend/tests/test_support_llm.py) 14 项、[看板](../backend/tests/api/routes/test_dashboard.py) 8 项和[迁移](../backend/tests/test_support_migrations.py) 3 项。AnyIO 的 pytest 接口弃用和开发库默认口令各有一条警告。
- 通过 Ruff 0.17.6 检查和格式校验、mypy 2.4.1（含测试）、ty（应用）、`uv lock --check`、当前配置及仅用 `.env.example` 的 Compose 校验。默认 `mock`，上游测试使用 HTTP 模拟响应，未调用真实模型。客服按词项和条款核验，无法确认适用条件时返回转人工。该次后端验收未执行 CI，后续前端结果见[前端验证记录](#模块-89-前端验证)。
- 在现有 PostgreSQL 18.7 容器内创建独立临时库。空库及合成恢复库均完成 `4a76912d1202 → a71c6d5f6cbe → 4a76912d1202 → a71c6d5f6cbe`，单一 head，`alembic check` 无差异。用 `pg_dump` 与 `pg_restore` 验证旧库与客服四表恢复，原有 25 张业务表逐行一致，重放保留消息 ID、引用和轮次。未迁移业务库。
- `EXPLAIN (ANALYZE, BUFFERS)` 在 5,000 件商品、5,000 个分块并整理 GIN 待处理列表后，选择性查询命中 `ix_products_kb_terms`、`ix_products_selection_lookup` 和 `ix_kb_chunks_terms`。看板汇总与趋势每次各用两条 SELECT，分别取快照时间和聚合结果，不含鉴权和事务控制。
- 看板合成库含 200 件商品、600 个比价目标、2 万个终态批次、6 万条快照、2 万笔订单和 10 万条明细。汇总顺序扫描商品、订单头、比价批次和快照，内存排序，未扫描订单明细。该次执行约 21.3 ms，核对 200 件预警和 GMV `100000.00`。7 天、30 天趋势分别使用 `ix_orders_status` 和 `ix_orders_created`，约 0.15 ms 和 0.27 ms。耗时仅为该次隔离库观测值。

部署时在项目根目录执行下列命令。先停止新请求并排空在途任务，确认每步成功后再继续。建商品表达式索引期间需要停写窗口，详见[迁移与回退](schema.md#模块-89-的迁移与回退)。

```powershell
docker compose config --quiet
docker compose build backend
docker compose up -d --wait db
docker compose stop worker backend
# 停写后备份数据库和已有导出文件，验证可恢复后继续
docker compose run --rm --no-deps backend sh -ec 'alembic upgrade head && alembic check && alembic current'
docker compose up -d --no-deps --force-recreate --wait backend worker
docker compose ps backend worker
```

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

## 模块 2 · 自动选品

### 选品开发顺序

- [x] **1. 数据与迁移**　按[选品模型](schema.md#模块-2--自动选品)实现任务、执行日志、候选和去重键，接在 `e604155d1b6e` 后生成选品 revision。验证正式库非唯一查重索引、定时触发唯一约束和在途执行限制。
- [x] **2. 采集器**　按[数据源契约](api.md#选品数据源)实现固定样本与真实 HTTP 适配器。统一平台代码、热销顺序、商品字段与逐条校验。提供可注入时钟、超时和错误样本，默认本地演示及自动化测试无需联网。
- [x] **3. 任务与执行器**　实现任务配置、启停、手动入队和到期扫描。提供持续执行及单轮执行入口，覆盖领取、超时回收、批次去重、事务提交、脱敏日志和查询。记录本地启动与单轮执行方法。
- [x] **4. 候选导入**　按[选品权限](api.md#选品接口与权限)接入列表、筛选、分页和导入。复用商品校验，原子创建待审核商品并回写关联。处理并发、重试、正式库冲突和已删除关联。
- [x] **5. 页面联调**　重建 OpenAPI 客户端，新增[自动选品](../frontend/src/routes/_layout/selection.tsx)入口。两角色均可查看任务、执行日志和候选，手动执行和导入。仅管理员显示配置和启停操作。轮询到终态，导入后同步候选与商品列表并提供商品详情入口。

### 选品验收

- [x] 在空候选库用[杯具样本](api.md#选品数据源)手动触发，核对 202 → 完成，抓取 2、新增 1、去重 1、无效 0。跨任务重跑新增 0、去重 2。检查日志的触发人、参数、开始和结束时间及候选首次来源。
- [x] 用固定时钟在 UTC 08:00 配置 60 分钟间隔，手动执行不改变 09:00 计划。暂停调度到 10:31，两个执行器同时恢复只补一批，下次为 11:00。验证修改间隔、仅手动、停用、重新启用和在途冲突 409。
- [x] 覆盖同平台同 ID 改名、不同 ID 同名同类目、无 ID 的空白和大小写差异、同名不同类目及两键冲突。并发抓取不产生重复或无键候选，已导入记录不重新进入未导入列表。
- [x] 用本地模拟上游验证切换 `real` 时的参数和映射。覆盖空批、部分无效、全无效、缺配置、超时、写入回滚和中断回收。检查计数、脱敏原因及迟到结果不覆盖终态，失败后可重新触发。
- [x] 两角色并发导入同一候选只新增一件 `pending_review` 商品，六字段一致。模拟关联回写失败时商品也回滚。已有同名同类目商品或原商品删除后重试返回 409。手工创建仍允许同名，账号删除不清除共享数据。
- [x] pytest 覆盖匿名 401、运营改配置或审核 403、越界字段 422 和筛选分页。走通运营导入 → 管理员审核 → 运营上架、下架 → 改价待复审，重复导入不改变商品状态。
- [x] 用 Playwright 验证任务新建、编辑与启停，运营手动执行后抓取 2 条、新增 1 条、去重 1 条。验证筛选分页、按钮权限、导入后提示 `pending_review`、审核、上下架及改价复审。

## 模块 3 · 自动比价

### 比价开发顺序

- [x] **1. 数据与迁移**　按[比价模型](schema.md#模块-3--自动比价)在选品 revision 后创建目标、批次和快照。验证同商品复合外键、目标唯一性、单批单目标唯一性及历史查询索引。
- [x] **2. 目标与报价**　按[比价权限](api.md#比价接口与权限)实现目标查询、新增和启停。注册淘宝、拼多多、京东、1688 的平台代码，接入离线多轮样本及可配置的报价器，统一单件价与失败原因。
- [x] **3. 手动刷新**　复用执行器，实现按商品提交、冻结目标集和当时售价、逐目标采集、追加快照、查询进度。区分成功、部分失败、全失败和整批中断。
- [x] **4. 汇总与历史**　按[计算口径](schema.md#汇总与预警口径)判定异常、筛选有效报价、计算四项指标和低价预警，支持按平台、目标、批次、来源、结果与时间范围查询历史。
- [x] **5. 页面联调**　新增[自动比价](../frontend/src/routes/_layout/comparison.tsx)入口，总览每页 10 件，按商品读取汇总。批量刷新对本页勾选的商品分组提交，每组最多 3 件，逐件提示提交失败原因。在商品详情展示多平台快照、我方售价、最低价、最高价、带符号价差和百分比、异常及低价标记、刷新时间、历史和趋势。两角色可刷新，仅管理员可添加、启停目标。

### 比价验收

- [x] 同一商品同平台同 SKU 重复绑定返回 409。跨平台同 SKU、同平台不同 SKU 可共存。运营维护目标返回 403，跨商品访问目标或执行详情返回 404，无启用目标、并发重复刷新及执行中变更目标返回 409。
- [x] 以[汇总示例](api.md#比价汇总与价格历史)首轮采集淘宝 24.90、京东 32.00，我方售价 29.90。核对最低 24.90、最高 32.00、价差 5.00、比例 20.08%，仅触发低价预警。
- [x] 次轮淘宝降至 12.45，恰好下跌 50%，保留异常快照并排除。京东仍为 32.00，最低与最高均为 32.00，价差 −2.10、比例 −6.56%，无低价预警。下一轮仍用淘宝 24.90 作参考，不能用异常价。
- [x] 覆盖涨幅恰好 50%、低价阈值恰好 10% 与显示舍入到 10.00% 但实际未达阈值、同价、我方零售价、竞品零价或负价、超精度及币种或规格不符。无正常报价时接口返回四项均为空。
- [x] 模拟单平台超时、全失败、全部异常和整批中断。核对状态、计数、脱敏错误、异常标记、无旧价补位和迟到写入被拒。多轮历史可追溯，停用目标退出汇总但保留历史。验证时间边界、分页和模拟与真实来源隔离。
- [x] 两角色调用刷新和历史接口。刷新期间修改未上架商品的售价，汇总按新售价重算，原批次售价保持不变。验证四种商品状态下比价均不改商品及时间戳，已上架商品仍不可删，管理员删除非上架商品后对应比价数据清除。
- [x] 两角色从商品详情刷新并查看历史。验证 10% 低价预警、50% 异常波动、异常价排除、无正常报价显示「—」、采集失败原因和批量刷新时单件冲突不影响其余商品。

### 两个模块的交付前回归

- [x] 按[迁移方案](schema.md#模块-23-的-alembic-迁移)在隔离空库和带数据的恢复库逐步升级、降级至商品版本、再升级，运行 `alembic check`。验证备份可恢复、已导入商品保留、原账号角色及 Items 归属不变。
- [x] 运行后端全量 pytest，复核登录、权限变更、商品审核与复审、AI 生图接口和原有分页。结果见[后端验证记录](#后端验证记录)。
- [x] 运行前端类型检查、Biome、生产构建及双角色 Playwright。复核登录、权限变更、商品审核与复审、AI 生图回填和原有分页，结果见[前端验证记录](#前端验证记录)。

### 本机查看模块 2、3

数据库已升级至 `b268672fd01a` 时，在项目根目录运行以下命令。API 和 worker 共用包含前端的镜像。旧数据库请先按[后端说明](../backend/README.md#selection-and-price-comparison)备份并升级。

```sh
docker compose up -d --build --wait backend worker
```

登录后打开[自动选品](http://localhost:8000/selection)或[自动比价](http://localhost:8000/comparison)。使用模拟数据演示时，请使用独立数据库。

## 模块 4 · 人工审核闭环

### 审核开发顺序

- [x] **1. 数据与回填**　按[审核模型](schema.md#审核队列与审核记录)在 `b268672fd01a` 后追加审核 revision `b6e22dc37710`。扩展商品状态、增加版本、创建活动队列及审核记录，回填存量待审商品，核对约束、唯一性和删除行为。
- [x] **2. 商品写入口**　统一创建、候选导入、编辑、下架后送审及删除的事务边界。补齐驳回后暂存、对照快照重提和已通过商品修改后的复审。移除原状态接口直接通过和 `delisted → listed` 路径。
- [x] **3. 审核服务**　按[审核接口与权限](api.md#审核接口与权限)实现队列、审核历史、通过、驳回和重提。锁商品和队列，校验待审项与版本，原子记录决定、移出队列并更新商品。
- [x] **4. 比价预警**　复用模块 3 当前汇总，按页批量加载预警，提供商品与报价详情接口。
- [x] **5. 审核页面**　重建 OpenAPI 客户端，增加[人工审核](../frontend/src/routes/_layout/reviews.tsx)、商品库驳回筛选、原因展示和重提入口。按角色隐藏决策按钮，处理冲突和缓存刷新。

### 审核验收

- [x] 在隔离空库和含四态商品的恢复库升级。版本从 1 开始，待审商品与队列逐一对应，未补造审核历史，既有已通过商品可上架。首次候选导入与手工创建均入队，重复导入不重入，模拟关联写入失败时整笔回滚。
- [x] 走通[审核示例](api.md#驳回修改与重新提交)。售价 29.90、最低价 24.90，队列接口返回 20.08% 预警。驳回后保存 26.90 仍为 `rejected`，重提才进入 `pending_review`，新队列显示 8.03% 且不再预警。审核通过后为 `approved`、版本 5，历史可查两次审核人、时间、结论、原因与通过意见。
- [x] 校验驳回无意见、纯空白、超过 500 字及伪造身份返回 422，通过可不填意见。未改、改后还原、重复提交、旧版本决定返回 409。两名管理员并发审核只有一条决定，待审期间修改不产生重复队列项。模拟写审核历史失败，状态与队列均不变。
- [x] 以匿名、operator、admin 分别验证权限。匿名 401，运营审核、删除 403。旧状态接口无法绕过审核。待审、驳回、已上架、已下架均不能手动上架。下架原样送审或改动触发复审，通过后才可再上架。已上架仍不可编辑或删除。
- [x] 对照比价汇总接口核验 10% 边界、异常价、部分失败、无报价、刷新中及不同来源。预警不替代人工决定，`rejected` 也可刷新比价，刷新不改商品版本。分别删除账号和非上架商品，核对历史 UUID、活动待办、候选关联和比价级联。
- [x] 用 pytest 覆盖事务、并发和接口矩阵。同步更新模块 1、2 中直接通过或直接重上的后端回归用例。
- [x] 用双角色 Playwright 覆盖队列筛选分页、比价预警、驳回原因、修改重提、审核历史、权限变化和过期页面刷新。同步更新前端回归用例。

## 模块 5 · 自动上架与失败重试

### 自动上架开发顺序

- [x] **1. 数据与迁移**　在审核迁移后用 `33d5ee994f09` 创建[上架任务与执行日志](schema.md#上架任务与执行日志)，实现批次键、审批版本、每商品在途互斥、尝试主键、时间与结果约束。存量上架商品不补发。
- [x] **2. 适配器**　按[上架适配器](api.md#上架适配器)实现固定样本、受控时钟、失败注入、幂等发布与查单，预留真实平台注册入口。默认模拟，未配置真实服务不得误报成功。
- [x] **3. 提交与重试**　按[权限矩阵](api.md#上架接口与权限)完成单件和批量提交、任务筛选、详情、执行日志、失败重试。手动上架、编辑和删除共用商品占用检查。实现同键回执、旧序号拒绝和批量有序加锁。
- [x] **4. 独立 worker**　扩展现有持续执行和 `--once`，接入领取、事务外调用、原子写回、超时回收、未确认结果查单和迟到响应保护。保留原选品调度和比价处理。
- [x] **5. 页面联调**　重建客户端，商品库仅允许勾选可上架的已通过商品。新增目标平台选择、模拟标识、[自动上架任务页](../frontend/src/routes/_layout/listing.tsx)、分批查询、终态刷新、外部 ID 和链接、错误码与原因、执行历史和一键重试。提交期间防重复点击，网络重发沿用原请求键。

### 自动上架验收

- [x] API 与 worker 指向同一隔离库，两角色分别提交单条和批量，先看到 202 与 `queued`，再由 worker 领取。仅成功更新商品为 `listed`，核对平台、外部 ID、链接、版本及时间。批次中一件执行失败不影响其他件，失败商品保持 `approved`。
- [x] 空数组、重复 ID、101 件、非法平台、缺幂等键、越界字段返回 422，100 件可受理。混入不存在商品返回 404，混入任一非 `approved` 商品或在途任务返回 409，整批零新增。按批次、商品、平台、结果筛选，核对分页总数。
- [x] 同键同集合换序重放仍返回原回执，同键换参数或用户、异键重复建任务均为 409。并发手动与自动、跨平台、交叉批次和两个 worker 竞争同商品，最多一次发布。在途时改删或手动上架返回 409。
- [x] 按[重试示例](api.md#任务执行日志与一键重试)注入首次拒绝，核对 `PLATFORM_REJECTED`、脱敏原因及商品未变。调用重试接口后原任务序号从 1 到 2，平台键不变，第二次成功，保留两条日志。双击只追加一次。旧序号、非失败任务、已删除、修改复审或手动已上架后重试均为 409。
- [x] 模拟平台已成功但响应丢失、本地写回回滚、worker 崩溃超过 5 分钟。结果未确认期间阻止新任务、手动上架及改删。原任务重试先查单，已发布只补本地结果，确认未发才可用原键发布，仍不明继续保护。验证迟到响应不覆盖新尝试，下架再审后同平台复用外部商品。
- [x] 用 pytest 验证无令牌、角色变更、并发事务和超时边界。默认模拟无需网络或凭证，真实适配器缺配置时不切换模拟，错误和日志无敏感信息。
- [x] 用 Playwright 走通审核 → 批量上架 → 失败重试 → 查看平台结果及历史。

### 模块 4、5 交付前回归

- [x] 按[迁移与回退](schema.md#模块-45-的迁移与回退)在空库和合成恢复库逐版升级、降级至 `b268672fd01a`、再升级。核对单一 head、`alembic check`、备份恢复、原用户与 Items、商品、选品及比价数据。验证外部结果未决和存量驳回分别阻断不安全的回退。恢复历史后新版本不与旧审核记录冲突，旧上架任务不可误重试。
- [x] 运行后端全量 pytest、Ruff、mypy，保留模块 0～3 历史基线，另记[新结果](#后端验证记录)。验证独立 worker 单轮及持续执行下三类队列均有进展，无需调用真实平台。
- [x] 运行前端类型检查、Biome、生产构建及双角色 Playwright，结果见[前端验证记录](#前端验证记录)。

### 本机验证模块 4、5

在项目根目录，使用已安装依赖的 Python 虚拟环境、Node.js、Docker 和 Chrome 执行[隔离回归脚本](../frontend/scripts/isolated_playwright.py)。使用 Playwright 自带 Chromium 时可省略第一行。

```powershell
$env:PLAYWRIGHT_CHANNEL = "chrome"
.\.venv\Scripts\python.exe -B frontend/scripts/isolated_playwright.py
```

脚本在本机回环地址运行临时 PostgreSQL 18、Mailpit、开发 API、独立 worker 和 Vite。脚本只迁移临时数据库，并在测试 worker 内让名称以 `E2E首次失败-` 开头的模拟商品首次发布时返回 `PLATFORM_REJECTED`。退出时停止测试进程、移除两个容器并清理临时登录态和报告。审核历史及上架任务会在删除商品后保留，请勿对业务库开启 `PLAYWRIGHT_ISOLATED_DB`。

查看页面前确认数据库已升级至 `33d5ee994f09`。旧库先按[后端迁移说明](../backend/README.md#reviews-and-automated-listing)停写、备份并升级。随后在项目根目录重建并启动共用镜像的 API 和 worker。

```sh
docker compose up -d --build --wait backend worker
```

登录后打开[商品库管理](http://localhost:8000/products)、[人工审核](http://localhost:8000/reviews)或[自动上架](http://localhost:8000/listing)。默认 `LISTING_PROVIDER=mock`，模拟商品链接仅供核对，平台不会实际发布商品。

## 模块 6 · 影刀 RPA 自动化对接

### RPA 开发顺序

- [x] **1. 数据与迁移**　以 `33d5ee994f09` 为 `down_revision`，创建 `rpa_tokens`、防重放 nonce、`rpa_tasks` 和 `rpa_execution_logs`。落实 `queued → dispatched → running → succeeded / failed` 检查约束、尝试序号、租约、耗时、脱敏错误、导出路径和查询索引。
- [x] **2. 客户端鉴权**　实现独立 RPA Token 的签发、轮换、撤销和作用域校验。影刀 pull/callback 使用 Token + HMAC-SHA256、timestamp、nonce 和原始请求体摘要，拒绝用户 JWT、过期签名和重复 nonce。
- [x] **3. 任务服务**　实现两类标准化载荷、管理端创建/查询/执行日志/重试和幂等键。冻结商品版本与报表筛选条件，重试只追加新 attempt，旧日志不可变。
- [x] **4. 影刀拉取与回执**　影刀 pull 或 mock worker 通过统一领取服务用 `FOR UPDATE SKIP LOCKED` 将任务从 queued 原子置为 dispatched 并设置租约。实现 running、成功、失败、迟到回调、重复 callback_id、租约超时和结果写回保护。
- [x] **5. 模拟执行器**　实现默认 `RPA_EXECUTOR=mock`，离线生成固定 listing 回执和 CSV/XLSX 文件，支持故障注入、重复回调和超时。`yingdao` 缺配置时明确失败，不回退 mock。
- [x] **6. 报表与查询接口**　导出文件限制在 `RPA_EXPORT_ROOT` 内，提供任务列表、执行日志、终态轮询、失败重试和受保护下载。后端限制 Token 管理权限。
- [x] **7. 页面联调**　新增[影刀 RPA](../frontend/src/routes/_layout/rpa.tsx)。管理员和运营可创建自动填表上架、销售报表导出任务，查看进度和日志、重试失败任务并下载报表。仅管理员可管理 Token，签发与轮换时明文只显示一次。

### RPA 验收

- [x] 匿名管理请求返回 401，operator 不能创建、撤销或轮换 Token，admin 可管理 Token；两种用户角色均可创建、查看、重试任务和下载报表。
- [x] 验证缺少 RPA Token、作用域不足、HMAC 错误、时间戳超窗、重复 nonce、重放 body 和登录 JWT 误用均被拒绝，正确签名只能使用一次 nonce。
- [x] 走通 `listing_form` 和 `report_export` 的 `202 queued → dispatched → running → succeeded`，核对冻结载荷、耗时、结果、CSV/XLSX 路径和下载响应。路径穿越、绝对路径和伪造 URL 返回 422。
- [x] 两个 worker 同时 pull 同一队列时每项只被领取一次。旧尝试、迟到回调、不同内容的重复 callback_id 和终态覆盖均返回 409 或被丢弃，执行日志完整保留。
- [x] 注入明确失败、平台不可用、执行超时和本地写回异常，核对脱敏错误、租约回收和 `max_retries`。仅失败任务可重试，重试后 attempt 从 1 递增，双击不重复入队。
- [x] 默认 mock 无网络、无真实影刀和凭证也能完成演示与自动化测试。切换 yingdao 缺配置时明确失败，不能误报成功或静默切回 mock。
- [x] 在空库和含模块 0～5 数据的恢复库逐版升级、`alembic check`、逆序降级并再次升级。降级前验证在途任务、外部未确认结果、Token 撤销和导出文件备份规则。

## 模块 7 · 订单与库存管理

### 订单库存开发顺序

- [x] **1. 数据与迁移**　以模块 6 revision 为 `down_revision`，给 `products` 增加可售库存、低库存阈值和库存更新时间，默认库存与阈值为 0。创建 `orders`、`order_items`、`inventory_logs`、`inventory_alerts`，落实金额、数量、状态、时间、外键和部分唯一索引。
- [x] **2. 库存服务**　实现入库和人工盘点。所有变动锁商品行、计算 before/after/delta、写不可变流水并同步创建或解决低库存告警。Idempotency-Key 重放返回原结果，不制造重复流水。
- [x] **3. 订单创建与状态**　实现手动订单和 `external_sync` 模拟订单，服务端冻结商品名称、售价、数量和总额。实现 `pending → paid → shipped → completed`，禁止跳步和客户端伪造状态时间。
- [x] **4. 并发与取消**　按商品 UUID 顺序锁行，使用 `available_stock >= quantity` 的条件更新和 `RETURNING` 原子扣减。任一商品库存不足整单回滚。取消锁订单后幂等回滚库存、写 `order_canceled` 流水并更新告警。
- [x] **5. 库存和订单接口**　完成库存列表、流水、告警确认、订单列表和详情、状态推进、取消及分页筛选。两角色可执行日常运营，阈值设置仅 admin，错误响应与 401/403/404/409/422 语义一致。
- [x] **6. 页面联调**　新增[库存管理](../frontend/src/routes/_layout/inventory.tsx)和[订单管理](../frontend/src/routes/_layout/orders.tsx)。两角色可入库、盘点、查看流水、确认告警、下单、推进或取消订单。仅管理员可设置阈值。已验证库存不足、取消回滚和商品删除保护提示。

### 订单库存验收

- [x] 两个并发订单竞争同一库存时最多一个成功。多商品订单任一件不足时整单失败，商品库存、订单、明细、流水和告警均不留下部分写入。
- [x] 入库和盘点核对数量 before/after、delta、操作人、备注和幂等键。盘点等于当前库存不写零流水，重复请求只返回首次结果。
- [x] 验证库存恰好等于阈值不告警，低于阈值只产生一个活动告警，确认后仍保持活动，恢复到阈值或以上自动解决，再次跌破生成新事件。
- [x] 创建订单冻结名称、单价和总额，客户端提交伪造金额、库存、状态时间或流水字段返回 422。重复 `Idempotency-Key`、重复 `external_order_id` 和同参数重放不重复扣减。
- [x] 验证 `pending`、`paid` 取消各只回滚一次，`shipped`、`completed` 或重复/跳步状态返回 409。取消流水与订单锁保证并发取消幂等，商品只要存在订单明细历史就拒绝删除并返回 409。
- [x] 运营和管理员分别验证库存读取、入库、盘点、订单创建、查询、状态推进和取消权限。只有管理员能改阈值，匿名请求返回 401，跨资源访问返回 404 或 403。
- [x] `external_sync` 使用 mock 固定样本，不访问真实平台。覆盖重复同步、缺货、无效商品、事务回滚和服务重试，确认唯一外部单号不产生第二笔订单。
- [x] 在空库和恢复库执行 `33d5ee994f09 → 模块 6 → 模块 7` 升级、`alembic check`、逆序降级和再升级。存在未完成订单或活动告警时验证回退被阻止，备份恢复后流水与库存对账一致。

## 模块 8 · AI 智能客服（RAG 知识库问答）

### 智能客服开发顺序

- [x] **1. 数据和迁移**　按[数据模型](schema.md#知识文档与分块)在 `4a76912d1202` 后追加 `a71c6d5f6cbe`，创建分词函数、四张表、外键、版本与消息检查约束、两类 GIN 索引和查询索引。保留既有商品及库存写入路径。
- [x] **2. 知识库管理**　按[权限矩阵](api.md#客服接口与权限矩阵)实现双角色查询，新增、编辑和删除限管理员。同步分块，记录原文区间，保证版本校验、重建索引和删除原子提交。
- [x] **3. 检索服务**　按[检索规则](schema.md#postgresql-检索与商品事实)实现查询分词、候选召回、排序去重及商品实时投影。保留向量召回扩展口。用实际 PostgreSQL 18 验证中文检索，不安装额外扩展或启动新容器。
- [x] **4. 回答与引用**　按[模型配置](api.md#客服模型配置)实现默认离线 mock 和 OpenAI 兼容适配器。两者共用证据选择、商品字段模板、原文核验、转人工和错误处理。限制外发字段，接入测试时钟及模拟 HTTP 响应。
- [x] **5. 会话接口**　实现本人建会话、列表、发送问题和历史分页。按[提问事务](schema.md#提问事务与防幻觉)落实幂等回放、并发复核、一问一答和引用快照同事务提交。
- [x] **6. 页面联调**　重建 OpenAPI 客户端和路由。知识库显示版本、分块数和编辑冲突，客服页支持会话切换、选定商品、历史引用、模拟标识和明确的转人工提示。退出或切换账号清空缓存。

### 智能客服验收

- [x] 匿名 401，运营直调文档新增、修改、删除均为 403。双角色可查政策和 FAQ、创建本人会话。管理员也不能跨账号读取或发问，均返回 404。覆盖账号停用、角色变化、删号后会话不可认领，以及伪造身份、引用和模型配置返回 422。
- [x] 测试空白、超长、换行和重复段落。单段 401 字符应得到 `[0,400)` 与 `[350,401)` 两块，重叠原文只展示一次。并发改同一版本只有一次成功，旧版本编辑或删除返回 409。重建中途失败仍能命中旧版，成功后检索不到旧块，删除不抹除历史引用。
- [x] 验证连续中文、英文大小写、数字、空词集、恰好 0.60、低于门槛、同分排序和前 5 条截取。回放[接口示例](api.md#提问与引用示例)，逐字比对政策、FAQ 及商品片段和来源 ID。在没有密钥和外网时分别验证有数据与空库场景。
- [x] 长问句包含唯一商品全名时可命中，同名商品不允许猜选。指定 ID 后核对标题、类目、售价、可售库存和状态。覆盖改价、上下架、入库、下单、取消、删除以及仅库存变化而商品版本未变。模型等待期间并发改文档或扣库存，禁止返回已失效的回答。
- [x] 使用只有标题命中、缺失例外条款、排第 6 的冲突政策、部分问题无依据、伪造编号、提示注入和模型自添价格的样本。每次均核对 `handoff`、原句「知识库未覆盖，建议转人工客服」及 `citations=[]`。有据回答每项结论必须能追溯到本次命中的证据。
- [x] 模拟上游成功、缺配置、非成功响应、协议损坏、超时，核对 200、503、502、504 和脱敏结果。真实模式不回落 mock，确认密钥仅在上游鉴权头中出现，日志和客户端响应不泄露密钥或成本。技术失败不提交半轮，不增加提问量。
- [x] 同键并发及回执丢失重发只落一轮，同键换内容 409，异键争抢同一轮次时仅一轮提交。模拟写回复失败确认整轮回滚。
- [x] 用双角色 Playwright 检查历史顺序、分页、文档权限与转人工展示。

## 模块 9 · 经营数据看板

### 看板开发顺序

- [x] **1. 指标定义与查询**　按[实时汇总口径](schema.md#实时汇总口径)分别聚合商品、当前比价、订单、活动告警、上架与 RPA 任务和已提交问答。在同一只读快照组合结果，不写统计表、不调用外部服务。
- [x] **2. 趋势与性能**　实现[订单趋势](schema.md#订单趋势与索引)的 UTC 起止边界、订单头条件求和、缺日补零与稳定排序。用有历史批次、多个比价目标及大量明细的隔离库检查执行计划，记录现有索引使用情况及查询次数。
- [x] **3. 只读接口**　按[看板权限矩阵](api.md#看板接口与权限矩阵)提供 `summary` 和 `order-trend`。验证双角色、参数、十进制金额、百分数、零分母和 `as_of`。禁止写死示例指标，查询错误不能按空集处理。
- [x] **4. 首页联调**　重建客户端，把现有 `/` 接到汇总卡片和趋势图。切换 7 天、30 天只刷新趋势，标明 UTC、更新时间和指标定义。区分加载中、真实零值、比率不可计算和请求失败。

### 看板验收

- [x] 空库五种商品状态与各计数均为 0，GMV 为 `"0.00"`，四项比率均为 `null`。写入真实测试记录后重新请求，和独立 SQL 对账，验证响应随提交变化，回滚不改变结果。查询失败不得展示伪造的全零看板。
- [x] 走通商品待审、驳回、通过、上架、下架和删除，核对五项之和。按模块 3 构造多个低价目标只计一件，覆盖阈值恰好 10%、显示 10.00% 但未达阈值、异常、目标停用、刷新中、最近批次全失败及来源切换。核对低库存告警从 open 到 acknowledged 数量不变，resolved 后减一。
- [x] 固定 UTC 时间，用[趋势示例](api.md#订单趋势示例)的五种订单状态验算 5 单、有效 GMV `"100.00"`。将 59.80 的已付款单跨日取消，仍为 5 单，GMV `"40.20"`，仅原下单日金额减少。覆盖多明细、商品改价、重复外部同步及幂等回放，不重复累计。
- [x] 校验默认 7 天和近 30 天分别返回 7、30 个点，包含起点零时、排除窗口外及 `as_of`，跨月、跨年和无单日补零。对照同一快照、相同范围的订单独立查询核对各日合计。`days=14`、非法类型返回 422。
- [x] 两类任务分别验证失败 → 排队重试 → 成功只保留一个当前任务。上架 2 成功 1 失败应为 `"66.67"`，RPA 1 成功 1 失败为 `"50.00"`。只含失败时为 `"0.00"`，仅在途时为 `null`。未确认上架失败仍进分母。
- [x] 使用模块 8 的三轮问答得到 3 次提问、2 次命中、1 次转人工，对应 `"66.67"` 与 `"33.33"`。单轮包含多条引用仍只算一次提问，同键重放、模型超时和删除来源不改历史统计。
- [x] 匿名 401，双角色查看同一快照时数据一致，响应无会话明细。
- [x] Playwright 覆盖首页、切换区间、缺日、零分母和错误重试，浏览器时区变化不移动横轴日期。

### 模块 8、9 交付前回归

- [x] 按[迁移与回退](schema.md#模块-89-的迁移与回退)在 PostgreSQL 18 隔离空库和模块 0～7 合成恢复库演练升级、降至 `4a76912d1202`、再升级和备份恢复。核对单一 head、`alembic check`、函数和表达式索引、历史引用与幂等回放，核对原商品、价格历史、任务、订单、库存及流水不变。
- [x] 本地使用默认 mock、临时测试库与模拟上游运行新增 pytest 和全量回归，完成 Ruff 和 mypy。版本、通过数及未验证项见[后端验证](#模块-89-后端验证)。
- [x] 前端类型检查、Biome、生产构建及双角色 Playwright 全量隔离回归，结果见[前端验证记录](#模块-89-前端验证)。
- [ ] CI 断网回归。

## 模块 10 · 全局审计日志、README 与面试演示

**审计接口与页面均已交付。** 依据 [schema.md](schema.md#模块-10--全局审计日志) 与 [api.md](api.md#模块-10--全局审计日志) 的设计落地，见[后端实测](#模块-10-后端实测)和[前端实测](#模块-10-前端实测)。下文收官基线、设计与验收计划保留供对照。

| 交付项 | 设计结论 | 通过条件 |
| --- | --- | --- |
| [全局审计](schema.md#审计表与索引) | 新增 1 张只追加表，成功变更与审计同事务，拒绝事件独立记录 | 对照[关键写入点](schema.md#关键写入点与对账)核验事务、身份快照、敏感数据和重放 |
| [审计日志页面](api.md#审计日志页面) | 仅管理员使用，列表与 CSV 共用六项筛选，详情复用列表行 | 两个 GET 对运营均返回 403，导出与列表全量对账，逐单元格防公式注入 |
| [静态资源](#静态资源-p1-关闭方案) | 保留一个生产产物目录，构建前阻止错误覆盖 | 本机与 Docker 在 8000 端口复验通过后关闭 P1 |
| [README](#根目录-readme-升级结构) 与[演示](#三分钟面试演示脚本规划) | 交代工程证据、启动与测试入口，用一笔订单贯穿 180 秒 | 新环境照文档可启动，演示中退库、GMV 和操作者可核对 |

### 模块 10 后端实测

本轮基于 `f1ef88a` 后的工作区变更。Windows、Python 3.14.4、PostgreSQL 18.7。未改动前端源码、构建配置、Compose 配置或 `.env`。

| 项目 | 实测结果与证据 |
| --- | --- |
| 数据库 | 本机停写并停止 worker，`pg_dump` 完整备份后恢复到临时校验库。升级前的恢复副本和升级后的原库均与原 29 张业务表逐表逐行一致。[迁移](../backend/app/alembic/versions/5350dc1bb692_append_only_audit_logs.py) 从 `a71c6d5f6cbe` 升至唯一 head `5350dc1bb692`，含版本表 30 → 31 张。审计表 11 字段、主键外 4 索引，初始为空，`alembic check` 无差异。 |
| 只追加与回退 | [隔离迁移回归](../backend/tests/test_audit_migrations.py)验证空库、合成数据、归档降级再升和原始记录恢复。未显式传 `-x audit_archived=true` 或有锁冲突时拒绝降级。语句级触发器拒绝 UPDATE、DELETE、TRUNCATE。临时受限角色实测 API 仅查询及追加，worker 仅追加且无 RETURNING。权限测试在事务内回滚，本机 Compose 仍共用数据库账号。 |
| 事件与一致性 | [统一服务](../backend/app/audit.py)登记 18 类资源、61 个动作。[身份](../backend/tests/api/routes/test_identity_audit.py)、[商品与自动化](../backend/tests/api/routes/test_product_audit.py)、[影刀、库存订单与客服](../backend/tests/api/routes/test_operations_audit.py)回归覆盖凭据禁记、同事务回滚、拒绝事件独立持久化、幂等与身份快照。 |
| 审计接口 | [两个 GET](../backend/app/api/routes/audit_logs.py) 已注册 OpenAPI。[接口回归](../backend/tests/api/routes/test_audit_logs.py)覆盖 401、403、降权、六项筛选、501 条匹配记录跨批对账、公式注入、失败与断连清理。隔离库另用 10,000 条合成记录抽查执行计划，组合筛选命中 20 行时使用邮箱索引，宽日期全量导出为顺序扫描及排序。 |
| 后端验收 | 独立临时 PostgreSQL 上全量 `pytest -q` **679 通过、0 失败、0 跳过**，含仓库内 31 项固定问答，1 条 AnyIO 关于 pytest 10 的弃用告警。`ruff check app tests`、`ruff format --check app tests`、`mypy app tests`、`ty check app` 均通过。 |
| 运行与材料 | 本机重建共享镜像、重建 API 与 worker，8000 端口健康检查返回 true，OpenAPI 仅有两个审计 GET。按 [README](../README.md#docker-快速启动) 另用独立 Compose 项目、新数据卷、已构建镜像验证初始化与启动，取消宿主机端口映射以避冲突。在容器内通过 HTTP 复核[三分钟脚本](demo-script.md)的模拟选品、比价、驳回重提、自动上架、影刀报表、库存 7 → 5 → 7、付款及取消后有效 GMV 53.80 → 0.00、有据回答和转人工。运营两次 403，管理员按六项条件导出与列表相符，确认 3 条订单及 2 条关联库存事件。隔离项目已清理。 |

**后端阶段记录（已在[前端复验](#静态资源双路径复验)关闭）。** [后端托管](../backend/app/static_site.py)限定 `backend/app/frontend/`，生产启动验证入口与直接引用，开发缺包告警，缺失脚本返回 404。[托管用例](../backend/tests/test_static_site.py)覆盖缓存策略和路径隔离。实测本机 Docker 的 `/support/documents` 返回入口并设置 `no-cache`，入口直接引用的 JS、CSS 均为 200 且带哈希的资源长缓存。当前 [HTML 模板](../frontend/index.html) 引用缺失的 `/vite.svg`，实际返回 404，生产校验会阻断启动。请角色 3 修正该引用并处理 Vite 构建保护、客户端与审计页。Compose Watch 排除项、主机与无缓存镜像双路径、双角色浏览器验收和现场计时尚未完成。本轮未复测真实上游或历史 86 题全包。

#### 模块 10 后端文件清单

**新增 14 个文件**

- `backend/app/`　[`audit.py`](../backend/app/audit.py)、[`audit_query.py`](../backend/app/audit_query.py)、[`static_site.py`](../backend/app/static_site.py)
- `backend/app/alembic/versions/`　[`5350dc1bb692_append_only_audit_logs.py`](../backend/app/alembic/versions/5350dc1bb692_append_only_audit_logs.py)
- `backend/app/api/`　[`audit_http.py`](../backend/app/api/audit_http.py)
- `backend/app/api/routes/`　[`audit_logs.py`](../backend/app/api/routes/audit_logs.py)
- `backend/tests/`　[`test_audit_migrations.py`](../backend/tests/test_audit_migrations.py)、[`test_static_site.py`](../backend/tests/test_static_site.py)
- `backend/tests/api/routes/`　[`test_audit_logs.py`](../backend/tests/api/routes/test_audit_logs.py)、[`test_identity_audit.py`](../backend/tests/api/routes/test_identity_audit.py)、[`test_operations_audit.py`](../backend/tests/api/routes/test_operations_audit.py)、[`test_product_audit.py`](../backend/tests/api/routes/test_product_audit.py)
- `backend/tests/utils/`　[`audit.py`](../backend/tests/utils/audit.py)
- `docs/`　[`demo-script.md`](../docs/demo-script.md)

**修改 38 个文件**

- 仓库根目录　[`README.md`](../README.md)
- `backend/app/`　[`crud.py`](../backend/app/crud.py)、[`inventory.py`](../backend/app/inventory.py)、[`knowledge.py`](../backend/app/knowledge.py)、[`listing.py`](../backend/app/listing.py)、[`listing_worker.py`](../backend/app/listing_worker.py)、[`main.py`](../backend/app/main.py)、[`models.py`](../backend/app/models.py)、[`orders.py`](../backend/app/orders.py)、[`reviews.py`](../backend/app/reviews.py)、[`rpa.py`](../backend/app/rpa.py)、[`rpa_auth.py`](../backend/app/rpa_auth.py)、[`rpa_worker.py`](../backend/app/rpa_worker.py)、[`selection.py`](../backend/app/selection.py)、[`support.py`](../backend/app/support.py)、[`worker.py`](../backend/app/worker.py)
- `backend/app/alembic/`　[`env.py`](../backend/app/alembic/env.py)
- `backend/app/api/`　[`deps.py`](../backend/app/api/deps.py)、[`main.py`](../backend/app/api/main.py)
- `backend/app/api/routes/`　[`comparison.py`](../backend/app/api/routes/comparison.py)、[`items.py`](../backend/app/api/routes/items.py)、[`login.py`](../backend/app/api/routes/login.py)、[`private.py`](../backend/app/api/routes/private.py)、[`products.py`](../backend/app/api/routes/products.py)、[`support.py`](../backend/app/api/routes/support.py)、[`users.py`](../backend/app/api/routes/users.py)
- `backend/app/core/`　[`db.py`](../backend/app/core/db.py)
- `backend/tests/`　[`test_automation_migrations.py`](../backend/tests/test_automation_migrations.py)、[`test_migrations.py`](../backend/tests/test_migrations.py)、[`test_review_listing_migrations.py`](../backend/tests/test_review_listing_migrations.py)、[`test_rpa_inventory_migrations.py`](../backend/tests/test_rpa_inventory_migrations.py)、[`test_support_migrations.py`](../backend/tests/test_support_migrations.py)
- `backend/tests/api/routes/`　[`test_login.py`](../backend/tests/api/routes/test_login.py)、[`test_product_images.py`](../backend/tests/api/routes/test_product_images.py)、[`test_users.py`](../backend/tests/api/routes/test_users.py)
- `backend/tests/utils/`　[`item.py`](../backend/tests/utils/item.py)、[`user.py`](../backend/tests/utils/user.py)
- `docs/`　[`progress.md`](../docs/progress.md)

### 模块 10 前端实测

基于 `87b5916` 后的工作区。**角色 3 前端已完成，静态资源构建路径 P1 在本轮验证环境中关闭。** 下文保留原始基线和方案。未改后端 Python、迁移或根目录 Compose 配置，未替换本机正在运行的业务服务。

- [x] 由开发环境 OpenAPI 执行 `npm run generate-client`，生成[列表和导出方法](../frontend/src/client/sdk.gen.ts)及类型。重建路由树，新增[审计日志](../frontend/src/routes/_layout/audit-logs.tsx)。管理员可按动作、资源类型、操作者邮箱、UTC 起止日期和关键词组合查询。运营无菜单，直访提示没有权限并返回看板，不请求审计数据。
- [x] 按服务端倒序和总数分页，每页 20、50 或 100 条。详情复用列表行，支持复制资源 ID、键盘关闭和焦点返回。导出只发送已应用的筛选，不带分页。检查 CSV 类型并解析 Blob 中的 JSON 错误。权限复核时隐藏数据，退出、切号或降权时取消请求并清理缓存。
- [x] Windows、Node.js 24.15.0、Vite 8.3.8。通过 `npm run typecheck`、Vite 配置类型检查、按 LF / CRLF 分组的 Biome 检查（147 个文件）和 `npm run build`。以 `PLAYWRIGHT_CHANNEL=chrome` 运行[全量隔离脚本](../frontend/scripts/isolated_playwright.py)，**106 通过、0 失败、0 跳过**，含登录准备。较上轮新增 [6 项审计测试](../frontend/tests/audit-logs.spec.ts)，覆盖 101 条跨页记录与 CSV 逐行对账、草稿与重置、空集、详情、运营拦截、错误重试、非法附件、降权、复核失败和切号取消下载。

#### 静态资源双路径复验

[构建脚本](../frontend/package.json)原已使用 `vite build`。[Vite](../frontend/vite.config.ts)限定 `backend/app/frontend/`，仅生产构建固定同源 API。空目录副本、已有旧包及重复构建的最终 78 个文件逐个同名同摘要，过期 `frontend/dist` 的 75 个文件未变。实测错误的 `--outDir dist` 在清空或写入前被拒绝。移除失效的 `/vite.svg`，缺入口或任一入口引用共 11 种情况均被生产校验拒绝。

| 路径 | 构建与常规刷新 | 最终 SHA-256 前 12 位，依次为 HTML、入口 JS、审计分块和文件清单 |
| --- | --- | --- |
| 本机 FastAPI | `frontend/` 下 `npm run build`，`index-GS7isRul.js` → `index-Byk101Yn.js`，审计分块 `audit-logs-fm0aiglO.js` | `ee44236b3c76`、`3d4031643f49`、`cc40a7f832d4`、`5ad151d9c74b` |
| Docker FastAPI | `docker build --no-cache -f backend/Dockerfile .`，执行 `bun install --frozen-lockfile` 与 `bun run build`。改动文案后再次构建并替换隔离 API 与 worker，`index-CsVMfwcw.js` → `index-BFsklsDM.js`，审计分块 `audit-logs-D6rtG-94.js` | `fe6d2bb848e8`、`4aae0f13e73e`、`73d3b66bb98c`、`5cbd542f311f` |

宿主 8000 已占用，直连隔离 FastAPI 使用回环端口 52051，Docker 使用 52956 映射容器 8000。每端 78/78 个 HTTP 文件与各自构建的摘要、类型相符，入口 `no-cache`，66 个 JS 和 1 个 CSS 长缓存。两端各完成双角色对 `/`、`/support`、`/support/documents`、`/audit-logs` 的 16 次直访及刷新，核对同源请求、详情、下载、390px 窄屏、健康检查、OpenAPI 和临时 WebP。两端同站点普通刷新均显示新文案和新分块，无旧引用或资源 404。本机截图与完整清单位于 `frontend/test-results/p1/`（忽略目录，未纳入版本库）。

**Watch 复验。** `50f9706` 依赖 [`.dockerignore`](../.dockerignore) 排除静态目录。Windows 上的 Compose 5.8.1 在 `app` 下新建普通文件时还可能同步父目录，把主机静态文件复制进容器。[后端同步规则](../compose.override.yml)依次忽略 `app` 目录事件、用 `!app/*` 恢复子文件同步，再排除 `app/frontend`。在有、无 `.dockerignore` 的临时项目各复验两轮，普通文件、嵌套源码、相似目录名和脚本均正常同步，静态目录及其子目录未被覆盖。

### 收官基线

- 现有交接记录将 2026-12-21 模块 8、9 第五轮独立验收对应到 `c6e0168`，结论通过，遗留 **0 个 P0、1 个 P1**。上一轮后端 pytest 619/619、Chromium Playwright 100/100。上文 425 项等数字保留各阶段原始记录。断网 CI、真实影刀及真实模型联调仍待验证。
- [现有表清单](schema.md#模块-10--全局审计日志)共 30 张，含 `alembic_version`。当前唯一 head `a71c6d5f6cbe`。目标只新增 `audit_logs`，含版本表共 31 张。历史审计从新版本启用时开始。
- **RAG 防幻觉回归基准为历史 86/86。** 据交接记录，上一轮部署镜像副本和同提交无缓存镜像各自在隔离 PostgreSQL 18.7 上以 `mock` 经 HTTP 回放同一批 86 题。前三轮原题 55 项、第四轮固定 JSON 31 项。每套 32 次有据回答、54 次转人工，逐项核对答复、引用和落库。两套环境不累加，已纳入 pytest 的 31 项不再重复计数。该结果只表示固定样本符合预期，不外推线上准确率。
- **可复核范围。** 当前仓库有[第四轮 31 题](../backend/tests/fixtures/模块8-9复测用例-00b8392a.json)及[回放用例](../backend/tests/test_support_acceptance.py)，未见第五轮原始报告及另 55 题的完整回放包。以上验收数字沿用既有记录，本次设计未重跑。后续 README 将历史结果与当前可执行的复测命令分列。

### 静态资源 P1 关闭方案

**以下是原始排查与方案，结果见[双路径复验](#静态资源双路径复验)。** [Vite 第 9～11 行](../frontend/vite.config.ts#L9-L11)默认 `outDir: "../backend/app/frontend"`、`emptyOutDir: true`。[后端第 14 行](../backend/app/main.py#L14)从 `__file__` 所在目录定位 `frontend`，[第 49 行](../backend/app/main.py#L49)用 `app.frontend("/", directory=FRONTEND_DIR)` 托管。两处默认值已指向同一目录。历史本机验证命令用 `--outDir dist` 覆盖配置，生成的新包留在 `frontend/dist`。单独重启 FastAPI 不会触发 Vite 构建。

本机只读核对发现，托管目录的入口引用 `index-DIEnQt7f.js`，而 `frontend/dist` 引用 `index-72v0dccB.js`。检索「知识库」，旧包 23 个 JS 中 0 个命中，新包 63 个中 5 个命中。交接记录显示 Docker 内 75 个前端文件与当时干净构建一致。文件名和数量仅用于定位旧包，不作为新版本验收阈值。

| 环节 | 确认后统一约定 |
| --- | --- |
| 构建 | 仓库内唯一生产产物目录为 `backend/app/frontend/`。Vite 显式用 `path.resolve(import.meta.dirname, "../backend/app/frontend")`，保留 `emptyOutDir: true`。在构建阶段的 `configResolved` 中按最终 `root` 解析 `build.outDir`，若与目标目录不一致，在清空或写入前报错。禁止双写、手工复制或按目录时间选包 |
| 本机 | 先停旧静态服务，在根目录安装锁定依赖，进入 `frontend/` 执行 `bun run build`（已有 npm 环境可用 `npm run build`），不传 `--outDir`。整站启动每次先构建，失败即停。检查入口和资源后，在已配置 `DATABASE_URL` 且完成迁移的 `backend/` 运行 `uv run fastapi dev`，另启 `uv run python -m app.worker` |
| API 地址 | 两端生产包将[客户端读取的 `VITE_API_URL`](../frontend/src/main.tsx#L13)固定为空字符串，向当前站点的 `/api/v1` 请求。Vite 构建配置只在 `build` 时覆盖该值，保留开发服务器和隔离 Playwright 使用独立 API 地址的能力 |
| FastAPI | 使用 `Path(__file__).resolve().parent / "frontend"`，与进程工作目录无关。保留 API 和 `/media/products/` 路由优先，最后挂载 SPA。生产启动检查 `index.html` 及其引用的静态文件，缺失则给出构建提示并阻断启动。纯 API 开发和测试允许无包启动并告警。入口 HTML 每次重新验证缓存，带内容哈希的资源才可长缓存。绝不回退到 `frontend/dist` |
| Docker | 保留[多阶段构建](../backend/Dockerfile#L9-L17)，在 `/app/frontend` 执行 `bun run build`，从构建阶段[复制](../backend/Dockerfile#L55) `/app/backend/app/frontend` 至运行阶段同路径。[.dockerignore](../.dockerignore)继续排除两份主机产物。禁止卷覆盖镜像中的前端目录。在 [Compose Watch](../compose.override.yml#L46-L56) 同步 `./backend` 的 `ignore` 中显式增加相对项 `app/frontend/`。源码变动后重新构建 backend 镜像并重建共用镜像的 API 与 worker 容器 |

**关闭证据须覆盖两条路径。** 本机直启与 Docker 无缓存构建分别在隔离环境执行，验收访问实际 FastAPI 端口 8000。Vite 5173 和组件测试不能覆盖打包问题。Docker 在[首次初始化](#readme-启动与验收指南)时将构建步骤替换为 `docker compose build --no-cache backend`，后续重建用 `docker compose up -d --force-recreate --wait backend worker`。

- [ ] 从无构建产物的副本完成标准构建。再用含旧包的副本执行新构建，保留一份过期 `frontend/dist` 验证它不会被读取。验证错误 `--outDir` 在写盘前被拒绝，缺失入口或资源无法通过发布检查。
- [ ] 分别比对两端 HTTP 返回的 `index.html`、全部引用的 JS/CSS 和懒加载分块与**各自本次构建**的路径、内容摘要和响应类型。再构建一次含可辨识变更的版本，常规刷新后必须展示新内容，无旧引用、资源 404 或用 HTML 代替 JS。开启 Watch 时验证主机旧包不覆盖镜像。
- [ ] 分别登录两种角色，直访及刷新 `/`、`/support`、`/support/documents`、`/audit-logs`。核对经营看板和客服实际请求、新菜单权限、`/api/v1/utils/health-check/`、`/api/v1/openapi.json` 及已知商品图的返回内容。记录提交、构建命令、入口和分块摘要、截图及两条路径的结果后，才把 P1 标为关闭。

### 根目录 README 升级结构

当前 [README.md](../README.md) 仍为 Full Stack FastAPI Template。确认后保留模板来源和许可，把首屏改为项目定位、业务图、可验证结果和快速体验入口。下列内容是后续编写顺序。

1. **定位与边界。** 标题拟用「电商运营后台｜从选品到订单履约与有据客服」。面向管理员和运营，说明要解决的重复录入、错价、超卖和客服无依据承诺问题。标明模拟数据源、上架适配器、影刀执行器与客服模型模式，明确真实接入条件。
2. **业务闭环图。** 仓库目前缺少 `docs/architecture.png`。后续据下方草图绘制并从根 README 以相对路径嵌入，加替代文字和文字版流程。图中区分 React 页面、FastAPI 与独立 worker、PostgreSQL 和文件卷三层。用虚线标出异步任务和外部适配器。
3. **技术栈与目录。** React 19、TypeScript、Vite、TanStack Router/Query、Tailwind CSS、OpenAPI 生成客户端。Python 3.14、FastAPI、Pydantic、SQLModel、Alembic、PostgreSQL 18、独立 worker、Docker Compose、pytest 和 Playwright。链接 `frontend/`、`backend/app/`、三份设计文档及后续演示脚本。
4. **模块全景。** 用下表展示责任边界和可演示证据。模块 10 在真正交付前保持「设计中」，演示与 README 不宣称已完成未验收能力。

```mermaid
flowchart LR
    UI["管理员与运营 · React"] --> API["FastAPI · 权限检查"]
    API --> S["选品去重"] --> P["商品库"] --> C["比价预警"] --> R["人工审核"]
    R -->|驳回后修改重提| P
    R -. 通过后提交 .-> W["worker · 自动上架"]
    W -->|确认成功| I["已上架商品与库存"]
    I -->|原子扣减| O["订单"]
    O -->|取消退库| I
    O -->|按当前状态重算 GMV| D["经营看板"]
    API -. 独立任务队列 .-> T["影刀派发与回执"]
    T --> F["报表卷"]
    P --> G["商品图卷"]
    K["知识库"] --> Q["有据客服或转人工"]
    I -->|实时售价与库存| Q
    Q -->|问答统计| D
    API --> A["PostgreSQL · 业务表与只追加审计"]
    W --> A
    T --> A
```

| 模块 | 功能与操作角色 | 可展示证据 |
| --- | --- | --- |
| 0 | 管理员建号与授权，运营管理本人资料 | 公开注册关闭、角色即时复核、最后一名管理员保护 |
| 1 | 两角色维护共享商品，管理员可删除 | 商品版本、状态约束、修改触发复审 |
| 1.5 | 两角色按需生成商品主图 | WebP 预览与保存分离，外部服务可选 |
| 2 | 管理员配置选品，两角色抓取和导入 | 同款跨平台去重，首次导入进入待审 |
| 3 | 管理员绑定 SKU，两角色刷新报价 | 多平台价格历史、低价预警与异常隔离 |
| 4 | 管理员决定，运营修改重提 | 版本冲突拦截、审核历史 |
| 5 | 两角色批量上架与重试 | 每件独立任务、结果未确认时先查单 |
| 6 | 两角色创建影刀任务，管理员管凭据 | 派发租约、签名防重放、模拟报表下载 |
| 7 | 两角色管理订单和库存，管理员设置阈值 | 条件扣减、取消退库、流水和告警对账 |
| 8 | 管理员维护知识库，两角色使用本人会话 | 原文引用、实时售价和库存、缺证转人工 |
| 9 | 两角色查看经营数据 | 实时有效 GMV、7/30 天趋势和客服指标 |
| 10 | 管理员查审计，项目提供部署与演示说明 | **设计中**，按动作追查、查看安全详情、导出 CSV |

5. **AI 与工程亮点。** 每项给出一个可核对的例子。区分管理员和运营的业务分权，以及架构、后端、前端、独立验收的多角色协作。

| 问题 | 做法 | README 可链接的证据 |
| --- | --- | --- |
| 多角色并行开发如何对齐 | 架构师定义数据与接口，后端交付迁移和 OpenAPI，前端按契约联调，独立验收按固定用例复测 | [数据模型](schema.md)、[接口矩阵](api.md)、[验收清单](#开发顺序与验收清单)，以静态资源 P1 说明问题如何复现和关闭 |
| RAG 如何避免无依据承诺 | PostgreSQL 检索、商品实时数据、证据编号选择、原文与版本复核。缺证或冲突转人工 | [问答事务](schema.md#提问事务与防幻觉)、[有据回答与转人工示例](../frontend/tests/support.spec.ts#L92-L119)、[历史 86/86 基准](#收官基线)及适用范围 |
| 多人抢购、整单失败或重复取消 | 按商品 UUID 顺序锁行，条件 `UPDATE … RETURNING` 原子扣库存，多商品整单回滚，唯一流水保证取消只退一次 | [并发取消](../backend/tests/api/routes/test_orders.py#L231)、[防超卖](../backend/tests/api/routes/test_orders.py#L283)、[整单回滚](../backend/tests/api/routes/test_orders.py#L375) |
| RPA 重复请求与异常重试 | 独立授权、HMAC-SHA256、±300 秒时间窗、一次性 nonce、派发租约和幂等回执。区分自动上架与模拟填表 | [签名校验](../backend/app/rpa_auth.py)、[回执重放用例](../backend/tests/api/routes/test_rpa.py#L421)、[上架查单与恢复](schema.md#上架并发与恢复) |
| 数据库安全与恢复 | 开发库端口仅绑定 `127.0.0.1:5432`，替换示例口令，隔离测试、备份及恢复对账。生产账号分离、审计只追加与导出防公式注入列为待验证项 | [开发配置](../compose.override.yml)、[临时测试库](../backend/tests/conftest.py)、[迁移与回退](schema.md#审计迁移与回退)。材料不得含真实凭据、用户邮箱、IP 或带登录态的截图 |

6. **启动、验收与限制。** 按下节给出可复制命令、健康检查、两个角色的体验路径、历史结果与未验证范围。链接演示脚本及迁移回退说明，说明如何区分模拟和真实上游。最后保留模板致谢和许可证。

### README 启动与验收指南

下列为 README 拟采用的本地 Docker 一键启动段，须在新建隔离环境复验。先准备支持 `--wait` 的 Docker Compose v2，确保 5432、8000、8025、1025 端口空闲。首次从 `.env.example` 建立本地 `.env`，已有配置不要覆盖。设置项目名、初始管理员邮箱，分别生成独立随机的 `SECRET_KEY`、`FIRST_SUPERUSER_PASSWORD`、`POSTGRES_PASSWORD`，数据库口令使用 URL 安全字符。演示将 `COMPARISON_PROVIDER`、`LISTING_PROVIDER`、`RPA_EXECUTOR`、`SUPPORT_LLM_PROVIDER` 设为 `mock`，选品任务也选 `mock`，无需外部密钥。开发覆盖配置启用开发专用建号，API 与 worker 共用数据库账号，仅供隔离演示。

在仓库根目录使用 PowerShell 7，按成功条件串联为一次执行。本机 Compose 加载 [compose.yml](../compose.yml) 和 [compose.override.yml](../compose.override.yml)。当前镜像启动命令不会自动迁移或建号，须显式运行[初始化](../backend/app/core/db.py)再启动共用该镜像的 API 与 worker。已有数据的环境另走[停写备份与迁移](schema.md#审计迁移与回退)。

```powershell
docker compose config --quiet &&
docker compose build backend &&
docker compose up -d --wait db mailpit &&
docker compose run --rm --no-deps backend sh -ec 'alembic upgrade head && python -m app.initial_data && alembic check && alembic current' &&
docker compose up -d --wait backend worker &&
docker compose ps backend worker &&
Invoke-RestMethod 'http://localhost:8000/api/v1/utils/health-check/'
```

- **冒烟。** 确认 backend 健康、worker 持续运行、迁移至唯一 head、健康接口返回 `true`。访问[首页](http://localhost:8000/)和 [API 文档](http://localhost:8000/docs)，使用初始管理员登录，在 Admin 创建演示运营账号。验证运营看不到审计入口且接口 403，管理员可筛选 `user.create`，核对建号记录与 CSV。结束时用 `docker compose stop worker backend mailpit db` 停止本演示环境，保留数据卷。
- **后端。** 使用独立测试 PostgreSQL 实例和有建临时库权限的测试账号，单独配置 `DATABASE_URL` 与 `FASTAPI_ENV=development`。在 `backend/` 运行 `uv sync --frozen`、`uv run pytest -q`、`uv run ruff check app tests`、`uv run ruff format --check app tests`、`uv run mypy app tests`、`uv run ty check app`。禁止指向业务实例。
- **前端。** 根目录 `bun install --frozen-lockfile`，在 `frontend/` 执行 `bunx tsc --noEmit -p tsconfig.json`、`bunx biome check src tests` 和[标准构建](#静态资源-p1-关闭方案)。按[隔离回归脚本](#本机验证模块-45)运行 Chromium 全量测试，另验 FastAPI 静态托管。报告提交、环境、通过数、失败数、跳过数及未验证项。
- **固定问答复测。** `uv run pytest -q tests/test_support_acceptance.py` 只覆盖仓库夹具 31 项。完整 86 项还需取原验收包中的 55 项输入、预期及初始化条件，复用同版隔离数据与 HTTP 回放，逐条比对答案、引用、落库和看板。缺少原始材料时只引用历史基线并明确本轮实测范围。

### 三分钟面试演示脚本规划

后续编写 `docs/demo-script.md`，按下列 **180 秒** 分镜准备逐句讲稿、操作、屏幕证据和异常替代步骤。主线只有一种商品「白瓷马克杯」和一笔订单，开场抛出问题「一笔已付款订单取消后，库存、销售额和操作责任能否同时对上？」

**场前准备**

1. 使用可复位的隔离演示库，初始无订单、无问答，API 和 worker 健康，自动化与客服使用 mock。两个隔离浏览器分别登录管理员和运营。只用虚构的演示身份。
2. 用[杯具样本](api.md#选品数据源)手动运行一次选品，抓取 2 条并导入唯一候选。管理员绑定淘宝 `tb-cup-1`，**仅刷新一次报价**。[模拟序列](../backend/app/providers.py#L80-L105)首轮 24.90 元，第二轮 12.45 元，再刷新会改变预警结论。按[审核示例](api.md#驳回修改与重新提交)驳回，运营将售价从 29.90 改到 26.90 并重提。确认待审、版本 4、库存 0。
3. 管理员预置一份[发货政策](api.md#知识库管理示例)，不放退货政策。预先完成一项影刀模拟报表任务，展示派发与回执即可。[报表使用固定样本](../backend/app/rpa_reports.py#L25-L53)，现场订单金额以经营看板为准。
4. 预开任务、订单、看板与客服标签页，准备可复制的[两句测试问题](../frontend/tests/support.spec.ts#L92-L119)。排练时在同一 UTC 日完成下单和取消，避免跨日误读趋势。

| 时间 | 现场操作 | 讲解与可观察结果 |
| --- | --- | --- |
| 00:00–00:15 | 打开 README 业务图，切到运营界面 | 「运营负责选品和履约，管理员控制审批与追溯。今天用一笔取消订单核对这条链。」点明模拟上游与实际数据库 |
| 00:15–00:40 | 展开选品执行、比价和驳回历史，管理员打开待审队列并通过 | 两条样本去重为一件，竞品 24.90 元。售价调整后价差比例从 20.08% 降至 8.03%，预警解除。强调由管理员决定和校验版本 |
| 00:40–01:05 | 运营提交自动上架，等待时切至预先完成的影刀模拟任务，展示派发和回执，再核对商品已上架 | 「平台确认成功才改上架状态。影刀走独立队列，真实客户端用签名、时间窗和一次性随机数防重放。」 |
| 01:05–01:35 | 运营入库 7 件，手动下单 2 件，详情中确认付款。刷新看板 | 下单扣减 7 → 5，付款后有效 GMV 为 26.90 × 2 = 53.80 元。指向订单明细和扣减流水，说明条件更新与整单回滚 |
| 01:35–02:05 | 客服选定该商品，问「这件商品的售价和可售库存是多少？普通订单发货时间？」再问「拆封后能无条件退货吗？」 | 展开商品与政策两条引用，核对 26.90 元、库存 5 及普通订单付款后 48 小时内发货。第二问应建议转人工且无引用。「历史 86 道固定题全部符合预期，其中 54 题应该转人工。」 |
| 02:05–02:30 | 运营[取消已付款订单](../frontend/tests/orders.spec.ts#L141-L180)，核对退回流水、刷新看板及当日趋势 | 「库存从 5 回到 7，订单仍计 1 单，有效 GMV 从 53.80 回到 0.00。重复取消不会再次退库。」 |
| 02:30–03:00 | 对照运营无入口与管理员审计页，按 `order.cancel`、运营邮箱和当日 UTC 日期查询，展开详情并导出 CSV | 展示[取消记录](api.md#审计筛选与分页)中的操作者、时间、订单 UUID、`paid → canceled` 和退回 2 件。以「数量、金额和责任都能核对」收尾 |

收尾时复制订单 UUID，重置筛选后按关键词查询，可见创建、付款、取消三条[订单事件](schema.md#关键写入点与对账)。若现场 worker 延迟，使用同版本脱敏录屏展示该段并切换到预置的对应状态，明确标注回放。排练全程计时，演示结束复位隔离环境，不通过删除审计行重置。

### 开发顺序与验收清单

- [x] **角色 1 · 设计。** 核对三份文档、表数、事务、权限、构建链和已有验收记录。约定事件字典、读接口、页面、P1 关闭条件、README 与演示分镜。
- [x] **角色 2 · 后端。** 已完成[迁移、统一写入、两项只读接口与后端托管校验](#模块-10-后端实测)。整站验收见[双路径复验](#静态资源双路径复验)。
- [x] **角色 3 · 前端。** 已重建客户端与路由树，实现[审计日志页面](api.md#审计日志页面)、Vite 构建路径校验和下载错误处理。双角色联调、全量回归及两种构建验收见[模块 10 前端实测](#模块-10-前端实测)。
- [ ] **材料与独立验收。** 复验后补齐 `README.md`、`docs/architecture.png`、`docs/demo-script.md`。从新环境照文档启动，检查相对链接、图片、模拟标识、脱敏截图，按秒表走完演示。把新结果、提交、限制及 P1 证据回填到本清单。

| 待验收项 | 通过条件 |
| --- | --- |
| 迁移与不可改写 | 隔离空库和恢复库升级、受控降至 `a71c6d5f6cbe`、再升及恢复对账。保留旧回归，后续适配 [原 head 断言](../backend/tests/test_support_migrations.py#L106-L107) 和带数据的降级演练。验证字段与来源约束、四个查询索引、触发器和实际授权。以独立运行账号实测 API 可追加和查询，worker 仅可追加，两者 UPDATE、DELETE、TRUNCATE 均被拒，删账号或资源后原快照逐字段不变 |
| 写入与回滚 | 每个登记动作核对操作者、主对象、摘要、详情和来源。注入业务回滚及审计写失败，二者无部分成功。验证登录失败、角色不足、RPA 拒绝在原事务回滚后只留一条安全事件，记录失败时仍拒绝并告警。并发审批、订单幂等重放、重复取消、回执重放及 worker 重试无重复成功事件 |
| 业务对账 | [示例订单](schema.md#关键写入点与对账)创建、付款、取消对应 3 条订单及 2 条库存事件。另用两种商品下单，任一种库存不足时整单回滚，成功事件为 0。一次领取 N 个影刀任务写 N 条派发，空领取与心跳为 0。验证文档上传、重建分块、删除各按文档记 1 条 |
| 安全与隐私 | 用合成标记覆盖密码、令牌、密钥、Cookie、嵌套对象、大小写变体、备注、上游错误和查询词。检查原始审计行、日志、JSON、弹窗及 CSV 均无凭据或客服正文。验证 IPv4、IPv6、伪造代理头及无请求来源。OpenAPI 只有两个审计 GET，匿名 401、运营 403，管理员降权后旧令牌立即失权 |
| 查询与导出 | 固定数据至少 101 行，含相同时间、UTC 日界、空身份、邮箱大小写及字面通配字符。六项单独与组合筛选、空集、末页、日期反序和越界参数按契约返回。固定快照无并发写时按 `created_at DESC, id DESC` 逐行比对全量 CSV 和拼接后的各页 ID，排除本次导出事件。检查 BOM、列序、空值、中文、逗号、双引号、换行和 JSON。用合成单元格验证 `= + - @`、空白、制表符、CR/LF 与 BOM 前缀，检查大文件、生成中途降权、失败及断连清理。降权返回 403，生成或留痕失败返回 503，均无附件 |
| 页面与回归 | 双角色 Playwright 覆盖菜单、直访、筛选重置、分页、弹窗、下载、错误重试、降权和切号。完成模块 0～10 全量 pytest、前端检查、隔离 Playwright、固定问答复测和[两种静态托管验收](#静态资源-p1-关闭方案)，对比历史基线并列出未跑项 |
