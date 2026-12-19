"""add selection

Revision ID: de35d9679019
Revises: e604155d1b6e
Create Date: 2026-12-20 05:09:34.477387

"""

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "de35d9679019"
down_revision = "e604155d1b6e"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "selection_tasks",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column(
            "provider", sa.String(length=16), server_default="mock", nullable=False
        ),
        sa.Column("category", sa.String(length=100), nullable=True),
        sa.Column("fetch_limit", sa.Integer(), server_default="20", nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("interval_minutes", sa.Integer(), nullable=True),
        sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "category ~ '[^[:space:]]'", name="ck_selection_tasks_category"
        ),
        sa.CheckConstraint("name ~ '[^[:space:]]'", name="ck_selection_tasks_name"),
        sa.CheckConstraint(
            "provider IN ('mock','real')", name="ck_selection_tasks_provider"
        ),
        sa.CheckConstraint(
            "(next_run_at IS NOT NULL) = (enabled AND interval_minutes IS NOT NULL)",
            name="ck_selection_tasks_schedule",
        ),
        sa.CheckConstraint(
            "fetch_limit BETWEEN 1 AND 100", name="ck_selection_tasks_limit"
        ),
        sa.CheckConstraint(
            "interval_minutes BETWEEN 1 AND 10080", name="ck_selection_tasks_interval"
        ),
        sa.CheckConstraint("updated_at >= created_at", name="ck_selection_tasks_times"),
        sa.ForeignKeyConstraint(["created_by"], ["user.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_selection_tasks_created",
        "selection_tasks",
        ["created_at", "id"],
        unique=False,
    )
    op.create_index(
        "ix_selection_tasks_due",
        "selection_tasks",
        ["next_run_at", "id"],
        unique=False,
        postgresql_where=sa.text("next_run_at IS NOT NULL"),
    )
    op.create_table(
        "selection_runs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("requested_by", sa.Uuid(), nullable=True),
        sa.Column("provider", sa.String(length=16), nullable=False),
        sa.Column(
            "status", sa.String(length=16), server_default="queued", nullable=False
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error", sa.String(length=500), nullable=True),
        sa.Column("task_id", sa.Uuid(), nullable=False),
        sa.Column("trigger", sa.String(length=16), nullable=False),
        sa.Column("scheduled_for", sa.DateTime(timezone=True), nullable=True),
        sa.Column("category", sa.String(length=100), nullable=True),
        sa.Column("fetch_limit", sa.Integer(), server_default="20", nullable=False),
        sa.Column("fetched_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("inserted_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("duplicate_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("invalid_count", sa.Integer(), server_default="0", nullable=False),
        sa.CheckConstraint(
            "(error IS NOT NULL) = (status IN ('failed','partial')) AND error ~ '[^[:space:]]'",
            name="ck_selection_runs_error",
        ),
        sa.CheckConstraint(
            "(started_at IS NULL) = (status = 'queued') AND (finished_at IS NULL) = (status IN ('queued','running')) AND (started_at IS NULL OR started_at >= created_at) AND (finished_at IS NULL OR finished_at >= started_at)",
            name="ck_selection_runs_times",
        ),
        sa.CheckConstraint(
            "(trigger = 'manual' AND scheduled_for IS NULL) OR (trigger = 'scheduled' AND scheduled_for IS NOT NULL AND scheduled_for <= created_at AND requested_by IS NULL)",
            name="ck_selection_runs_trigger",
        ),
        sa.CheckConstraint(
            "category ~ '[^[:space:]]'", name="ck_selection_runs_category"
        ),
        sa.CheckConstraint(
            "fetched_count BETWEEN 0 AND fetch_limit AND inserted_count >= 0 AND duplicate_count >= 0 AND invalid_count >= 0 AND inserted_count + duplicate_count + invalid_count <= fetched_count AND (status <> 'succeeded' OR (fetched_count = inserted_count + duplicate_count + invalid_count AND (fetched_count = 0 OR invalid_count < fetched_count))) AND (status <> 'failed' OR (inserted_count = 0 AND duplicate_count = 0))",
            name="ck_selection_runs_counts",
        ),
        sa.CheckConstraint(
            "provider IN ('mock','real')", name="ck_selection_runs_provider"
        ),
        sa.CheckConstraint(
            "status IN ('queued','running','succeeded','failed')",
            name="ck_selection_runs_status",
        ),
        sa.CheckConstraint(
            "fetch_limit BETWEEN 1 AND 100", name="ck_selection_runs_limit"
        ),
        sa.ForeignKeyConstraint(["requested_by"], ["user.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["task_id"], ["selection_tasks.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "task_id", "scheduled_for", name="uq_selection_runs_schedule"
        ),
    )
    op.create_index(
        "ix_selection_runs_created",
        "selection_runs",
        ["created_at", "id"],
        unique=False,
    )
    op.create_index(
        "ix_selection_runs_queued",
        "selection_runs",
        ["created_at", "id"],
        unique=False,
        postgresql_where=sa.text("status = 'queued'"),
    )
    op.create_index(
        "ix_selection_runs_running",
        "selection_runs",
        ["started_at"],
        unique=False,
        postgresql_where=sa.text("status = 'running'"),
    )
    op.create_index(
        "ix_selection_runs_task",
        "selection_runs",
        ["task_id", "created_at", "id"],
        unique=False,
    )
    op.create_index(
        "uq_selection_runs_active",
        "selection_runs",
        ["task_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('queued','running')"),
    )
    op.create_table(
        "selection_candidates",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("first_run_id", sa.Uuid(), nullable=False),
        sa.Column("source_platform", sa.String(length=100), nullable=False),
        sa.Column("external_id", sa.String(length=128), nullable=True),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("category", sa.String(length=100), nullable=False),
        sa.Column("image_url", sa.String(length=2048), nullable=True),
        sa.Column("cost_price", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("sale_price", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("imported_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("imported_by", sa.Uuid(), nullable=True),
        sa.Column("product_id", sa.Uuid(), nullable=True),
        sa.CheckConstraint(
            "cost_price >= 0 AND cost_price < 'Infinity' AND sale_price >= 0 AND sale_price < 'Infinity'",
            name="ck_selection_candidates_prices",
        ),
        sa.CheckConstraint(
            "external_id ~ '[^[:space:]]'", name="ck_selection_candidates_external"
        ),
        sa.CheckConstraint(
            "name ~ '[^[:space:]]' AND category ~ '[^[:space:]]'",
            name="ck_selection_candidates_labels",
        ),
        sa.CheckConstraint(
            "source_platform IN ('taobao', 'pinduoduo', 'jd', '1688')",
            name="ck_selection_candidates_platform",
        ),
        sa.CheckConstraint(
            "(imported_at IS NULL AND imported_by IS NULL AND product_id IS NULL) OR (imported_at IS NOT NULL AND imported_at >= created_at)",
            name="ck_selection_candidates_import",
        ),
        sa.ForeignKeyConstraint(
            ["first_run_id"], ["selection_runs.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(["imported_by"], ["user.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("product_id", name="uq_selection_candidates_product"),
    )
    op.create_index(
        "ix_selection_candidates_created",
        "selection_candidates",
        ["created_at", "id"],
        unique=False,
    )
    op.create_index(
        "ix_selection_candidates_first",
        "selection_candidates",
        ["first_run_id", "created_at", "id"],
        unique=False,
    )
    op.create_index(
        "ix_selection_candidates_pending",
        "selection_candidates",
        ["created_at", "id"],
        unique=False,
        postgresql_where=sa.text("imported_at IS NULL"),
    )
    op.create_table(
        "selection_candidate_keys",
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("key_a", sa.String(length=255), nullable=False),
        sa.Column("key_b", sa.String(length=128), nullable=False),
        sa.Column("candidate_id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "key_a ~ '[^[:space:]]' AND key_b ~ '[^[:space:]]'",
            name="ck_selection_keys_values",
        ),
        sa.CheckConstraint(
            "kind = 'title' OR (kind = 'external' AND key_a IN ('taobao', 'pinduoduo', 'jd', '1688'))",
            name="ck_selection_keys_kind",
        ),
        sa.ForeignKeyConstraint(
            ["candidate_id"], ["selection_candidates.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("kind", "key_a", "key_b"),
    )
    op.create_index(
        "ix_selection_keys_candidate",
        "selection_candidate_keys",
        ["candidate_id"],
        unique=False,
    )
    op.create_index(
        "ix_products_selection_lookup",
        "products",
        [
            sa.literal_column(
                "lower(btrim(regexp_replace(name, '[[:space:]]+', ' ', 'g')))"
            ),
            sa.literal_column(
                "lower(btrim(regexp_replace(category, '[[:space:]]+', ' ', 'g')))"
            ),
        ],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_products_selection_lookup", table_name="products")
    op.drop_table("selection_candidate_keys")
    op.drop_table("selection_candidates")
    op.drop_table("selection_runs")
    op.drop_table("selection_tasks")
