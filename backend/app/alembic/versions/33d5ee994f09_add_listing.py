"""add listing

Revision ID: 33d5ee994f09
Revises: b6e22dc37710
Create Date: 2026-12-20 07:58:25.003987

"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = "33d5ee994f09"
down_revision = "b6e22dc37710"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "listing_tasks",
        sa.Column("requested_by", sa.Uuid(), nullable=True),
        sa.Column("queued_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "status", sa.String(length=16), server_default="queued", nullable=False
        ),
        sa.Column(
            "outcome_unknown", sa.Boolean(), server_default="false", nullable=False
        ),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("batch_id", sa.Uuid(), nullable=False),
        sa.Column("product_id", sa.Uuid(), nullable=True),
        sa.Column("product_ref", sa.Uuid(), nullable=False),
        sa.Column("approved_version", sa.BigInteger(), nullable=False),
        sa.Column("platform", sa.String(length=32), nullable=False),
        sa.Column(
            "provider", sa.String(length=16), server_default="mock", nullable=False
        ),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("attempt_no", sa.Integer(), server_default="1", nullable=False),
        sa.Column("external_product_id", sa.String(length=128), nullable=True),
        sa.Column("external_url", sa.String(length=2048), nullable=True),
        sa.CheckConstraint(
            "(external_product_id IS NOT NULL) = (status = 'succeeded') AND "
            "(external_url IS NOT NULL) = (status = 'succeeded') AND "
            "external_product_id ~ '[^[:space:]]' AND "
            "external_url ~* '^https://[^/[:space:]?#]+[^[:space:]]*$'",
            name="ck_listing_tasks_result",
        ),
        sa.CheckConstraint(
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
        sa.CheckConstraint(
            "NOT outcome_unknown OR status = 'failed'", name="ck_listing_tasks_outcome"
        ),
        sa.CheckConstraint(
            "platform IN ('taobao', 'pinduoduo', 'jd', '1688')",
            name="ck_listing_tasks_platform",
        ),
        sa.CheckConstraint(
            "product_id IS NOT NULL OR NOT (status IN ('queued','running') OR outcome_unknown)",
            name="ck_listing_tasks_active",
        ),
        sa.CheckConstraint(
            "provider IN ('mock','real')", name="ck_listing_tasks_provider"
        ),
        sa.CheckConstraint(
            "status IN ('queued','running','succeeded','failed')",
            name="ck_listing_tasks_status",
        ),
        sa.CheckConstraint("approved_version >= 1", name="ck_listing_tasks_version"),
        sa.CheckConstraint("attempt_no >= 1", name="ck_listing_tasks_attempt"),
        sa.CheckConstraint(
            "product_id IS NULL OR product_id = product_ref",
            name="ck_listing_tasks_product",
        ),
        sa.CheckConstraint("queued_at >= created_at", name="ck_listing_tasks_times"),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["requested_by"], ["user.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("batch_id", "product_ref", name="uq_listing_tasks_batch"),
        sa.UniqueConstraint(
            "product_ref",
            "approved_version",
            "platform",
            name="uq_listing_tasks_version",
        ),
    )
    op.create_index(
        "ix_listing_tasks_created",
        "listing_tasks",
        [sa.literal_column("created_at DESC"), sa.literal_column("id DESC")],
        unique=False,
    )
    op.create_index(
        "ix_listing_tasks_product",
        "listing_tasks",
        [
            "product_ref",
            sa.literal_column("created_at DESC"),
            sa.literal_column("id DESC"),
        ],
        unique=False,
    )
    op.create_index(
        "ix_listing_tasks_queued",
        "listing_tasks",
        ["queued_at", "id"],
        unique=False,
        postgresql_where=sa.text("status = 'queued'"),
    )
    op.create_index(
        "uq_listing_tasks_active",
        "listing_tasks",
        ["product_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('queued','running') OR outcome_unknown"),
    )
    op.create_table(
        "listing_attempts",
        sa.Column("requested_by", sa.Uuid(), nullable=True),
        sa.Column("queued_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "status", sa.String(length=16), server_default="queued", nullable=False
        ),
        sa.Column(
            "outcome_unknown", sa.Boolean(), server_default="false", nullable=False
        ),
        sa.Column("task_id", sa.Uuid(), nullable=False),
        sa.Column("attempt_no", sa.Integer(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("error_message", sa.String(length=500), nullable=True),
        sa.CheckConstraint(
            "(error_code IS NOT NULL) = (status = 'failed') AND "
            "(error_message IS NOT NULL) = (status = 'failed') AND "
            "error_code ~ '[^[:space:]]' AND error_message ~ '[^[:space:]]'",
            name="ck_listing_attempts_error",
        ),
        sa.CheckConstraint(
            "(started_at IS NULL) = (status = 'queued') AND "
            "(finished_at IS NULL) = (status IN ('queued','running')) AND "
            "(started_at IS NULL OR started_at >= queued_at) AND "
            "(finished_at IS NULL OR finished_at >= started_at)",
            name="ck_listing_attempts_times",
        ),
        sa.CheckConstraint(
            "NOT outcome_unknown OR status = 'failed'",
            name="ck_listing_attempts_outcome",
        ),
        sa.CheckConstraint(
            "status IN ('queued','running','succeeded','failed')",
            name="ck_listing_attempts_status",
        ),
        sa.CheckConstraint("attempt_no >= 1", name="ck_listing_attempts_attempt"),
        sa.ForeignKeyConstraint(["requested_by"], ["user.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["task_id"], ["listing_tasks.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("task_id", "attempt_no"),
    )
    op.create_index(
        "ix_listing_attempts_running",
        "listing_attempts",
        ["started_at"],
        unique=False,
        postgresql_where=sa.text("status = 'running'"),
    )


def downgrade() -> None:
    op.execute("LOCK TABLE listing_tasks, listing_attempts IN ACCESS EXCLUSIVE MODE")
    # Older failed attempts may have been reconciled in a later attempt.
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM listing_tasks
                WHERE status IN ('queued', 'running') OR outcome_unknown
            ) THEN
                RAISE EXCEPTION 'Resolve pending or unknown listing tasks before downgrading';
            END IF;
        END $$;
    """)
    op.drop_table("listing_attempts")
    op.drop_table("listing_tasks")
