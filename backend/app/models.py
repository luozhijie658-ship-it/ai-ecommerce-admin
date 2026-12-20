import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from ipaddress import IPv4Address, IPv6Address
from typing import Annotated, Any, Self
from urllib.parse import urlsplit

from pydantic import (
    AfterValidator,
    AnyHttpUrl,
    EmailStr,
    StringConstraints,
    model_validator,
)
from pydantic import Field as PydanticField
from pydantic_core import MISSING
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ColumnElement,
    DateTime,
    Enum,
    ForeignKeyConstraint,
    Index,
    Numeric,
    SQLColumnExpression,
    String,
    Text,
    UniqueConstraint,
    column,
    desc,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, INET, JSONB
from sqlmodel import Field, Relationship, SQLModel
from sqlmodel._compat import SQLModelConfig

REQUEST_CONFIG = SQLModelConfig(extra="forbid")


def get_datetime_utc() -> datetime:
    return datetime.now(UTC)


def string_enum(enum_type: type[StrEnum]) -> Enum:
    """Keep Python enum values on reads and store lowercase VARCHARs in PostgreSQL."""
    return Enum(
        enum_type,
        native_enum=False,
        length=16,
        values_callable=lambda members: [member.value for member in members],
    )


class UserRole(StrEnum):
    ADMIN = "admin"
    OPERATOR = "operator"


class AuditLog(SQLModel, table=True):
    __tablename__ = "audit_logs"
    __table_args__ = (
        CheckConstraint(
            "summary ~ '[^[:space:]]' AND summary !~ E'[\\r\\n]'",
            name="ck_audit_logs_summary",
        ),
        CheckConstraint(
            "action ~ '^[a-z_]+[.][a-z_]+$' AND resource_type = split_part(action, '.', 1)",
            name="ck_audit_logs_action",
        ),
        CheckConstraint(
            """CASE WHEN action = 'auth.login_success'
                     THEN actor_id IS NOT NULL AND resource_id IS NOT NULL AND resource_id = actor_id
                     WHEN resource_type = 'auth' OR action = 'audit_log.export'
                     THEN resource_id IS NULL ELSE resource_id IS NOT NULL END""",
            name="ck_audit_logs_resource",
        ),
        CheckConstraint(
            """jsonb_typeof(detail_json) = 'object' AND octet_length(detail_json::text) <= 4096
               AND detail_json->>'source' IS NOT NULL
               AND detail_json->>'source' IN ('user','anonymous','worker','rpa_client','system')""",
            name="ck_audit_logs_detail",
        ),
        CheckConstraint(
            """CASE WHEN detail_json->>'source' = 'user' THEN
               actor_id IS NOT NULL AND actor_email IS NOT NULL AND actor_email ~ '[^[:space:]]'
               AND actor_role IS NOT NULL AND actor_role IN ('admin','operator')
               ELSE actor_id IS NULL AND actor_email IS NULL AND actor_role IS NULL END""",
            name="ck_audit_logs_actor",
        ),
        CheckConstraint(
            """ip_address IS NULL OR (detail_json->>'source' NOT IN ('worker','system')
               AND masklen(ip_address) = CASE family(ip_address) WHEN 4 THEN 32 ELSE 128 END)""",
            name="ck_audit_logs_ip",
        ),
        Index("ix_audit_logs_created", desc("created_at"), desc("id")),
        Index("ix_audit_logs_action", "action", desc("created_at"), desc("id")),
        Index(
            "ix_audit_logs_resource", "resource_type", desc("created_at"), desc("id")
        ),
        Index(
            "ix_audit_logs_actor_email",
            func.lower(column("actor_email")),
            desc("created_at"),
            desc("id"),
            postgresql_where=text("actor_email IS NOT NULL"),
        ),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    actor_id: uuid.UUID | None = None
    actor_email: str | None = Field(default=None, max_length=255)
    actor_role: str | None = Field(default=None, max_length=16)
    action: str = Field(max_length=64)
    resource_type: str = Field(max_length=32)
    resource_id: uuid.UUID | None = None
    summary: str = Field(max_length=255)
    detail_json: dict[str, Any] = Field(sa_type=JSONB)
    ip_address: IPv4Address | IPv6Address | None = Field(default=None, sa_type=INET)
    created_at: datetime = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),
        sa_column_kwargs={"server_default": text("clock_timestamp()")},
    )


# Shared properties
class UserBase(SQLModel):
    email: EmailStr = Field(unique=True, index=True, max_length=255)
    is_active: bool = True
    role: UserRole = Field(
        default=UserRole.OPERATOR,
        sa_type=string_enum(UserRole),
        sa_column_kwargs={"server_default": UserRole.OPERATOR.value},
    )
    full_name: str | None = Field(default=None, max_length=255)


# Properties to receive via API on creation
class UserCreate(UserBase):
    model_config = REQUEST_CONFIG

    password: str = Field(min_length=8, max_length=128)


class UserUpdateMe(SQLModel):
    model_config = REQUEST_CONFIG

    full_name: str | None = Field(default=None, max_length=255)
    email: EmailStr | MISSING = Field(default=MISSING, max_length=255)


# Properties to receive via API on update, all are optional
class UserUpdate(UserUpdateMe):
    is_active: bool | MISSING = MISSING
    role: UserRole | MISSING = MISSING
    password: str | MISSING = Field(default=MISSING, min_length=8, max_length=128)


class UpdatePassword(SQLModel):
    model_config = REQUEST_CONFIG

    current_password: str = Field(min_length=8, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


# Database model, database table inferred from class name
class User(UserBase, table=True):
    __table_args__ = (
        CheckConstraint("role IN ('admin', 'operator')", name="ck_user_role"),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    hashed_password: str
    created_at: datetime | None = Field(default_factory=get_datetime_utc)
    items: list[Item] = Relationship(back_populates="owner", cascade_delete=True)


# Properties to return via API, id is always required
class UserPublic(UserBase):
    id: uuid.UUID
    role: UserRole = Field()
    created_at: datetime | None = None


class UsersPublic(SQLModel):
    data: list[UserPublic]
    count: int


# Shared properties
class ItemBase(SQLModel):
    title: str = Field(min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=255)


# Properties to receive on item creation
class ItemCreate(ItemBase):
    model_config = REQUEST_CONFIG


# Properties to receive on item update
class ItemUpdate(SQLModel):
    model_config = REQUEST_CONFIG

    title: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=255)


# Database model, database table inferred from class name
class Item(ItemBase, table=True):
    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    created_at: datetime | None = Field(default_factory=get_datetime_utc)
    owner_id: uuid.UUID = Field(
        foreign_key="user.id", nullable=False, ondelete="CASCADE"
    )
    owner: User | None = Relationship(back_populates="items")


# Properties to return via API, id is always required
class ItemPublic(ItemBase):
    id: uuid.UUID
    owner_id: uuid.UUID
    created_at: datetime | None = None


class ItemsPublic(SQLModel):
    data: list[ItemPublic]
    count: int


class ProductStatus(StrEnum):
    PENDING_REVIEW = "pending_review"
    APPROVED = "approved"
    REJECTED = "rejected"
    LISTED = "listed"
    DELISTED = "delisted"


def validate_image_url(value: str) -> str:
    # Require an explicit authority and preserve the original URL (e.g. signed URLs).
    if not urlsplit(value).hostname or any(char.isspace() for char in value):
        raise ValueError("Expected an absolute HTTP(S) URL")
    AnyHttpUrl(value)
    return value


def validate_price_scale(value: Decimal) -> Decimal:
    # Pydantic's decimal_places constraint ignores trailing zeroes.
    exponent = value.as_tuple().exponent
    if not isinstance(exponent, int) or exponent < -2:
        raise ValueError("Prices can have at most two decimal places")
    return value


ProductName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)
]
ProductLabel = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
]
ImageUrl = Annotated[
    str, StringConstraints(max_length=2048), AfterValidator(validate_image_url)
]
Price = Annotated[
    Decimal,
    PydanticField(ge=0, max_digits=12, decimal_places=2, allow_inf_nan=False),
    AfterValidator(validate_price_scale),
]


