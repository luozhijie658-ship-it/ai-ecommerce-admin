# 电商运营后台｜从选品到订单履约与有据客服

一笔已付款订单取消后，仓库应退几件，经营看板应扣多少钱，谁能查到操作人？这套后台面向管理员和运营。选品去重减少重复录入，比价预警和人工审核拦截错价，条件扣减防止超卖，客服按原文和实时商品数据答复。订单、库存、看板与审计共用 PostgreSQL，能按同一笔业务交叉核对。

**模块 0～10 已全部交付**　`50f9706` 验收共通过 **785 项自动化测试**，包括 [679 项 pytest](docs/progress.md#模块-10-后端实测) 和 [106 项 Playwright](docs/progress.md#模块-10-前端实测)。管理员可在「审计日志」按订单 ID 追溯操作并导出 CSV。[静态资源 P1 已关闭](docs/progress.md#静态资源双路径复验)。

**[Docker 快速启动](#docker-快速启动)** · **[180 秒演示脚本](docs/demo-script.md)** · [数据模型](docs/schema.md) · [接口与权限](docs/api.md) · [验收记录](docs/progress.md)

在空演示库里，给售价 **26.90 元** 的白瓷马克杯入库 **7 件**，下一笔 **2 件** 的订单。下表按[看板口径](docs/schema.md#实时汇总口径)和[审计事件字典](docs/schema.md#审计事件字典)列出预期值。已在独立 Docker 环境用 mock 上游和真实 PostgreSQL 复核付款、取消与重放。

| 操作后 | 可售库存 | 订单数 | 有效 GMV | 本次新增的订单和库存事件 |
| --- | ---: | ---: | ---: | --- |
| 下单 | 5 | 1 | 0.00 元 | `order.create`、`inventory.order_debit` |
| 确认付款 | 5 | 1 | 53.80 元 | `order.status_change` |
| 取消已付款订单 | 7 | 1 | 0.00 元 | `order.cancel`、`inventory.order_return` |
| 重放取消请求 | 7 | 1 | 0.00 元 | 无 |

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
        I -->|实时售价与库存| Q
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

- [前端](frontend/)使用 React 19、TypeScript、Vite、TanStack Router / Query、Tailwind CSS 和 OpenAPI 生成客户端。
- [后端](backend/app/)使用 Python 3.14、FastAPI、Pydantic、SQLModel 与 [Alembic](backend/app/alembic/versions/)。[独立 worker](backend/app/worker.py) 从 PostgreSQL 18 领取任务。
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

## AI 与工程取舍

**怎样避免客服擅自承诺退货？** [检索服务](backend/app/retrieval.py) 从 PostgreSQL 取政策和 FAQ，价格与可售库存取商品行。模型只能选择服务端给出的证据编号。[问答事务](backend/app/support.py) 在提交前复核原文、版本与库存更新时间。只有发货政策时，可以引用发货时限，问「拆封后能无条件退货吗」则建议转人工，引用为空。历史引用保留当时快照。

**怎样防止超卖和重复退库？** [订单服务](backend/app/orders.py) 按商品 UUID 固定顺序锁行，[库存服务](backend/app/inventory.py) 用条件 `UPDATE … RETURNING` 取得实际余额。任一商品库存不足则整单回滚。取消按原单明细退库，唯一流水约束和状态复核共同防止重复退库。可复测[并发取消、抢购与整单回滚](backend/tests/api/routes/test_orders.py)。本项目的付款、取消是订单状态流转，没有接入真实资金结算。

**外部任务已成功，本地写回失败怎么办？** 上架按任务 ID [查单和重试](backend/app/listing_worker.py)，未确认结果期间限制商品变更。影刀客户端使用[独立鉴权](backend/app/rpa_auth.py)、HMAC-SHA256、±300 秒时间窗、一次性 nonce 和派发租约，重复回执返回既有结果。

**如何追责又避免泄密？** [统一审计服务](backend/app/audit.py) 按 18 类资源、61 个动作限定可写字段。业务变更与成功事件一起提交，失败和拒绝安全事件独立留痕。只记录必要的身份快照、对象 ID、受控状态与计数，排除凭据、问答原文和任意请求内容。管理员按动作、资源类型、历史邮箱、UTC 起止日期和关键词查询。CSV 导出全部匹配项，逐格防公式注入，发送前复核权限并登记行数。

**四个开发角色怎样交接？** 架构设计先约定[数据不变量](docs/schema.md)和[接口权限](docs/api.md)，后端交付迁移、OpenAPI 与回归测试，前端由契约生成客户端，独立验收再对照[进度清单](docs/progress.md)复测。例如主机曾把新包输出到 `frontend/dist`，导致 FastAPI 继续提供旧页面。统一构建与托管目录后，[本机与 Docker 复验](docs/progress.md#静态资源双路径复验)分别核对了全部 78 个文件，并用两种角色直访、刷新看板、客服和审计页面。

## Docker 快速启动

在**全新隔离的开发环境**使用 PowerShell 7 与支持 `--wait` 的 Docker Compose v2，确保 5432、8000、8025、1025 端口空闲。以下步骤使用 [Compose 开发覆盖配置](compose.override.yml)。已有业务数据时，先[停写、备份并验证恢复](docs/schema.md#审计迁移与回退)。

1. 在仓库根目录仅首次执行 `if (-not (Test-Path .env)) { Copy-Item .env.example .env }`。在本地配置 `PROJECT_NAME` 和初始管理员邮箱 `FIRST_SUPERUSER`。用密码管理器独立生成 `SECRET_KEY`（至少 32 个随机字节）、`FIRST_SUPERUSER_PASSWORD`（至少 16 位，含大小写字母、数字与符号）和 `POSTGRES_PASSWORD`（使用 URL 安全字符）。不要提交配置或展示真实登录信息。
2. 确认 `COMPARISON_PROVIDER`、`LISTING_PROVIDER`、`RPA_EXECUTOR` 和 `SUPPORT_LLM_PROVIDER` 均为 `mock`。新建选品任务也选 `mock`。演示无需外部密钥。
3. 在根目录一次执行以下命令。API 与 worker 共用镜像，首次启动要显式迁移并初始化管理员。

```powershell
docker compose config --quiet &&
docker compose build backend &&
docker compose up -d --wait db mailpit &&
docker compose run --rm --no-deps backend sh -ec 'alembic upgrade head && python -m app.initial_data && alembic check && alembic current' &&
docker compose up -d --wait backend worker &&
docker compose ps backend worker &&
Invoke-RestMethod 'http://127.0.0.1:8000/api/v1/utils/health-check/'
```

**冒烟验收**　确认 Alembic 在唯一 head `5350dc1bb692`，backend 健康、worker 持续运行、健康接口返回 `true`。打开[首页](http://127.0.0.1:8000/)，以管理员登录，在「Admin」创建虚构运营账号。进入[审计日志](http://127.0.0.1:8000/audit-logs)，按 `user.create` 查询，核对详情并导出 CSV。另开浏览器配置文件以运营身份登录，核对看板、商品库和客服。运营直访 `/audit-logs` 应提示无权限并返回看板，列表与导出接口均应返回 403。演示结束执行 `docker compose stop worker backend mailpit db` 保留数据卷。

### 接入边界与部署注意事项

- 选品、比价可配置[授权数据源](backend/app/providers.py)。真实上架需在[适配器注册表](backend/app/listing_adapters.py)接入发布与查单。影刀需客户端地址、有效授权和真实执行器。模拟报表使用固定样本。客服可选配[模型服务](docs/api.md#客服模型配置)，[Gemini 生图](backend/app/product_images.py)需要单独配置。模拟结果不能证明外部联调通过。
- 开发后端和数据库分别仅绑定 `127.0.0.1:8000` 与 `127.0.0.1:5432`。开发配置启用专用建号接口、API 和 worker 共用数据库账号，仅供隔离演示。生产分离迁移、API、worker 账号。审计表对 API 仅授权 `SELECT / INSERT`，worker 仅 `INSERT`。触发器拒绝修改、删除和清空，无法防御超级用户或能移除触发器的表主。保护历史邮箱、IP、备份和导出物，代理和监控应屏蔽查询串与鉴权头。
- 主机整站启动前在 `frontend/` 执行 `bun run build`。[Vite](frontend/vite.config.ts) 只允许输出到 FastAPI 托管的 `backend/app/frontend/`，在清空目录前拒绝其他路径。[HTML 模板](frontend/index.html) 引用[随包发布的图标](frontend/public/assets/images/favicon.png)，生产启动会检查入口及引用文件。纯 API 开发可无包启动。Compose Watch 显式排除后端的 `app/frontend/` 目录。更新前端后，重建 API 与 worker 共用的镜像并重新创建容器，再通过 8000 端口核对页面。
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

**最终验收（`50f9706`）**　后端 pytest 679/679、前端 Playwright 106/106，合计 785 项通过、0 失败、0 跳过。后端含仓库固定问答夹具，另有 1 条 AnyIO 对 pytest 10 的弃用提醒。Ruff 检查和格式校验、mypy、ty、Alembic 结构比对均通过。前端含 [6 项审计测试](frontend/tests/audit-logs.spec.ts)，覆盖跨页导出对账、运营访问限制与降权处理。模拟订单的库存 `7 → 5 → 7`、有效 GMV `53.80 → 0.00`、3 条订单与 2 条关联库存事件均已通过 HTTP 核对。

**历史基线**　[模块 8、9 的交接记录](docs/progress.md#收官基线)对应 `c6e0168`，pytest 619/619、Chromium 100/100。固定问答在 mock 下历史回放 86/86 符合预期，含 32 次有据回答、54 次建议转人工。这个结果仅适用于固定样本。仓库可用 `uv run pytest -q tests/test_support_acceptance.py` 在 `backend/` 重跑 [31 项夹具](backend/tests/test_support_acceptance.py)，其余 55 项缺完整回放包。两组数字不可累加，真实模型与影刀联调、断网 CI 仍待验证。

## 致谢与许可

项目基于 [Full Stack FastAPI Template](https://github.com/fastapi/full-stack-fastapi-template) 开发，采用 [MIT 许可证](LICENSE)。
