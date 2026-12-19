"""add price comparison

Revision ID: b268672fd01a
Revises: de35d9679019
Create Date: 2026-12-20 05:10:25.733518

"""

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "b268672fd01a"
down_revision = "de35d9679019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "comparison_targets",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("product_id", sa.Uuid(), nullable=False),
        sa.Column("platform", sa.String(length=32), nullable=False),
        sa.Column("external_sku", sa.String(length=128), nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "external_sku ~ '[^[:space:]]'", name="ck_comparison_targets_sku"
        ),
        sa.CheckConstraint(
            "platform IN ('taobao', 'pinduoduo', 'jd', '1688')",
            name="ck_comparison_targets_platform",
        ),
        sa.CheckConstraint(
            "updated_at >= created_at", name="ck_comparison_targets_times"
        ),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "product_id", "id", name="uq_comparison_targets_product_id"
        ),
        sa.UniqueConstraint(
            "product_id", "platform", "external_sku", name="uq_comparison_targets_sku"
        ),
    )
    op.create_index(
        "ix_comparison_targets_enabled",
        "comparison_targets",
        ["product_id", "enabled", "id"],
        unique=False,
    )
    op.create_table(
        "comparison_runs",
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
        sa.Column("product_id", sa.Uuid(), nullable=False),
        sa.Column(
            "sale_price_at_run", sa.Numeric(precision=12, scale=2), nullable=False
        ),
        sa.Column("target_count", sa.Integer(), nullable=False),
        sa.Column("quoted_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("failed_count", sa.Integer(), server_default="0", nullable=False),
        sa.CheckConstraint(
            "(error IS NOT NULL) = (status IN ('failed','partial')) AND error ~ '[^[:space:]]'",
            name="ck_comparison_runs_error",
        ),
        sa.CheckConstraint(
            "(started_at IS NULL) = (status = 'queued') AND (finished_at IS NULL) = (status IN ('queued','running')) AND (started_at IS NULL OR started_at >= created_at) AND (finished_at IS NULL OR finished_at >= started_at)",
            name="ck_comparison_runs_times",
        ),
        sa.CheckConstraint(
            "provider IN ('mock','real')", name="ck_comparison_runs_provider"
        ),
        sa.CheckConstraint(
            "sale_price_at_run >= 0 AND sale_price_at_run < 'Infinity'",
            name="ck_comparison_runs_price",
        ),
        sa.CheckConstraint(
            "status IN ('queued','running','succeeded','partial','failed')",
            name="ck_comparison_runs_status",
        ),
        sa.CheckConstraint(
            "target_count > 0 AND quoted_count >= 0 AND failed_count >= 0 AND ((status IN ('queued','running') AND quoted_count = 0 AND failed_count = 0) OR (quoted_count + failed_count = target_count AND ((status = 'succeeded' AND failed_count = 0) OR (status = 'partial' AND failed_count > 0 AND quoted_count > 0) OR (status = 'failed' AND quoted_count = 0))))",
            name="ck_comparison_runs_counts",
        ),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["requested_by"], ["user.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("product_id", "id", name="uq_comparison_runs_product_id"),
    )
    op.create_index(
        "ix_comparison_runs_latest",
        "comparison_runs",
        ["product_id", "provider", "created_at", "id"],
        unique=False,
    )
    op.create_index(
        "ix_comparison_runs_queued",
        "comparison_runs",
        ["created_at", "id"],
        unique=False,
        postgresql_where=sa.text("status = 'queued'"),
    )
    op.create_index(
        "ix_comparison_runs_running",
        "comparison_runs",
        ["started_at"],
        unique=False,
        postgresql_where=sa.text("status = 'running'"),
    )
    op.create_index(
        "uq_comparison_runs_active",
        "comparison_runs",
        ["product_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('queued','running')"),
    )
    op.create_table(
        "price_snapshots",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("product_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("target_id", sa.Uuid(), nullable=False),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("price", sa.Numeric(precision=12, scale=2), nullable=True),
        sa.Column("reference_price", sa.Numeric(precision=12, scale=2), nullable=True),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("error", sa.String(length=500), nullable=True),
        sa.CheckConstraint(
            "(state = 'failed' AND price IS NULL AND error IS NOT NULL AND error ~ '[^[:space:]]') OR (state IN ('ok','anomaly') AND price IS NOT NULL AND error IS NULL AND (state = 'ok' OR reference_price IS NOT NULL))",
            name="ck_price_snapshots_state",
        ),
        sa.CheckConstraint(
            "price > 0 AND price < 'Infinity'", name="ck_price_snapshots_price"
        ),
        sa.CheckConstraint(
            "reference_price > 0 AND reference_price < 'Infinity'",
            name="ck_price_snapshots_reference",
        ),
        sa.ForeignKeyConstraint(
            ["product_id", "run_id"],
            ["comparison_runs.product_id", "comparison_runs.id"],
            name="fk_price_snapshots_run",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["product_id", "target_id"],
            ["comparison_targets.product_id", "comparison_targets.id"],
            name="fk_price_snapshots_target",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "run_id", "target_id", name="uq_price_snapshots_run_target"
        ),
    )
    op.create_index(
        "ix_price_snapshots_product",
        "price_snapshots",
        [
            "product_id",
            sa.literal_column("checked_at DESC"),
            sa.literal_column("id DESC"),
        ],
        unique=False,
    )
    op.create_index(
        "ix_price_snapshots_target",
        "price_snapshots",
        [
            "target_id",
            sa.literal_column("checked_at DESC"),
            sa.literal_column("id DESC"),
        ],
        unique=False,
    )


def downgrade() -> None:
    op.drop_table("price_snapshots")
    op.drop_table("comparison_runs")
    op.drop_table("comparison_targets")
