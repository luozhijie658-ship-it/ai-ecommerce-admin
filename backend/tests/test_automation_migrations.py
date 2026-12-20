"""Exercise the two automation revisions on disposable PostgreSQL databases."""

from argparse import Namespace

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Connection, Engine, inspect
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app.models import (
    Item,
    Product,
    ProductStatus,
    SelectionCandidate,
    User,
    UserRole,
)
from tests.utils.utils import random_email, random_lower_string

PRODUCTS = "e604155d1b6e"
SELECTION = "de35d9679019"
COMPARISON = "b268672fd01a"
SELECTION_TABLES = {
    "selection_tasks",
    "selection_runs",
    "selection_candidates",
    "selection_candidate_keys",
}
COMPARISON_TABLES = {"comparison_targets", "comparison_runs", "price_snapshots"}
TASK = """INSERT INTO selection_tasks (id, name, created_by, created_at, updated_at)
    VALUES (gen_random_uuid(), 'Cups', (SELECT id FROM "user" WHERE role='admin'), now(), now())"""
SCHEDULED_RUN = """INSERT INTO selection_runs
    (id, task_id, trigger, provider, scheduled_for, created_at, started_at, finished_at,
     status, fetched_count, inserted_count)
    SELECT gen_random_uuid(), id, 'scheduled', provider, now(), now(), now(), now(), 'succeeded', 1, 1
    FROM selection_tasks"""


def test_round_trip_preserves_existing_and_imported_products(
    migration_engine: Engine,
) -> None:
    config = Config("alembic.ini")
    command.upgrade(config, PRODUCTS)
    baseline = set(inspect(migration_engine).get_table_names())
    with Session(migration_engine, expire_on_commit=False) as session:
        admin = User(
            email=random_email(),
            hashed_password=random_lower_string(),
            role=UserRole.ADMIN,
        )
        operator = User(email=random_email(), hashed_password=random_lower_string())
        item = Item(title="Keep", owner_id=operator.id)
        session.add_all([admin, operator, item])
        # These historical schemas predate products.version and review_queue.
        product_id = (
            session.connection()
            .exec_driver_sql("""
            INSERT INTO products
                (id, name, category, cost_price, sale_price, source_platform, status, created_at, updated_at)
            VALUES (gen_random_uuid(), 'Book', 'Books', 5, 8, 'jd', 'listed', now(), now())
            RETURNING id
        """)
            .scalar_one()
        )
        session.commit()

    command.upgrade(config, SELECTION)
    assert (
        set(inspect(migration_engine).get_table_names()) == baseline | SELECTION_TABLES
    )
    with migration_engine.begin() as conn:
        conn.exec_driver_sql(TASK)
        conn.exec_driver_sql(SCHEDULED_RUN)
        conn.exec_driver_sql("""INSERT INTO selection_candidates
            (id, first_run_id, name, category, source_platform, cost_price, sale_price, created_at)
            SELECT gen_random_uuid(), id, 'Cup', 'Cups', '1688', 12.50, 29.90, now() FROM selection_runs""")
        title = """INSERT INTO selection_candidate_keys
            (kind, key_a, key_b, candidate_id) SELECT 'title','cup','cups',id FROM selection_candidates"""
        conn.exec_driver_sql(title)
        _reject(conn, "selection_candidate_keys_pkey", title)
        _check_updates(
            conn,
            "selection_candidates",
            prices="cost_price=-1",
            external="external_id=' '",
        )
        imported_id = conn.exec_driver_sql(
            """
            WITH imported AS (
                INSERT INTO products
                    (id, name, category, cost_price, sale_price, source_platform, created_at, updated_at)
                SELECT gen_random_uuid(), name, category, cost_price, sale_price, source_platform, now(), now()
                FROM selection_candidates RETURNING id
            )
            UPDATE selection_candidates
            SET product_id = imported.id, imported_at = now(), imported_by = %s
            FROM imported RETURNING product_id
        """,
            (operator.id,),
        ).scalar_one()

    command.upgrade(config, COMPARISON)
    assert (
        set(inspect(migration_engine).get_table_names())
        == baseline | SELECTION_TABLES | COMPARISON_TABLES
    )
    with migration_engine.begin() as conn:
        _reject(
            conn,
            "ck_selection_candidates_import",
            "UPDATE selection_candidates SET imported_at=NULL",
        )
        _reject(
            conn,
            "uq_selection_candidates_product",
            """INSERT INTO selection_candidates
            (id, first_run_id, name, category, source_platform, cost_price, sale_price, created_at, product_id, imported_at)
            SELECT gen_random_uuid(), first_run_id, 'Bowl', 'Bowls', 'jd', 5, 10, now(), product_id, now()
            FROM selection_candidates""",
        )
        _seed_comparison(conn)
        assert (
            conn.exec_driver_sql("SELECT count(*) FROM price_snapshots").scalar_one()
            == 2
        )

    command.downgrade(config, SELECTION)
    assert (
        set(inspect(migration_engine).get_table_names()) == baseline | SELECTION_TABLES
    )
    with Session(migration_engine) as session:
        assert session.exec(select(SelectionCandidate.product_id)).one() == imported_id

    command.downgrade(config, PRODUCTS)
    assert set(inspect(migration_engine).get_table_names()) == baseline
    assert "ix_products_selection_lookup" not in {
        i["name"] for i in inspect(migration_engine).get_indexes("products")
    }
    command.upgrade(config, "head")
    command.check(config)
    with Session(migration_engine) as session:
        assert {(u.id, u.role) for u in session.exec(select(User))} == {
            (admin.id, UserRole.ADMIN),
            (operator.id, UserRole.OPERATOR),
        }
        assert session.exec(select(Item.id, Item.owner_id)).one() == (
            item.id,
            operator.id,
        )
        assert {(p.id, p.name, p.status) for p in session.exec(select(Product))} == {
            (product_id, "Book", ProductStatus.LISTED),
            (imported_id, "Cup", ProductStatus.PENDING_REVIEW),
        }
        assert not session.exec(select(SelectionCandidate)).all()


