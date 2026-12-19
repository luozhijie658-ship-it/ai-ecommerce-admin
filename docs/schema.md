# 数据模型与迁移方案

基线为仓库 `1924503` 的 [SQLModel 模型](../backend/app/models.py) 和 [Alembic 版本目录](../backend/app/alembic/versions/)。下文描述拟实施的变更。接口与角色权限见 [API 设计](api.md)，实施顺序见 [进度清单](progress.md)。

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

[env.py](../backend/app/alembic/env.py) 从 `app.models` 加载 `SQLModel.metadata`。以当前仓库末版 [fe56fa70289e](../backend/app/alembic/versions/fe56fa70289e_add_created_at_to_user_and_item.py) 为起点，依次追加角色迁移和商品迁移。实施时在 `backend/` 用 `uv run alembic revision --autogenerate -m "..."` 分别生成草稿，人工调整回填顺序、约束及降级逻辑，审核后运行 `uv run alembic upgrade head`。保留历史版本。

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
| `status` | `VARCHAR(16)` | 是 | 默认 `pending_review`，其余合法值为 `approved`、`listed`、`delisted` |
| `created_at` | `TIMESTAMP WITH TIME ZONE` | 是 | 创建时写入 UTC 时间，后续保持不变 |
| `updated_at` | `TIMESTAMP WITH TIME ZONE` | 是 | 初值与创建时间相同，资料或状态实际变化时刷新 |

### 模型与约束

- 延续 `ItemBase` 的拆分方式。`ProductBase` 只含上表中从 `name` 到 `source_platform` 的六个业务字段。`ProductCreate` 继承它，`ProductUpdate` 允许按字段更新。`ProductStatusUpdate` 单独接收目标状态。表模型和 `ProductPublic` 增加主键、状态及时间，`ProductsPublic` 返回 `data: list[ProductPublic]` 与 `count: int`。
- 两个金额使用 Python `Decimal`，同一结算币种，最多 10 位整数、2 位小数。接口在入库前校验精度，拒绝非有限值、负数和超限值。数据库分别加非负检查约束，避免用浮点数计算金额。
- `ProductStatus` 使用与角色相同的字符串映射方式。应用与数据库都默认待审核，`ck_products_status` 限定上述四值。事务中按 [状态流转规则](api.md#商品状态流转) 校验当前状态和角色，用 `get_datetime_utc()` 写时间，SQLAlchemy 列显式指定 `DateTime(timezone=True)`。

### 商品迁移

第二条 revision 的 `down_revision` 指向角色迁移。升级时创建 `products`、主键、检查约束和索引。为默认排序建 `(created_at, id)` 联合索引，为 `status`、`category`、`source_platform` 建筛选索引。名称使用包含搜索，普通 B-tree 无法有效支持前置通配符，后续根据执行计划评估专用索引。

降级会删除商品表及数据。已有业务数据时先备份并验证可恢复性，再按相反顺序移除索引和表。只回退到角色版本时保留 `"user".role`，全程保持 `item` 表不变。
