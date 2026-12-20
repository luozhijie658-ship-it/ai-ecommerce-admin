"""add orders and inventory

Revision ID: 4a76912d1202
Revises: ff925444a3fc
Create Date: 2026-12-20 22:04:14.823692

"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = "4a76912d1202"
down_revision = "ff925444a3fc"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "products",
        sa.Column("available_stock", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column(
        "products",
        sa.Column(
            "low_stock_threshold", sa.Integer(), server_default="0", nullable=False
        ),
    )
    op.add_column(
        "products",
        sa.Column(
            "stock_updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    op.execute("UPDATE products SET stock_updated_at = updated_at")
    op.create_check_constraint("ck_products_stock", "products", "available_stock >= 0")
    op.create_check_constraint(
        "ck_products_threshold", "products", "low_stock_threshold >= 0"
    )
    op.create_table(
        "inventory_operations",
        sa.Column("kind", sa.String(length=24), nullable=False),
        sa.Column("operation_key", sa.Uuid(), nullable=False),
        sa.Column("product_ref", sa.Uuid(), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column("response", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.CheckConstraint(
            "kind IN ('inbound','count_adjustment')",
            name="ck_inventory_operations_kind",
        ),
        sa.PrimaryKeyConstraint("kind", "operation_key", "product_ref"),
    )
    op.create_table(
        "inventory_alerts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("product_ref", sa.Uuid(), nullable=False),
        sa.Column("product_id", sa.Uuid(), nullable=True),
        sa.Column("threshold", sa.Integer(), nullable=False),
        sa.Column("stock_at_trigger", sa.Integer(), nullable=False),
        sa.Column(
            "status", sa.String(length=16), server_default="open", nullable=False
        ),
        sa.Column("triggered_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("acknowledged_by", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "(status = 'open' AND acknowledged_at IS NULL AND acknowledged_by IS NULL AND resolved_at IS NULL) OR (status = 'acknowledged' AND acknowledged_at IS NOT NULL AND resolved_at IS NULL) OR (status = 'resolved' AND resolved_at IS NOT NULL AND (acknowledged_at IS NOT NULL OR acknowledged_by IS NULL))",
            name="ck_inventory_alerts_status",
        ),
        sa.CheckConstraint(
            "acknowledged_at >= triggered_at AND resolved_at >= coalesce(acknowledged_at,triggered_at)",
            name="ck_inventory_alerts_times",
        ),
        sa.CheckConstraint(
            "product_id IS NULL OR product_id = product_ref",
            name="ck_inventory_alerts_product",
        ),
        sa.CheckConstraint(
            "stock_at_trigger >= 0 AND threshold > stock_at_trigger",
            name="ck_inventory_alerts_stock",
        ),
        sa.ForeignKeyConstraint(["acknowledged_by"], ["user.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_inventory_alerts_product",
        "inventory_alerts",
        [
            "product_ref",
            sa.literal_column("triggered_at DESC"),
            sa.literal_column("id DESC"),
        ],
        unique=False,
    )
    op.create_index(
        "uq_inventory_alerts_active",
        "inventory_alerts",
        ["product_ref"],
        unique=True,
        postgresql_where=sa.text("status IN ('open','acknowledged')"),
    )
    op.create_table(
        "orders",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("order_no", sa.String(length=32), nullable=False),
        sa.Column("source", sa.String(length=16), nullable=False),
        sa.Column("external_order_id", sa.String(length=128), nullable=True),
        sa.Column(
            "status", sa.String(length=16), server_default="pending", nullable=False
        ),
        sa.Column("total_amount", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("requested_by", sa.Uuid(), nullable=True),
        sa.Column("idempotency_key", sa.Uuid(), nullable=False),
        sa.Column("version", sa.BigInteger(), server_default="1", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("shipped_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("canceled_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "(source = 'manual' AND external_order_id IS NULL) OR (source = 'external_sync' AND external_order_id IS NOT NULL AND external_order_id ~ '[^[:space:]]')",
            name="ck_orders_source",
        ),
        sa.CheckConstraint(
            "status IN ('pending','paid','shipped','completed','canceled')",
            name="ck_orders_status",
        ),
        sa.CheckConstraint(
            "total_amount >= 0 AND total_amount <> 'NaN'::numeric",
            name="ck_orders_amount",
        ),
        sa.CheckConstraint(
            "updated_at >= created_at AND (status = 'canceled' OR (paid_at IS NOT NULL) = (status <> 'pending')) AND (shipped_at IS NOT NULL) = (status IN ('shipped','completed')) AND (completed_at IS NOT NULL) = (status = 'completed') AND (canceled_at IS NOT NULL) = (status = 'canceled') AND paid_at BETWEEN created_at AND updated_at AND shipped_at BETWEEN paid_at AND updated_at AND completed_at BETWEEN shipped_at AND updated_at AND canceled_at BETWEEN coalesce(paid_at,created_at) AND updated_at",
            name="ck_orders_times",
        ),
        sa.CheckConstraint("version >= 1", name="ck_orders_version"),
        sa.ForeignKeyConstraint(["requested_by"], ["user.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("order_no", name="uq_orders_no"),
    )
    op.create_index(
        "ix_orders_created",
        "orders",
        [sa.literal_column("created_at DESC"), sa.literal_column("id DESC")],
        unique=False,
    )
    op.create_index(
        "ix_orders_requester",
        "orders",
        [
            "requested_by",
            sa.literal_column("created_at DESC"),
            sa.literal_column("id DESC"),
        ],
        unique=False,
    )
    op.create_index(
        "ix_orders_status",
        "orders",
        ["status", sa.literal_column("created_at DESC"), sa.literal_column("id DESC")],
        unique=False,
    )
    op.create_index(
        "uq_orders_external",
        "orders",
        ["source", "external_order_id"],
        unique=True,
        postgresql_where=sa.text("source='external_sync'"),
    )
    op.create_index("uq_orders_key", "orders", ["idempotency_key"], unique=True)
    op.create_index(
        "uq_orders_request", "orders", ["requested_by", "idempotency_key"], unique=True
    )
    op.create_table(
        "inventory_logs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("product_ref", sa.Uuid(), nullable=False),
        sa.Column("product_id", sa.Uuid(), nullable=True),
        sa.Column("order_id", sa.Uuid(), nullable=True),
        sa.Column("kind", sa.String(length=24), nullable=False),
        sa.Column("delta", sa.Integer(), nullable=False),
        sa.Column("quantity_before", sa.Integer(), nullable=False),
        sa.Column("quantity_after", sa.Integer(), nullable=False),
        sa.Column("operation_key", sa.Uuid(), nullable=False),
        sa.Column("note", sa.String(length=500), nullable=True),
        sa.Column("actor_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "(order_id IS NOT NULL) = (kind IN ('order_created','order_canceled')) AND (order_id IS NULL OR operation_key = order_id)",
            name="ck_inventory_logs_order",
        ),
        sa.CheckConstraint(
            "kind IN ('inbound','count_adjustment','order_created','order_canceled')",
            name="ck_inventory_logs_kind",
        ),
        sa.CheckConstraint(
            "quantity_before >= 0 AND quantity_after >= 0 AND quantity_after = quantity_before::bigint + delta AND delta <> 0 AND (kind = 'count_adjustment' OR (delta < 0) = (kind = 'order_created'))",
            name="ck_inventory_logs_delta",
        ),
        sa.CheckConstraint(
            "product_id IS NULL OR product_id = product_ref",
            name="ck_inventory_logs_product",
        ),
        sa.ForeignKeyConstraint(["actor_id"], ["user.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["order_id"], ["orders.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "order_id", "product_ref", "kind", name="uq_inventory_logs_order"
        ),
    )
    op.create_index(
        "ix_inventory_logs_order",
        "inventory_logs",
        ["order_id", "created_at", "id"],
        unique=False,
    )
    op.create_index(
        "ix_inventory_logs_product",
        "inventory_logs",
        [
            "product_ref",
            sa.literal_column("created_at DESC"),
            sa.literal_column("id DESC"),
        ],
        unique=False,
    )
    op.create_index(
        "uq_inventory_logs_manual",
        "inventory_logs",
        ["kind", "operation_key", "product_ref"],
        unique=True,
        postgresql_where=sa.text("kind IN ('inbound','count_adjustment')"),
    )
    op.create_table(
        "order_items",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.Column("product_id", sa.Uuid(), nullable=False),
        sa.Column("product_ref", sa.Uuid(), nullable=False),
        sa.Column("product_name_snapshot", sa.String(length=255), nullable=False),
        sa.Column("unit_price", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("line_total", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "unit_price >= 0 AND unit_price <> 'NaN'::numeric AND line_total = unit_price * quantity",
            name="ck_order_items_amount",
        ),
        sa.CheckConstraint("product_id = product_ref", name="ck_order_items_product"),
        sa.CheckConstraint("quantity > 0", name="ck_order_items_quantity"),
        sa.ForeignKeyConstraint(["order_id"], ["orders.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("order_id", "product_id", name="uq_order_items_product"),
    )
    op.create_index(
        "ix_order_items_product", "order_items", ["product_id"], unique=False
    )

    op.create_table(
        "order_replays",
        sa.Column("idempotency_key", sa.Uuid(), nullable=False),
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(["order_id"], ["orders.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("idempotency_key"),
    )
    op.execute("""
        CREATE FUNCTION check_order_transition() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF NOT ((OLD.status = 'pending' AND NEW.status IN ('paid','canceled'))
                 OR (OLD.status = 'paid' AND NEW.status IN ('shipped','canceled'))
                 OR (OLD.status = 'shipped' AND NEW.status = 'completed'))
               OR NEW.version <> OLD.version + 1 THEN
                RAISE EXCEPTION 'Invalid order transition' USING ERRCODE='23514',
                    CONSTRAINT='ck_orders_transition';
            END IF;
            RETURN NEW;
        END $$;
    """)
    op.execute("""
        CREATE TRIGGER order_transition BEFORE UPDATE OF status ON orders
        FOR EACH ROW WHEN (OLD.status IS DISTINCT FROM NEW.status)
        EXECUTE FUNCTION check_order_transition()
    """)
    # A user or product may be removed. Only the FK's SET NULL may change the ledger.
    op.execute("""
        CREATE FUNCTION protect_inventory_history() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP='UPDATE' AND pg_trigger_depth() > 1
               AND (to_jsonb(OLD) - 'actor_id' - 'product_id') = (to_jsonb(NEW) - 'actor_id' - 'product_id')
               AND (NEW.actor_id IS NULL OR NEW.actor_id = OLD.actor_id)
               AND (NEW.product_id IS NULL OR NEW.product_id = OLD.product_id)
            THEN RETURN NEW;
            END IF;
            RAISE EXCEPTION 'Inventory logs are append only';
        END $$;
    """)
    op.execute("""
        CREATE TRIGGER immutable_inventory_logs BEFORE UPDATE OR DELETE
        ON inventory_logs FOR EACH ROW EXECUTE FUNCTION protect_inventory_history()
    """)
    # Require an actor at acknowledgment, while permitting ON DELETE SET NULL later.
    op.execute("""
        CREATE FUNCTION protect_alert_ack() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP='UPDATE' AND OLD.acknowledged_at IS NOT NULL THEN
                IF NEW.acknowledged_at IS DISTINCT FROM OLD.acknowledged_at
                   OR (NEW.acknowledged_by IS DISTINCT FROM OLD.acknowledged_by AND
                       (NEW.acknowledged_by IS NOT NULL OR pg_trigger_depth() = 1)) THEN
                    RAISE EXCEPTION 'Alert acknowledgment is immutable';
                END IF;
            ELSIF NEW.acknowledged_at IS NOT NULL AND NEW.acknowledged_by IS NULL THEN
                RAISE EXCEPTION 'Missing acknowledgment actor' USING ERRCODE='23514',
                    CONSTRAINT='ck_inventory_alerts_actor';
            END IF;
            IF TG_OP='UPDATE' AND OLD.status='resolved' AND (NEW.resolved_at IS DISTINCT FROM OLD.resolved_at
               OR NEW.acknowledged_at IS DISTINCT FROM OLD.acknowledged_at) THEN
                RAISE EXCEPTION 'Resolved alerts cannot be reopened';
            END IF;
            RETURN NEW;
        END $$;
    """)
    op.execute("""
        CREATE TRIGGER inventory_alert_ack BEFORE INSERT OR UPDATE
        ON inventory_alerts FOR EACH ROW EXECUTE FUNCTION protect_alert_ack()
    """)


def downgrade() -> None:
    op.execute(
        "LOCK TABLE products, orders, inventory_alerts, inventory_logs IN ACCESS EXCLUSIVE MODE"
    )
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM orders WHERE status IN ('pending','paid','shipped'))
               OR EXISTS (SELECT 1 FROM inventory_alerts WHERE status IN ('open','acknowledged'))
            THEN
                RAISE EXCEPTION 'Resolve unfinished orders and active inventory alerts before downgrading';
            END IF;
        END $$;
    """)
    op.drop_table("inventory_operations")
    op.drop_table("inventory_alerts")
    op.execute("DROP FUNCTION protect_alert_ack()")
    op.drop_table("inventory_logs")
    op.execute("DROP FUNCTION protect_inventory_history()")
    op.drop_table("order_replays")
    op.drop_table("order_items")
    op.drop_table("orders")
    op.execute("DROP FUNCTION check_order_transition()")
    op.drop_constraint("ck_products_threshold", "products", type_="check")
    op.drop_constraint("ck_products_stock", "products", type_="check")
    op.drop_column("products", "stock_updated_at")
    op.drop_column("products", "low_stock_threshold")
    op.drop_column("products", "available_stock")