class ProductBase(SQLModel):
    name: ProductName = Field(sa_type=String(255))
    category: ProductLabel = Field(sa_type=String(100), index=True)
    image_url: ImageUrl | None = Field(default=None, sa_type=String(2048))
    cost_price: Price = Field(sa_type=Numeric(12, 2))
    sale_price: Price = Field(sa_type=Numeric(12, 2))
    source_platform: ProductLabel = Field(sa_type=String(100), index=True)


class ProductCreate(ProductBase):
    model_config = REQUEST_CONFIG


class ProductImageRequest(SQLModel):
    model_config = REQUEST_CONFIG

    name: ProductName
    category: ProductLabel
    description: (
        Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] | None
    ) = None


class ProductImageResponse(SQLModel):
    image_url: ImageUrl


class ProductUpdate(SQLModel):
    model_config = REQUEST_CONFIG

    name: ProductName | MISSING = MISSING
    category: ProductLabel | MISSING = MISSING
    image_url: ImageUrl | None = None
    cost_price: Price | MISSING = MISSING
    sale_price: Price | MISSING = MISSING
    source_platform: ProductLabel | MISSING = MISSING

    @model_validator(mode="after")
    def check_changes(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("At least one product field is required")
        return self


class ProductStatusUpdate(SQLModel):
    model_config = REQUEST_CONFIG

    status: ProductStatus


def norm(value: SQLColumnExpression[str]) -> ColumnElement[str]:
    """The product index, candidate identities and import lookup must agree."""
    return func.lower(func.btrim(func.regexp_replace(value, "[[:space:]]+", " ", "g")))


class Product(ProductBase, table=True):
    __tablename__ = "products"
    __table_args__ = (
        CheckConstraint("cost_price >= 0", name="ck_products_cost_price"),
        CheckConstraint("sale_price >= 0", name="ck_products_sale_price"),
        CheckConstraint(
            "status IN ('pending_review', 'approved', 'rejected', 'listed', 'delisted')",
            name="ck_products_status",
        ),
        CheckConstraint("version >= 1", name="ck_products_version"),
        CheckConstraint("available_stock >= 0", name="ck_products_stock"),
        CheckConstraint("low_stock_threshold >= 0", name="ck_products_threshold"),
        Index("ix_products_created_at_id", "created_at", "id"),
        Index(
            "ix_products_selection_lookup",
            norm(column("name")),
            norm(column("category")),
        ),
        Index(
            "ix_products_kb_terms",
            # PostgreSQL's reflected spelling avoids a spurious Alembic index diff.
            text("kb_terms_v1((name::text || ' '::text) || category::text)"),
            postgresql_using="gin",
        ),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    status: ProductStatus = Field(
        default=ProductStatus.PENDING_REVIEW,
        sa_type=string_enum(ProductStatus),
        sa_column_kwargs={"server_default": ProductStatus.PENDING_REVIEW.value},
        index=True,
    )
    version: int = Field(
        default=1, sa_type=BigInteger(), sa_column_kwargs={"server_default": "1"}
    )
    created_at: datetime = Field(
        default_factory=get_datetime_utc, sa_type=DateTime(timezone=True)
    )
    updated_at: datetime = Field(
        default=None, nullable=False, sa_type=DateTime(timezone=True)
    )

    available_stock: int = Field(default=0, sa_column_kwargs={"server_default": "0"})
    low_stock_threshold: int = Field(
        default=0, sa_column_kwargs={"server_default": "0"}
    )
    stock_updated_at: datetime = Field(
        default_factory=get_datetime_utc,
        sa_type=DateTime(timezone=True),
        sa_column_kwargs={"server_default": func.now()},
    )

    def model_post_init(self, context: Any) -> None:
        if self.updated_at is None:
            # SQLModel attaches ORM instrumentation after Pydantic validation.
            self.__dict__["updated_at"] = self.created_at


class ProductPublic(ProductBase):
    id: uuid.UUID
    status: ProductStatus
    version: int = Field(ge=1)
    created_at: datetime
    updated_at: datetime


class ProductsPublic(SQLModel):
    data: list[ProductPublic]
    count: int


RUN_TIMEOUT = timedelta(minutes=5)
PLATFORMS_SQL = "('taobao', 'pinduoduo', 'jd', '1688')"


class SelectionTask(SQLModel, table=True):
    __tablename__ = "selection_tasks"
    __table_args__ = (
        CheckConstraint("name ~ '[^[:space:]]'", name="ck_selection_tasks_name"),
        CheckConstraint(
            "provider IN ('mock','real')", name="ck_selection_tasks_provider"
        ),
        CheckConstraint(
            "category ~ '[^[:space:]]'", name="ck_selection_tasks_category"
        ),
        CheckConstraint(
            "fetch_limit BETWEEN 1 AND 100", name="ck_selection_tasks_limit"
        ),
        CheckConstraint(
            "interval_minutes BETWEEN 1 AND 10080", name="ck_selection_tasks_interval"
        ),
        CheckConstraint(
            "(next_run_at IS NOT NULL) = (enabled AND interval_minutes IS NOT NULL)",
            name="ck_selection_tasks_schedule",
        ),
        CheckConstraint("updated_at >= created_at", name="ck_selection_tasks_times"),
        Index("ix_selection_tasks_created", "created_at", "id"),
        Index(
            "ix_selection_tasks_due",
            "next_run_at",
            "id",
            postgresql_where=text("next_run_at IS NOT NULL"),
        ),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    created_by: uuid.UUID | None = Field(
        default=None, foreign_key="user.id", ondelete="SET NULL"
    )
    name: str = Field(max_length=100)
    provider: str = Field(
        default="mock", max_length=16, sa_column_kwargs={"server_default": "mock"}
    )
    category: str | None = Field(default=None, max_length=100)
    fetch_limit: int = Field(default=20, sa_column_kwargs={"server_default": "20"})
    enabled: bool = Field(default=True, sa_column_kwargs={"server_default": "true"})
    interval_minutes: int | None = None
    next_run_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))
    created_at: datetime = Field(
        default_factory=get_datetime_utc, sa_type=DateTime(timezone=True)
    )
    updated_at: datetime = Field(
        default_factory=get_datetime_utc, sa_type=DateTime(timezone=True)
    )


class RunFields(SQLModel):
    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    requested_by: uuid.UUID | None = Field(
        default=None, foreign_key="user.id", ondelete="SET NULL"
    )
    provider: str = Field(max_length=16)
    status: str = Field(
        default="queued", max_length=16, sa_column_kwargs={"server_default": "queued"}
    )
    created_at: datetime = Field(
        default_factory=get_datetime_utc, sa_type=DateTime(timezone=True)
    )
    started_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))
    finished_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))
    error: str | None = Field(default=None, max_length=500)


