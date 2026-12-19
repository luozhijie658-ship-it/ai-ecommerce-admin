# 数据模型与迁移方案

模块 0～3 已在隔离环境验收，模块 1.5 复用主图字段。当前 [SQLModel 模型](../backend/app/models.py) 对应 [Alembic 版本目录](../backend/app/alembic/versions/) 中的 `b268672fd01a`。下文保留各阶段的设计基线。[模块 4](#模块-4--人工审核闭环)和[模块 5](#模块-5--自动上架与失败重试)尚未实施，拟按[迁移与回退方案](#模块-45-的迁移与回退)顺序交付。接口与角色权限见 [API 设计](api.md)，实施顺序见 [进度清单](progress.md)。

## 模块 0 · 用户角色

### 现状与目标

`User` 对应 PostgreSQL 的 `"user"` 表。`UserBase.is_superuser` 默认 `False`，由 `UserCreate`、`User`、`UserPublic` 继承，`UserUpdate` 另有可选布尔字段。数据库旧列非空，初始迁移没有为它设置数据库默认值。

目标是让每个用户只有一个角色。**`role` 取代 `is_superuser`，`is_active` 独立控制账号能否使用。** 保留 UUID 主键、唯一邮箱、密码哈希、姓名、创建时间和原有 `items` 关联。

| 原 `is_superuser` | 新 `role` | 业务身份 | 权限摘要 |
| --- | --- | --- | --- |
| `true` | `admin` | 管理员 | 管理账号、审核和删除商品，具备运营操作权限 |
| `false` | `operator` | 运营 | 维护商品资料，执行已审核商品的上下架 |

- `"user".role` 使用 `VARCHAR(16) NOT NULL DEFAULT 'operator'`，命名约束 `ck_user_role` 只允许 `admin`、`operator`。SQLModel 用字符串枚举 `UserRole` 约束输入和输出，显式映射为字符串列，存储小写值。
- `UserBase` 和 `UserCreate` 默认 `operator`。`UserPublic` 将 `role` 声明为必返字段，列表仍用 `UsersPublic(data, count)`。移除旧字段的读写，拒绝包含 `is_superuser` 的请求体。
- 管理员使用 `UserUpdate` 调整他人角色，省略 `role` 保持原值，显式 `null` 或非法值返回 422。`UserUpdateMe` 只允许 `email`、`full_name`，改密仍走 `UpdatePassword`。请求模型显式拒绝越界字段。

### Alembic 升级与回退

[env.py](../backend/app/alembic/env.py) 从 `app.models` 加载 `SQLModel.metadata`。以原模板末版 [fe56fa70289e](../backend/app/alembic/versions/fe56fa70289e_add_created_at_to_user_and_item.py) 为起点，依次追加角色迁移和商品迁移。实施时在 `backend/` 用 `uv run alembic revision --autogenerate -m "..."` 分别生成草稿，人工调整回填顺序、约束及降级逻辑，审核后运行 `uv run alembic upgrade head`。保留历史版本。

**角色迁移采用停写窗口，前后端同步切换。** 旧应用依赖 `is_superuser`，新旧版本不能混跑。

1. 备份并停止旧服务写入，包含公开注册。核对存量账号与内部人员名单，先停用未获授权的历史自注册账号，避免它们直接访问共享商品和成本。记录两类账号数量、启用状态及可用管理员。
2. 新增可空的 `role`。使用 `UPDATE "user" SET role = CASE WHEN is_superuser THEN 'admin' ELSE 'operator' END` 回填所有行，含停用账号。只改角色，不重置密码、标识或启用状态。
3. 在同一迁移事务内核对总数、两类人数和逐行映射，确认没有空值或非法值。非空用户表须有至少一名启用的管理员，否则中止并核实。随后添加默认值、非空及检查约束，最后删除 `is_superuser`。
4. [启动脚本](../backend/scripts/prestart.sh) 先升级再初始化，空库允许零行通过迁移。现有 [init_db](../backend/app/core/db.py) 按 `FIRST_SUPERUSER` 邮箱是否存在判断是否建号。拟改为仅在用户表为空时引导创建首个账号，显式写入 `role="admin"`、`is_active=true`。已有用户时保留迁移结果，避免管理员改邮箱后重启又创建旧账号。初始化后验证可用管理员及 `GET /users/me` 再开放流量。

**角色降级**同样停写。先加回可空布尔列，用 `UPDATE "user" SET is_superuser = (role = 'admin')` 按回退时的角色恢复，核验后设为非空，移除 `ck_user_role` 和 `role`。再切回匹配的应用版本，保持公开注册关闭。若商品迁移已应用，按版本链先处理其回退风险。

## 模块 1 · 商品库

在 `backend/app/models.py` 新增 `Product(ProductBase, table=True)`，显式指定 `__tablename__ = "products"`，避免按类名默认生成单数表名。模板的 `Item` 是按 `owner_id` 隔离的个人数据，保留原表和接口。商品由团队共享，不复制个人条目，也不随账号删除而级联删除。

| 字段 | PostgreSQL 类型 | 非空 | 含义及校验 |
| --- | --- | --- | --- |
| `id` | `UUID` | 是 | 主键，沿用 `Field(default_factory=uuid.uuid4, primary_key=True)` |
| `name` | `VARCHAR(255)` | 是 | 商品名称，去首尾空白后 1–255 字符，允许同名 |
| `category` | `VARCHAR(100)` | 是 | 类目名称，去首尾空白后 1–100 字符 |
| `image_url` | `VARCHAR(2048)` | 否 | 单张主图的 HTTP(S) 绝对地址，默认 `null`，可清空 |
| `cost_price` | `NUMERIC(12,2)` | 是 | 成本，非负 |
| `sale_price` | `NUMERIC(12,2)` | 是 | 售价，非负 |
| `source_platform` | `VARCHAR(100)` | 是 | 来源平台，去首尾空白后 1–100 字符 |
| `status` | `VARCHAR(16)` | 是 | 默认 `pending_review`，现有 `approved`、`listed`、`delisted`，模块 4 新增 `rejected` |
| `created_at` | `TIMESTAMP WITH TIME ZONE` | 是 | 创建时写入 UTC 时间，后续保持不变 |
| `updated_at` | `TIMESTAMP WITH TIME ZONE` | 是 | 初值与创建时间相同，资料或状态实际变化时刷新 |

### 模型与约束

- 延续 `ItemBase` 的拆分方式。`ProductBase` 只含上表中从 `name` 到 `source_platform` 的六个业务字段。`ProductCreate` 继承它，`ProductUpdate` 允许按字段更新。`ProductStatusUpdate` 单独接收目标状态。表模型和 `ProductPublic` 增加主键、状态及时间，`ProductsPublic` 返回 `data: list[ProductPublic]` 与 `count: int`。
- 两个金额使用 Python `Decimal`，同一结算币种，最多 10 位整数、2 位小数。接口在入库前校验精度，拒绝非有限值、负数和超限值。数据库分别加非负检查约束，避免用浮点数计算金额。
- `ProductStatus` 使用与角色相同的字符串映射方式。应用与数据库都默认待审核，`ck_products_status` 在模块 0～3 限定四值，模块 4 扩为五值。事务中按 [状态流转规则](api.md#商品状态流转) 校验当前状态和角色，用 `get_datetime_utc()` 写时间，SQLAlchemy 列显式指定 `DateTime(timezone=True)`。

### 商品迁移

第二条 revision 的 `down_revision` 指向角色迁移。升级时创建 `products`、主键、检查约束和索引。为默认排序建 `(created_at, id)` 联合索引，为 `status`、`category`、`source_platform` 建筛选索引。名称使用包含搜索，普通 B-tree 无法有效支持前置通配符，后续根据执行计划评估专用索引。

降级会删除商品表及数据。已有业务数据时先备份并验证可恢复性，再按相反顺序移除索引和表。只回退到角色版本时保留 `"user".role`，全程保持 `item` 表不变。

## 模块 2、3 的存储约定

- 下表使用 PostgreSQL 类型，`?` 表示可空，其余列均为 `NOT NULL`。有 `id` 列的表使用应用生成的 UUID 主键。时间均为 UTC `TIMESTAMPTZ`，由服务端写入。金额沿用商品库的结算币种、精度和有限数校验。枚举使用 `VARCHAR`。枚举取值、数值范围、时间顺序和行内字段间的约束均加命名 `CHECK`。
- 数据由团队共享。`created_by`、`requested_by`、`imported_by` 均引用 `"user".id ON DELETE SET NULL`，删除账号保留业务数据。未另行说明的业务外键均为 `ON DELETE RESTRICT`。

### 两类执行日志的公共列

以下列分别建在 `selection_runs` 和 `comparison_runs` 中。两张表兼作持久化队列，接口和定时器只负责提交，后台执行器领取任务。

| 字段 | 类型 | 约束与含义 |
| --- | --- | --- |
| `id`、`requested_by` | `UUID`、`UUID?` | 执行 ID、手动触发人，定时触发时后者为空 |
| `provider` | `VARCHAR(16)` | 提交时确定的 `mock` 或 `real`，不保存凭证 |
| `status` | `VARCHAR(16)` | 默认 `queued`，领取后为 `running`，终态 `succeeded`、`failed`，比价另有 `partial` |
| `created_at`、`started_at`、`finished_at` | `TIMESTAMPTZ`、`TIMESTAMPTZ?`、`TIMESTAMPTZ?` | 分别为提交、领取、结束时间 |
| `error` | `VARCHAR(500)?` | 失败或部分失败必填脱敏原因，其余为空 |

两表各建 `(created_at, id) WHERE status='queued'` 和 `(started_at) WHERE status='running'` 索引。检查时间顺序，排队时起止时间均空，执行中只有开始时间，终态两者齐全。执行器以 `FOR UPDATE SKIP LOCKED` 领取并提交开始时间，在事务外访问数据源。写结果前重新锁定执行行，仅 `running` 可写，结果与终态同事务提交。异常时回滚结果，另开事务写失败日志。执行超过 5 分钟按同一规则标为超时失败，迟到结果丢弃，重新触发产生新 ID。

## 模块 2 · 自动选品

### 选品任务与执行记录

| 表 | 字段 | 类型 | 约束与含义 |
| --- | --- | --- | --- |
| `selection_tasks` | `id`、`created_by` | `UUID`、`UUID?` | 主键、创建人 |
| | `name`、`provider` | `VARCHAR(100)`、`VARCHAR(16)` | 非空白任务名，数据源默认 `mock`，可选 `real` |
| | `category`、`fetch_limit` | `VARCHAR(100)?`、`INTEGER` | 类目为空表示全部，每次抓取 1–100 条，默认 20 |
| | `enabled`、`interval_minutes` | `BOOLEAN`、`INTEGER?` | 默认启用，间隔为空表示仅手动，否则为 1–10080 分钟 |
| | `next_run_at` | `TIMESTAMPTZ?` | 当且仅当启用且配置间隔时非空 |
| | `created_at`、`updated_at` | `TIMESTAMPTZ` | 创建时间、最近一次配置变更时间 |
| `selection_runs` | 公共列及 `task_id` | `UUID`（外键） | 引用 `selection_tasks.id`，已停用任务保留日志 |
| | `trigger`、`scheduled_for` | `VARCHAR(16)`、`TIMESTAMPTZ?` | `manual` 对应空值，`scheduled` 记录原定触发时间 |
| | `category`、`fetch_limit` | `VARCHAR(100)?`、`INTEGER` | 与公共列 `provider` 一起冻结本次抓取参数，限制同任务 |
| | `fetched_count`、`inserted_count`、`duplicate_count`、`invalid_count` | `INTEGER` | 依次为抓取、新增、去重跳过、无效条数，均非负且默认 0 |

- 任务建 `(created_at, id)`、`(next_run_at, id) WHERE next_run_at IS NOT NULL` 索引。日志建 `(task_id, created_at, id)`、`(created_at, id)` 索引，唯一约束 `(task_id, scheduled_for)` 允许多次手动触发。部分唯一索引 `(task_id) WHERE status IN ('queued','running')` 保证每任务至多一次在途执行。
- 启用定时任务或实际修改间隔时，按当前时间加新间隔重算 `next_run_at`。停用或清空间隔时置空，修改其他配置不推迟计划。手动触发锁任务行，不改变定时计划。停用阻止新触发，已提交的执行按原参数完成。
- 调度器以 `FOR UPDATE SKIP LOCKED` 锁定到期任务行，将原到期时间写入执行记录，按原周期推进到首个未来时点，同事务提交。漏跑多期只补一次。已有在途执行时跳过该期并推进时间。
- 成功时检查 `fetched_count = inserted_count + duplicate_count + invalid_count`，按原始条数计，每条只归一类。空批次成功，全无效批次失败并记录原因。失败时新增和去重数为 0，抓取和无效数保留已确认值。采集器契约与样例见 [选品数据源](api.md#选品数据源)。

### 候选与去重

| 表 | 字段 | 类型 | 约束与含义 |
| --- | --- | --- | --- |
| `selection_candidates` | `id`、`first_run_id` | `UUID` | 主键、首次收录的 `selection_runs.id` 外键 |
| | `source_platform`、`external_id` | `VARCHAR(100)`、`VARCHAR(128)?` | 首次收录的平台代码和平台商品标识，空白标识转空值 |
| | `name`、`category`、`image_url` | `VARCHAR(255)`、`VARCHAR(100)`、`VARCHAR(2048)?` | 标题、类目、主图，沿用商品校验 |
| | `cost_price`、`sale_price` | `NUMERIC(12,2)` | 建议成本和售价，均须非负，缺失时拒收该条 |
| | `created_at`、`imported_at` | `TIMESTAMPTZ`、`TIMESTAMPTZ?` | 首次收录时间、导入成功时间，后者决定是否已导入 |
| | `imported_by`、`product_id` | `UUID?` | 导入人、唯一外键 `products.id ON DELETE SET NULL`。未导入时两列均空 |
| `selection_candidate_keys` | `candidate_id` | `UUID` | 引用 `selection_candidates.id`，一个候选可关联多个去重键 |
| | `kind`、`key_a`、`key_b` | `VARCHAR(16)`、`VARCHAR(255)`、`VARCHAR(128)` | 联合主键 `(kind, key_a, key_b)`，两段均非空白，含义如下 |

候选建 `(created_at, id)`、`(first_run_id, created_at, id)`、`(created_at, id) WHERE imported_at IS NULL` 索引。键表另建 `(candidate_id)` 索引。去重覆盖所有任务和历史批次，包括已导入候选。

| `kind` | `key_a` | `key_b` | 何时写入 |
| --- | --- | --- | --- |
| `external` | 统一的平台代码 | 去首尾空白、保留大小写的外部 ID | 有标识时 |
| `title` | `norm(name)` | `norm(category)` | 每条有效记录 |

1. `norm(x)` 统一使用 PostgreSQL 表达式 `lower(btrim(regexp_replace(x, '[[:space:]]+', ' ', 'g')))`，归并连续空白、去两端空格、转小写。各批可并行抓取和校验。落库时在 `READ COMMITTED` 事务中先对 `selection_candidate_keys` 取 `SHARE ROW EXCLUSIVE` 锁，串行处理每批至多 100 条的查键和写入，避免不同批次按相反顺序抢占相同键。
2. 按热销顺序查键。所有可用键均未命中时新增候选和对应键。仅命中一个候选时补齐缺少的键，计一次去重，保留原始资料和导入关系。例如同名同类目的第二个平台 ID 被记录后，该 ID 改标题仍能去重。两键分别指向不同候选时计无效，不自动合并。
3. 导入时在 `READ COMMITTED` 短事务内先取 `products` 的 `SHARE ROW EXCLUSIVE` 表锁，再锁候选行。已导入则返回原商品，商品已物理删除则保留导入时间并报冲突。首次导入按相同的 `norm(name), norm(category)` 查正式库，已有匹配时拒绝导入，不自动关联。为此在 `products` 上建**非唯一**表达式索引 `ix_products_selection_lookup`，保留手工录入允许同名的约定。
4. 复用 `ProductCreate` 校验六个业务字段，服务端创建 `pending_review` 商品，`flush` 取得商品 ID，回写导入人、时间和关联后一次提交。失败全部回滚。表锁用于串行化查重与同期商品写入，仅覆盖本地查重和落库，采集与网络请求均在锁外。

## 模块 3 · 自动比价

### 比价目标、刷新记录与价格快照

一个比价目标是与我方某件商品同规格的外部 SKU。每次刷新为每个启用目标追加一条结果。同一批次的结果构成快照，历次结果构成历史，无需另写一份可变的最新价格。

| 表 | 字段 | 类型 | 约束与含义 |
| --- | --- | --- | --- |
| `comparison_targets` | `id`、`product_id` | `UUID` | 主键、外键 `products.id ON DELETE CASCADE` |
| | `platform`、`external_sku` | `VARCHAR(32)`、`VARCHAR(128)` | 平台代码限 `taobao`、`pinduoduo`、`jd`、`1688`。SKU 区分大小写，去首尾空白后非空。两列建成后固定 |
| | `enabled` | `BOOLEAN` | 默认 `true`，停用保留历史 |
| | `created_at`、`updated_at` | `TIMESTAMPTZ` | 创建、最后变更时间 |
| `comparison_runs` | 公共列及 `product_id` | `UUID`（外键） | 引用 `products.id ON DELETE CASCADE`，一次手动刷新对应一行 |
| | `sale_price_at_run` | `NUMERIC(12,2)` | 提交时我方售价，非负，供历史对照 |
| | `target_count`、`quoted_count`、`failed_count` | `INTEGER` | 目标数为正，取得报价数（含异常价）和失败数非负、默认 0 |
| `price_snapshots` | `id`、`product_id`、`run_id`、`target_id` | `UUID` | 主键、我方商品、刷新批次、比价目标，见下文复合外键 |
| | `checked_at` | `TIMESTAMPTZ` | 本次取得报价或确认失败的时间 |
| | `price`、`reference_price` | `NUMERIC(12,2)?` | 本次报价、同来源同目标上一次正常价，存在时均为有限正数 |
| | `state`、`error` | `VARCHAR(16)`、`VARCHAR(500)?` | `ok`、`anomaly` 必有报价且无错误，异常须有参考价。`failed` 无报价且须有脱敏原因 |

- 目标唯一约束 `(product_id, platform, external_sku)` 允许同平台多个 SKU，另建 `(product_id, enabled, id)` 索引。批次建 `(product_id, provider, created_at, id)` 索引与部分唯一索引 `(product_id) WHERE status IN ('queued','running')`。配置变更和刷新提交均先锁商品行，有在途执行时拒绝变更或重复刷新，保证本批目标集固定。锁在访问上游前释放。
- 目标与批次各加 `UNIQUE(product_id, id)`，快照以 `(product_id, target_id)` 和 `(product_id, run_id)` 分别引用两表，均为 `ON DELETE CASCADE`，禁止跨商品拼接。快照唯一约束 `(run_id, target_id)` 防止重复写入。按历史查询建 `(product_id, checked_at DESC, id DESC)`、`(target_id, checked_at DESC, id DESC)` 索引。管理员按模块 1 规则物理删除商品时级联清除其比价数据，执行器发现批次已删除即丢弃结果。
- 正常完成时 `quoted_count + failed_count = target_count`。全部取得报价为 `succeeded`，部分取得为 `partial`，全部失败为 `failed`。单目标失败保留失败记录。执行器超时等整批中断回滚全部快照，按全部失败计数并写批次错误。

### 汇总与预警口径

1. 当前汇总取该商品、当前数据源最近一个**已结束**的批次（`created_at DESC, id DESC`，含失败批次）。只纳入仍启用、该批次 `state=ok` 的目标。刷新中沿用上次批次的报价并返回在途 ID。新增目标待刷新后才有报价。失败或异常项不拿旧价补齐，历史查询仍可查看已落库的结果及已停用目标。
2. 只比较同规格、同结算币种的单件价。缺价、非正价、超精度、规格或币种不符均记为 `failed`。按同一 `provider` 和 `target_id` 查最近一条 `ok` 作为参考价，按 `checked_at DESC, id DESC` 取首条。首条有效报价为 `ok`。以后若 `abs(price - reference_price) / reference_price >= 0.50`，记 `anomaly` 并保留原价，不更新参考基准。
3. `min_price`、`max_price` 为纳入报价的最小值和最大值。`price_diff = products.sale_price - min_price`，正数表示我方更贵。`price_diff_pct = price_diff / min_price × 100`，达到 **10%** 时 `low_price_alert=true`，提示竞品低价。`has_anomaly` 独立表示本批启用目标中存在异常价。首版预警阈值为服务端固定值。
4. 使用 Decimal，阈值用未舍入的值比较，百分数最终按 `ROUND_HALF_UP` 保留两位。无可用报价时最低价、最高价、价差和比例均为 `null`，低价预警为 `false`，异常标记仍按实际结果返回。汇总在读取时按当前售价计算，改价不重写历史，比价不修改商品资料、状态或 `updated_at`。

## 模块 2、3 的 Alembic 迁移

版本链为 [e604155d1b6e](../backend/app/alembic/versions/e604155d1b6e_create_products.py) → [de35d9679019](../backend/app/alembic/versions/de35d9679019_add_selection.py)（选品）→ [b268672fd01a](../backend/app/alembic/versions/b268672fd01a_add_price_comparison.py)（比价）。模块 1.5 无独立 revision。以下为已验收的迁移步骤，实施后续模块时保留这些历史版本。

1. 在 `backend/` 分阶段将新表注册到 `SQLModel.metadata`，分别执行 `uv run alembic revision --autogenerate -m "add selection"` 和 `uv run alembic revision --autogenerate -m "add price comparison"`。逐阶段审核并升级，再生成下一条。手工核对命名检查约束、部分唯一索引、表达式索引、复合外键与删除动作。
2. 选品 revision 的 `down_revision` 为 `e604155d1b6e`。依次建 `selection_tasks`、`selection_runs`、`selection_candidates`、`selection_candidate_keys` 及索引，安排低峰期在商品表创建非唯一查重索引。比价 revision 接在选品之后，先建目标和批次，再建快照及索引。新表初始为空，不回填虚构的候选或价格，不写演示数据。
3. 先在隔离空库和带存量商品的恢复库演练 `uv run alembic upgrade head`、`uv run alembic check`。核对唯一约束、并发冲突、删除行为及原有用户、Items、商品行数和状态。部署时先迁移，再启用接口和执行器。
4. 降级前停止调度、执行器及相关写入，备份并演练恢复。按版本逆序先删快照、批次和目标，再按需移除 `ix_products_selection_lookup`、键表、候选、选品日志和任务。随表移除所属索引和约束。降至 `e604155d1b6e` 会丢失选品关联、日志及比价历史，已导入的正式商品仍保留。重新升级只恢复结构，业务数据需从备份恢复。

## 模块 4 · 人工审核闭环

### 商品版本与状态机

`products.status` 保留 `VARCHAR(16) NOT NULL DEFAULT 'pending_review'`。应用枚举 `ProductStatus` 和 `ck_products_status` 同步纳入 `rejected`。新增 `products.version BIGINT NOT NULL DEFAULT 1 CHECK (version >= 1)`。创建为 1，此后一次写入只要资料或状态确实变化，版本加 1 并刷新 `updated_at`。同次改价并转待审只加 1。比价、无变化保存、上架排队和失败均不改商品版本。

| 事件 | 商品状态 | 同事务中的审核或上架写入 |
| --- | --- | --- |
| 手工创建、候选首次导入 | 新建 → `pending_review` | 创建一条待审项，首次导入与候选关联一起提交。重复导入不动队列 |
| 待审时修改资料 | `pending_review → pending_review` | 更新同一队列行的商品版本、提交人和提交时间 |
| 管理员通过或驳回 | `pending_review → approved / rejected` | 追加一条决定并移出队列。驳回必填意见 |
| 驳回后修改、显式重提 | `rejected → rejected → pending_review` | 保存时不入队，重提时对比最近一次驳回的商品快照，有实质变化才新建待审项 |
| 已通过或下架后修改资料 | `approved / delisted → pending_review` | 自动重新入队，旧审批和旧上架任务不能用于新版本 |
| 下架后原样送审 | `delisted → pending_review` | 显式提交并新建待审项，取消直接重上 |
| 手动上架或模块 5 自动上架成功 | `approved → listed` | 手动登记按商品行互斥。自动上架同时保存平台结果和执行终态 |
| 登记下架 | `listed → delisted` | 保留历次审核及上架结果 |

**只有 `approved` 能发起手动或自动上架。** 自动任务提交、重试、执行前和成功落库时均复核。`listed` 不可编辑或删除。旧状态接口不能写入审核结论或直接退回待审，角色和错误见[接口状态机](api.md#商品状态流转)。

### 审核队列与审核记录

模块 4、5 沿用 UUID 主键、UTC `TIMESTAMPTZ`、`?` 表示可空及命名 `CHECK` 的约定。`submitted_by`、`reviewed_by`、`requested_by` 均为 `"user".id ON DELETE SET NULL` 外键，正常提交时由服务端写当前用户。审核记录和上架任务的 `product_id` 引用 `products.id ON DELETE SET NULL`，同时保留不可变的原商品 UUID `product_ref`，检查 `product_id IS NULL OR product_id = product_ref`。

| 表 | 字段 | 类型 | 约束与含义 |
| --- | --- | --- | --- |
| `review_queue` | `id`、`product_id` | `UUID`、`UUID` | 待审项主键，商品外键 `UNIQUE REFERENCES products(id) ON DELETE CASCADE` |
| | `product_version` | `BIGINT` | 正整数，应等于当前待审商品版本 |
| | `submitted_by`、`submitted_at` | `UUID?`、`TIMESTAMPTZ` | 提交人和最近提交时间，存量回填允许无提交人 |
| `review_records` | `id`、`queue_id` | `UUID`、`UUID` | 主键，已消费的待审项 ID 唯一，留作快照，不外键关联活动队列 |
| | `product_id`、`product_ref`、`product_version` | `UUID?`、`UUID`、`BIGINT` | 商品关联与审核前的正整数版本，`UNIQUE(product_ref, product_version)` |
| | `product_snapshot` | `JSONB` | 审核时的六项商品资料，按 `ProductCreate` 规范化，含可空主图和两位小数金额字符串。检查对象及必需键 |
| | `submitted_by`、`submitted_at` | `UUID?`、`TIMESTAMPTZ` | 从待审项复制 |
| | `reviewed_by`、`reviewer_ref`、`reviewed_at` | `UUID?`、`UUID`、`TIMESTAMPTZ` | 审核人外键及原 UUID，写入时两者相同。审核时间不得早于提交时间 |
| | `decision`、`comment` | `VARCHAR(16)`、`VARCHAR(500)?` | 仅 `approved`、`rejected`。意见去首尾空白后 1～500 字符，通过可为空，驳回必须非空且含非空白字符 |

- `review_queue` 只存待办，建 `(submitted_at, id)` 索引。`review_records` 建 `(product_ref, reviewed_at DESC, id DESC)` 索引。应用只追加决定，删除账号或商品只清空对应外键。管理员物理删除商品时清理活动待审项，保留历史，候选和比价仍按模块 2、3 处理。
- 以商品行为互斥点，先 `FOR UPDATE` 锁商品，再锁待审项。事务提交时 `pending_review` 恰有一项，其余状态无待审项。审核须同时匹配商品、待审项 ID、`expected_version` 和队列版本。双审、过期版本、重复重提均回滚并返回 409。驳回后按 `product_version` 降序取最近决定，对照六字段逐项比较，改后又改回不可重提。
- 审核页按[模块 3 汇总口径](#汇总与预警口径)读取当前售价和最新比价预警，显示刷新中、异常或缺价。队列表不缓存预警，审核不触发采集，低价或无报价均不自动决定审核结果。

## 模块 5 · 自动上架与失败重试

### 上架任务与执行日志

一次请求选择一个目标平台，涉及 1～100 件商品。每件商品一条 `listing_tasks`，同一请求共用 `batch_id`，单件也使用批次 ID。每次入队追加一条 `listing_attempts`，日志记录从排队到结束的完整过程。批次只用于分组，执行结果逐件独立。

| 表 | 字段 | 类型 | 约束与含义 |
| --- | --- | --- | --- |
| `listing_tasks` | `id`、`batch_id` | `UUID`、`UUID` | 任务主键，首次提交的 `Idempotency-Key` 作为批次 ID。`UNIQUE(batch_id, product_ref)` |
| | `product_id`、`product_ref`、`approved_version` | `UUID?`、`UUID`、`BIGINT` | 商品外键及原 UUID、入队时已通过的版本，版本为正。`UNIQUE(product_ref, approved_version, platform)` |
| | `platform`、`provider` | `VARCHAR(32)`、`VARCHAR(16)` | 目标限 `taobao`、`pinduoduo`、`jd`、`1688`。服务端选适配器 `mock`（默认）或 `real`，入队后固定 |
| | `payload` | `JSONB` | 固定本次发布资料，仅含 `name`、`category`、`image_url`、`sale_price`，校验对象、键和商品字段格式，不含成本或凭证 |
| | `requested_by`、`created_at`、`queued_at` | `UUID?`、`TIMESTAMPTZ`、`TIMESTAMPTZ` | 首次发起人和时间、最近一次入队时间，`queued_at >= created_at` |
| | `status`、`attempt_no` | `VARCHAR(16)`、`INTEGER` | 当前执行状态和尝试序号，默认 `queued`、1，序号为正 |
| | `outcome_unknown` | `BOOLEAN` | 默认 `false`，仅失败且平台结果未确认时为 `true`。在途或结果未确认时 `product_id` 必须非空 |
| | `external_product_id`、`external_url` | `VARCHAR(128)?`、`VARCHAR(2048)?` | 成功时两者必填，外部标识非空白，链接为经适配器校验的 HTTPS 绝对地址。其他状态均空 |
| `listing_attempts` | `task_id`、`attempt_no` | `UUID`、`INTEGER` | 联合主键，任务外键 `listing_tasks.id ON DELETE RESTRICT`，从 1 连续递增 |
| | `requested_by`、`queued_at` | `UUID?`、`TIMESTAMPTZ` | 本次提交或重试人、入队时间 |
| | `status`、`started_at`、`finished_at` | `VARCHAR(16)`、`TIMESTAMPTZ?`、`TIMESTAMPTZ?` | 默认 `queued`，领取与结束时间按状态约束 |
| | `error_code`、`error_message`、`outcome_unknown` | `VARCHAR(64)?`、`VARCHAR(500)?`、`BOOLEAN` | 失败必须有稳定错误码及非空白脱敏原因，其他状态两者为空。未确认标志规则同任务 |

- 两表用 `CHECK` 限定四个状态。每次尝试只允许 `queued → running → succeeded / failed`，任务另有下述人工重试路径。日志排队时起止时间均空，执行时只有开始时间，终态两者齐全，按入队、开始、结束顺序非递减。日志终态不可改写。任务与当前序号的日志在同一事务更新，状态、入队时间、未确认标志一致。查询任务时按当前序号关联日志取得时间和错误。
- 任务建 `(queued_at, id) WHERE status='queued'`、`(created_at DESC, id DESC)` 和 `(product_ref, created_at DESC, id DESC)` 索引。日志建 `(started_at) WHERE status='running'` 索引。任务部分唯一索引 `(product_id) WHERE status IN ('queued','running') OR outcome_unknown` 实现跨平台互斥，同一商品全局只允许一项在途或待确认。
- 失败后只允许人工重试。锁定商品、任务和当前日志，校验最新尝试失败、`failed_attempt_no = attempt_no`、商品仍为原 `approved` 版本且没有其他任务占用。原任务 `failed → queued`，序号加 1，写新的入队时间，`outcome_unknown` 重置为 `false`，新增日志。保留旧错误及未确认标记，原平台、适配器、载荷和任务 ID 不变。

### 上架并发与恢复

1. **提交去重**。在 `READ COMMITTED` 事务中先按批次 UUID 取得事务级咨询锁（`pg_advisory_xact_lock`，使用 UUID 的稳定 64 位映射），再按完整批次 ID 查库。相同发起人、平台和商品 ID 集合的重放返回原受理回执，参数不同返回 409。新请求按 UUID 升序锁商品，全部存在、`approved` 且无冲突才统一插入任务和首条日志。任一失败整批回滚。换请求键也不能为同商品、同审批版本、同平台重复建任务。
2. **商品互斥**。手动上架、自动入队、重试、编辑和删除均先锁商品再检查任务。排队、执行或外部结果待确认时拒绝这些操作，唯一例外为重试原待确认任务。明确失败解锁，商品仍为 `approved`，可修改并走复审。手动上架成功或重新审核后旧版本不可再试。
3. **领取执行**。复用[独立 worker](../backend/app/worker.py) 的持续运行与 `--once`，每轮在选品、比价之外最多领一件上架任务。按 `queued_at, id` 从待领取任务关联商品，先用 `FOR UPDATE OF products SKIP LOCKED` 锁商品，再依次锁任务和本次日志，复核状态和序号。将二者改为 `running`、记开始时间并提交。商品状态或版本不符时禁止发布，确认未发出且无未决结果才记 `PRODUCT_CHANGED`。仅在事务外用冻结参数调用[上架适配器](api.md#上架适配器)。
4. **写回**。按相同锁序复核 `running`、尝试序号、5 分钟期限和商品审批版本。成功时任务写外部 ID 和链接，任务与日志记成功，商品改 `listed`、版本加 1 并更新时间，一次提交。明确失败时只更新任务与日志，例如 `PLATFORM_REJECTED`。结果事务异常先回滚，再用独立短事务记录失败。终态或序号不符时丢弃迟到响应。
5. **外部幂等**。任务 ID 作为平台操作幂等键，跨尝试不变。每轮回收超 5 分钟的 `running`（含 worker 崩溃），同序加锁复核后记 `failed / WORKER_TIMEOUT` 和 `outcome_unknown=true`。网络超时、回执无效、发出后商品校验或本地提交失败也必须保留未确认标志。
6. **未确认结果**。重试时检查上一条日志，结果未确认则先按原键查单。已发布时复用结果完成本地写回，确认未发布且无在途请求才可按原键发布。查单缺配置、查不到确定结果或仍无法安全写回时记 `failed / RESULT_UNKNOWN`，继续占用该商品。禁止换键盲发。

### 模块 4、5 的迁移与回退

计划版本链为 `b268672fd01a → 审核 revision → 上架 revision`。新 ID 在实施时生成，审核的 `down_revision = "b268672fd01a"`，上架的 `down_revision` 为审核 revision 的实际 ID。保留旧文件，分阶段注册 SQLModel、生成并复核 Alembic 草稿，尤其是 `CHECK` 替换、数据回填、删除动作和部分索引。

1. **升级准备**。在隔离空库及带四态商品、选品关联、比价历史的恢复库演练。部署前停写并停旧 worker，备份并验证恢复。每阶段先迁移并核验，再切换匹配的 API、前端和 worker，避免旧写入口绕过队列。
2. **审核升级**。增加 `version` 并将存量置 1，事务内用五值约束替换 `ck_products_status`，保留原默认值和索引。创建 `review_queue`、`review_records` 及索引。仅为存量 `pending_review` 按商品逐行生成待审项，使用商品 `updated_at` 作为提交时间，`submitted_by=NULL`。核对待审 ID 集合、版本和数量完全一致，其他状态及商品时间不变。既有 `approved` 可直接上架，不补造历史决定。
3. **上架升级**。依次创建 `listing_tasks`、`listing_attempts` 和索引。两表初始为空，既有 `listed` 商品不补发，不伪造平台 ID。逐版运行 `uv run alembic upgrade head` 和 `uv run alembic check`（在 `backend/` 使用对应版本的模型），核对单一 head 及原表数据。
4. **先退上架**。关闭新任务入口，等待在途执行结束，按原任务核实未确认结果，有未决项时中止降级。停止 worker 和写入，备份任务、日志及平台映射后，先删 `listing_attempts` 再删 `listing_tasks`，保留商品当前状态。数据库降级不会撤销平台发布。
5. **再退审核至 `b268672fd01a`**。备份商品版本、待审项和审核历史。仍有 `rejected` 时默认中止，须先在新版完成修改重提，或经确认导出驳回明细并将这些商品转为 `pending_review`，不得自动通过。核对只剩旧四态后恢复原 `ck_products_status`，删除审核记录、队列和 `products.version`。随表移除所属约束和索引。旧应用会恢复原上架规则，切回前核对权限与入口。
6. **重新升级**。迁移只恢复结构及待审回填。恢复历史时先对账并还原平台映射和幂等键。若曾移除 `version`，在恢复写入前将每件存量商品的版本设为其备份版本、历史审核版本和上架版本的最大值加 1，同步当前待审项版本，防止复用旧决定或重试旧任务。核对无悬空关联后再启动 worker。
