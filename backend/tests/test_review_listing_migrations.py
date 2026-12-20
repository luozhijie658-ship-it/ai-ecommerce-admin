"""Review and listing revisions on PostgreSQL, including guarded downgrades."""

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Connection, Engine, inspect
from sqlalchemy.exc import DBAPIError

from tests.test_automation_migrations import (
    COMPARISON,
    _check_updates,
    _reject,
    _seed_comparison,
)

REVIEW = "b6e22dc37710"
LISTING = "33d5ee994f09"
REVIEW_TABLES = {"review_queue", "review_records"}
LISTING_TABLES = {"listing_tasks", "listing_attempts"}
PRODUCTS = """INSERT INTO products
    (id, name, category, cost_price, sale_price, source_platform, created_at, updated_at, status)
    SELECT gen_random_uuid(), 'Cup', 'Cups', 12.50, 29.90, '1688',
           now() - interval '2 days', now() - interval '1 day', status
    FROM (VALUES ('pending_review'), ('pending_review'), ('approved'), ('listed'), ('delisted')) p(status)"""
PRODUCT_STATE = "SELECT id, status, created_at, updated_at FROM products"


def seed_listing(conn: Connection) -> None:
    """Populate the pre-audit listing schema without running modern services."""
    conn.exec_driver_sql("""
        WITH task AS (
            INSERT INTO listing_tasks
                (id, batch_id, product_id, product_ref, approved_version, platform,
                 payload, requested_by, queued_at, created_at)
            SELECT gen_random_uuid(), gen_random_uuid(), p.id, p.id, p.version, 'jd',
                   jsonb_build_object('name', p.name, 'category', p.category,
                                      'image_url', p.image_url, 'sale_price', p.sale_price::text),
                   (SELECT id FROM "user" WHERE role = 'admin'), now(), now()
            FROM products p WHERE p.status='approved'
            RETURNING id, attempt_no, requested_by, queued_at
        )
        INSERT INTO listing_attempts (task_id, attempt_no, requested_by, queued_at)
        SELECT id, attempt_no, requested_by, queued_at FROM task
    """)


def test_review_backfill_and_listing_round_trip(migration_engine: Engine) -> None:
    config = Config("alembic.ini")
    command.upgrade(config, COMPARISON)
    baseline = set(inspect(migration_engine).get_table_names())
    with migration_engine.begin() as conn:
        conn.exec_driver_sql(PRODUCTS)
        _seed_comparison(conn)
        original = set(conn.exec_driver_sql(PRODUCT_STATE))
        snapshots = set(conn.exec_driver_sql("SELECT * FROM price_snapshots"))
    pending = {
        (pid, 1, updated, None)
        for pid, status, _, updated in original
        if status == "pending_review"
    }
    for upgrade in range(2):
        command.upgrade(config, REVIEW)
        assert (
            set(inspect(migration_engine).get_table_names()) == baseline | REVIEW_TABLES
        )
        with migration_engine.begin() as conn:
            assert set(conn.exec_driver_sql(PRODUCT_STATE)) == original
            assert set(
                conn.exec_driver_sql("SELECT DISTINCT version FROM products")
            ) == {(1,)}
            queue = conn.exec_driver_sql(
                "SELECT product_id, product_version, submitted_at, submitted_by FROM review_queue"
            )
            assert set(queue) == pending
            assert not conn.exec_driver_sql("SELECT * FROM review_records").first()
        command.upgrade(config, LISTING)
        assert (
            set(inspect(migration_engine).get_table_names())
            == baseline | REVIEW_TABLES | LISTING_TABLES
        )
        with migration_engine.begin() as conn:
            for table in LISTING_TABLES:
                assert not conn.exec_driver_sql(f"SELECT * FROM {table}").first()
            assert (
                set(conn.exec_driver_sql("SELECT * FROM price_snapshots")) == snapshots
            )
        if upgrade == 0:
            command.downgrade(config, REVIEW)
            assert (
                set(inspect(migration_engine).get_table_names())
                == baseline | REVIEW_TABLES
            )
            command.downgrade(config, COMPARISON)
            assert set(inspect(migration_engine).get_table_names()) == baseline
            assert "version" not in {
                c["name"] for c in inspect(migration_engine).get_columns("products")
            }
            with migration_engine.begin() as conn:
                _reject(
                    conn, "ck_products_status", "UPDATE products SET status='rejected'"
                )