def _run_constraints(table: str, parent: str) -> tuple[CheckConstraint | Index, ...]:
    return (
        CheckConstraint("provider IN ('mock','real')", name=f"ck_{table}_provider"),
        CheckConstraint(
            "(started_at IS NULL) = (status = 'queued') AND "
            "(finished_at IS NULL) = (status IN ('queued','running')) AND "
            "(started_at IS NULL OR started_at >= created_at) AND "
            "(finished_at IS NULL OR finished_at >= started_at)",
            name=f"ck_{table}_times",
        ),
        CheckConstraint(
            "(error IS NOT NULL) = (status IN ('failed','partial')) AND error ~ '[^[:space:]]'",
            name=f"ck_{table}_error",
        ),
        Index(
            f"ix_{table}_queued",
            "created_at",
            "id",
            postgresql_where=text("status = 'queued'"),
        ),
        Index(
            f"ix_{table}_running",
            "started_at",
            postgresql_where=text("status = 'running'"),
        ),
        Index(
            f"uq_{table}_active",
            parent,
            unique=True,
            postgresql_where=text("status IN ('queued','running')"),
        ),
    )


class SelectionRun(RunFields, table=True):
    __tablename__ = "selection_runs"
    __table_args__ = (
        *_run_constraints("selection_runs", "task_id"),
        CheckConstraint(
            "status IN ('queued','running','succeeded','failed')",
            name="ck_selection_runs_status",
        ),
        CheckConstraint(
            "(trigger = 'manual' AND scheduled_for IS NULL) OR "
            "(trigger = 'scheduled' AND scheduled_for IS NOT NULL AND scheduled_for <= created_at AND requested_by IS NULL)",
            name="ck_selection_runs_trigger",
        ),
        CheckConstraint("category ~ '[^[:space:]]'", name="ck_selection_runs_category"),
        CheckConstraint(
            "fetch_limit BETWEEN 1 AND 100", name="ck_selection_runs_limit"
        ),
        CheckConstraint(
            "fetched_count BETWEEN 0 AND fetch_limit AND inserted_count >= 0 AND "
            "duplicate_count >= 0 AND invalid_count >= 0 AND "
            "inserted_count + duplicate_count + invalid_count <= fetched_count AND "
            "(status <> 'succeeded' OR (fetched_count = inserted_count + duplicate_count + invalid_count "
            "AND (fetched_count = 0 OR invalid_count < fetched_count))) AND "
            "(status <> 'failed' OR (inserted_count = 0 AND duplicate_count = 0))",
            name="ck_selection_runs_counts",
        ),
        UniqueConstraint("task_id", "scheduled_for", name="uq_selection_runs_schedule"),
        Index("ix_selection_runs_task", "task_id", "created_at", "id"),
        Index("ix_selection_runs_created", "created_at", "id"),
    )

    task_id: uuid.UUID = Field(foreign_key="selection_tasks.id", ondelete="RESTRICT")
    trigger: str = Field(max_length=16)
    scheduled_for: datetime | None = Field(
        default=None, sa_type=DateTime(timezone=True)
    )
    category: str | None = Field(default=None, max_length=100)
    fetch_limit: int = Field(default=20, sa_column_kwargs={"server_default": "20"})
    fetched_count: int = Field(default=0, sa_column_kwargs={"server_default": "0"})
    inserted_count: int = Field(default=0, sa_column_kwargs={"server_default": "0"})
    duplicate_count: int = Field(default=0, sa_column_kwargs={"server_default": "0"})
    invalid_count: int = Field(default=0, sa_column_kwargs={"server_default": "0"})


class SelectionCandidate(SQLModel, table=True):
    __tablename__ = "selection_candidates"
    __table_args__ = (
        CheckConstraint(
            f"source_platform IN {PLATFORMS_SQL}",
            name="ck_selection_candidates_platform",
        ),
        CheckConstraint(
            "external_id ~ '[^[:space:]]'", name="ck_selection_candidates_external"
        ),
        CheckConstraint(
            "name ~ '[^[:space:]]' AND category ~ '[^[:space:]]'",
            name="ck_selection_candidates_labels",
        ),
        CheckConstraint(
            "cost_price >= 0 AND cost_price < 'Infinity' AND sale_price >= 0 AND sale_price < 'Infinity'",
            name="ck_selection_candidates_prices",
        ),
        CheckConstraint(
            "(imported_at IS NULL AND imported_by IS NULL AND product_id IS NULL) OR "
            "(imported_at IS NOT NULL AND imported_at >= created_at)",
            name="ck_selection_candidates_import",
        ),
        UniqueConstraint("product_id", name="uq_selection_candidates_product"),
        Index("ix_selection_candidates_created", "created_at", "id"),
        Index("ix_selection_candidates_first", "first_run_id", "created_at", "id"),
        Index(
            "ix_selection_candidates_pending",
            "created_at",
            "id",
            postgresql_where=text("imported_at IS NULL"),
        ),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    first_run_id: uuid.UUID = Field(
        foreign_key="selection_runs.id", ondelete="RESTRICT"
    )
    source_platform: str = Field(max_length=100)
    external_id: str | None = Field(default=None, max_length=128)
    name: str = Field(max_length=255)
    category: str = Field(max_length=100)
    image_url: str | None = Field(default=None, max_length=2048)
    cost_price: Price = Field(sa_type=Numeric(12, 2))
    sale_price: Price = Field(sa_type=Numeric(12, 2))
    created_at: datetime = Field(
        default_factory=get_datetime_utc, sa_type=DateTime(timezone=True)
    )
    imported_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))
    imported_by: uuid.UUID | None = Field(
        default=None, foreign_key="user.id", ondelete="SET NULL"
    )
    product_id: uuid.UUID | None = Field(
        default=None, foreign_key="products.id", ondelete="SET NULL"
    )


class SelectionCandidateKey(SQLModel, table=True):
    __tablename__ = "selection_candidate_keys"
    __table_args__ = (
        CheckConstraint(
            f"kind = 'title' OR (kind = 'external' AND key_a IN {PLATFORMS_SQL})",
            name="ck_selection_keys_kind",
        ),
        CheckConstraint(
            "key_a ~ '[^[:space:]]' AND key_b ~ '[^[:space:]]'",
            name="ck_selection_keys_values",
        ),
        Index("ix_selection_keys_candidate", "candidate_id"),
    )

    kind: str = Field(primary_key=True, max_length=16)
    key_a: str = Field(primary_key=True, max_length=255)
    key_b: str = Field(primary_key=True, max_length=128)
    candidate_id: uuid.UUID = Field(
        foreign_key="selection_candidates.id", ondelete="RESTRICT"
    )


