"""PostgreSQL constraints, upgrade preservation, and rollback interlocks."""

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import Connection, Engine, inspect
from sqlalchemy.exc import DBAPIError

from tests.test_automation_migrations import _check_updates, _reject, _seed_comparison
from tests.test_review_listing_migrations import LISTING, PRODUCT_STATE, PRODUCTS

RPA = "ff925444a3fc"
ORDERS = "4a76912d1202"
RPA_TABLES = {
    "rpa_tokens",
    "rpa_request_nonces",
    "rpa_tasks",
    "rpa_execution_logs",
    "rpa_callbacks",
}
STOCK_TABLES = {
    "orders",
    "order_items",
    "order_replays",
    "inventory_logs",
    "inventory_operations",
    "inventory_alerts",
}


@pytest.mark.parametrize("populated", [False, True])
def test_backfill_and_round_trip(migration_engine: Engine, populated: bool) -> None:
    config = Config("alembic.ini")
    scripts = ScriptDirectory.from_config(config)
    assert [r.revision for r in scripts.iterate_revisions(ORDERS, LISTING)] == [
        ORDERS,
        RPA,
    ]
    command.upgrade(config, LISTING)
    baseline = set(inspect(migration_engine).get_table_names())
    with migration_engine.begin() as conn:
        if populated:
            conn.exec_driver_sql(PRODUCTS)
            _seed_comparison(conn)
        original = set(conn.exec_driver_sql(PRODUCT_STATE))
        snapshots = set(conn.exec_driver_sql("SELECT * FROM price_snapshots"))
    for cycle in range(2):
        command.upgrade(config, RPA)
        assert set(inspect(migration_engine).get_table_names()) == baseline | RPA_TABLES
        command.upgrade(config, ORDERS)
        assert (
            set(inspect(migration_engine).get_table_names())
            == baseline | RPA_TABLES | STOCK_TABLES
        )
        with migration_engine.begin() as conn:
            assert set(conn.exec_driver_sql(PRODUCT_STATE)) == original
            assert (
                set(conn.exec_driver_sql("SELECT * FROM price_snapshots")) == snapshots
            )
            assert not conn.exec_driver_sql("""
                SELECT 1 FROM products WHERE available_stock <> 0 OR low_stock_threshold <> 0
                    OR stock_updated_at IS DISTINCT FROM updated_at
            """).first()
            for table in RPA_TABLES | STOCK_TABLES:
                assert not conn.exec_driver_sql(f"SELECT 1 FROM {table}").first()
            if populated:
                _check_updates(
                    conn,
                    "products",
                    stock="available_stock=-1",
                    threshold="low_stock_threshold=-1",
                )
        if cycle == 0:
            command.downgrade(config, RPA)
            assert (
                set(inspect(migration_engine).get_table_names())
                == baseline | RPA_TABLES
            )
            assert "available_stock" not in {
                c["name"] for c in inspect(migration_engine).get_columns("products")
            }
            command.downgrade(config, LISTING)
            assert set(inspect(migration_engine).get_table_names()) == baseline


def seed_rpa(conn: Connection) -> None:
    """Seed the pre-audit schema without invoking today's task service."""
    conn.exec_driver_sql("""
        WITH task AS (
            INSERT INTO rpa_tasks (
                id, provider, scenario, payload, payload_hash, request_hash,
                idempotency_key, created_at, queued_at
            ) VALUES (
                gen_random_uuid(), 'yingdao', 'report_export',
                '{"report_type":"sales","format":"csv","filters":{}}',
                repeat('a',64), repeat('b',64), gen_random_uuid(), now(), now()
            ) RETURNING id, provider
        )
        INSERT INTO rpa_execution_logs(id, task_id, provider)
        SELECT gen_random_uuid(), id, provider FROM task
    """)