def _reject(conn: Connection, constraint: str, sql: str) -> None:
    # Check the specific database rule; a different failure must not pass the test.
    with pytest.raises(IntegrityError) as failure, conn.begin_nested():
        conn.exec_driver_sql(sql)
    assert isinstance(failure.value.orig, psycopg.IntegrityError)
    assert failure.value.orig.diag.constraint_name == constraint


def _check_updates(conn: Connection, table: str, **changes: str) -> None:
    for rule, change in changes.items():
        _reject(conn, f"ck_{table}_{rule}", f"UPDATE {table} SET {change}")


def test_selection_constraints_and_active_queue(migration_engine: Engine) -> None:
    command.upgrade(Config("alembic.ini"), SELECTION)
    with migration_engine.begin() as conn:
        conn.exec_driver_sql(TASK)
        _check_updates(
            conn,
            "selection_tasks",
            schedule="interval_minutes=60",
            limit="fetch_limit=101",
            provider="provider='bad'",
        )
        conn.exec_driver_sql(SCHEDULED_RUN)
        _reject(conn, "uq_selection_runs_schedule", SCHEDULED_RUN)
        _check_updates(
            conn,
            "selection_runs",
            counts="fetched_count=2",
            trigger="trigger='manual'",
            times="started_at=NULL",
        )
        manual = """INSERT INTO selection_runs (id, task_id, trigger, provider, created_at)
            SELECT gen_random_uuid(), id, 'manual', provider, now() FROM selection_tasks"""
        conn.exec_driver_sql(manual)
        _reject(conn, "uq_selection_runs_active", manual)
        conn.exec_driver_sql(
            "UPDATE selection_runs SET status='running', started_at=now() WHERE status='queued'"
        )
        _reject(conn, "uq_selection_runs_active", manual)
        conn.exec_driver_sql(
            "UPDATE selection_runs SET status='succeeded', finished_at=now() WHERE status='running'"
        )
        conn.exec_driver_sql(manual)


