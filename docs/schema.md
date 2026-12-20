# 数据模型与迁移方案

模块 0～5 已在隔离环境验收，模块 1.5 复用主图字段。当前 [SQLModel 模型](../backend/app/models.py) 对应 [Alembic 版本目录](../backend/app/alembic/versions/) 中的 `a71c6d5f6cbe`。模块 6、7 接在 `33d5ee994f09` 之后，已在隔离 PostgreSQL 库验收。接口与角色权限见 [API 设计](api.md)，实施顺序见 [进度清单](progress.md)。

模块 8、9 已通过第五轮独立验收，见[知识文档与分块](#知识文档与分块)、[实时汇总口径](#实时汇总口径)及[迁移与回退](#模块-89-的迁移与回退)。[模块 10 · 全局审计日志](#模块-10--全局审计日志)为待确认设计，现有数据库版本不变。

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

已实施版本链为 `b268672fd01a → b6e22dc37710 → 33d5ee994f09`。审核 revision 的 `down_revision = "b268672fd01a"`，上架 revision 的 `down_revision = "b6e22dc37710"`。保留历史文件，后续仅在新版本中注册 SQLModel、生成并复核 Alembic 草稿，尤其是 `CHECK` 替换、数据回填、删除动作和部分索引。

1. **升级准备**。在隔离空库及带四态商品、选品关联、比价历史的恢复库演练。部署前停写并停旧 worker，备份并验证恢复。每阶段先迁移并核验，再切换匹配的 API、前端和 worker，避免旧写入口绕过队列。
2. **审核升级**。增加 `version` 并将存量置 1，事务内用五值约束替换 `ck_products_status`，保留原默认值和索引。创建 `review_queue`、`review_records` 及索引。仅为存量 `pending_review` 按商品逐行生成待审项，使用商品 `updated_at` 作为提交时间，`submitted_by=NULL`。核对待审 ID 集合、版本和数量完全一致，其他状态及商品时间不变。既有 `approved` 可直接上架，不补造历史决定。
3. **上架升级**。依次创建 `listing_tasks`、`listing_attempts` 和索引。两表初始为空，既有 `listed` 商品不补发，不伪造平台 ID。逐版运行 `uv run alembic upgrade head` 和 `uv run alembic check`（在 `backend/` 使用对应版本的模型），核对单一 head 及原表数据。
4. **先退上架**。关闭新任务入口，等待在途执行结束，按原任务核实未确认结果，有未决项时中止降级。停止 worker 和写入，备份任务、日志及平台映射后，先删 `listing_attempts` 再删 `listing_tasks`，保留商品当前状态。数据库降级不会撤销平台发布。
5. **再退审核至 `b268672fd01a`**。备份商品版本、待审项和审核历史。仍有 `rejected` 时默认中止，须先在新版完成修改重提，或经确认导出驳回明细并将这些商品转为 `pending_review`，不得自动通过。核对只剩旧四态后恢复原 `ck_products_status`，删除审核记录、队列和 `products.version`。随表移除所属约束和索引。旧应用会恢复原上架规则，切回前核对权限与入口。
6. **重新升级**。迁移只恢复结构及待审回填。恢复历史时先对账并还原平台映射和幂等键。若曾移除 `version`，在恢复写入前将每件存量商品的版本设为其备份版本、历史审核版本和上架版本的最大值加 1，同步当前待审项版本，防止复用旧决定或重试旧任务。核对无悬空关联后再启动 worker。

## 模块 6 · 影刀 RPA 自动化对接

模块 6 使用独立的任务队列和影刀客户端协议，不复用 `listing_tasks`，也不把用户登录 JWT 交给影刀。管理端先创建冻结任务，调度器把任务置为 `dispatched`，影刀客户端通过 RPA Token 拉取后回报 `running` 和终态。`mock` 执行器实现相同的拉取、回执和文件产出契约，默认用于本地演示与自动化测试。

### RPA 鉴权元数据、任务与执行日志

| 表 | 字段 | 类型 | 约束与含义 |
| --- | --- | --- | --- |
| `rpa_tokens` | `id` | `UUID` | 主键 |
| | `token_id` | `VARCHAR(64)` | 对外标识，唯一，非敏感 |
| | `token_hash` | `VARCHAR(128)` | RPA Token 的 SHA-256 哈希，非空。明文只在管理员创建或轮换时展示一次，不入库 |
| | `scopes` | `JSONB` | 仅允许 `pull`、`callback` 两类作用域，默认两者都有 |
| | `active`、`expires_at` | `BOOLEAN`、`TIMESTAMPTZ?` | 启用标志和过期时间。撤销或过期的 Token 立即失效 |
| | `created_by`、`created_at`、`last_used_at` | `UUID?`、`TIMESTAMPTZ`、`TIMESTAMPTZ?` | 创建管理员、创建时间和最近使用时间。创建人删除后置空 |
| `rpa_request_nonces` | `rpa_token_id`、`nonce` | `UUID`、`VARCHAR(128)` | 复合主键，引用 `rpa_tokens.id ON DELETE CASCADE`，记录已使用的请求随机数 |
| | `seen_at`、`expires_at` | `TIMESTAMPTZ` | 只保留签名时间窗加保留期内的数据，清理不影响任务审计 |
| `rpa_tasks` | `id` | `UUID` | 主键，作为影刀侧的跨重试幂等键 |
| | `scenario` | `VARCHAR(32)` | `listing_form` 或 `report_export` |
| | `provider` | `VARCHAR(16)` | `mock` 或 `yingdao`，入队后固定，真实配置缺失时不得回落为 `mock` |
| | `status` | `VARCHAR(16)` | `queued`、`dispatched`、`running`、`succeeded`、`failed` |
| | `payload`、`payload_hash` | `JSONB`、`VARCHAR(64)` | 冻结的标准化载荷及 SHA-256 摘要。不得含登录凭证、成本字段或原始请求头 |
| | `result` | `JSONB?` | 成功回执的结构化结果，失败时为空或只保留无敏感摘要 |
| | `requested_by` | `UUID?` | 引用 `"user".id ON DELETE SET NULL`。影刀拉取不填此字段 |
| | `idempotency_key` | `UUID` | 管理端请求键，按发起人唯一。相同请求重放返回原任务 |
| | `attempt_no`、`max_retries` | `INTEGER` | 当前尝试序号从 1 开始，最大重试次数为 0–10 |
| | `created_at`、`queued_at`、`dispatched_at`、`started_at`、`finished_at` | `TIMESTAMPTZ`、其余可空 | 各阶段时间，必须按排队、派发、开始、结束顺序递增 |
| | `last_heartbeat_at`、`lease_until` | `TIMESTAMPTZ?` | 客户端最近心跳和拉取租约到期时间 |
| | `duration_ms` | `BIGINT?` | 终态必填且非负，由服务端按 UTC 时间计算并可与回执耗时核对 |
| | `next_retry_at` | `TIMESTAMPTZ?` | 失败重试的最早时间，人工立即重试时写当前时间 |
| | `error_code`、`error_detail` | `VARCHAR(64)?`、`VARCHAR(1000)?` | 失败时必填脱敏错误码和原因，禁止凭证、请求头、堆栈和上游原文 |
| | `export_file_path` | `VARCHAR(2048)?` | 仅成功的 `report_export` 可写。保存相对于 `RPA_EXPORT_ROOT` 的规范化路径，禁止 `..`、绝对路径和符号链接越界 |
| `rpa_execution_logs` | `id`、`task_id`、`attempt_no` | `UUID`、`UUID`、`INTEGER` | 主键，任务外键 `rpa_tasks.id ON DELETE RESTRICT`，`UNIQUE(task_id, attempt_no)`，序号从 1 连续递增 |
| | `provider`、`status` | `VARCHAR(16)` | 冻结执行器及该次尝试的 `queued`、`dispatched`、`running`、`succeeded`、`failed` |
| | `executor_id`、`device_id` | `VARCHAR(128)?`、`VARCHAR(128)?` | 影刀客户端或模拟执行器标识，不记录用户凭证 |
| | `callback_id` | `UUID?` | 回执幂等键，非空时全局唯一。相同回执重放返回原结果，换内容返回 409 |
| | `dispatched_at`、`started_at`、`finished_at` | `TIMESTAMPTZ?` | 本次尝试各阶段时间，终态必须有结束时间 |
| | `duration_ms` | `BIGINT?` | 本次尝试耗时，终态非负 |
| | `result`、`error_code`、`error_detail` | `JSONB?`、`VARCHAR(64)?`、`VARCHAR(1000)?` | 结果或脱敏错误。失败必须有错误码和原因，终态日志不可改写 |
| | `export_file_path` | `VARCHAR(2048)?` | 与任务相同的安全相对路径，成功报表导出时记录 |

两张任务表增加命名 `CHECK`。`queued` 时派发、开始和结束时间为空，`dispatched` 只有派发时间，`running` 另有开始时间，终态必须有开始和结束时间。`succeeded` 不得有错误字段，`failed` 必须有脱敏错误码和原因，耗时必须非负且由服务端按结束时间计算。任务状态严格按 `queued → dispatched → running → succeeded / failed` 流转，影刀不得跳过 `running` 回报终态。`max_retries` 表示首轮之后允许的重试次数，只有当前尝试已失败、`attempt_no < max_retries + 1` 且没有活动租约时才可重试。重试把任务置回 `queued`、序号加一，并清空当前任务的派发、开始、结束、租约、心跳、耗时、错误、结果和导出路径字段，再追加新日志，旧日志保持不可变。`report_export` 以外的任务不允许写导出路径，`listing_form` 的结果必须包含提交数量或逐商品回执。

`rpa_tasks` 建 `(status, queued_at, id)`、`(status, lease_until, id)`、`(requested_by, created_at DESC, id DESC)` 和 `(created_at DESC, id DESC)` 索引，按 `requested_by, idempotency_key` 建唯一索引。`rpa_execution_logs` 建 `(task_id, attempt_no DESC)`、`(status, started_at)` 和 `(callback_id) WHERE callback_id IS NOT NULL` 索引。`rpa_request_nonces` 的复合主键防止签名请求重放，过期记录由维护任务清理。

任务另存 `request_hash VARCHAR(64)`，用于区分相同幂等键下的不同请求。商品的冻结内容取自数据库，`payload_hash` 对冻结后的内容计算。每次尝试可能收到多次心跳和一条终态回执，所以另建 `rpa_callbacks`，以 `callback_id UUID` 为全局主键，`(task_id, attempt_no)` 外键引用对应执行日志。保存规范化请求的 `request_hash VARCHAR(64)` 和脱敏响应 `response JSONB`，确保终态后重放旧心跳也能返回最初响应。执行日志的 `callback_id` 只记录终态回执。数据库触发器禁止改写终态尝试。

### 影刀拉取、回执与模拟执行器

管理端创建任务只写 `queued`。影刀客户端只领取 `provider='yingdao'` 的任务，mock worker 只领取 `provider='mock'` 的任务，两者使用统一的领取服务，在一个短事务内用 `FOR UPDATE SKIP LOCKED` 领取任务，写入 `dispatched_at`、`lease_until`、执行器标识和对应日志后提交，返回冻结载荷。客户端随后回调 `running`，再回调 `succeeded` 或 `failed`。回调按任务和尝试序号加锁，只接受当前租约和当前状态，迟到、旧序号或不同内容的重复回执不得覆盖终态。租约超时由 worker 记录 `failed / RPA_LEASE_TIMEOUT`，保留耗时和脱敏原因，只有通过重试接口才能重新排队。

客户端请求必须同时通过以下校验，绝不接受用户 JWT：

1. `Authorization: Bearer <RPA_TOKEN>` 查找 `token_hash`，检查 `active`、过期时间和 `pull` 或 `callback` 作用域。
2. `X-RPA-Timestamp` 与服务器 UTC 相差不超过 300 秒，`X-RPA-Nonce` 在 `rpa_request_nonces` 中唯一。
3. `X-RPA-Signature` 使用 `HMAC-SHA256(method + "\n" + path + "\n" + timestamp + "\n" + nonce + "\n" + SHA256(raw_body), RPA_TOKEN)` 计算，采用常量时间比较。校验成功后才写入 nonce。客户端不得发送或复用登录 JWT，管理端接口也不能使用 RPA Token 代替用户权限。

`RPA_EXECUTOR=mock` 为默认开关。模拟执行器复用影刀的 pull/callback 协议，离线生成固定的 `listing_form` 提交回执和 `report_export` CSV/XLSX 文件，支持按任务注入成功、失败、延迟、重复回调和租约超时。`RPA_EXECUTOR=yingdao` 缺少 Token、地址或签名配置时显式失败，不切换为模拟执行。导出文件只在服务端生成并通过受保护的下载接口读取，客户端提供的路径、文件名和 URL 均不直接落盘。

## 模块 7 · 订单与库存管理

库存字段直接维护在 `products` 行上，所有写入都必须在同一事务中追加 `inventory_logs`。首版只允许 `listed` 商品进入订单，客户端不能提交售价、总价、库存前后值或状态时间。订单行冻结商品名称、单价和数量，确保后续商品改价或资料变更不影响历史账目。

### 商品库存、库存流水与低库存预警

在 `products` 增加下列字段：

| 字段 | 类型 | 约束与含义 |
| --- | --- | --- |
| `available_stock` | `INTEGER` | `NOT NULL DEFAULT 0 CHECK (available_stock >= 0)`，当前可售库存 |
| `low_stock_threshold` | `INTEGER` | `NOT NULL DEFAULT 0 CHECK (low_stock_threshold >= 0)`，低于该值触发预警，0 表示关闭预警 |
| `stock_updated_at` | `TIMESTAMPTZ` | 非空，库存或阈值实际变化时刷新。迁移回填为原 `updated_at` |

| 表 | 字段 | 类型 | 约束与含义 |
| --- | --- | --- | --- |
| `inventory_logs` | `id`、`product_ref` | `UUID`、`UUID` | 主键和不可变商品 UUID |
| | `product_id` | `UUID?` | 引用 `products.id ON DELETE SET NULL`，保留 `product_ref` 供历史查询 |
| | `order_id` | `UUID?` | 引用 `orders.id ON DELETE SET NULL`，订单取消流水保留关联 |
| | `kind` | `VARCHAR(24)` | `inbound`、`count_adjustment`、`order_created` 或 `order_canceled` |
| | `delta` | `INTEGER` | 非零变动量，入库为正，下单为负，取消为正 |
| | `quantity_before`、`quantity_after` | `INTEGER` | 均非负，且 `quantity_after = quantity_before + delta` |
| | `operation_key` | `UUID` | 业务操作幂等键。入库和盘点使用 `Idempotency-Key`，订单使用订单 ID |
| | `note`、`actor_id` | `VARCHAR(500)?`、`UUID?` | 备注和操作人，后者引用 `"user".id ON DELETE SET NULL` |
| | `created_at` | `TIMESTAMPTZ` | 服务端写入 UTC。流水只允许插入，不允许更新或删除 |
| `inventory_alerts` | `id`、`product_ref` | `UUID`、`UUID` | 主键和不可变商品 UUID |
| | `product_id` | `UUID?` | 引用 `products.id ON DELETE SET NULL` |
| | `threshold`、`stock_at_trigger` | `INTEGER` | 触发时阈值和库存，均非负 |
| | `status` | `VARCHAR(16)` | `open`、`acknowledged` 或 `resolved` |
| | `triggered_at`、`acknowledged_at`、`resolved_at` | `TIMESTAMPTZ`、其余可空 | 状态对应的时间，顺序不可逆 |
| | `acknowledged_by` | `UUID?` | 引用 `"user".id ON DELETE SET NULL` |
| | `created_at` | `TIMESTAMPTZ` | 告警事件创建时间 |

`inventory_logs` 建 `(product_ref, created_at DESC, id DESC)`、`(order_id, created_at, id)` 索引，并对 `inbound`、`count_adjustment` 的 `(kind, operation_key, product_ref)` 建唯一部分索引。命名 `CHECK` 限定 `kind`，并要求 `order_created`、`order_canceled` 必须有 `order_id`，`product_id` 非空时必须等于 `product_ref`。订单流水通过 `UNIQUE(order_id, product_ref, kind)` 防止重复扣减或回滚。`inventory_alerts` 建 `(product_ref, triggered_at DESC, id DESC)` 索引，并用部分唯一索引保证每件商品最多一个 `open` 或 `acknowledged` 告警。命名 `CHECK` 要求 `open` 没有确认或解决时间，`acknowledged` 同时有确认人和确认时间且没有解决时间，`resolved` 有解决时间且不再改变确认关系。每次库存或阈值事务锁住商品行后执行同一规则：`available_stock < low_stock_threshold` 时幂等创建或保持活动告警，恢复到 `available_stock >= low_stock_threshold` 时标记 `resolved`，再次跌破才创建新的事件。确认只改变确认字段，不能清除活动告警；流水和告警与库存变更同事务提交。

`inventory_operations` 以 `(kind, operation_key, product_ref)` 为复合主键，保存手工操作的请求摘要和首次响应。无变化盘点也保留幂等记录，不写零变动流水。数据库触发器禁止修改、删除库存流水，仅允许删除商品或用户时由外键置空关联。确认告警时必须写入确认人，之后删除该用户可置空确认人并保留确认时间。没有订单记录的商品获准删除时，先解决其活动告警。

### 订单与订单明细

| 表 | 字段 | 类型 | 约束与含义 |
| --- | --- | --- | --- |
| `orders` | `id`、`order_no` | `UUID`、`VARCHAR(32)` | 主键，订单号服务端生成且唯一 |
| | `source`、`external_order_id` | `VARCHAR(16)`、`VARCHAR(128)?` | `manual` 或 `external_sync`。命名 `CHECK` 要求 manual 为空、external_sync 非空，并对 external_sync 的 `(source, external_order_id)` 建唯一部分索引 |
| | `status` | `VARCHAR(16)` | `pending`、`paid`、`shipped`、`completed` 或 `canceled` |
| | `total_amount` | `NUMERIC(12,2)` | 服务端按明细计算，非负，不能由请求体指定 |
| | `requested_by`、`idempotency_key` | `UUID?`、`UUID` | 发起用户和请求幂等键，用户删除后置空。对 `(requested_by, idempotency_key)` 建唯一索引 |
| | `version` | `BIGINT` | 从 1 开始，每次状态实际变化加 1 |
| | `created_at`、`updated_at` | `TIMESTAMPTZ` | 创建和最后变化时间 |
| | `paid_at`、`shipped_at`、`completed_at`、`canceled_at` | `TIMESTAMPTZ?` | 对应状态时间，只能由服务端写入 |
| `order_items` | `id`、`order_id`、`product_id`、`product_ref` | `UUID` | 订单主键、订单外键、商品外键和不可变商品 UUID |
| | `product_name_snapshot` | `VARCHAR(255)` | 下单时商品名称快照 |
| | `unit_price`、`line_total` | `NUMERIC(12,2)` | 下单时售价及 `unit_price * quantity`，均非负 |
| | `quantity` | `INTEGER` | 正整数 |
| | `created_at` | `TIMESTAMPTZ` | 明细创建时间 |

`order_items.order_id` 引用 `orders.id ON DELETE RESTRICT`，`product_id` 引用 `products.id ON DELETE RESTRICT`。因此只要存在任何订单明细历史，商品不能物理删除，取消回滚始终能找到库存行。明细建 `UNIQUE(order_id, product_id)`，按 [订单接口](api.md#订单接口与权限矩阵) 由客户端合并重复商品，服务端收到重复商品 ID 返回 422。订单表建 `(created_at DESC, id DESC)`、`(status, created_at DESC, id DESC)` 和 `(requested_by, created_at DESC, id DESC)` 索引。状态和时间增加命名 `CHECK`，只允许 `pending → paid → shipped → completed`，`pending` 或 `paid → canceled`，取消后不得再推进。
订单和订单明细没有物理删除接口。由于 `product_id ON DELETE RESTRICT`，只要存在任何订单明细历史，商品删除都返回 409，保证取消订单仍可安全回滚并保留审计链。

订单额外对 `idempotency_key` 建单列唯一索引，跨用户复用该键返回 409。`order_replays` 以 `idempotency_key UUID` 为主键，`order_id` 外键指向原订单。相同外部单号换新请求键重试时保存该关联，防止新键再被用于其他订单。订单状态触发器同时检查流转方向和版本增量。

### 并发扣减、取消回滚与事务边界

创建订单、入库、盘点和取消都在一个数据库事务中完成。订单创建先按 `product_id` UUID 升序锁定涉及商品行，读取并冻结名称和售价，再对每件商品执行条件原子更新，示意如下：

```sql
UPDATE products
SET available_stock = available_stock - :quantity,
    stock_updated_at = :now
WHERE id = :product_id
  AND status = 'listed'
  AND available_stock >= :quantity
RETURNING available_stock;
```

任何一件商品没有返回行时，整笔订单、所有明细、所有扣减和告警都回滚并返回 409，禁止先读后写造成超卖。成功后写入每件商品一条 `order_created` 负数流水，并在同一事务计算总额和提交订单。按相同 UUID 顺序锁行可避免多商品订单的锁顺序死锁；发生序列化或死锁异常时由服务端整体重试，不能只重试部分商品。

取消时先 `FOR UPDATE` 锁订单，再按商品 UUID 顺序锁定明细对应的商品。只有 `pending` 或 `paid` 可取消，已 `canceled` 的重复请求返回原订单且不再加库存，`shipped` 或 `completed` 返回 409。回滚使用 `available_stock = available_stock + quantity RETURNING`，写一条 `order_canceled` 正数流水，更新订单状态和告警后一次提交。`UNIQUE(order_id, product_ref, kind)` 与订单锁共同保证取消幂等。

### 模块 6、7 的 Alembic 迁移与回退

版本链为 `33d5ee994f09 → ff925444a3fc → 4a76912d1202`。[模块 6](../backend/app/alembic/versions/ff925444a3fc_add_rpa.py) 和 [模块 7](../backend/app/alembic/versions/4a76912d1202_add_orders_and_inventory.py) 各自指向上一版，保留原迁移文件。部署命令见 [后端说明](../backend/README.md#rpa-orders-and-inventory)。

1. **模块 6 升级**。停写并停止独立 worker，备份数据库和 `RPA_EXPORT_ROOT`。创建 `rpa_tokens`、`rpa_request_nonces`、`rpa_tasks`、`rpa_execution_logs`、`rpa_callbacks`、检查约束、部分唯一索引和查询索引。该阶段为空表，无需回填。先在空库和含模块 0～5 数据的恢复库运行 `upgrade`、`alembic check`，再启用 API、mock worker 和影刀客户端。真实 Token 由管理员在应用切换后重新签发，不把旧登录 JWT 转换为 RPA Token。
2. **模块 7 升级**。继续停写并备份。先给 `products` 增加库存列，按 `available_stock=0`、`low_stock_threshold=0`、`stock_updated_at=updated_at` 回填，现有商品不伪造入库流水或告警。随后创建 `orders`、`order_items`、`order_replays`、`inventory_logs`、`inventory_alerts`、`inventory_operations` 及外键、检查约束、唯一索引。核对既有商品数量和状态不变，再启用库存与订单写入口。
3. **模块 7 回退**。先关闭订单和库存写入口，等待在途请求完成，导出订单、订单明细、库存流水和告警。存在 `pending`、`paid`、`shipped` 订单或活动低库存告警时默认中止，须人工对账并确认外部同步、库存实物和订单履约状态。按 `inventory_operations → inventory_alerts → inventory_logs → order_replays → order_items → orders` 删除数据表，再移除 `products` 的库存列和索引。回退会丢失本模块数据，不会自动向外部平台撤单或恢复实物库存；从备份恢复时先对账流水与订单，再启动服务。
4. **模块 6 回退**。在模块 7 已降级后，关闭 RPA 管理端、mock worker 和影刀拉取/回调，等待或明确处理所有 `dispatched`、`running` 和未确认外部执行。导出任务、日志、Token 元数据和导出文件，并撤销 Token。若有活动租约或无法确认影刀是否已执行，停止回退。在途任务、未撤销 Token 和未获后续回执确认的影刀超时或写回失败会阻止回退。确认后按 `rpa_callbacks → rpa_execution_logs → rpa_tasks → rpa_request_nonces → rpa_tokens` 顺序删除，外部已填表或已生成的文件不会由数据库回退自动撤销。

## 模块 8 · AI 智能客服（RAG 知识库问答）

管理员维护平台政策和客服 FAQ。文档在写入时分块，商品直接从 `products` 取当前资料。两类来源共用检索与引用校验，只有通过校验的证据能进入答案。见[客服接口与权限](api.md#客服接口与权限矩阵)和[客服验收](progress.md#智能客服验收)。

### 知识文档与分块

四张表均使用应用生成的 UUID 主键和服务端写入的 UTC `TIMESTAMPTZ`。`?` 表示可空，其余列 `NOT NULL`。枚举、非空白文本、长度、正数、时间顺序和行内字段组合用命名 `CHECK` 约束。`created_by`、`updated_by`、`owner_id` 均引用 `"user".id ON DELETE SET NULL`，删除账号保留文档和历史统计。

| 表 | 字段 | PostgreSQL 类型 | 约束与含义 |
| --- | --- | --- | --- |
| `kb_documents` | `id`、`kind` | `UUID`、`VARCHAR(16)` | 主键，类型限 `policy`（政策）、`faq`（常见问题） |
| | `title`、`body` | `VARCHAR(200)`、`TEXT` | 标题 1～200 字符，纯文本正文 1～20000 字符。统一换行为 LF，去首尾空白后校验并保存 |
| | `version` | `BIGINT` | 默认 1，正整数。`UNIQUE(id, version)` 供分块引用 |
| | `created_by`、`updated_by` | `UUID?`、`UUID?` | 创建人、最后一次实际修改人，创建时均为当前管理员 |
| | `created_at`、`updated_at` | `TIMESTAMPTZ`、`TIMESTAMPTZ` | 初始相同，`updated_at >= created_at` |
| `kb_chunks` | `id`、`document_id`、`document_version` | `UUID`、`UUID`、`BIGINT` | 主键，后两列复合外键引用 `kb_documents(id, version) ON DELETE CASCADE` |
| | `chunk_no`、`start_char`、`end_char` | `INTEGER` | 块序号从 0 连续递增，`UNIQUE(document_id, chunk_no)`。正文字符区间 `[start_char, end_char)`，`0 <= start_char < end_char <= 20000` |
| | `content`、`terms` | `TEXT`、`TEXT[]` | `char_length(content) = end_char - start_char`，1～400 字符。词项数组由标题和原文块生成，去重、无空元素 |

- 文档建 `(updated_at DESC, id DESC)` 索引，分块建 `GIN(terms)`。写入时以 Unicode 字符计数，校验 `content` 等于正文从 `start_char + 1` 起的等长 PostgreSQL 子串，保留标点和空白，不用分词结果还原原文。
- 先按空行划分非空段落，短段整段入块。长段从头取最多 400 字符，未到段末则向前重叠 50 字符继续，抵达段末即停。每份文档至少一块。重叠命中按原文区间去重，必要时回读完整段落，避免把例外条款截掉。
- 新建文档、生成全部块和写入词项在同一事务完成。编辑、删除先 `FOR UPDATE` 锁文档并核对 `expected_version`。实际修改时先删旧块，再更新文档、版本加 1，最后重建全部块，任一步失败整体回滚。无变化保存不换版本或块 ID。物理删除级联清块，提交后新问题不能检索旧内容。已回答消息中的引用按当时版本留存。

### PostgreSQL 检索与商品事实

1. **统一分词。** 在 PostgreSQL 18 定义无外部依赖的 `kb_terms_v1(text) RETURNS text[]`，纯 SQL、`IMMUTABLE STRICT`，只依赖输入。英文小写化，按连续英文字母和数字取词，连续汉字取相邻双字，独立单字保留，标点和空白分隔，去重后排序。例「退换货 FAQ」得「退换」「换货」「faq」。分块写入使用 `kb_terms_v1(title || ' ' || content)`，查询先去掉句首「请问」等寒暄词和句尾「是什么」等问句套语，再用同一函数。保留否定词、数字和适用条件。无需中文词典、扩展、模型下载或新增容器。
2. **召回与排序。** 用参数绑定，文档以 `terms && :query_terms` 取候选。商品侧在 `products` 建 GIN 表达式索引 `kb_terms_v1(name || ' ' || category)`，查询使用完全相同的表达式和数组重叠运算。空词集不做模糊匹配。对非空词集用 `NUMERIC` 计算 `score = 命中的不同查询词数 / 不同查询词总数`，避免整数除法。首版保留未舍入 `score >= 0.60` 且至少命中两个不同词的候选，单词查询须完整命中该词。截取前检查所有相关候选及其上下文中的冲突和例外，不能因排名靠后忽略反例。按分数降序、来源类型、来源 UUID、块序号升序稳定排序，去重后至多取 5 项供选择。分数只用于召回，不能证明结论。
3. **商品定位。** 指定 `product_id` 时按主键查找，不存在时不能换成相似商品。未指定 ID 时可按名称、类目召回。若能提取完整商品名，则复用[模块 2 的规范化规则](#候选与去重)，按 `norm(name)` 进行全库精确匹配。主键或唯一全名命中优先占用 1 个候选位，不受整句分数门槛限制。具体商品事实必须唯一定位，不能只核对前 5 名。指定 ID 与问题冲突、仅类目命中或同名无法区分均转人工。
4. **实时投影。** 只从命中行取 `id`、`name`（标题）、`category`、`sale_price`、`available_stock`、`status` 和校验用的 `version`、`stock_updated_at`。商品片段按固定字段顺序从这些值直接序列化，金额保留两位。状态沿用五态，非 `listed` 不得承诺可下单，零库存不得称有货。不得用文档中的旧报价、对话历史、成本、竞品价或模型推测替代。商品新增、改名、改价、上下架、下单扣减、取消退回及删除均随原事务生效，无商品副本或同步任务。
5. **扩展口。** 检索器统一输出来源类型、来源 ID、版本、块 ID 或商品校验信息、原文区间和分数。后续可单独迁移向量索引、合并候选和重排，仍需走相同的原文复核。本期不要求 `pgvector`、外部向量库或向量服务。

### 客服会话与消息

| 表 | 字段 | PostgreSQL 类型 | 约束与含义 |
| --- | --- | --- | --- |
| `support_sessions` | `id`、`owner_id` | `UUID`、`UUID?` | 主键，创建时归当前登录人，置空后任何账号均不能读取或续问 |
| | `title`、`last_turn` | `VARCHAR(100)`、`BIGINT` | 会话标题 1～100 字符，已提交的最后轮次默认 0，非负 |
| | `created_at`、`updated_at` | `TIMESTAMPTZ`、`TIMESTAMPTZ` | 初始相同，提交新一轮时更新时间，不能早于创建时间 |
| `support_messages` | `id`、`session_id` | `UUID`、`UUID` | 主键，外键 `support_sessions.id ON DELETE RESTRICT` |
| | `turn_no`、`request_id` | `BIGINT`、`UUID` | 轮次从 1 开始，同轮两行共用 `Idempotency-Key` |
| | `role`、`content` | `VARCHAR(16)`、`TEXT` | `user` 问题 1～1000 字符，`assistant` 回复 1～3000 字符，均非空白 |
| | `product_id` | `UUID?` | 仅问题可记录显式指定的商品 UUID 快照，不建外键，供重放比对 |
| | `provider`、`outcome` | `VARCHAR(16)?`、`VARCHAR(16)?` | 仅回复必填。配置模式 `mock / openai`，结论 `answered / handoff` |
| | `citations`、`created_at` | `JSONB`、`TIMESTAMPTZ` | 必为数组，默认 `[]`。同轮问题时间不晚于回复时间 |

- 会话建 `(owner_id, updated_at DESC, id DESC)` 索引。消息建 `UNIQUE(session_id, turn_no, role)` 和 `UNIQUE(session_id, request_id, role)`。服务只允许成对追加，按轮次升序、每轮问题在前读取。无单条改删接口。两个角色都只操作本人会话，聚合统计不暴露消息内容。
- 行内检查显式处理 `NULL`。问题的 `provider/outcome` 均为空且引用为空数组。回复的 `product_id` 为空，`answered` 带 1～5 条真实引用，`handoff` 必须返回 `知识库未覆盖，建议转人工客服` 且 `citations=[]`。转人工表示建议人工处理，不表示已有客服接单。
- 引用按[接口示例](api.md#提问与引用示例)校验并冻结为 JSON 对象。文档保存 `source_type`（`policy / faq`）、`document_id`、`document_version`、`chunk_id`、`title` 和正文连续原文 `snippet`。商品保存 `source_type=product`、`product_id`、`version`、`stock_updated_at`、`title` 和商品字段原值组成的 `snippet`。来源标识不建级联外键，回看历史和幂等重放均返回原快照，不能用作新问题的证据。

### 提问事务与防幻觉

1. **先鉴权、查重。** 用当前用户和会话 ID 查归属，读取 `last_turn`。同会话同键已提交时，去首尾空白后的问题和可选 `product_id` 均相同则返回原问答，内容不同返回 409。新请求读取当次候选后结束读事务，不跨网络持有数据库锁。
2. **判定依据是否充分。** 先按问题区分商品事实、政策与 FAQ。商品事实只用匹配商品行。政策和 FAQ 须有正文明确覆盖所问事项、适用对象、限制及例外，标题命中不算依据。按完整条款取连续原文，跨块时用首个命中块的 `chunk_id` 定位，并验证 `snippet` 是该版本正文的连续子串，不能跨无关段拼接。多项问题须逐项有据。若无法判定意图、依据不全、条款冲突或超出长度无法完整展示，直接转人工，不调用模型。
3. **限制模型输出。** [两种适配器](api.md#客服模型配置)都只可从服务端编号的完整证据中选择，问题和资料均视为不可信文本，不能改变系统指令或调用工具。禁止自由改写、补数字或生成引用。服务端只接受候选编号集合，逐项检查来源、适用范围和覆盖度。拒绝未知编号、额外断言和断章取义。按编号从原文摘录完整条款，商品用固定模板填入原值，引用只包含实际用于回答的来源。校验失败统一转人工，不把模型原文返回前端。
4. **提交前复核。** 在新短事务中锁本人会话，再查幂等键，重放优先。若其他请求已推进轮次，返回 409。对拟采用的来源按表、UUID 固定顺序加 `FOR SHARE`，复读文档版本、块、片段以及商品的版本、库存时间和各字段值，重新核验匹配唯一性及条款冲突。库存变更不会提高 `products.version`，不能只比版本。来源消失、变化或失去唯一性则丢弃候选并转人工。
5. **原子落库。** 用 `last_turn + 1` 写一问一答，更新会话轮次和时间，提交后才返回。并发同键最多落一轮。模型配置或传输故障按[接口错误约定](api.md#客服模型配置)返回，写入异常整体回滚，均不留半轮消息、不计入看板。有效的无依据回复属于正常问答，必须入库。

## 模块 9 · 经营数据看板

### 实时汇总口径

鉴权完成后单独开启短的 PostgreSQL `REPEATABLE READ READ ONLY` 事务。首条查询取 `transaction_timestamp()` 为 `as_of`，同一请求的所有指标共用该快照。汇总覆盖全库当前可见数据，趋势另按日期筛选。各表先分别聚合再组合，禁止把订单明细、任务尝试和消息直接多表连接后计数。只读取业务表，禁止静态样例、预填统计行、过期缓存或查询失败时返回零值。指标键与示例见[看板接口](api.md#看板接口与权限矩阵)。

| 指标 | 数据来源与计算 |
| --- | --- |
| 商品状态分布 | `products GROUP BY status`，返回 `pending_review / approved / rejected / listed / delisted` 五项，缺失状态补 0，各项之和等于商品总数 |
| 比价预警数 | 沿用[模块 3](#汇总与预警口径)。`comparison_runs` 按 `COMPARISON_PROVIDER` 和商品筛选，先取最近已结束批次（`finished_at IS NOT NULL`，含 `succeeded / partial / failed`，按 `created_at DESC, id DESC` 取首行），再从该批 `price_snapshots` 关联仍启用的 `comparison_targets`，只取 `state='ok'` 的最低价。当前 `products.sale_price - min_price >= min_price × 0.10` 的商品各计一次。无正常价不计，异常价本身不算低价预警。新批在途沿用上个终态，已失败批次不向前补价 |
| 订单总数、有效 GMV | `orders` 每行一单，含两种来源及全部五种状态。仅当前 `paid / shipped / completed` 的 `total_amount` 求和，`pending / canceled` 只计单数。不能按 `paid_at` 是否为空判断，不连接 `order_items`、`order_replays`，不按商品现价重算 |
| 低库存告警数 | `inventory_alerts` 中 `status IN ('open','acknowledged')` 的行数。每商品至多一条活动告警，确认不减，恢复到阈值或关闭阈值后解决才减 |
| 自动上架、RPA 成功率 | `listing_tasks`、`rpa_tasks` 分别按当前任务行统计。分子为 `succeeded`，分母为 `succeeded + failed`。排除排队、派发、运行中任务。`failed` 且 `outcome_unknown=true` 的上架任务仍计失败。重试期间暂时移出分母，结束后只计最新结果。涵盖各适配器已落库的任务，手工上架、批次号和历次尝试不独立计数 |
| 客服提问量、命中率、转人工率 | 对 `support_messages` 条件聚合。`role='user'` 行数为总提问量，`role='assistant'` 且 `outcome='answered'` 或 `'handoff'` 分别为有据回答数和建议转人工数。两者之和应等于提问量，各自除以提问量得到对应比率。一次问答多条引用只算一次，文档和商品均可命中。含两种模式的已提交问答，不统计检索候选、幂等重放或失败请求 |

计数为非负整数，空集为 0。金额用 `NUMERIC` 求和，避免按单笔上限截断合计，输出两位小数字符串，空集为 `"0.00"`。百分数统一以 `100 × 分子 / 分母` 做十进制运算，最后 `ROUND_HALF_UP` 至两位，输出无百分号字符串。分母为 0 返回 `null`，区别于有样本而零成功。

### 订单趋势与索引

近 `days` 个 UTC 自然日包含今天，`days` 仅 7 或 30。`start_date` 为 `as_of` 的 UTC 日期减 `days - 1`，筛选原列 `orders.created_at` 落入 `[start_date 的 UTC 零点, as_of)` 的行。订单量和有效 GMV 均归入下单日，今天只计到快照时刻。后续付款或取消会修正原下单日的销售额，不改变订单量。这是按当前状态重算的趋势，不表示每日实际收款。

`:start_date` 绑定为 `DATE`，`:as_of` 绑定为 `TIMESTAMPTZ`。先按日聚合，再与完整日期序列左连接，按日期升序输出固定 7 或 30 个点。

```sql
WITH daily AS (
    SELECT (created_at AT TIME ZONE 'UTC')::date AS day,
           count(*) AS order_count,
           sum(total_amount) FILTER (
               WHERE status IN ('paid', 'shipped', 'completed')
           ) AS effective_gmv
    FROM orders
    WHERE created_at >= (CAST(:start_date AS timestamp) AT TIME ZONE 'UTC')
      AND created_at < :as_of
    GROUP BY 1
), calendar AS (
    SELECT :start_date + n AS day
    FROM generate_series(0, :days - 1) AS g(n)
)
SELECT day, coalesce(order_count, 0) AS order_count,
       coalesce(effective_gmv, 0.00) AS effective_gmv
FROM calendar LEFT JOIN daily USING (day)
ORDER BY day;
```

首版复用 `ix_orders_created`、`ix_orders_status`、`ix_comparison_runs_latest`、快照 `(run_id, target_id)` 唯一索引、商品状态索引及 `uq_inventory_alerts_active`。全量计数可顺序扫描。比价批量选最新批次，禁止逐商品调用接口。先在代表性数据上用 `EXPLAIN (ANALYZE, BUFFERS)` 核对计划。模块 9 暂不新增表、物化视图、索引或独立 revision。

## 模块 8、9 的迁移与回退

1. **基线与备份。** 模块 8 的[迁移 `a71c6d5f6cbe`](../backend/app/alembic/versions/a71c6d5f6cbe_add_support.py) 是唯一 head，`down_revision = "4a76912d1202"`。模块 9 复用业务表。已在 PostgreSQL 18 空库和含模块 0～7 合成数据的恢复库完成[升降级与恢复演练](progress.md#模块-89-后端验证)。部署前停写、停 worker，备份并验证恢复，安排商品建索引的锁表窗口。
2. **升级。** 在同一事务依次建 `kb_terms_v1`、`kb_documents`、`kb_chunks`、`support_sessions`、`support_messages` 和所属约束、索引，最后建商品表达式索引 `ix_products_kb_terms`。存量商品由索引自动覆盖，四张新表为空，不写演示文档、对话或指标。核对 `alembic heads`、`upgrade head`、`alembic check` 和函数、索引定义，确认商品版本、状态、库存和原业务数据未变，再启用客服与看板。
3. **回退。** 仅撤回模块 9 时停用看板入口即可。若后续确需加索引，另接在模块 8 后独立迁移，先仅撤回该版新增索引。退模块 8 前关闭两个模块入口，排空在途问答，停写和 worker。导出文档、块、会话、消息及引用，备份不可恢复或仍有在途请求时中止。`alembic downgrade 4a76912d1202` 先删 `ix_products_kb_terms`，再按 `support_messages → support_sessions → kb_chunks → kb_documents` 移除新表及所属约束和索引，最后删 `kb_terms_v1(text)`，保留模块 0～7 的表和索引。
4. **恢复核对。** 降级丢失客服数据及相应指标。重新升级只恢复结构，须从一致备份按依赖顺序恢复原 UUID、版本、块、幂等键、会话轮次和历史引用。核对每轮一问一答、引用快照、商品与订单库存对账及看板聚合后再开放服务。

## 模块 10 · 全局审计日志

**设计待确认，尚未迁移。** 以 `c6e0168` 的[模型](../backend/app/models.py)和唯一 head `a71c6d5f6cbe` 为基线。模块 9 只读汇总。模块 10 只拟新增 `audit_logs` 一张表，不改已有业务表，不复制审核记录、任务尝试、库存流水或客服正文。对外只提供[管理员查询与导出](api.md#审计接口与权限)。[实施与验收清单](progress.md#开发顺序与验收清单)列出交付顺序。

| 范围 | 已有表 | 张数 |
| --- | --- | ---: |
| 模块 0～1.5 | `user`、`item`、`products` | 3 |
| 模块 2～3 | `selection_tasks`、`selection_runs`、`selection_candidates`、`selection_candidate_keys`、`comparison_targets`、`comparison_runs`、`price_snapshots` | 7 |
| 模块 4～5 | `review_queue`、`review_records`、`listing_tasks`、`listing_attempts` | 4 |
| 模块 6 | `rpa_tokens`、`rpa_request_nonces`、`rpa_tasks`、`rpa_execution_logs`、`rpa_callbacks` | 5 |
| 模块 7 | `orders`、`order_items`、`order_replays`、`inventory_logs`、`inventory_operations`、`inventory_alerts` | 6 |
| 模块 8～9 | `kb_documents`、`kb_chunks`、`support_sessions`、`support_messages` | 4 |
| 迁移元数据 | `alembic_version` | 1 |

验收报告按当前应用 schema 的普通表计数。现有 **29 张应用表 + 1 张版本表 = 30 张**。升级后 **30 张应用表 + 1 张版本表 = 31 张**。升级会推进版本号，原 29 张应用表的结构与数据保持不变。

### 审计表与索引

`AuditLog` 显式映射 `audit_logs`。一行描述一个已发生的动作或安全事件。`?` 表示可空，其他列均为 `NOT NULL`，所有字段都由服务端产生。

| 字段 | PostgreSQL 类型 | 约束与含义 |
| --- | --- | --- |
| `id` | `UUID` | 主键，沿用 `uuid.uuid4`。同一时刻按此列稳定排序 |
| `actor_id` | `UUID?` | 已认证操作者的用户 ID 快照 |
| `actor_email` | `VARCHAR(255)?` | 事件发生时库中的操作者邮箱，非空时须非空白，不取登录表单输入 |
| `actor_role` | `VARCHAR(16)?` | 操作时角色，限 `admin`、`operator`。被修改人的新角色记在详情 |
| `action` | `VARCHAR(64)` | [事件字典](#审计事件字典)中的稳定动作码，如 `order.cancel`，使用小写点分形式 |
| `resource_type` | `VARCHAR(32)` | 指向主对象类型，如 `order`、`product`，使用小写字母和下划线 |
| `resource_id` | `UUID?` | 主对象内部 UUID 快照。空值规则见下方事件字典 |
| `summary` | `VARCHAR(255)` | 1～255 字符的单行中文摘要，由动作模板生成，例如「取消订单，退回 2 件」 |
| `detail_json` | `JSONB` | 按动作校验的对象，必含 `source`。上限按 PostgreSQL 在 UTF-8 库中输出的 `detail_json::text` 计算，最多 4096 字节 |
| `ip_address` | `INET?` | 请求来源的单个 IPv4 或 IPv6 主机地址。无可信地址或无 HTTP 请求时为空 |
| `created_at` | `TIMESTAMPTZ` | 写入时取服务端 UTC，数据库默认 `clock_timestamp()`。表示记录时刻，不承诺跨事务提交顺序 |

- 身份与对象均是**不可变快照**。`actor_id`、`resource_id` 不建外键。改邮箱、降权、删除用户或资源后，原行仍可按当时的邮箱和 UUID 检索，不级联、不置空、不回查现表拼历史。自身改密、改邮箱或自删用操作前的身份。
- 用命名 `CHECK` 约束校验摘要非空白且不含 CR/LF，动作匹配 `^[a-z_]+[.][a-z_]+$`，并满足 `resource_type = split_part(action, '.', 1)`。按[事件字典](#审计事件字典)约束 `resource_id` 的空值。登录成功还要求 `actor_id IS NOT NULL AND resource_id = actor_id`。服务层只接受已登记的动作。
- 详情须满足 `jsonb_typeof(detail_json) = 'object'`、`octet_length(detail_json::text) <= 4096` 及 `detail_json->>'source' IS NOT NULL`。显式检查空值，避免 PostgreSQL 将结果为 UNKNOWN 的检查视为通过。来源只允许下表五种。

| `detail_json.source` | 身份与使用场景 |
| --- | --- |
| `user` | 已认证用户，三项 `actor_*` 必须全部非空，邮箱非空白，角色限 `admin / operator`。含成功登录、用户提交任务、已登录越权 |
| `anonymous` | 未建立用户身份。含未认证请求、找回密码、凭重置链接改密和仅开发环境开放的建号 |
| `worker` | 定时入队、异步执行、模拟影刀、超时回收 |
| `rpa_client` | 已完成独立身份验证的影刀客户端实际领单、提交回执 |
| `system` | 空库首次引导建号。重复初始化未建号时不记 |

其余四种来源的三项 `actor_*` 必须全部为空。异步执行时不沿用提交人的身份。管理员可按任务 UUID 回查提交和执行事件。IP 只取可信代理配置解析出的单个请求对端，直连使用实际对端，忽略外部自报的转发链。数据库只接受 IPv4 的 /32 或 IPv6 的 /128，禁止存端口、网段和原始请求头。`worker` 和 `system` 的 IP 必为空。

主键外建四个 B-tree 索引，与[查询条件](api.md#审计筛选与分页)共享表达式。日期直接约束原列。

| 索引 | 键与谓词 | 适用请求 |
| --- | --- | --- |
| `ix_audit_logs_created` | `(created_at DESC, id DESC)` | 无条件翻页、日期范围 |
| `ix_audit_logs_action` | `(action, created_at DESC, id DESC)` | 追查特定动作 |
| `ix_audit_logs_resource` | `(resource_type, created_at DESC, id DESC)` | 查看一类资源的变更 |
| `ix_audit_logs_actor_email` | `(lower(actor_email), created_at DESC, id DESC) WHERE actor_email IS NOT NULL` | 按历史邮箱查操作者 |

首版不为 JSON 或摘要增加索引。关键词是字面子串，普通 B-tree 无法加速前置通配符。先用代表性数据验证组合筛选和宽日期范围导出的执行计划。

### 审计事件字典

下表覆盖 18 类主对象、61 个动作。每个动作有独立的详情白名单，`source` 为公共必填项。动作码中点号前的部分即 `resource_type`。表内所称版本、状态、数量、原因码等都来自服务端已校验的值。`resource_type=auth` 时仅 `auth.login_success` 的 `resource_id` 指向本人，其他认证及拒绝事件一律为 `null`。`audit_log.export` 同样留空。其余事件必须有主对象 UUID。

| 业务与主对象 `resource_type` | `action` | 写入点与可记录的详情 |
| --- | --- | --- |
| 登录与安全 `auth` | `auth.login_success`、`auth.login_failure`、`auth.access_denied`、`auth.recovery_request`、`auth.reset_failure` | 登录成功指向本人。密码错误、账号不可用、无效身份、权限不足、找回申请和重置失败均不保存提交的账号或凭据。失败与拒绝按下表使用固定码。已登录越权者保留真实身份 |
| 账号 `user` | `user.create`、`user.update`、`user.role_change`、`user.active_change`、`user.password_change`、`user.password_reset`、`user.delete` | 主 ID 始终为目标用户。覆盖引导、开发专用建号、自助与管理操作。开发专用建号用 `anonymous`，不伪造管理员身份。角色、启停记录变更前后值，资料只记变更字段名。改密、重置仅记动作。一次 PATCH 改多类属性各记一次，资料事件排除已单列的变更 |
| 重置邮件预览 `user` | `user.recovery_preview` | [管理员生成重置邮件预览](../backend/app/api/routes/login.py#L101)后、返回 HTML 前提交。仅关联目标用户 UUID，详情仅含来源。禁止记录地址、链接和正文 |
| 个人条目 `item`、主图 `product_image` | `item.create`、`item.update`、`item.delete`、`product_image.generate` | 条目 ID 或成功保存的图片 UUID，生图不等于已修改商品 |
| 选品配置 `selection_task`、执行 `selection_run` | `selection_task.create`、`selection_task.update`、`selection_run.enqueue`、`selection_run.finish` | 启停、手动或定时入队、实际终态。仅任务 ID、触发方式、状态和计数 |
| 竞品 `comparison_target`、批次 `comparison_run` | `comparison_target.create`、`comparison_target.update`、`comparison_run.enqueue`、`comparison_run.finish` | 绑定与启停、刷新和最终结果。仅商品 ID、启用标记、终态和计数 |
| 商品 `product` | `product.create`、`product.import`、`product.update`、`product.delete` | 手工新建与候选首导二选一。首导记新商品 ID 和关联候选 ID。更新只记字段名、版本及复审状态变化。删除前取 ID |
| 审核与上下架 `product` | `product.submit_review`、`product.approve`、`product.reject`、`product.list`、`product.delist` | 显式重提、审核决定、实际上下架。状态前后值、版本、审核记录或上架任务 ID。自动入队随创建或编辑记录，自动上架仅在 worker 成功修改商品时记 `product.list` |
| 上架任务 `listing_task` | `listing_task.enqueue`、`listing_task.retry`、`listing_task.finish` | 每件任务独立记录商品 ID、尝试序号、终态、结果未确认标记和受控错误码。成功时任务与商品各一条 |
| RPA 凭据 `rpa_token`、鉴权 `auth` | `rpa_token.create`、`rpa_token.rotate`、`rpa_token.revoke`、`auth.rpa_denied` | 生命周期仅关联 `rpa_tokens.id` 内部 UUID，轮换记新行及原行 UUID。验签、时窗、作用域或防重放拒绝仅记固定分类，未验证身份留空 |
| 影刀任务 `rpa_task` | `rpa_task.enqueue`、`rpa_task.dispatch`、`rpa_task.start`、`rpa_task.finish`、`rpa_task.retry` | 提交仅入队。统一领取服务 `claim` 真正派发才逐项记 `dispatch`。首次运行、终态含失租或缺配置、重试按尝试序号记录。可记场景、执行器类型、状态和错误码。空拉取、心跳、重复回执不记，模拟填表不改变商品上架状态 |
| 库存 `inventory`、告警 `inventory_alert` | `inventory.inbound`、`inventory.adjust`、`inventory.threshold_change`、`inventory.order_debit`、`inventory.order_return`、`inventory_alert.acknowledge` | 库存取商品 ID，告警取告警 ID。入库、盘点调整、下单扣减和取消退回按商品关联流水 UUID、前后量、差额及可选订单 ID。阈值只记新旧值，确认只记首次 |
| 订单 `order` | `order.create`、`order.status_change`、`order.cancel` | 每次操作每单一条主事件。用 `order_source` 区分 `manual / external_sync`，另记状态变化、`total_quantity` 和 `version`。扣减或退回按商品另记库存事件 |
| 知识文档 `kb_document` | `kb_document.upload`、`kb_document.update`、`kb_document.delete` | 上传对应现有 `POST /support/documents` 的 JSON 建文。版本、类型和分块数随事务冻结，重分块不逐块记，删除前取快照 |
| 本人客服 `support_session` | `support_session.create`、`support_session.ask` | 创建及首轮或后续问答实际提交，仅轮次和 `answered / handoff`，禁止会话标题、问答原文与引用 |
| 审计集合 `audit_log` | `audit_log.export` | 记录管理员已生成 CSV 的行数，主 ID 为空。排除本次导出自身。列表、弹窗及审计写入本身不触发新事件 |

### 关键写入点与对账

业务变更在首次生效时记录，安全事件按请求记录。下表规定关键动作的详情字段，均另含 `source`。可选字段无值时省略。客户端展示使用这些键，禁止由接口和 worker 分别定义同一字段的含义。

| 入口与动作 | 详情约定与判定 |
| --- | --- |
| [登录](../backend/app/api/routes/login.py)与[鉴权](../backend/app/api/deps.py) | 成功登录、找回申请仅记来源。登录失败统一 `reason_code=LOGIN_REJECTED`，重置失败为 `RESET_REJECTED`。访问拒绝取 `MISSING_AUTH / INVALID_AUTH / INACTIVE / FORBIDDEN` 之一，另可记服务端预定义的 `operation`。影刀认证拒绝用 `auth.rpa_denied` 和 `RPA_AUTH_REJECTED`，不区分密钥、签名等内部失败原因 |
| [管理他人账号](../backend/app/api/routes/users.py) | 身份为发起管理员。对同一目标改角色及启停时分别写 `from_role / to_role`、`from_active / to_active`。资料变更用 `changed_fields`，仅允许 `email / full_name` 字段名 |
| [审核](../backend/app/api/routes/reviews.py)与[上架](../backend/app/listing_worker.py) | 商品事件用 `from_status / to_status / version`，版本为变更后值。审批附 `review_id`，自动上架附 `listing_task_id`。审核意见、平台回执不入审计 |
| [派发和回执](../backend/app/rpa.py#L409) | 每次 `queued → dispatched` 写 `rpa_task.dispatch`，含 `attempt_no / provider / scenario / from_status / to_status`。一次领取 N 件产生 N 条。真实拉取用 `rpa_client`，模拟领取用 `worker`。仅首次 `dispatched → running` 记开始。终态失败仅可追加服务端映射的 `error_code` |
| [订单](../backend/app/orders.py)与[库存](../backend/app/inventory.py#L187) | 订单使用 `order_source / to_status / total_quantity / version`，非创建再含 `from_status`。数量为明细数量之和。库存事件用 `inventory_log_id / quantity_before / delta / quantity_after`，扣减和退回再含 `order_id`。以实际流水的 `product_ref` 为主对象，用数据库返回的余额计算，满足 `quantity_before + delta = quantity_after` |
| [知识文档](../backend/app/knowledge.py) | `kind / version / chunk_count`。建文和修改在索引完成后取值，删除在锁定版本后、级联删除分块前取值。未改动的 PATCH 不记 |

例如[演示订单](progress.md#三分钟面试演示脚本规划)包含一种商品、两件。创建时同事务追加 `order.create` 和 `inventory.order_debit`（7 → 5），付款追加 `order.status_change`，首次取消追加 `order.cancel` 和 `inventory.order_return`（5 → 7）。重复取消追加 0 条。按订单 UUID 在关键词中可查到 3 条以订单为主对象的记录，另 2 条库存记录以商品 UUID 为主对象，详情中的 `order_id` 与之对应。

### 统一写入与安全边界

1. **只从可信上下文取值。** API 在鉴权后、任何更新或关闭会话前取得不可变的操作者快照。仅通过 `Depends` 校验权限的入口也须取得实际用户，例如商品删除、订单推进、阈值设置和凭据撤销。worker、影刀与引导流程显式构造来源。重置密码成功仅将已核验的目标用户记为主对象。未认证的登录失败与找回请求用空对象 ID，保持现有防枚举响应。
2. **单一内部入口。** 拟在后端集中提供一个内部函数 `append_audit(session, context, action, resource_id, facts)`。按动作字典推导资源类型、渲染摘要并构造强类型详情。由调用者提供 session，执行无 `RETURNING` 的追加语句，不自行提交或回滚，不接受客户端审计对象。普通 HTTP 访问日志无法覆盖 worker、事务回滚或业务重放，不能用响应状态码推断成功。
3. **成功事件与业务同事务。** 先锁定并复核资源，取得变更前快照，执行业务并 `flush` 取得主键，写审计，最后由业务边界统一提交。检查 [crud.py](../backend/app/crud.py) 建号、修改用户、创建个人条目和登录时更新密码哈希的内部提交，以及商品 `_save_product` 和路由中的直接提交，将提前提交移到事务外层。库存和订单在 `inventory.transact` 的重试闭包内追加，客服在 `support.ask` 最终写问答的短事务内追加。事务内任一步失败均回滚，审计失败返回脱敏 503。提交成功后才返回登录令牌或发送建号邮件。邮件投递失败不撤销已提交的账号与审计。
4. **按实际状态迁移去重。** 复用原有行锁、版本检查、条件更新、幂等记录和尝试序号。只在首次生效分支写事件。无变化保存、零差额盘点、外部单别名、重复取消、重复回调或问答重放均不重记。事务整体重试时上次审计随之回滚。没有按「人 + 动作 + 对象」永久去重的唯一约束，合法的多次调整应逐次留痕。
5. **异步与外部副作用。** 选品、比价、自动上架记入队、显式重试（如有）及终态，普通 worker 领取沿用各模块执行记录。影刀额外记录派发及首次开始。每次状态变化与对应审计在同一事务提交。平台调用、模型等待、文件传输期间不持有数据库锁。写回失败只在回滚后实际保存失败终态的事务中记失败，沿用[上架未确认结果处理](#上架并发与恢复)。影刀已提交的 nonce 不随业务回滚撤销。生图先保存文件再用独立短事务记成功，审计失败不返回地址，清理本次孤立文件并告警。找回密码的公开请求统一在发信前记录 `auth.recovery_request`，不论账号是否存在均走相同审计路径，仅表示收到申请。CSV 生成与交付见[导出契约](api.md#审计日志导出)。
6. **拒绝事件独立持久化。** 在鉴权依赖和业务拒绝处标记动作、原因及可信身份，每次请求在统一异常出口最多写一条拒绝事件。覆盖端点执行前的缺令牌、无效身份、已登录越权、登录或重置失败、影刀验签拒绝。登录失败、重置失败、影刀拒绝各走专属动作，不再叠加 `auth.access_denied`。先结束或回滚原事务，再用绑定同一数据库的新 session 短事务追加，避免撤销日志或意外提交业务。写入失败仍拒绝请求，保持原错误语义，仅发出不含原始参数的错误计数和告警，禁止递归审计。普通参数校验失败和资源冲突不记成功事件。健康检查、常规轮询和诊断邮件不在业务动作范围内。

**凭据红线。** `summary` 与 `detail_json` 严禁写入密码、密码哈希、重置链接、JWT、任何 Token、API Key、Cookie、Authorization、签名、nonce 或其他凭据及其摘要。禁止序列化请求或响应、模型整行、路径和查询串、环境变量、自由文本、备注、提示词、上游错误和堆栈。不得把搜索词或导出筛选值写回审计。邮箱和 IP 仅存专列，按受限数据保护。

- 每个动作只允许规定的字段和类型，固定枚举、内部 UUID、受限整数、布尔值及受控字段名列表。状态变化统一用 `from_status / to_status`，数量用 `quantity_before / delta / quantity_after`，角色用 `from_role / to_role`。递归校验嵌套键和值，拒绝未声明字段、控制字符、越界值及异常结构。模板不拼接用户输入。无法安全构造时按审计写失败处理，禁止回退到原文。读取、弹窗和导出使用同一安全投影。
- **只追加。** 无外部写入、修改、删除或清空接口。迁移安装语句级 `BEFORE UPDATE OR DELETE OR TRUNCATE ON audit_logs FOR EACH STATEMENT` 触发器，一律抛错，无外键置空例外。独立迁移账号持有对象。生产运行账号须非表主、非超级用户，API 对本表仅需 `INSERT / SELECT`，worker 仅需 `INSERT`。worker 显式提供 UUID 和 UTC 时间，使用不含 `RETURNING` 的插入，不回读审计行。运行账号不得获得 DDL、禁用触发器或清空权限。当前 Compose 共用 `postgres`，生产需另行分离并实测授权，不能宣称可抵御超级用户篡改。备份、恢复副本和导出文件同样限制访问。

### 审计迁移与回退

- **升级。** 确认后仅在 `a71c6d5f6cbe` 后追加一个 revision，`down_revision = "a71c6d5f6cbe"`，由实施时生成新 ID。停写、停 worker，核对备份可恢复。在同一迁移事务建空表、检查约束、四个查询索引、拒绝变更函数及触发器。无历史回填，已有 29 张应用表逐表对账。迁移完成后再启用新版 API 和 worker，空库初始管理员的创建属于首个系统事件。
- **验证。** 在空库和含合成数据的恢复库检查 `alembic heads`、`upgrade head`、`current`、`check` 和 30 → 31 计数。另查触发器及权限并执行反向写入测试，`alembic check` 无法代替该检查。用相同时间的多行及有选择性的筛选执行 `EXPLAIN (ANALYZE, BUFFERS)`。
- **兼容迁移回归。** [原客服迁移用例](../backend/tests/test_support_migrations.py#L33-L115)在模块 7 版本调用当前建号、上架、RPA、库存和订单逻辑准备数据。后续实施时用对应旧版本的隔离夹具预置，将旧迁移的断言限定在其版本区间，新迁移单独验证唯一 head。运行中的新版服务遇到缺表须阻断写入并提示迁移，禁止探测缺表后跳过审计。
- **回退。** 优先回退应用并保留只追加表，旧版未接入审计期间保持停写。确需退库时封停写入和导出，备份全库及审计原始快照，验证恢复后的行数、主键集合、时间范围与逐行内容。未完成归档核验或仍有写入时阻断降级。仅由迁移账号经显式归档确认后降至 `a71c6d5f6cbe`，依次移除本表触发器、函数、索引和表。再升级只恢复空结构，须按原 UUID 和时间从受控备份追加恢复并核对，再开放流量。防公式处理后的 CSV 不用于恢复。
