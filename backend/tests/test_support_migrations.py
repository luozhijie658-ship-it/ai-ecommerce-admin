"""Exercise support on isolated PostgreSQL databases, including data restoration."""

from collections.abc import Iterable
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient
from sqlalchemy import Connection, Engine, inspect, text
from sqlmodel import Session, select

from app import inventory, listing, orders, rpa
from app.core.config import settings
from app.core.db import init_db
from app.models import Product, ProductStatus, User
from tests.test_automation_migrations import (
    SCHEDULED_RUN,
    TASK,
    _check_updates,
    _reject,
    _seed_comparison,
)
from tests.test_review_listing_migrations import PRODUCTS
from tests.test_rpa_inventory_migrations import ORDERS
from tests.utils.utils import get_superuser_token_headers

SUPPORT = "a71c6d5f6cbe"
SUPPORT_TABLES = ("kb_documents", "kb_chunks", "support_sessions", "support_messages")


def _seed_business(engine: Engine) -> None:
    with Session(engine) as session:
        init_db(session)
        actor = session.exec(select(User.id)).one()
        conn = session.connection()
        conn.exec_driver_sql(PRODUCTS)
        conn.exec_driver_sql(TASK)
        conn.exec_driver_sql(SCHEDULED_RUN)
        _seed_comparison(conn)
        listed = session.exec(
            select(Product.id).where(Product.status == ProductStatus.LISTED)
        ).one()
        approved = session.exec(
            select(Product.id).where(Product.status == ProductStatus.APPROVED)
        ).one()
        listing.submit(
            session,
            batch_id=uuid4(),
            product_ids=[approved],
            platform="jd",
            user_id=actor,
        )
        rpa.submit(
            session,
            actor,
            uuid4(),
            rpa.TaskCreate.model_validate(
                {
                    "scenario": "report_export",
                    "provider": "mock",
                    "payload": {"report_type": "sales", "format": "csv"},
                }
            ),
        )
        inventory.adjust(
            session,
            listed,
            kind="inbound",
            quantity=5,
            note=None,
            key=uuid4(),
            actor_id=actor,
        )
        inventory.set_threshold(session, listed, 5)
        order = orders.create(
            session,
            key=uuid4(),
            actor_id=actor,
            source="manual",
            external_order_id=None,
            quantities={listed: 2},
        )
        orders.advance(session, order.id, "paid", "pending", 1)
        session.commit()


def _snapshot(conn: Connection, tables: Iterable[str]) -> dict[str, str]:
    # Preserve the exact NUMERIC and timestamp values, including inside JSONB.
    return {
        table: conn.exec_driver_sql(
            f"""SELECT coalesce(jsonb_agg(to_jsonb(t) ORDER BY to_jsonb(t)), '[]')::text
                FROM "{table}" t"""
        ).scalar_one()
        for table in tables
    }


@pytest.mark.parametrize("populated", [False, True])
def test_support_upgrade_and_restore(
    migration_engine: Engine, client: TestClient, populated: bool
) -> None:
    config = Config("alembic.ini")
    scripts = ScriptDirectory.from_config(config)
    assert scripts.get_heads() == [SUPPORT]
    assert [r.revision for r in scripts.iterate_revisions("head", ORDERS)] == [SUPPORT]
    command.upgrade(config, ORDERS)
    baseline = set(inspect(migration_engine).get_table_names()) - {"alembic_version"}
    if populated:
        _seed_business(migration_engine)
    with migration_engine.connect() as conn:
        original = _snapshot(conn, baseline)

    command.upgrade(config, "head")
    command.check(config)
    with migration_engine.connect() as conn:
        assert _snapshot(conn, baseline) == original
        assert set(_snapshot(conn, SUPPORT_TABLES).values()) == {"[]"}
        indexes = dict(
            conn.exec_driver_sql(
                "SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = current_schema()"
            )
            .tuples()
            .all()
        )
        assert "USING gin (kb_terms_v1(" in indexes["ix_products_kb_terms"]
        assert "USING gin (terms)" in indexes["ix_kb_chunks_terms"]
        assert conn.exec_driver_sql("""
            SELECT proisstrict, provolatile, lanname
            FROM pg_proc JOIN pg_language ON prolang = pg_language.oid
            WHERE pg_proc.oid = 'kb_terms_v1(text)'::regprocedure
        """).one() == (True, "i", "sql")
        assert conn.exec_driver_sql(
            "SELECT kb_terms_v1('退换货 FAQ，faq 123 甲')"
        ).scalar_one() == ["123", "faq", "换货", "甲", "退换"]

    if populated:
        support = f"{settings.API_V1_STR}/support"
        headers = get_superuser_token_headers(client)
        document = client.post(
            f"{support}/documents",
            headers=headers,
            json={
                "kind": "policy",
                "title": "发货时间",
                "body": "普通订单付款后 48 小时内发货。",
            },
        )
        assert document.status_code == 201
        created = client.post(
            f"{support}/sessions", headers=headers, json={"title": "发货咨询"}
        )
        assert created.status_code == 201
        url = f"{support}/sessions/{created.json()['id']}/messages"
        headers["Idempotency-Key"] = str(uuid4())
        body = {"question": "普通订单发货时间？"}
        turn = client.post(url, headers=headers, json=body)
        assert (
            turn.status_code == 200 and turn.json()["answer"]["outcome"] == "answered"
        )
    with migration_engine.connect() as conn:
        backup = _snapshot(conn, SUPPORT_TABLES)

    command.downgrade(config, ORDERS)
    with migration_engine.connect() as conn:
        assert _snapshot(conn, baseline) == original
        assert set(inspect(conn).get_table_names()) == baseline | {"alembic_version"}
        assert conn.exec_driver_sql("""
            SELECT to_regprocedure('kb_terms_v1(text)'), to_regclass('ix_products_kb_terms')
        """).one() == (None, None)
    command.upgrade(config, "head")
    command.check(config)
    with migration_engine.begin() as conn:
        assert _snapshot(conn, baseline) == original
        assert set(_snapshot(conn, SUPPORT_TABLES).values()) == {"[]"}
        for table, rows in backup.items():
            conn.execute(
                text(f"""
                INSERT INTO {table}
                SELECT * FROM jsonb_populate_recordset(NULL::{table}, CAST(:rows AS jsonb))
            """),
                {"rows": rows},
            )
        assert _snapshot(conn, SUPPORT_TABLES) == backup
    if populated:
        assert client.post(url, headers=headers, json=body).json() == turn.json()
        assert client.get(url, headers=headers).json()["count"] == 2