class ComparisonTarget(SQLModel, table=True):
    __tablename__ = "comparison_targets"
    __table_args__ = (
        CheckConstraint(
            f"platform IN {PLATFORMS_SQL}", name="ck_comparison_targets_platform"
        ),
        CheckConstraint(
            "external_sku ~ '[^[:space:]]'", name="ck_comparison_targets_sku"
        ),
        CheckConstraint("updated_at >= created_at", name="ck_comparison_targets_times"),
        UniqueConstraint(
            "product_id", "platform", "external_sku", name="uq_comparison_targets_sku"
        ),
        UniqueConstraint("product_id", "id", name="uq_comparison_targets_product_id"),
        Index("ix_comparison_targets_enabled", "product_id", "enabled", "id"),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    product_id: uuid.UUID = Field(foreign_key="products.id", ondelete="CASCADE")
    platform: str = Field(max_length=32)
    external_sku: str = Field(max_length=128)
    enabled: bool = Field(default=True, sa_column_kwargs={"server_default": "true"})
    created_at: datetime = Field(
        default_factory=get_datetime_utc, sa_type=DateTime(timezone=True)
    )
    updated_at: datetime = Field(
        default_factory=get_datetime_utc, sa_type=DateTime(timezone=True)
    )


class ComparisonRun(RunFields, table=True):
    __tablename__ = "comparison_runs"
    __table_args__ = (
        *_run_constraints("comparison_runs", "product_id"),
        CheckConstraint(
            "status IN ('queued','running','succeeded','partial','failed')",
            name="ck_comparison_runs_status",
        ),
        CheckConstraint(
            "sale_price_at_run >= 0 AND sale_price_at_run < 'Infinity'",
            name="ck_comparison_runs_price",
        ),
        CheckConstraint(
            "target_count > 0 AND quoted_count >= 0 AND failed_count >= 0 AND "
            "((status IN ('queued','running') AND quoted_count = 0 AND failed_count = 0) OR "
            "(quoted_count + failed_count = target_count AND "
            "((status = 'succeeded' AND failed_count = 0) OR "
            "(status = 'partial' AND failed_count > 0 AND quoted_count > 0) OR "
            "(status = 'failed' AND quoted_count = 0))))",
            name="ck_comparison_runs_counts",
        ),
        UniqueConstraint("product_id", "id", name="uq_comparison_runs_product_id"),
        Index(
            "ix_comparison_runs_latest", "product_id", "provider", "created_at", "id"
        ),
    )

    product_id: uuid.UUID = Field(foreign_key="products.id", ondelete="CASCADE")
    sale_price_at_run: Price = Field(sa_type=Numeric(12, 2))
    target_count: int
    quoted_count: int = Field(default=0, sa_column_kwargs={"server_default": "0"})
    failed_count: int = Field(default=0, sa_column_kwargs={"server_default": "0"})


class PriceSnapshot(SQLModel, table=True):
    __tablename__ = "price_snapshots"
    __table_args__ = (
        ForeignKeyConstraint(
            ["product_id", "target_id"],
            ["comparison_targets.product_id", "comparison_targets.id"],
            ondelete="CASCADE",
            name="fk_price_snapshots_target",
        ),
        ForeignKeyConstraint(
            ["product_id", "run_id"],
            ["comparison_runs.product_id", "comparison_runs.id"],
            ondelete="CASCADE",
            name="fk_price_snapshots_run",
        ),
        UniqueConstraint("run_id", "target_id", name="uq_price_snapshots_run_target"),
        CheckConstraint(
            "price > 0 AND price < 'Infinity'", name="ck_price_snapshots_price"
        ),
        CheckConstraint(
            "reference_price > 0 AND reference_price < 'Infinity'",
            name="ck_price_snapshots_reference",
        ),
        CheckConstraint(
            "(state = 'failed' AND price IS NULL AND error IS NOT NULL AND error ~ '[^[:space:]]') OR "
            "(state IN ('ok','anomaly') AND price IS NOT NULL AND error IS NULL AND "
            "(state = 'ok' OR reference_price IS NOT NULL))",
            name="ck_price_snapshots_state",
        ),
        Index(
            "ix_price_snapshots_product", "product_id", desc("checked_at"), desc("id")
        ),
        Index("ix_price_snapshots_target", "target_id", desc("checked_at"), desc("id")),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    product_id: uuid.UUID
    run_id: uuid.UUID
    target_id: uuid.UUID
    checked_at: datetime = Field(sa_type=DateTime(timezone=True))
    price: Decimal | None = Field(default=None, sa_type=Numeric(12, 2))
    reference_price: Decimal | None = Field(default=None, sa_type=Numeric(12, 2))
    state: str = Field(max_length=16)
    error: str | None = Field(default=None, max_length=500)


class ReviewQueue(SQLModel, table=True):
    __tablename__ = "review_queue"
    __table_args__ = (
        UniqueConstraint("product_id", name="uq_review_queue_product"),
        CheckConstraint("product_version >= 1", name="ck_review_queue_version"),
        Index("ix_review_queue_submitted", "submitted_at", "id"),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    product_id: uuid.UUID = Field(foreign_key="products.id", ondelete="CASCADE")
    product_version: int = Field(sa_type=BigInteger())
    submitted_by: uuid.UUID | None = Field(
        default=None, foreign_key="user.id", ondelete="SET NULL"
    )
    submitted_at: datetime = Field(sa_type=DateTime(timezone=True))


class ReviewRecord(SQLModel, table=True):
    __tablename__ = "review_records"
    __table_args__ = (
        UniqueConstraint("queue_id", name="uq_review_records_queue"),
        UniqueConstraint(
            "product_ref", "product_version", name="uq_review_records_version"
        ),
        CheckConstraint("product_version >= 1", name="ck_review_records_version"),
        CheckConstraint(
            "product_id IS NULL OR product_id = product_ref",
            name="ck_review_records_product",
        ),
        CheckConstraint(
            "reviewed_by IS NULL OR reviewed_by = reviewer_ref",
            name="ck_review_records_reviewer",
        ),
        CheckConstraint("reviewed_at >= submitted_at", name="ck_review_records_times"),
        CheckConstraint(
            "decision IN ('approved','rejected')", name="ck_review_records_decision"
        ),
        CheckConstraint(
            "(decision <> 'rejected' OR comment IS NOT NULL) AND "
            "comment <> '' AND comment !~ '^[[:space:]]|[[:space:]]$'",
            name="ck_review_records_comment",
        ),
        CheckConstraint(
            "jsonb_typeof(product_snapshot) = 'object' AND product_snapshot ?& "
            "ARRAY['name','category','image_url','cost_price','sale_price','source_platform']",
            name="ck_review_records_snapshot",
        ),
        Index(
            "ix_review_records_product", "product_ref", desc("reviewed_at"), desc("id")
        ),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    queue_id: uuid.UUID
    product_id: uuid.UUID | None = Field(
        default=None, foreign_key="products.id", ondelete="SET NULL"
    )
    product_ref: uuid.UUID
    product_version: int = Field(sa_type=BigInteger())
    product_snapshot: dict[str, Any] = Field(sa_type=JSONB())
    submitted_by: uuid.UUID | None = Field(
        default=None, foreign_key="user.id", ondelete="SET NULL"
    )
    submitted_at: datetime = Field(sa_type=DateTime(timezone=True))
    reviewed_by: uuid.UUID | None = Field(
        default=None, foreign_key="user.id", ondelete="SET NULL"
    )
    reviewer_ref: uuid.UUID
    reviewed_at: datetime = Field(sa_type=DateTime(timezone=True))
    decision: str = Field(max_length=16)
    comment: str | None = Field(default=None, max_length=500)


class ListingFields(SQLModel):
    requested_by: uuid.UUID | None = Field(
        default=None, foreign_key="user.id", ondelete="SET NULL"
    )
    queued_at: datetime = Field(sa_type=DateTime(timezone=True))
    status: str = Field(
        default="queued", max_length=16, sa_column_kwargs={"server_default": "queued"}
    )
    outcome_unknown: bool = Field(
        default=False, sa_column_kwargs={"server_default": "false"}
    )


def _listing_constraints(table: str) -> tuple[CheckConstraint, ...]:
    return (
        CheckConstraint(
            "status IN ('queued','running','succeeded','failed')",
            name=f"ck_{table}_status",
        ),
        CheckConstraint("attempt_no >= 1", name=f"ck_{table}_attempt"),
        CheckConstraint(
            "NOT outcome_unknown OR status = 'failed'", name=f"ck_{table}_outcome"
        ),
    )


LISTING_ACTIVE = "status IN ('queued','running') OR outcome_unknown"


class ListingTask(ListingFields, table=True):
    __tablename__ = "listing_tasks"
    __table_args__ = (
        *_listing_constraints("listing_tasks"),
        UniqueConstraint("batch_id", "product_ref", name="uq_listing_tasks_batch"),
        UniqueConstraint(
            "product_ref",
            "approved_version",
            "platform",
            name="uq_listing_tasks_version",
        ),
        CheckConstraint(
            "product_id IS NULL OR product_id = product_ref",
            name="ck_listing_tasks_product",
        ),
        CheckConstraint(
            f"product_id IS NOT NULL OR NOT ({LISTING_ACTIVE})",
            name="ck_listing_tasks_active",
        ),
        CheckConstraint("approved_version >= 1", name="ck_listing_tasks_version"),
        CheckConstraint(
            f"platform IN {PLATFORMS_SQL}", name="ck_listing_tasks_platform"
        ),
        CheckConstraint(
            "provider IN ('mock','real')", name="ck_listing_tasks_provider"
        ),
        CheckConstraint("queued_at >= created_at", name="ck_listing_tasks_times"),
        CheckConstraint(
            "(external_product_id IS NOT NULL) = (status = 'succeeded') AND "
            "(external_url IS NOT NULL) = (status = 'succeeded') AND "
            "external_product_id ~ '[^[:space:]]' AND "
            "external_url ~* '^https://[^/[:space:]?#]+[^[:space:]]*$'",
            name="ck_listing_tasks_result",
        ),
        CheckConstraint(
            "CASE WHEN jsonb_typeof(payload) = 'object' THEN "
            "payload ?& ARRAY['name','category','image_url','sale_price'] AND "
            "payload - ARRAY['name','category','image_url','sale_price'] = '{}'::jsonb AND "
            "jsonb_typeof(payload->'name') = 'string' AND "
            "length(payload->>'name') BETWEEN 1 AND 255 AND "
            "payload->>'name' !~ '^[[:space:]]|[[:space:]]$' AND "
            "jsonb_typeof(payload->'category') = 'string' AND "
            "length(payload->>'category') BETWEEN 1 AND 100 AND "
            "payload->>'category' !~ '^[[:space:]]|[[:space:]]$' AND "
            "(jsonb_typeof(payload->'image_url') = 'null' OR "
            "(jsonb_typeof(payload->'image_url') = 'string' AND "
            "length(payload->>'image_url') <= 2048 AND "
            "payload->>'image_url' ~* '^https?://[^/[:space:]?#]+[^[:space:]]*$')) AND "
            "jsonb_typeof(payload->'sale_price') = 'string' AND "
            "payload->>'sale_price' ~ '^[0-9]{1,10}[.][0-9]{2}$' ELSE FALSE END",
            name="ck_listing_tasks_payload",
        ),
        Index(
            "ix_listing_tasks_queued",
            "queued_at",
            "id",
            postgresql_where=text("status = 'queued'"),
        ),
        Index("ix_listing_tasks_created", desc("created_at"), desc("id")),
        Index(
            "ix_listing_tasks_product", "product_ref", desc("created_at"), desc("id")
        ),
        Index(
            "uq_listing_tasks_active",
            "product_id",
            unique=True,
            postgresql_where=text(LISTING_ACTIVE),
        ),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    batch_id: uuid.UUID
    product_id: uuid.UUID | None = Field(
        default=None, foreign_key="products.id", ondelete="SET NULL"
    )
    product_ref: uuid.UUID
    approved_version: int = Field(sa_type=BigInteger())
    platform: str = Field(max_length=32)
    provider: str = Field(
        default="mock", max_length=16, sa_column_kwargs={"server_default": "mock"}
    )
    payload: dict[str, Any] = Field(sa_type=JSONB())
    created_at: datetime = Field(sa_type=DateTime(timezone=True))
    attempt_no: int = Field(default=1, sa_column_kwargs={"server_default": "1"})
    external_product_id: str | None = Field(default=None, max_length=128)
    external_url: str | None = Field(default=None, max_length=2048)


class ListingAttempt(ListingFields, table=True):
    __tablename__ = "listing_attempts"
    __table_args__ = (
        *_listing_constraints("listing_attempts"),
        CheckConstraint(
            "(started_at IS NULL) = (status = 'queued') AND "
            "(finished_at IS NULL) = (status IN ('queued','running')) AND "
            "(started_at IS NULL OR started_at >= queued_at) AND "
            "(finished_at IS NULL OR finished_at >= started_at)",
            name="ck_listing_attempts_times",
        ),
        CheckConstraint(
            "(error_code IS NOT NULL) = (status = 'failed') AND "
            "(error_message IS NOT NULL) = (status = 'failed') AND "
            "error_code ~ '[^[:space:]]' AND error_message ~ '[^[:space:]]'",
            name="ck_listing_attempts_error",
        ),
        Index(
            "ix_listing_attempts_running",
            "started_at",
            postgresql_where=text("status = 'running'"),
        ),
    )

    task_id: uuid.UUID = Field(
        primary_key=True, foreign_key="listing_tasks.id", ondelete="RESTRICT"
    )
    attempt_no: int = Field(primary_key=True)
    started_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))
    finished_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))
    error_code: str | None = Field(default=None, max_length=64)
    error_message: str | None = Field(default=None, max_length=500)


class RpaToken(SQLModel, table=True):
    __tablename__ = "rpa_tokens"
    __table_args__ = (
        UniqueConstraint("token_id", name="uq_rpa_tokens_token_id"),
        UniqueConstraint("token_hash", name="uq_rpa_tokens_hash"),
        CheckConstraint(
            """scopes IN ('["pull"]'::jsonb, '["callback"]'::jsonb,
               '["pull","callback"]'::jsonb, '["callback","pull"]'::jsonb)""",
            name="ck_rpa_tokens_scopes",
        ),
    )
    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    token_id: str = Field(max_length=64)
    token_hash: str = Field(max_length=128)
    scopes: list[str] = Field(
        default_factory=lambda: ["pull", "callback"], sa_type=JSONB()
    )
    active: bool = True
    expires_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))
    created_by: uuid.UUID | None = Field(
        default=None, foreign_key="user.id", ondelete="SET NULL"
    )
    created_at: datetime = Field(
        default_factory=get_datetime_utc, sa_type=DateTime(timezone=True)
    )
    last_used_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))