def test_rpa_guards_and_immutable_attempt(migration_engine: Engine) -> None:
    config = Config("alembic.ini")
    command.upgrade(config, RPA)
    with migration_engine.begin() as conn:
        seed_rpa(conn)
        conn.exec_driver_sql("""
            INSERT INTO rpa_tokens(id,token_id,token_hash,scopes,active,created_at)
            VALUES(gen_random_uuid(),'fixture','fixture','["pull","callback"]',true,now())
        """)
    with pytest.raises(DBAPIError, match="Revoke RPA tokens"):
        command.downgrade(config, LISTING)
    with migration_engine.begin() as conn:
        _check_updates(conn, "rpa_tokens", scopes="""scopes='["admin"]'""")
        _check_updates(
            conn,
            "rpa_tasks",
            retries="max_retries=11",
            status="status='done'",
            times="started_at=now()",
        )
        _check_updates(
            conn,
            "rpa_execution_logs",
            attempt="attempt_no=0",
            path="export_file_path='../x.csv'",
            error="error_code='invalid'",
        )
        _reject(
            conn,
            "uq_rpa_execution_logs_attempt",
            """INSERT INTO rpa_execution_logs(id,task_id,attempt_no,provider)
            SELECT gen_random_uuid(),task_id,attempt_no,provider FROM rpa_execution_logs""",
        )
    with migration_engine.begin() as conn:
        conn.exec_driver_sql("""
            UPDATE rpa_tasks SET status='dispatched', dispatched_at=now(),
                lease_until=now()+interval '1 minute'
        """)
        conn.exec_driver_sql("""
            UPDATE rpa_execution_logs SET status='dispatched', dispatched_at=now()
        """)
    with pytest.raises(DBAPIError, match="active or unconfirmed"):
        command.downgrade(config, LISTING)
    with migration_engine.begin() as conn:
        timeout = """status='failed', started_at=dispatched_at, finished_at=now(),
            duration_ms=0, error_code='RPA_LEASE_TIMEOUT', error_detail='timeout'"""
        conn.exec_driver_sql(f"UPDATE rpa_tasks SET lease_until=NULL, {timeout}")
        conn.exec_driver_sql(f"UPDATE rpa_execution_logs SET {timeout}")
    with pytest.raises(DBAPIError, match="active or unconfirmed"):
        command.downgrade(config, LISTING)
    with pytest.raises(DBAPIError, match="immutable"), migration_engine.begin() as conn:
        conn.exec_driver_sql("UPDATE rpa_execution_logs SET error_detail='changed'")
    with migration_engine.begin() as conn:
        conn.exec_driver_sql("""
            UPDATE rpa_tasks SET status='queued', attempt_no=2, queued_at=now(),
                dispatched_at=NULL, started_at=NULL, finished_at=NULL,
                duration_ms=NULL, error_code=NULL, error_detail=NULL
        """)
        conn.exec_driver_sql("""
            INSERT INTO rpa_execution_logs(id,task_id,attempt_no,provider)
            SELECT gen_random_uuid(),id,attempt_no,provider FROM rpa_tasks
        """)
    # Re-queueing alone does not confirm what happened in the previous attempt.
    with pytest.raises(DBAPIError, match="active or unconfirmed"):
        command.downgrade(config, LISTING)
    with migration_engine.begin() as conn:
        confirmed = """status='failed', dispatched_at=now(), started_at=now(), finished_at=now(),
            duration_ms=0, error_code='RPA_FORM_VALIDATION_FAILED', error_detail='invalid'"""
        conn.exec_driver_sql(f"UPDATE rpa_tasks SET {confirmed}")
        conn.exec_driver_sql(
            f"UPDATE rpa_execution_logs SET callback_id=gen_random_uuid(), {confirmed} WHERE attempt_no=2"
        )
        conn.exec_driver_sql("UPDATE rpa_tokens SET active=false")
    command.downgrade(config, LISTING)


def seed_order(conn: Connection) -> None:
    """Module 7 fixture for a paid order on the single listed PRODUCTS row."""
    conn.exec_driver_sql("""
        UPDATE products SET available_stock=3, low_stock_threshold=5, stock_updated_at=now()
        WHERE status='listed'
    """)
    conn.exec_driver_sql("""
        WITH paid AS (
            INSERT INTO orders (id,order_no,source,total_amount,idempotency_key,created_at,
                                updated_at,status,paid_at,version,requested_by)
            SELECT gen_random_uuid(),'demo','manual',sale_price*2,gen_random_uuid(),now(),
                   now(),'paid',now(),2,(SELECT id FROM "user" WHERE role='admin')
            FROM products WHERE status='listed' RETURNING id
        )
        INSERT INTO order_items (id,order_id,product_id,product_ref,product_name_snapshot,
                                 unit_price,line_total,quantity,created_at)
        SELECT gen_random_uuid(),paid.id,p.id,p.id,p.name,p.sale_price,p.sale_price*2,2,now()
        FROM products p CROSS JOIN paid WHERE p.status='listed'
    """)
    conn.exec_driver_sql("""
        WITH inbound AS (
            INSERT INTO inventory_logs(id,product_ref,product_id,kind,delta,quantity_before,
                                       quantity_after,operation_key,created_at)
            SELECT gen_random_uuid(),id,id,'inbound',5,0,5,gen_random_uuid(),now()
            FROM products WHERE status='listed' RETURNING *
        )
        INSERT INTO inventory_operations(kind,operation_key,product_ref,request_hash,response)
        SELECT kind,operation_key,product_ref,repeat('c',64),jsonb_build_object('inventory_log',to_jsonb(inbound))
        FROM inbound
    """)
    conn.exec_driver_sql("""
        INSERT INTO inventory_logs(id,product_ref,product_id,kind,delta,quantity_before,
                                   quantity_after,operation_key,order_id,created_at)
        SELECT gen_random_uuid(),product_id,product_id,'order_created',-2,5,3,order_id,order_id,now()
        FROM order_items
    """)
    conn.exec_driver_sql("""
        INSERT INTO inventory_alerts(id,product_ref,product_id,threshold,stock_at_trigger,
                                     triggered_at,created_at)
        SELECT gen_random_uuid(),id,id,5,3,now(),now() FROM products WHERE status='listed'
    """)