def test_review_guards_and_history(migration_engine: Engine) -> None:
    config = Config("alembic.ini")
    command.upgrade(config, COMPARISON)
    with migration_engine.begin() as conn:
        conn.exec_driver_sql(PRODUCTS)
    command.upgrade(config, REVIEW)
    with migration_engine.begin() as conn:
        _check_updates(conn, "products", version="version=0")
        _check_updates(conn, "review_queue", version="product_version=0")
        _reject(
            conn,
            "uq_review_queue_product",
            """INSERT INTO review_queue (id, product_id, product_version, submitted_at)
               SELECT gen_random_uuid(), product_id, product_version, now() FROM review_queue""",
        )
        conn.exec_driver_sql("""
            INSERT INTO review_records
                (id, queue_id, product_id, product_ref, product_version, product_snapshot,
                 submitted_at, reviewed_at, reviewer_ref, decision, comment)
            SELECT gen_random_uuid(), q.id, p.id, p.id, p.version,
                   jsonb_build_object('name', name, 'category', category, 'image_url', image_url,
                                      'sale_price', sale_price::text, 'cost_price', cost_price::text,
                                      'source_platform', source_platform),
                   submitted_at, now(), gen_random_uuid(), 'rejected', 'Please revise'
            FROM products p JOIN review_queue q ON p.id = q.product_id
        """)
        _check_updates(
            conn,
            "review_records",
            product="product_ref=gen_random_uuid()",
            decision="decision='listed'",
            comment="comment=NULL",
            snapshot="product_snapshot=product_snapshot - 'image_url'",
            times="reviewed_at=submitted_at - interval '1 second'",
            version="product_version=0",
        )
        _check_updates(conn, "review_records", comment="comment=E' \\t '")
        _reject(
            conn,
            "uq_review_records_queue",
            "UPDATE review_records SET queue_id=(SELECT queue_id FROM review_records LIMIT 1)",
        )
        _reject(
            conn,
            "uq_review_records_version",
            "UPDATE review_records SET product_id=NULL, product_ref=(SELECT product_ref FROM review_records LIMIT 1)",
        )
        conn.exec_driver_sql("DELETE FROM review_queue")
        conn.exec_driver_sql(
            "UPDATE products SET status='rejected', version=2 WHERE status='pending_review'"
        )
    with pytest.raises(DBAPIError, match="Resolve rejected products"):
        command.downgrade(config, COMPARISON)
    with migration_engine.begin() as conn:
        assert (
            conn.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one()
            == REVIEW
        )
        assert (
            conn.exec_driver_sql(
                "SELECT count(*) FROM products WHERE status='rejected'"
            ).scalar_one()
            == 2
        )
        conn.exec_driver_sql("DELETE FROM products WHERE status='rejected'")
        assert (
            conn.exec_driver_sql(
                "SELECT count(*) FROM review_records WHERE product_id IS NULL"
            ).scalar_one()
            == 2
        )
    command.downgrade(config, COMPARISON)


