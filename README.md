# 电商运营后台｜从选品、订单履约到 AI 客服

> [!IMPORTANT]
> **仅供学习使用，禁止商用**。个人学习、技术交流与求职作品展示的使用范围见 [LICENSE](LICENSE)。

**作者：罗志杰** · **联系邮箱：[luozhijie658@gmail.com](mailto:luozhijie658@gmail.com)**

这套全栈后台面向电商运营和管理员。运营可以从选品、比价一路处理到上架、履约和售后，管理员负责审核、权限管理与操作追溯。

**独立开发范围**　我基于 [Full Stack FastAPI Template](https://github.com/fastapi/full-stack-fastapi-template) 独立完成了模块 0～10 的业务建模、数据库迁移、后端接口、前端页面和自动化测试。[模块 10 验收](docs/progress.md)通过 **785 项自动化测试**。

**技术栈**　FastAPI + SQLModel + Alembic + React + TypeScript + PostgreSQL + Docker Compose

**[三分钟演示](docs/demo-script.md)** · [功能清单](#模块与验证入口) · [系统界面预览](#系统界面预览) · [工程复盘](#真实排坑与工程化复盘) · [本地启动](#docker-快速启动) · [验收记录](docs/progress.md)

## 用一笔取消单核对四个模块

一笔已付款订单取消两次，库存会多退一次吗？看板上的销售额又怎么算？

在空演示库给单价 **26.90 元** 的白瓷马克杯入库 **7 件**，下单 **2 件**，付款后取消，再重放一次取消请求。按同一个订单 ID 对照[库存流水和看板](docs/schema.md#实时汇总口径)与[审计事件](docs/schema.md#审计事件字典)，可以逐步核对结果。

| 操作后 | 可售库存 | 订单数 | 有效 GMV | 本次新增的订单和库存事件 |
| --- | ---: | ---: | ---: | --- |
| 下单 | 5 | 1 | 0.00 元 | `order.create`、`inventory.order_debit` |
| 确认付款 | 5 | 1 | 53.80 元 | `order.status_change` |
| 取消已付款订单 | 7 | 1 | 0.00 元 | `order.cancel`、`inventory.order_return` |
| 重放取消请求 | 7 | 1 | 0.00 元 | 无 |

取消后保留订单记录，有效成交额（GMV）归零。重放请求不会重复退库。管理员能查到 **3 条订单事件与 2 条库存事件**，并导出 CSV。[隔离环境验收](docs/progress.md#模块-10-后端实测)使用模拟上游与真实 PostgreSQL。项目模拟付款状态流转，不涉及实际资金结算。

## 系统界面预览

界面截图预留在 [`docs/screenshots/`](docs/screenshots/)。目前可查看下方的[系统架构图](#业务闭环与架构)、[设计阶段的架构草图](docs/progress.md#根目录-readme-升级结构)，或按[演示脚本](docs/demo-script.md)在本机查看商品审核、订单退库、客服引用和审计导出。

## 业务闭环与架构

```mermaid
flowchart TB
    UI["React · 运营与管理员"] --> API["FastAPI · 验证身份、实时复核权限"]
    subgraph Core["业务流程"]
        S["选品去重"] --> P["商品库"] --> C["比价预警"] --> R["人工审核"]
        R -->|驳回后修改重提| P
        R -. 通过后提交 .-> W["独立 worker · 自动上架"]
        W -->|发布成功| I["已上架商品与库存"]
        I -->|下单扣减| O["订单"]
        O -->|取消退回| I
        O -->|按当前状态计算 GMV| D["经营看板"]
        K["知识库"] --> Q["有据客服或建议转人工"]
        I -->|实时售价、库存与上架状态| Q
        Q -->|问答统计| D
    end
    API --> S
    API --> K
    API -. 独立队列 .-> T["影刀 RPA · 派发与回执"]
    W -. 发布或查单 .-> E["平台适配器"]
    Q -. 选择证据编号 .-> M["客服模型"]
    subgraph Storage["持久化"]
        DB["PostgreSQL · 业务表、任务与只追加审计"]
        F["报表卷"]
        G["商品图卷"]
    end
    API --> DB
    W --> DB
    T --> DB
    T --> F
    P --> G
```

实线表示业务流转与数据读写，虚线表示异步任务或适配器调用。运营导入候选商品，管理员结合竞品价审核。审批通过后，运营可以提交上架任务。worker 确认平台发布成功才修改商品状态。订单和库存共用事务，客服取实时商品数据，看板读取一致的数据库快照。影刀模拟填表不会改变商品上架状态。

- [前端](frontend/)使用 React 19、TypeScript、Vite、TanStack Router / Query 和 Tailwind CSS，按 [OpenAPI 契约](docs/api.md)生成请求客户端。
- [后端](backend/app/)使用 Python 3.14、FastAPI、Pydantic 和 SQLModel，通过 [Alembic](backend/app/alembic/versions/) 维护[数据模型](docs/schema.md)。[独立 worker](backend/app/worker.py) 从 PostgreSQL 18 领取任务。
- [Docker Compose](compose.yml) 编排开发环境。[pytest](backend/tests/) 覆盖接口、事务与迁移，[Playwright](frontend/tests/) 验证双角色浏览器操作。

## 模块与验证入口

| 模块 | 谁能做什么 | 可查看的证据 |
| --- | --- | --- |
| 0 账号与角色 | 管理员建号授权，运营管理本人资料 | [关闭公开注册、保护最后一名管理员](backend/tests/api/routes/test_users.py) |
| 1 商品库 | 两种角色维护共享商品，管理员可删除 | [商品版本、状态约束与编辑复审](backend/tests/api/routes/test_products.py) |
| 1.5 AI 商品图 | 两种角色均可请求生图 | [WebP 预览与商品保存分离](backend/tests/api/routes/test_product_images.py) |
| 2 自动选品 | 管理员配任务，两种角色均可抓取和导入 | [跨平台去重，首次导入进入待审](backend/tests/api/routes/test_selection.py) |
| 3 自动比价 | 管理员绑定 SKU，两种角色均可刷新 | [历史报价、低价预警、异常价隔离](backend/tests/api/routes/test_comparison.py) |
| 4 人工审核 | 管理员决定，运营修改重提 | [过期版本拦截和审核记录](backend/tests/api/routes/test_reviews.py) |
| 5 自动上架 | 两种角色批量上架、按失败任务重试 | [结果未确认时先查单](backend/tests/test_listing_worker.py) |
| 6 影刀 RPA | 两种角色创建任务，管理员管理凭据 | [派发租约、回执重放、模拟报表](backend/tests/api/routes/test_rpa.py) |
| 7 订单与库存 | 两种角色履约和盘点，管理员设阈值 | [条件扣减、取消退库](backend/tests/api/routes/test_orders.py)与[告警](backend/tests/api/routes/test_inventory.py) |
| 8 AI 智能客服 | 管理员维护知识库，两种角色使用本人会话 | [原文与商品引用、缺证转人工](frontend/tests/support.spec.ts) |
| 9 经营看板 | 两种角色查看团队汇总 | [有效 GMV、7 / 30 天趋势和客服指标](backend/tests/api/routes/test_dashboard.py) |
| 10 全局审计 | 管理员在「审计日志」筛选、查看详情和导出 CSV，运营无菜单且接口返回 403 | [双角色页面与导出测试](frontend/tests/audit-logs.spec.ts)、[接口权限](docs/api.md#审计接口与权限)与[业务事件对账](backend/tests/api/routes/test_product_audit.py) |

## 真实排坑与工程化复盘

### 1. AI 客服 RAG 幻觉与过期价格

用户问「白瓷马克杯的售价和材质是什么？」时，客服曾在同一条回复里报出 **99.00 和 32.50 两个价格**。[原始失败样本](backend/tests/fixtures/模块8-9复测用例-00b8392a.json#L99-L120)显示，材质 FAQ 里夹着一句「每只仅售 99.00（含运费）」，检索命中后把这句旧报价和数据库现价一起带进了答案。

我把 **PostgreSQL 商品表设为实时售价、可售库存和上架状态的唯一权威来源**。[检索服务](backend/app/retrieval.py)检查知识库标题与命中片段，拦截包括无货币单位在内的[旧报价](backend/app/support_product.py)。模型只能选证据编号，[服务端](backend/app/support.py)在保存答复前锁行复核原文、版本和商品数据。上面这道题里，材质证据混有旧价，整条问题会提示转人工，避免再次给出矛盾报价。

### 2. 商品型号串台与售后政策冲突

问的是 `S24+`，库里只有 `S24`，前缀命中就可能报错价。退换货咨询也有类似问题，「买家承担」和「买家无需承担」只差两个字，结论正好相反。

- **型号精确匹配**　校验完整型号边界，把 `+`、`Pro`、`Max` 等后缀纳入识别。如果指定的商品 ID 与问题中的型号矛盾，也拒绝引用。[型号回归测试](backend/tests/test_product_grounding.py#L161-L201)
- **运费承担方与极性判断**　处理退换货等售后政策时，先识别承担方和否定词，再从买家视角比较同一条件下的条款。「商家承担」与「买家无需支付」一致，「免邮」与「买家承担」冲突。[判断逻辑](backend/app/support_policy.py#L116-L191) · [运费回归测试](backend/tests/test_policy_scope.py#L123-L137)
- **统一兜底**　只要型号不确定、政策冲突，或复合问题中有一项缺少依据，就不返回部分承诺。系统清空引用并提示「知识库未覆盖，建议转人工客服」。例如只有发货时限的文档，无法据此承诺拆封后无条件退货。[问答页面测试](frontend/tests/support.spec.ts)

### 3. 质量与安全加固

每次修复客服误答，我都会把触发问题的问法、预期答复和引用条件纳入回归。验收时还要核对答案写入数据库后的结果，以及用户权限变化后页面和接口的行为。

| 验收范围 | 结果与可复核边界 |
| --- | --- |
| [86 条 RAG 固定回归用例](docs/progress.md#收官基线) | `c6e0168` 阶段使用 `mock` 经 HTTP 回放，32 条有依据回答、54 条建议转人工，86 条均符合预期。仓库现有 [31 条可复跑用例](backend/tests/test_support_acceptance.py)，其余 55 条缺少完整回放材料。 |
| **785 项自动化测试** | `50f9706` 验收通过 [679 项 pytest](docs/progress.md#模块-10-后端实测) + [106 项 Playwright](docs/progress.md#模块-10-前端实测)，0 失败、0 跳过。上述 31 条已计入 pytest，两组数字不累加。 |
| [密钥、密码轮换与端口隔离](docs/progress.md#模块-0-至-10-进度清单) | 分别轮换签名密钥与初始管理员密码，同步已有账号的密码哈希，再验证登录、令牌与健康检查。[开发配置](compose.override.yml#L28-L36)将 API 和 PostgreSQL 的宿主机端口分别绑定到 `127.0.0.1:8000` 与 `127.0.0.1:5432`。 |

## 订单、异步任务与审计

**怎样防止超卖和重复退库？** [订单服务](backend/app/orders.py) 按商品 UUID 固定顺序锁行，[库存服务](backend/app/inventory.py) 用条件 `UPDATE … RETURNING` 取得实际余额。任一商品库存不足则整单回滚。取消按原单明细退库，唯一流水约束和状态复核共同防止重复退库。可复测[并发取消、抢购与整单回滚](backend/tests/api/routes/test_orders.py)。

**外部任务已成功，本地写回失败怎么办？** 上架按任务 ID [查单和重试](backend/app/listing_worker.py)，未确认结果期间限制商品变更。影刀客户端使用[独立鉴权](backend/app/rpa_auth.py)、HMAC-SHA256、±300 秒时间窗、一次性 nonce 和派发租约，重复回执返回既有结果。

**如何追责又避免泄密？** [统一审计服务](backend/app/audit.py) 按 18 类资源、61 个动作限定可写字段。业务变更与成功事件一起提交，失败和拒绝安全事件独立留痕。只记录必要的身份快照、对象 ID、受控状态与计数，排除凭据、问答原文和任意请求内容。管理员按动作、资源类型、历史邮箱、UTC 起止日期和关键词查询。CSV 导出全部匹配项，逐格防公式注入，发送前复核权限并登记行数。

## Docker 快速启动

在**全新隔离的开发环境**使用 PowerShell 7 与支持 `--wait` 的 Docker Compose v2，确保 5432、8000、8025、1025 端口空闲。[开发配置](compose.override.yml)中的 Mailpit 端口 8025、1025 未限制为本机访问，请使用隔离网络和虚构数据。已有业务数据时，先[停写、备份并验证恢复](docs/schema.md#审计迁移与回退)。

### 1. 准备本地配置

在仓库根目录用[示例文件](.env.example)创建本机配置，已有文件会保留。

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

编辑根目录的 `.env`，设置 `PROJECT_NAME` 和初始管理员邮箱 `FIRST_SUPERUSER`。用密码管理器分别生成 `SECRET_KEY`（至少 32 个随机字节）、`FIRST_SUPERUSER_PASSWORD`（至少 16 位，含大小写字母、数字与符号）和 `POSTGRES_PASSWORD`（使用 URL 安全字符），替换全部密码和密钥占位符。

保留 `COMPARISON_PROVIDER`、`LISTING_PROVIDER`、`RPA_EXECUTOR`、`SUPPORT_LLM_PROVIDER` 的默认值 `mock`，新建选品任务时也选 `mock`。演示无需外部密钥。

### 2. 构建、迁移并启动

API 与 worker 共用镜像，首次启动需要迁移数据库并初始化管理员。在根目录执行以下命令。

```powershell
docker compose config --quiet &&
docker compose build backend &&
docker compose up -d --wait db mailpit &&
docker compose run --rm --no-deps backend sh -ec 'alembic upgrade head && python -m app.initial_data && alembic check && alembic current' &&
docker compose up -d --wait backend worker &&
docker compose ps backend worker &&
Invoke-RestMethod 'http://127.0.0.1:8000/api/v1/utils/health-check/'
```

### 3. 验证两种角色

1. 确认 Alembic 的唯一 head 为 `5350dc1bb692`，backend 健康、worker 持续运行，健康接口返回 `true`。
2. 打开[首页](http://127.0.0.1:8000/)，以管理员登录并创建虚构运营账号。进入[审计日志](http://127.0.0.1:8000/audit-logs)，按 `user.create` 查询，核对详情并导出 CSV。
3. 另开浏览器配置文件以运营身份登录，核对看板、商品库和客服。运营直访 `/audit-logs` 应提示无权限并返回看板，列表与导出接口均应返回 403。

演示结束后执行 `docker compose stop worker backend mailpit db`，保留数据卷。

### 可选：单独运行前端

Docker 已包含前端构建产物。需要 Vite 热更新时，保持上述 API 运行，在根目录用 Bun 和 PowerShell 7 执行以下命令，再打开 [localhost:5173](http://localhost:5173/)。

```powershell
if (-not (Test-Path frontend/.env)) { Copy-Item frontend/.env.example frontend/.env }
bun install --frozen-lockfile &&
bun run dev
```

[`frontend/.env.example`](frontend/.env.example) 仅含本机 API 与 Mailpit 地址。`VITE_*` 的值会暴露给浏览器。请将服务端密钥保留在根目录本机配置中，不要提交任何 `.env`。

### 接入边界与部署注意事项

- 选品、比价可配置[授权数据源](backend/app/providers.py)。真实上架需在[适配器注册表](backend/app/listing_adapters.py)接入发布与查单。影刀需客户端地址、有效授权和真实执行器。模拟报表使用固定样本。客服可选配[模型服务](docs/api.md#客服模型配置)，[Gemini 生图](backend/app/product_images.py)需要单独配置。模拟结果不能证明外部联调通过。
- 开发后端和数据库分别仅绑定 `127.0.0.1:8000` 与 `127.0.0.1:5432`。开发配置启用专用建号接口、API 和 worker 共用数据库账号，仅供隔离演示。生产分离迁移、API、worker 账号。审计表对 API 仅授权 `SELECT / INSERT`，worker 仅 `INSERT`。触发器拒绝修改、删除和清空，无法防御超级用户或能移除触发器的表主。保护历史邮箱、IP、备份和导出物，代理和监控应屏蔽查询串与鉴权头。
- 主机整站启动前在 `frontend/` 执行 `bun run build`。构建曾输出到 `frontend/dist`，导致 FastAPI 继续提供旧页面。现在 [Vite](frontend/vite.config.ts) 只允许输出到 FastAPI 托管的 `backend/app/frontend/`，Compose Watch 排除该目录。[本机与 Docker 复验](docs/progress.md#静态资源双路径复验)分别核对了 78 个文件。更新前端后，重建 API 与 worker 共用的镜像并重新创建容器，再通过 8000 端口核对页面。
- 审计从迁移启用起记录，无历史回填。回退优先保留审计表。确需降级时按[审计归档与恢复](docs/schema.md#审计迁移与回退)核对原始备份。停写并验证原始备份可恢复后，才可由迁移账号在 `backend/` 执行 `alembic -x audit_archived=true downgrade a71c6d5f6cbe`。此操作会移除审计表，锁冲突时立即失败。重新升级后需按原 UUID 和时间恢复记录。已做公式转义的 CSV 不适用于数据库恢复。

## 回归与可复核范围

**后端**　配置独立的 PostgreSQL 18 测试实例，测试账号须有 `CREATEDB` 和 `CREATEROLE` 权限，供临时数据库和事务内的授权测试使用。通过当前进程环境提供该实例的 `DATABASE_URL`，不要指向业务实例。根目录的其余配置沿用上文。[pytest 夹具](backend/tests/conftest.py) 仅管理为本轮创建的随机命名数据库。以下命令从 `backend/` 运行。

```powershell
$env:FASTAPI_ENV = 'development'
uv sync --frozen &&
uv run pytest -q &&
uv run ruff check app tests &&
uv run ruff format --check app tests &&
uv run mypy app tests &&
uv run ty check app
```

**前端**　从根目录运行，准备 Bun、Node.js、Chrome、Docker 和上一步的 Python 虚拟环境。[隔离脚本](frontend/scripts/isolated_playwright.py) 自建临时数据库、Mailpit、API、worker 和 Vite。若使用 Playwright 自带 Chromium，省略 `PLAYWRIGHT_CHANNEL` 设置。`frontend/src` 和 `frontend/tests` 统一使用 LF，直接执行下方 Biome 命令即可。

```powershell
bun install --frozen-lockfile &&
Set-Location frontend &&
bunx tsc --noEmit -p tsconfig.json &&
bunx biome check src tests &&
bun run build &&
Set-Location ..
$env:PLAYWRIGHT_CHANNEL = 'chrome'
.\.venv\Scripts\python.exe -B frontend/scripts/isolated_playwright.py
```

**单独复跑客服用例**　在上述后端测试环境中，从 `backend/` 运行 `uv run pytest -q tests/test_support_acceptance.py`。这条命令覆盖仓库中的 31 条固定问答。历史回放仅说明固定样本符合预期，无法推断真实模型的线上准确率。真实模型和影刀客户端联调仍待验证。

**其他验收记录**　`50f9706` 阶段还通过了 Ruff 检查和格式校验、mypy、ty 与 Alembic 结构比对。[6 项审计页面测试](frontend/tests/audit-logs.spec.ts)覆盖跨页导出对账、运营访问限制与降权处理。完整结果见[验收记录](docs/progress.md)。

## 致谢与许可

Copyright (c) 2026 罗志杰 · All Rights Reserved

本项目基于 [fastapi/full-stack-fastapi-template](https://github.com/fastapi/full-stack-fastapi-template) 二次开发。原模板保留 MIT 许可，其他第三方内容适用各自的许可证。原创部分的使用范围及上游许可全文见 [LICENSE](LICENSE)。授权联系 [luozhijie658@gmail.com](mailto:luozhijie658@gmail.com)。

> [!WARNING]
> **仅供学习使用，禁止商用**
>
> 本项目仅供个人学习、技术交流与求职作品展示使用，未经作者书面许可，禁止用于任何商业用途、二次分发或生产环境商用。