class RpaRequestNonce(SQLModel, table=True):
    __tablename__ = "rpa_request_nonces"
    __table_args__ = (Index("ix_rpa_request_nonces_expiry", "expires_at"),)
    rpa_token_id: uuid.UUID = Field(
        primary_key=True, foreign_key="rpa_tokens.id", ondelete="CASCADE"
    )
    nonce: str = Field(primary_key=True, max_length=128)
    seen_at: datetime = Field(sa_type=DateTime(timezone=True))
    expires_at: datetime = Field(sa_type=DateTime(timezone=True))


class RpaAttemptFields(SQLModel):
    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    attempt_no: int = Field(default=1, sa_column_kwargs={"server_default": "1"})
    provider: str = Field(max_length=16)
    status: str = Field(
        default="queued", max_length=16, sa_column_kwargs={"server_default": "queued"}
    )
    dispatched_at: datetime | None = Field(
        default=None, sa_type=DateTime(timezone=True)
    )
    started_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))
    finished_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))
    duration_ms: int | None = Field(default=None, sa_type=BigInteger())
    result: dict[str, Any] | None = Field(
        default=None, sa_type=JSONB(none_as_null=True)
    )
    error_code: str | None = Field(default=None, max_length=64)
    error_detail: str | None = Field(default=None, max_length=1000)
    export_file_path: str | None = Field(default=None, max_length=2048)