def test_listing_constraints_and_downgrade_guards(migration_engine: Engine) -> None:
    config = Config("alembic.ini")
    command.upgrade(config, COMPARISON)
    with migration_engine.begin() as conn:
        conn.exec_driver_sql(PRODUCTS)
    command.upgrade(config, "a71c6d5f6cbe")
    with migration_engine.begin() as conn:
        conn.exec_driver_sql("""
            INSERT INTO "user" (id, email, hashed_password, role, is_active)
            VALUES (gen_random_uuid(), 'listing@example.com', 'disabled', 'admin', true)
        """)
        seed_listing(conn)
        approved = conn.exec_driver_sql(
            "SELECT id FROM products WHERE status='approved'"
        ).scalar_one()
        assert conn.exec_driver_sql(
            "SELECT product_id, approved_version FROM listing_tasks"
        ).one() == (approved, 1)

    command.downgrade(config, LISTING)
    duplicate = """INSERT INTO listing_tasks
        (id, batch_id, product_id, product_ref, approved_version, platform, payload, created_at, queued_at)
        SELECT gen_random_uuid(), {batch}, product_id, product_ref, approved_version,
               '{platform}', payload, now(), now() FROM listing_tasks"""
    with migration_engine.begin() as conn:
        _check_updates(
            conn,
            "listing_tasks",
            product="product_ref=gen_random_uuid()",
            active="product_id=NULL",
            version="approved_version=0",
            attempt="attempt_no=0",
            times="queued_at=created_at - interval '1 second'",
            platform="platform='unregistered'",
            provider="provider='unknown'",
            status="status='partial'",
            result="status='succeeded'",
            outcome="outcome_unknown=true",
        )
        for invalid in (
            "'[]'",
            "payload - 'image_url'",
            """payload || '{"cost_price":"1.00"}'""",
            """payload || '{"name":" "}'""",
            """payload || '{"image_url":"ftp://example.com"}'""",
            """payload || '{"sale_price":29.90}'""",
            """payload || '{"sale_price":"-2.00"}'""",
        ):
            _check_updates(conn, "listing_tasks", payload=f"payload={invalid}")
        _check_updates(
            conn,
            "listing_attempts",
            status="status='partial', started_at=now(), finished_at=now()",
            attempt="attempt_no=0",
            times="status='running', started_at=queued_at - interval '1 second'",
            error="status='failed', started_at=now(), finished_at=now(), error_code='INVALID', error_message=' '",
            outcome="outcome_unknown=true",
        )
        _reject(
            conn,
            "listing_attempts_pkey",
            "INSERT INTO listing_attempts SELECT * FROM listing_attempts",
        )
        _reject(conn, "listing_attempts_task_id_fkey", "DELETE FROM listing_tasks")
    for state in ("queued", "running", "failed"):
        with migration_engine.begin() as conn:
            if state == "running":
                conn.exec_driver_sql("UPDATE listing_tasks SET status='running'")
                conn.exec_driver_sql(
                    "UPDATE listing_attempts SET status='running', started_at=now()"
                )
            elif state == "failed":
                conn.exec_driver_sql(
                    "UPDATE listing_tasks SET status='failed', outcome_unknown=true"
                )
                conn.exec_driver_sql("""UPDATE listing_attempts
                    SET status='failed', outcome_unknown=true, finished_at=now(),
                        error_code='WORKER_TIMEOUT', error_message='Timeout'""")
            _reject(
                conn,
                "uq_listing_tasks_active",
                duplicate.format(batch="gen_random_uuid()", platform="taobao"),
            )
        with pytest.raises(
            DBAPIError, match="Resolve pending or unknown listing tasks"
        ):
            command.downgrade(config, REVIEW)
    with migration_engine.begin() as conn:
        assert (
            conn.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one()
            == LISTING
        )
        # A later confirmed attempt permits downgrade even if the first timed out.
        conn.exec_driver_sql("""
            UPDATE listing_tasks SET attempt_no=2, queued_at=now(), outcome_unknown=false
        """)
        conn.exec_driver_sql("""
            INSERT INTO listing_attempts
                (task_id, attempt_no, requested_by, queued_at, started_at, finished_at,
                 status, error_code, error_message)
            SELECT id, attempt_no, requested_by, queued_at, now(), now(),
                   'failed', 'PLATFORM_REJECTED', 'Confirmed rejection'
            FROM listing_tasks
        """)
        _reject(
            conn,
            "uq_listing_tasks_batch",
            duplicate.format(batch="batch_id", platform="taobao"),
        )
        _reject(
            conn,
            "uq_listing_tasks_version",
            duplicate.format(batch="gen_random_uuid()", platform="jd"),
        )
        _check_updates(
            conn,
            "listing_tasks",
            result="status='succeeded', external_product_id='abc', external_url='http://example.com'",
        )
        conn.exec_driver_sql('DELETE FROM "user"')
        conn.exec_driver_sql("DELETE FROM products")
        assert conn.exec_driver_sql(
            "SELECT product_id, product_ref, requested_by FROM listing_tasks"
        ).one() == (None, approved, None)
        assert (
            conn.exec_driver_sql(
                "SELECT count(*) FROM listing_attempts WHERE requested_by IS NULL"
            ).scalar_one()
            == 2
        )
    command.downgrade(config, REVIEW)
