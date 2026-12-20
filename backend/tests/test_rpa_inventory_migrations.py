"""PostgreSQL constraints, upgrade preservation, and rollback interlocks."""

import secrets
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import Engine, inspect
from sqlalchemy.exc import DBAPIError
from sqlmodel import Session

from app import rpa
from app.core.config import settings
from app.models import RpaToken, User
from tests.test_automation_migrations import _check_updates, _reject, _seed_comparison
from tests.test_review_listing_migrations import LISTING, PRODUCT_STATE, PRODUCTS
from tests.utils.utils import random_email, random_lower_string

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
    assert scripts.get_heads() == [ORDERS]
    assert [r.revision for r in scripts.iterate_revisions("head", LISTING)] == [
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
        command.check(config)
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


def test_rpa_guards_and_immutable_attempt(
    migration_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "RPA_CLIENT_URL", "https://yingdao.example.invalid")
    config = Config("alembic.ini")
    command.upgrade(config, RPA)
    with Session(migration_engine) as session, session.begin():
        admin = User(email=random_email(), hashed_password=random_lower_string())
        session.add(admin)
        session.add(RpaToken(token_id=uuid4().hex, token_hash=secrets.token_hex(32)))
        session.flush()
        task = rpa.submit(
            session,
            admin.id,
            uuid4(),
            rpa.TaskCreate.model_validate(
                {
                    "scenario": "report_export",
                    "provider": "yingdao",
                    "payload": {"report_type": "sales", "format": "csv"},
                }
            ),
        )
        task_id = task.id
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
    with Session(migration_engine) as session, session.begin():
        (job,) = rpa.claim(session, provider="yingdao", executor_id="test", limit=1)
        assert job.task_id == task_id
    with pytest.raises(DBAPIError, match="active or unconfirmed"):
        command.downgrade(config, LISTING)
    with Session(migration_engine) as session, session.begin():
        rpa.recover(session, job.lease_until)
    with pytest.raises(DBAPIError, match="active or unconfirmed"):
        command.downgrade(config, LISTING)
    with pytest.raises(DBAPIError, match="immutable"), migration_engine.begin() as conn:
        conn.exec_driver_sql("UPDATE rpa_execution_logs SET error_detail='changed'")
    with Session(migration_engine) as session, session.begin():
        rpa.retry(session, task_id, 1)
    # Re-queueing alone does not confirm what happened in the previous attempt.
    with pytest.raises(DBAPIError, match="active or unconfirmed"):
        command.downgrade(config, LISTING)
    with Session(migration_engine) as session, session.begin():
        rpa.claim(session, provider="yingdao", executor_id="test", limit=1)
        for status in ("running", "failed"):
            receipt = rpa.Callback.model_validate(
                {
                    "attempt_no": 2,
                    "executor_id": "test",
                    "callback_id": uuid4(),
                    "status": status,
                    **(
                        {
                            "error_code": "RPA_FORM_VALIDATION_FAILED",
                            "error_detail": "invalid",
                        }
                        if status == "failed"
                        else {}
                    ),
                }
            )
            rpa.callback(session, task_id, receipt, provider="yingdao")
    with migration_engine.begin() as conn:
        conn.exec_driver_sql("UPDATE rpa_tokens SET active=false")
    command.downgrade(config, LISTING)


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
