"""create products

Revision ID: e604155d1b6e
Revises: bcc6a107aa29
Create Date: 2026-12-20 02:15:21.009311

"""

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "e604155d1b6e"
down_revision = "bcc6a107aa29"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "products",
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("category", sa.String(length=100), nullable=False),
        sa.Column("image_url", sa.String(length=2048), nullable=True),
        sa.Column("cost_price", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("sale_price", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("source_platform", sa.String(length=100), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "status",
            sa.String(length=16),
            server_default="pending_review",
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('pending_review', 'approved', 'listed', 'delisted')",
            name="ck_products_status",
        ),
        sa.CheckConstraint("cost_price >= 0", name="ck_products_cost_price"),
        sa.CheckConstraint("sale_price >= 0", name="ck_products_sale_price"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_products_category"), "products", ["category"], unique=False
    )
    op.create_index(
        "ix_products_created_at_id", "products", ["created_at", "id"], unique=False
    )
    op.create_index(
        op.f("ix_products_source_platform"),
        "products",
        ["source_platform"],
        unique=False,
    )
    op.create_index(op.f("ix_products_status"), "products", ["status"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_products_status"), table_name="products")
    op.drop_index(op.f("ix_products_source_platform"), table_name="products")
    op.drop_index("ix_products_created_at_id", table_name="products")
    op.drop_index(op.f("ix_products_category"), table_name="products")
    op.drop_table("products")
