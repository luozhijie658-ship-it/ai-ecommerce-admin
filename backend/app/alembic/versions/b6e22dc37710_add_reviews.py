"""add reviews

Revision ID: b6e22dc37710
Revises: b268672fd01a
Create Date: 2026-12-20 07:57:54.568601

"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = "b6e22dc37710"
down_revision = "b268672fd01a"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "products",
        sa.Column("version", sa.BigInteger(), server_default="1", nullable=False),
    )
    op.create_check_constraint("ck_products_version", "products", "version >= 1")
    op.drop_constraint("ck_products_status", "products", type_="check")
    op.create_check_constraint(
        "ck_products_status",
        "products",
        "status IN ('pending_review', 'approved', 'rejected', 'listed', 'delisted')",
    )
    op.create_table(
        "review_queue",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("product_id", sa.Uuid(), nullable=False),
        sa.Column("product_version", sa.BigInteger(), nullable=False),
        sa.Column("submitted_by", sa.Uuid(), nullable=True),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("product_version >= 1", name="ck_review_queue_version"),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["submitted_by"], ["user.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("product_id", name="uq_review_queue_product"),
    )
    op.create_index(
        "ix_review_queue_submitted",
        "review_queue",
        ["submitted_at", "id"],
        unique=False,
    )
    op.create_table(
        "review_records",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("queue_id", sa.Uuid(), nullable=False),
        sa.Column("product_id", sa.Uuid(), nullable=True),
        sa.Column("product_ref", sa.Uuid(), nullable=False),
        sa.Column("product_version", sa.BigInteger(), nullable=False),
        sa.Column(
            "product_snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=False
        ),
        sa.Column("submitted_by", sa.Uuid(), nullable=True),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reviewed_by", sa.Uuid(), nullable=True),
        sa.Column("reviewer_ref", sa.Uuid(), nullable=False),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("decision", sa.String(length=16), nullable=False),
        sa.Column("comment", sa.String(length=500), nullable=True),
        sa.CheckConstraint(
            "(decision <> 'rejected' OR comment IS NOT NULL) AND comment <> '' AND comment !~ '^[[:space:]]|[[:space:]]$'",
            name="ck_review_records_comment",
        ),
        sa.CheckConstraint(
            "decision IN ('approved','rejected')", name="ck_review_records_decision"
        ),
        sa.CheckConstraint(
            "jsonb_typeof(product_snapshot) = 'object' AND product_snapshot ?& ARRAY['name','category','image_url','cost_price','sale_price','source_platform']",
            name="ck_review_records_snapshot",
        ),
        sa.CheckConstraint(
            "product_id IS NULL OR product_id = product_ref",
            name="ck_review_records_product",
        ),
        sa.CheckConstraint("product_version >= 1", name="ck_review_records_version"),
        sa.CheckConstraint(
            "reviewed_at >= submitted_at", name="ck_review_records_times"
        ),
        sa.CheckConstraint(
            "reviewed_by IS NULL OR reviewed_by = reviewer_ref",
            name="ck_review_records_reviewer",
        ),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["reviewed_by"], ["user.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["submitted_by"], ["user.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "product_ref", "product_version", name="uq_review_records_version"
        ),
        sa.UniqueConstraint("queue_id", name="uq_review_records_queue"),
    )
    op.create_index(
        "ix_review_records_product",
        "review_records",
        [
            "product_ref",
            sa.literal_column("reviewed_at DESC"),
            sa.literal_column("id DESC"),
        ],
        unique=False,
    )
    op.execute("""
        INSERT INTO review_queue (id, product_id, product_version, submitted_at)
        SELECT gen_random_uuid(), id, version, updated_at
        FROM products WHERE status = 'pending_review'
    """)
    # The unique FK prevents duplicate or orphan queue rows.
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM products p LEFT JOIN review_queue q ON q.product_id = p.id
                WHERE p.version <> 1
                   OR (p.status = 'pending_review') <> (q.id IS NOT NULL)
                   OR q.product_version <> p.version OR q.submitted_at <> p.updated_at
                   OR q.submitted_by IS NOT NULL
            ) THEN
                RAISE EXCEPTION 'Review queue backfill verification failed';
            END IF;
        END $$;
    """)


def downgrade() -> None:
    op.execute("LOCK TABLE products IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM products WHERE status = 'rejected') THEN
                RAISE EXCEPTION 'Resolve rejected products before downgrading reviews';
            END IF;
        END $$;
    """)
    op.drop_constraint("ck_products_status", "products", type_="check")
    op.create_check_constraint(
        "ck_products_status",
        "products",
        "status IN ('pending_review', 'approved', 'listed', 'delisted')",
    )
    op.drop_table("review_records")
    op.drop_table("review_queue")
    op.drop_column("products", "version")