def _rpa_constraints(table: str) -> tuple[CheckConstraint, ...]:
    return (
        CheckConstraint("provider IN ('mock','yingdao')", name=f"ck_{table}_provider"),
        CheckConstraint("attempt_no >= 1", name=f"ck_{table}_attempt"),
        CheckConstraint(
            "status IN ('queued','dispatched','running','succeeded','failed')",
            name=f"ck_{table}_status",
        ),
        CheckConstraint(
            "(dispatched_at IS NULL) = (status = 'queued') AND "
            "(started_at IS NULL) = (status IN ('queued','dispatched')) AND "
            "(finished_at IS NOT NULL) = (status IN ('succeeded','failed')) AND "
            "(duration_ms IS NOT NULL) = (finished_at IS NOT NULL) AND "
            "started_at >= dispatched_at AND finished_at >= started_at AND duration_ms >= 0",
            name=f"ck_{table}_times",
        ),
        CheckConstraint(
            "(error_code IS NOT NULL) = (status = 'failed') AND "
            "(error_detail IS NOT NULL) = (status = 'failed') AND "
            "error_code ~ '[^[:space:]]' AND error_detail ~ '[^[:space:]]'",
            name=f"ck_{table}_error",
        ),
        CheckConstraint(
            "export_file_path IS NULL OR (status = 'succeeded' AND "
            "export_file_path ~ '^([A-Za-z0-9_-]+/)*[A-Za-z0-9_-]+[.](csv|xlsx)$')",
            name=f"ck_{table}_path",
        ),
    )


class RpaTask(RpaAttemptFields, table=True):
    __tablename__ = "rpa_tasks"
    __table_args__ = (
        *_rpa_constraints("rpa_tasks"),
        CheckConstraint(
            "scenario IN ('listing_form','report_export')", name="ck_rpa_tasks_scenario"
        ),
        CheckConstraint(
            "max_retries BETWEEN 0 AND 10 AND attempt_no <= max_retries + 1",
            name="ck_rpa_tasks_retries",
        ),
        CheckConstraint(
            "queued_at >= created_at AND dispatched_at >= queued_at",
            name="ck_rpa_tasks_queue",
        ),
        CheckConstraint(
            "(lease_until IS NOT NULL) = (status IN ('dispatched','running')) AND "
            "lease_until >= dispatched_at AND last_heartbeat_at >= dispatched_at",
            name="ck_rpa_tasks_lease",
        ),
        CheckConstraint(
            "(export_file_path IS NOT NULL) = (scenario='report_export' AND status='succeeded')",
            name="ck_rpa_tasks_export",
        ),
        CheckConstraint(
            "jsonb_typeof(payload)='object' AND payload_hash ~ '^[0-9a-f]{64}$'",
            name="ck_rpa_tasks_payload",
        ),
        CheckConstraint(
            "status <> 'succeeded' OR scenario <> 'listing_form' OR "
            "(result IS NOT NULL AND jsonb_typeof(result)='object' AND "
            "(result ? 'submitted_count' OR result ? 'products'))",
            name="ck_rpa_tasks_submission",
        ),
        Index("ix_rpa_tasks_queue", "status", "queued_at", "id"),
        Index("ix_rpa_tasks_lease", "status", "lease_until", "id"),
        Index("ix_rpa_tasks_requester", "requested_by", desc("created_at"), desc("id")),
        Index("ix_rpa_tasks_created", desc("created_at"), desc("id")),
        Index("uq_rpa_tasks_request", "requested_by", "idempotency_key", unique=True),
    )
    scenario: str = Field(max_length=32)
    payload: dict[str, Any] = Field(sa_type=JSONB())
    payload_hash: str = Field(max_length=64)
    request_hash: str = Field(max_length=64)
    requested_by: uuid.UUID | None = Field(
        default=None, foreign_key="user.id", ondelete="SET NULL"
    )
    idempotency_key: uuid.UUID
    max_retries: int = Field(default=2, sa_column_kwargs={"server_default": "2"})
    created_at: datetime = Field(
        default_factory=get_datetime_utc, sa_type=DateTime(timezone=True)
    )
    queued_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))
    last_heartbeat_at: datetime | None = Field(
        default=None, sa_type=DateTime(timezone=True)
    )
    lease_until: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))
    next_retry_at: datetime | None = Field(
        default=None, sa_type=DateTime(timezone=True)
    )


class RpaExecutionLog(RpaAttemptFields, table=True):
    __tablename__ = "rpa_execution_logs"
    __table_args__ = (
        *_rpa_constraints("rpa_execution_logs"),
        UniqueConstraint("task_id", "attempt_no", name="uq_rpa_execution_logs_attempt"),
        Index("ix_rpa_execution_logs_task", "task_id", desc("attempt_no")),
        Index("ix_rpa_execution_logs_status", "status", "started_at"),
        Index(
            "uq_rpa_execution_logs_callback",
            "callback_id",
            unique=True,
            postgresql_where=text("callback_id IS NOT NULL"),
        ),
    )
    task_id: uuid.UUID = Field(foreign_key="rpa_tasks.id", ondelete="RESTRICT")
    executor_id: str | None = Field(default=None, max_length=128)
    device_id: str | None = Field(default=None, max_length=128)
    callback_id: uuid.UUID | None = None


class RpaCallback(SQLModel, table=True):
    """Deduplicate both running and terminal receipts, including across attempts."""

    __tablename__ = "rpa_callbacks"
    __table_args__ = (
        ForeignKeyConstraint(
            ["task_id", "attempt_no"],
            ["rpa_execution_logs.task_id", "rpa_execution_logs.attempt_no"],
            ondelete="RESTRICT",
        ),
    )
    callback_id: uuid.UUID = Field(primary_key=True)
    task_id: uuid.UUID
    attempt_no: int
    request_hash: str = Field(max_length=64)
    response: dict[str, Any] = Field(sa_type=JSONB())