def test_support_database_guards(migration_engine: Engine) -> None:
    command.upgrade(Config("alembic.ini"), SUPPORT)
    with migration_engine.begin() as conn:
        conn.exec_driver_sql("""
            INSERT INTO kb_documents (id,kind,title,body,created_at,updated_at)
            VALUES (gen_random_uuid(),'faq','退货','退货须知',now(),now())""")
        _check_updates(
            conn,
            "kb_documents",
            kind="kind='video'",
            title="title=' '",
            body="body=repeat('a',20001)",
            version="version=0",
            times="updated_at=created_at-interval '1 second'",
        )
        chunk = """INSERT INTO kb_chunks
            (id,document_id,document_version,chunk_no,start_char,end_char,content,terms)
            SELECT gen_random_uuid(),id,version,0,0,4,body,kb_terms_v1(title || ' ' || body)
            FROM kb_documents"""
        conn.exec_driver_sql(chunk)
        _reject(conn, "uq_kb_chunks_number", chunk)
        _reject(
            conn, "fk_kb_chunks_document", "UPDATE kb_chunks SET document_version=2"
        )
        _check_updates(
            conn,
            "kb_chunks",
            number="chunk_no=-1",
            span="end_char=3",
            terms="terms=ARRAY[NULL]::text[]",
        )
        conn.exec_driver_sql("DELETE FROM kb_documents")
        assert not conn.exec_driver_sql("SELECT 1 FROM kb_chunks").first()

        conn.exec_driver_sql("""
            INSERT INTO support_sessions (id,title,created_at,updated_at)
            VALUES (gen_random_uuid(),'订单',now(),now())""")
        _check_updates(
            conn,
            "support_sessions",
            title="title=' '",
            turn="last_turn=-1",
            times="updated_at=created_at-interval '1 second'",
        )
        question = """INSERT INTO support_messages
            (id,session_id,turn_no,request_id,role,content,created_at)
            SELECT gen_random_uuid(),id,1,gen_random_uuid(),'user','发货？',now()
            FROM support_sessions"""
        conn.exec_driver_sql(question)
        _reject(conn, "uq_support_messages_turn", question)
        _reject(
            conn,
            "uq_support_messages_request",
            """
            INSERT INTO support_messages (id,session_id,turn_no,request_id,role,content,created_at)
            SELECT gen_random_uuid(),session_id,2,request_id,role,content,now() FROM support_messages""",
        )
        _check_updates(
            conn,
            "support_messages",
            turn="turn_no=0",
            content="content=repeat('问',1001)",
            payload="provider='mock'",
        )
        conn.exec_driver_sql("""
            INSERT INTO support_messages
                (id,session_id,turn_no,request_id,role,content,provider,outcome,created_at)
            SELECT gen_random_uuid(),session_id,1,request_id,'assistant',
                   '知识库未覆盖，建议转人工客服','mock','handoff',now()
            FROM support_messages""")
        for change in (
            "provider=NULL",
            "outcome=NULL",
            "outcome='answered'",
            "content='无依据'",
            "product_id=gen_random_uuid()",
            """citations='[{}]'""",
            """outcome='answered',citations='[{},{},{},{},{},{}]'""",
        ):
            _reject(
                conn,
                "ck_support_messages_payload",
                f"UPDATE support_messages SET {change} WHERE role='assistant'",
            )
        _reject(
            conn, "support_messages_session_id_fkey", "DELETE FROM support_sessions"
        )