def test_stock_ledger_and_active_downgrade_guards(migration_engine: Engine) -> None:
    config = Config("alembic.ini")
    command.upgrade(config, LISTING)
    with migration_engine.begin() as conn:
        conn.exec_driver_sql(PRODUCTS)
    command.upgrade(config, ORDERS)
    with migration_engine.begin() as conn:
        conn.exec_driver_sql("""INSERT INTO orders
            (id,order_no,source,total_amount,idempotency_key,created_at,updated_at)
            VALUES(gen_random_uuid(),'demo','manual',29.90,gen_random_uuid(),now(),now())""")
        _check_updates(
            conn,
            "orders",
            amount="total_amount=-1",
            source="source='external_sync'",
            times="paid_at=now()",
            version="version=0",
            transition="status='completed',version=2",
        )
        conn.exec_driver_sql("""INSERT INTO order_items
            (id,order_id,product_id,product_ref,product_name_snapshot,unit_price,line_total,quantity,created_at)
            SELECT gen_random_uuid(),o.id,p.id,p.id,p.name,p.sale_price,p.sale_price,1,now()
            FROM products p CROSS JOIN orders o WHERE p.status='listed'""")
        _check_updates(
            conn,
            "order_items",
            amount="line_total=1",
            product="product_ref=gen_random_uuid()",
        )
        _reject(
            conn,
            "order_items_product_id_fkey",
            "DELETE FROM products WHERE status='listed'",
        )
        alert = """INSERT INTO inventory_alerts
            (id,product_ref,product_id,threshold,stock_at_trigger,created_at,triggered_at)
            SELECT gen_random_uuid(),id,id,2,1,now(),now() FROM products WHERE status='listed'"""
        conn.exec_driver_sql(alert)
        _reject(conn, "uq_inventory_alerts_active", alert)
        _reject(
            conn,
            "ck_inventory_alerts_actor",
            "UPDATE inventory_alerts SET status='acknowledged',acknowledged_at=now()",
        )
        log = """INSERT INTO inventory_logs
            (id,product_ref,product_id,order_id,kind,delta,quantity_before,quantity_after,operation_key,created_at)
            SELECT gen_random_uuid(),product_id,product_id,order_id,'order_created',-1,2,1,order_id,now()
            FROM order_items"""
        conn.exec_driver_sql(log)
        _reject(conn, "uq_inventory_logs_order", log)
        _reject(conn, "ck_inventory_logs_delta", log.replace("-1,2,1", "1,2,3"))
    for sql in (
        "UPDATE inventory_logs SET note='change'",
        "DELETE FROM inventory_logs",
    ):
        with (
            pytest.raises(DBAPIError, match="append only"),
            migration_engine.begin() as conn,
        ):
            conn.exec_driver_sql(sql)
    for statement in (
        "UPDATE inventory_alerts SET status='resolved',resolved_at=now()",
        "UPDATE orders SET status='paid',version=2,paid_at=now(),updated_at=now()",
        "UPDATE orders SET status='shipped',version=3,shipped_at=now(),updated_at=now()",
        "UPDATE orders SET status='completed',version=4,completed_at=now(),updated_at=now()",
    ):
        with pytest.raises(DBAPIError, match="unfinished orders"):
            command.downgrade(config, RPA)
        with migration_engine.begin() as conn:
            assert (
                conn.exec_driver_sql(
                    "SELECT version_num FROM alembic_version"
                ).scalar_one()
                == ORDERS
            )
            conn.exec_driver_sql(statement)
    command.downgrade(config, RPA)