class Order(SQLModel, table=True):
    __tablename__ = "orders"
    __table_args__ = (
        UniqueConstraint("order_no", name="uq_orders_no"),
        CheckConstraint(
            "(source = 'manual' AND external_order_id IS NULL) OR "
            "(source = 'external_sync' AND external_order_id IS NOT NULL AND "
            "external_order_id ~ '[^[:space:]]')",
            name="ck_orders_source",
        ),
        CheckConstraint(
            "status IN ('pending','paid','shipped','completed','canceled')",
            name="ck_orders_status",
        ),
        CheckConstraint(
            "total_amount >= 0 AND total_amount <> 'NaN'::numeric",
            name="ck_orders_amount",
        ),
        CheckConstraint("version >= 1", name="ck_orders_version"),
        CheckConstraint(
            "updated_at >= created_at AND "
            "(status = 'canceled' OR (paid_at IS NOT NULL) = (status <> 'pending')) AND "
            "(shipped_at IS NOT NULL) = (status IN ('shipped','completed')) AND "
            "(completed_at IS NOT NULL) = (status = 'completed') AND "
            "(canceled_at IS NOT NULL) = (status = 'canceled') AND "
            "paid_at BETWEEN created_at AND updated_at AND shipped_at BETWEEN paid_at AND updated_at AND "
            "completed_at BETWEEN shipped_at AND updated_at AND canceled_at BETWEEN coalesce(paid_at,created_at) AND updated_at",
            name="ck_orders_times",
        ),
        Index(
            "uq_orders_external",
            "source",
            "external_order_id",
            unique=True,
            postgresql_where=text("source='external_sync'"),
        ),
        Index("uq_orders_request", "requested_by", "idempotency_key", unique=True),
        Index("uq_orders_key", "idempotency_key", unique=True),
        Index("ix_orders_created", desc("created_at"), desc("id")),
        Index("ix_orders_status", "status", desc("created_at"), desc("id")),
        Index("ix_orders_requester", "requested_by", desc("created_at"), desc("id")),
    )
    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    order_no: str = Field(max_length=32)
    source: str = Field(max_length=16)
    external_order_id: str | None = Field(default=None, max_length=128)
    status: str = Field(
        default="pending", max_length=16, sa_column_kwargs={"server_default": "pending"}
    )
    total_amount: Decimal = Field(sa_type=Numeric(12, 2))
    requested_by: uuid.UUID | None = Field(
        default=None, foreign_key="user.id", ondelete="SET NULL"
    )
    idempotency_key: uuid.UUID
    version: int = Field(
        default=1, sa_type=BigInteger(), sa_column_kwargs={"server_default": "1"}
    )
    created_at: datetime = Field(
        default_factory=get_datetime_utc, sa_type=DateTime(timezone=True)
    )
    updated_at: datetime = Field(
        default_factory=get_datetime_utc, sa_type=DateTime(timezone=True)
    )
    paid_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))
    shipped_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))
    completed_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))
    canceled_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))


class OrderReplay(SQLModel, table=True):
    """Additional keys used when the same external order is delivered again."""

    __tablename__ = "order_replays"

    idempotency_key: uuid.UUID = Field(primary_key=True)
    order_id: uuid.UUID = Field(foreign_key="orders.id", ondelete="RESTRICT")


class OrderItem(SQLModel, table=True):
    __tablename__ = "order_items"
    __table_args__ = (
        UniqueConstraint("order_id", "product_id", name="uq_order_items_product"),
        CheckConstraint("product_id = product_ref", name="ck_order_items_product"),
        CheckConstraint("quantity > 0", name="ck_order_items_quantity"),
        CheckConstraint(
            "unit_price >= 0 AND unit_price <> 'NaN'::numeric AND line_total = unit_price * quantity",
            name="ck_order_items_amount",
        ),
        Index("ix_order_items_product", "product_id"),
    )
    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    order_id: uuid.UUID = Field(foreign_key="orders.id", ondelete="RESTRICT")
    product_id: uuid.UUID = Field(foreign_key="products.id", ondelete="RESTRICT")
    product_ref: uuid.UUID
    product_name_snapshot: str = Field(max_length=255)
    unit_price: Decimal = Field(sa_type=Numeric(12, 2))
    line_total: Decimal = Field(sa_type=Numeric(12, 2))
    quantity: int
    created_at: datetime = Field(
        default_factory=get_datetime_utc, sa_type=DateTime(timezone=True)
    )


class InventoryLog(SQLModel, table=True):
    __tablename__ = "inventory_logs"
    __table_args__ = (
        CheckConstraint(
            "product_id IS NULL OR product_id = product_ref",
            name="ck_inventory_logs_product",
        ),
        CheckConstraint(
            "kind IN ('inbound','count_adjustment','order_created','order_canceled')",
            name="ck_inventory_logs_kind",
        ),
        CheckConstraint(
            "(order_id IS NOT NULL) = (kind IN ('order_created','order_canceled')) AND "
            "(order_id IS NULL OR operation_key = order_id)",
            name="ck_inventory_logs_order",
        ),
        CheckConstraint(
            "quantity_before >= 0 AND quantity_after >= 0 AND quantity_after = quantity_before::bigint + delta AND delta <> 0 AND "
            "(kind = 'count_adjustment' OR (delta < 0) = (kind = 'order_created'))",
            name="ck_inventory_logs_delta",
        ),
        UniqueConstraint(
            "order_id", "product_ref", "kind", name="uq_inventory_logs_order"
        ),
        Index(
            "uq_inventory_logs_manual",
            "kind",
            "operation_key",
            "product_ref",
            unique=True,
            postgresql_where=text("kind IN ('inbound','count_adjustment')"),
        ),
        Index(
            "ix_inventory_logs_product", "product_ref", desc("created_at"), desc("id")
        ),
        Index("ix_inventory_logs_order", "order_id", "created_at", "id"),
    )
    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    product_ref: uuid.UUID
    product_id: uuid.UUID | None = Field(
        default=None, foreign_key="products.id", ondelete="SET NULL"
    )
    order_id: uuid.UUID | None = Field(
        default=None, foreign_key="orders.id", ondelete="SET NULL"
    )
    kind: str = Field(max_length=24)
    delta: int
    quantity_before: int
    quantity_after: int
    operation_key: uuid.UUID
    note: str | None = Field(default=None, max_length=500)
    actor_id: uuid.UUID | None = Field(
        default=None, foreign_key="user.id", ondelete="SET NULL"
    )
    created_at: datetime = Field(
        default_factory=get_datetime_utc, sa_type=DateTime(timezone=True)
    )


class InventoryOperation(SQLModel, table=True):
    """Preserve the first response even for a count that did not change stock."""

    __tablename__ = "inventory_operations"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('inbound','count_adjustment')",
            name="ck_inventory_operations_kind",
        ),
    )
    kind: str = Field(primary_key=True, max_length=24)
    operation_key: uuid.UUID = Field(primary_key=True)
    product_ref: uuid.UUID = Field(primary_key=True)
    request_hash: str = Field(max_length=64)
    response: dict[str, Any] = Field(sa_type=JSONB())