def _seed_comparison(conn: Connection) -> None:
    conn.exec_driver_sql("""INSERT INTO comparison_targets
        (id, product_id, platform, external_sku, created_at, updated_at)
        SELECT gen_random_uuid(), id, 'jd', '00A', now(), now() FROM products""")
    conn.exec_driver_sql("""INSERT INTO comparison_runs
        (id, product_id, provider, created_at, started_at, finished_at, status,
         target_count, quoted_count, sale_price_at_run)
        SELECT gen_random_uuid(), id, 'mock', now(), now(), now(), 'succeeded', 1, 1, sale_price
        FROM products""")
    conn.exec_driver_sql("""INSERT INTO price_snapshots
        (id, product_id, run_id, target_id, checked_at, price, state)
        SELECT gen_random_uuid(), product_id, r.id, t.id, now(), 24.90, 'ok'
        FROM comparison_runs r JOIN comparison_targets t USING (product_id)""")


def test_empty_round_trip_and_snapshot_constraints(migration_engine: Engine) -> None:
    config = Config("alembic.ini")
    command.upgrade(config, "head")
    command.check(config)
    config.cmd_opts = Namespace(x=["audit_archived=true"])
    command.downgrade(config, PRODUCTS)
    command.upgrade(config, COMPARISON)
    with migration_engine.begin() as conn:
        indexes = dict(
            conn.exec_driver_sql(
                "SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = current_schema()"
            )
            .tuples()
            .all()
        )
        lookup = indexes["ix_products_selection_lookup"]
        assert (
            "UNIQUE" not in lookup and lookup.count("lower(btrim(regexp_replace(") == 2
        )
        for key in ("product", "target"):
            assert (
                f"({key}_id, checked_at DESC, id DESC)"
                in indexes[f"ix_price_snapshots_{key}"]
            )

        # Manual entries with the same normalized name and category must remain legal.
        conn.exec_driver_sql("""INSERT INTO products
            (id, name, category, source_platform, cost_price, sale_price, created_at, updated_at)
            SELECT gen_random_uuid(), 'Cup', 'Cups', '1688', 12.50, 29.90, now(), now()
            FROM generate_series(1, 2)""")
        _seed_comparison(conn)
        _reject(
            conn,
            "uq_comparison_targets_sku",
            """INSERT INTO comparison_targets
            (id, product_id, platform, external_sku, created_at, updated_at)
            SELECT gen_random_uuid(), product_id, platform, external_sku, now(), now() FROM comparison_targets""",
        )
        _reject(
            conn,
            "uq_price_snapshots_run_target",
            """INSERT INTO price_snapshots
            (id, product_id, run_id, target_id, checked_at, price, state)
            SELECT gen_random_uuid(), product_id, run_id, target_id, now(), 5, 'ok' FROM price_snapshots""",
        )
        for key in ("run", "target"):
            _reject(
                conn,
                f"fk_price_snapshots_{key}",
                f"""UPDATE price_snapshots a
                SET {key}_id=b.{key}_id FROM price_snapshots b
                WHERE a.product_id <> b.product_id""",
            )
        _check_updates(
            conn,
            "price_snapshots",
            state="state='anomaly'",
            price="price='NaN'",
            reference="reference_price=0",
        )
        _check_updates(
            conn, "comparison_runs", counts="failed_count=1", error="error='unexpected'"
        )
        refresh = """INSERT INTO comparison_runs
            (id, product_id, provider, created_at, target_count, sale_price_at_run)
            SELECT gen_random_uuid(), id, 'real', now(), 1, sale_price FROM products"""
        conn.exec_driver_sql(refresh)
        _reject(conn, "uq_comparison_runs_active", refresh)
        conn.exec_driver_sql(
            "UPDATE comparison_runs SET status='running', started_at=now() WHERE status='queued'"
        )
        _reject(conn, "uq_comparison_runs_active", refresh)
        conn.exec_driver_sql("DELETE FROM products")
        for table in COMPARISON_TABLES:
            assert (
                conn.exec_driver_sql(f"SELECT count(*) FROM {table}").scalar_one() == 0
            )