class InventoryAlert(SQLModel, table=True):
    __tablename__ = "inventory_alerts"
    __table_args__ = (
        CheckConstraint(
            "product_id IS NULL OR product_id = product_ref",
            name="ck_inventory_alerts_product",
        ),
        CheckConstraint(
            "stock_at_trigger >= 0 AND threshold > stock_at_trigger",
            name="ck_inventory_alerts_stock",
        ),
        CheckConstraint(
            "(status = 'open' AND acknowledged_at IS NULL AND acknowledged_by IS NULL AND resolved_at IS NULL) OR "
            "(status = 'acknowledged' AND acknowledged_at IS NOT NULL AND resolved_at IS NULL) OR "
            "(status = 'resolved' AND resolved_at IS NOT NULL AND (acknowledged_at IS NOT NULL OR acknowledged_by IS NULL))",
            name="ck_inventory_alerts_status",
        ),
        CheckConstraint(
            "acknowledged_at >= triggered_at AND resolved_at >= coalesce(acknowledged_at,triggered_at)",
            name="ck_inventory_alerts_times",
        ),
        Index(
            "ix_inventory_alerts_product",
            "product_ref",
            desc("triggered_at"),
            desc("id"),
        ),
        Index(
            "uq_inventory_alerts_active",
            "product_ref",
            unique=True,
            postgresql_where=text("status IN ('open','acknowledged')"),
        ),
    )
    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    product_ref: uuid.UUID
    product_id: uuid.UUID | None = Field(
        default=None, foreign_key="products.id", ondelete="SET NULL"
    )
    threshold: int
    stock_at_trigger: int
    status: str = Field(
        default="open", max_length=16, sa_column_kwargs={"server_default": "open"}
    )
    triggered_at: datetime = Field(
        default_factory=get_datetime_utc, sa_type=DateTime(timezone=True)
    )
    acknowledged_at: datetime | None = Field(
        default=None, sa_type=DateTime(timezone=True)
    )
    resolved_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))
    acknowledged_by: uuid.UUID | None = Field(
        default=None, foreign_key="user.id", ondelete="SET NULL"
    )
    created_at: datetime = Field(
        default_factory=get_datetime_utc, sa_type=DateTime(timezone=True)
    )


class SupportRecord(SQLModel):
    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    created_at: datetime = Field(
        default_factory=get_datetime_utc, sa_type=DateTime(timezone=True)
    )
    updated_at: datetime = Field(
        default=None, nullable=False, sa_type=DateTime(timezone=True)
    )

    def model_post_init(self, context: Any) -> None:
        if self.updated_at is None:
            self.__dict__["updated_at"] = self.created_at


class KBDocument(SupportRecord, table=True):
    __tablename__ = "kb_documents"
    __table_args__ = (
        UniqueConstraint("id", "version", name="uq_kb_documents_version"),
        CheckConstraint("kind IN ('policy', 'faq')", name="ck_kb_documents_kind"),
        CheckConstraint("version > 0", name="ck_kb_documents_version"),
        CheckConstraint(
            "title ~ '[^[:space:]]' AND strpos(title, chr(13)) = 0",
            name="ck_kb_documents_title",
        ),
        CheckConstraint(
            "char_length(body) BETWEEN 1 AND 20000 AND body ~ '[^[:space:]]' "
            "AND strpos(body, chr(13)) = 0",
            name="ck_kb_documents_body",
        ),
        CheckConstraint("updated_at >= created_at", name="ck_kb_documents_times"),
        Index("ix_kb_documents_updated", desc("updated_at"), desc("id")),
    )

    kind: str = Field(max_length=16)
    title: str = Field(max_length=200)
    body: str = Field(sa_type=Text())
    version: int = Field(
        default=1, sa_type=BigInteger(), sa_column_kwargs={"server_default": "1"}
    )
    created_by: uuid.UUID | None = Field(
        default=None, foreign_key="user.id", ondelete="SET NULL"
    )
    updated_by: uuid.UUID | None = Field(
        default=None, foreign_key="user.id", ondelete="SET NULL"
    )


class KBChunk(SQLModel, table=True):
    __tablename__ = "kb_chunks"
    __table_args__ = (
        ForeignKeyConstraint(
            ["document_id", "document_version"],
            ["kb_documents.id", "kb_documents.version"],
            name="fk_kb_chunks_document",
            ondelete="CASCADE",
        ),
        UniqueConstraint("document_id", "chunk_no", name="uq_kb_chunks_number"),
        CheckConstraint("chunk_no >= 0", name="ck_kb_chunks_number"),
        CheckConstraint(
            "start_char >= 0 AND end_char <= 20000 "
            "AND end_char - start_char BETWEEN 1 AND 400 "
            "AND char_length(content) = end_char - start_char",
            name="ck_kb_chunks_span",
        ),
        CheckConstraint(
            "array_position(terms, NULL) IS NULL AND array_position(terms, '') IS NULL",
            name="ck_kb_chunks_terms",
        ),
        Index("ix_kb_chunks_terms", "terms", postgresql_using="gin"),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    document_id: uuid.UUID
    document_version: int = Field(sa_type=BigInteger())
    chunk_no: int
    start_char: int
    end_char: int
    content: str = Field(sa_type=Text())
    terms: list[str] = Field(sa_type=ARRAY(Text()))


class SupportSession(SupportRecord, table=True):
    __tablename__ = "support_sessions"
    __table_args__ = (
        CheckConstraint("title ~ '[^[:space:]]'", name="ck_support_sessions_title"),
        CheckConstraint("last_turn >= 0", name="ck_support_sessions_turn"),
        CheckConstraint("updated_at >= created_at", name="ck_support_sessions_times"),
        Index("ix_support_sessions_owner", "owner_id", desc("updated_at"), desc("id")),
    )

    owner_id: uuid.UUID | None = Field(
        default=None, foreign_key="user.id", ondelete="SET NULL"
    )
    title: str = Field(max_length=100)
    last_turn: int = Field(
        default=0, sa_type=BigInteger(), sa_column_kwargs={"server_default": "0"}
    )


class SupportMessage(SQLModel, table=True):
    __tablename__ = "support_messages"
    __table_args__ = (
        UniqueConstraint(
            "session_id", "turn_no", "role", name="uq_support_messages_turn"
        ),
        UniqueConstraint(
            "session_id", "request_id", "role", name="uq_support_messages_request"
        ),
        CheckConstraint("turn_no > 0", name="ck_support_messages_turn"),
        CheckConstraint(
            "content ~ '[^[:space:]]' AND char_length(content) <= "
            "CASE WHEN role = 'user' THEN 1000 ELSE 3000 END",
            name="ck_support_messages_content",
        ),
        CheckConstraint(
            "jsonb_typeof(citations) = 'array' AND ("
            "(role = 'user' AND provider IS NULL AND outcome IS NULL AND citations = '[]'::jsonb) OR "
            "(role = 'assistant' AND product_id IS NULL AND provider IS NOT NULL "
            "AND provider IN ('mock', 'openai') AND outcome IS NOT NULL AND ("
            "(outcome = 'answered' AND jsonb_array_length(citations) BETWEEN 1 AND 5) OR "
            "(outcome = 'handoff' AND content = '知识库未覆盖，建议转人工客服' AND citations = '[]'::jsonb))))",
            name="ck_support_messages_payload",
        ),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    session_id: uuid.UUID = Field(
        foreign_key="support_sessions.id", ondelete="RESTRICT"
    )
    turn_no: int = Field(sa_type=BigInteger())
    request_id: uuid.UUID
    role: str = Field(max_length=16)
    content: str = Field(sa_type=Text())
    product_id: uuid.UUID | None = None
    provider: str | None = Field(default=None, max_length=16)
    outcome: str | None = Field(default=None, max_length=16)
    citations: list[dict[str, Any]] = Field(
        default_factory=list,
        sa_type=JSONB(),
        sa_column_kwargs={"server_default": text("'[]'::jsonb")},
    )
    created_at: datetime = Field(
        default_factory=get_datetime_utc, sa_type=DateTime(timezone=True)
    )


# Generic message
class Message(SQLModel):
    message: str


# JSON payload containing access token
class Token(SQLModel):
    access_token: str
    token_type: str = "bearer"


# Contents of JWT token
class TokenPayload(SQLModel):
    sub: uuid.UUID


class NewPassword(SQLModel):
    model_config = REQUEST_CONFIG

    token: str
    new_password: str = Field(min_length=8, max_length=128)
