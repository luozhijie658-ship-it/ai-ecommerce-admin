"""Verify the append-only revision on disposable PostgreSQL databases."""

import json
from argparse import Namespace
from typing import Any
from uuid import uuid4

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import Connection, Engine, event, inspect, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlmodel import Session

from app.audit import WORKER, AuditContext, append_audit
from tests.test_support_migrations import SUPPORT, _seed_business, _snapshot

AUDIT = "5350dc1bb692"
MUTATIONS = (
    "UPDATE audit_logs SET summary='modified' WHERE false",
    "DELETE FROM audit_logs WHERE false",
    "TRUNCATE audit_logs",
)


def _check_schema(conn: Connection) -> None:
    columns = inspect(conn).get_columns("audit_logs")
    assert [c["name"] for c in columns] == [
        "id",
        "actor_id",
        "actor_email",
        "actor_role",
        "action",
        "resource_type",
        "resource_id",
        "summary",
        "detail_json",
        "ip_address",
        "created_at",
    ]
    assert {c["name"] for c in columns if c["nullable"]} == {
        "actor_id",
        "actor_email",
        "actor_role",
        "resource_id",
        "ip_address",
    }
    assert columns[-1]["default"] == "clock_timestamp()"
    assert not inspect(conn).get_foreign_keys("audit_logs")
    assert inspect(conn).get_pk_constraint("audit_logs")["constrained_columns"] == [
        "id"
    ]
    indexes = dict(
        conn.exec_driver_sql("""
        SELECT indexname, split_part(indexdef, 'USING btree ', 2)
        FROM pg_indexes WHERE schemaname = current_schema() AND tablename='audit_logs'
        AND indexname <> 'audit_logs_pkey'
    """)
        .tuples()
        .all()
    )
    assert indexes == {
        "ix_audit_logs_created": "(created_at DESC, id DESC)",
        "ix_audit_logs_action": "(action, created_at DESC, id DESC)",
        "ix_audit_logs_resource": "(resource_type, created_at DESC, id DESC)",
        "ix_audit_logs_actor_email": (
            "(lower((actor_email)::text), created_at DESC, id DESC) WHERE (actor_email IS NOT NULL)"
        ),
    }
    assert set(
        conn.exec_driver_sql("""
        SELECT event_manipulation, action_timing, action_orientation
        FROM information_schema.triggers WHERE event_object_schema = current_schema()
        AND event_object_table = 'audit_logs'
    """)
    ) == {("UPDATE", "BEFORE", "STATEMENT"), ("DELETE", "BEFORE", "STATEMENT")}
    # information_schema.triggers omits TRUNCATE, so exercise each operation too.
    for sql in MUTATIONS:
        with (
            pytest.raises(DBAPIError, match="audit_logs is append only"),
            conn.begin_nested(),
        ):
            conn.exec_driver_sql(sql)


@pytest.mark.parametrize("populated", [False, True])
def test_upgrade_guarded_downgrade_and_restore(
    migration_engine: Engine, populated: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = Config("alembic.ini")
    scripts = ScriptDirectory.from_config(config)
    assert scripts.get_heads() == [AUDIT]
    assert [r.revision for r in scripts.iterate_revisions(AUDIT, SUPPORT)] == [AUDIT]
    command.upgrade(config, SUPPORT)
    if populated:
        _seed_business(migration_engine)
    with migration_engine.connect() as conn:
        baseline = set(inspect(conn).get_table_names()) - {"alembic_version"}
        assert len(baseline) == 29
        original = _snapshot(conn, baseline)

    command.upgrade(config, "head")
    command.check(config)
    with migration_engine.begin() as conn:
        assert conn.scalar(text("SELECT version_num FROM alembic_version")) == AUDIT
        assert set(inspect(conn).get_table_names()) == baseline | {
            "audit_logs",
            "alembic_version",
        }
        assert _snapshot(conn, baseline) == original
        assert conn.scalar(text("SELECT count(*) FROM audit_logs")) == 0
        _check_schema(conn)
        conn.exec_driver_sql("""
            INSERT INTO audit_logs(id, action, resource_type, summary, detail_json, ip_address)
            SELECT gen_random_uuid(), 'auth.recovery_request', 'auth', '找回申请',
                   '{"source":"anonymous"}', ip::inet
            FROM (VALUES ('192.0.2.4'), ('2001:db8::1')) AS ips(ip)
        """)
        archive = _snapshot(conn, ["audit_logs"])
        rows = json.loads(archive["audit_logs"])
        assert len({row["id"] for row in rows}) == len(rows) == 2

    for options in ([], ["audit_archived=false"]):
        config.cmd_opts = Namespace(x=options)
        with pytest.raises(RuntimeError, match="audit_archived=true"):
            command.downgrade(config, SUPPORT)
    config.cmd_opts = Namespace(x=["audit_archived=true"])
    # A running reader must block a confirmed downgrade immediately, not queue it.
    with migration_engine.connect() as reader:
        assert _snapshot(reader, archive) == archive
        with monkeypatch.context() as environment:
            environment.setenv("PGOPTIONS", "-c lock_timeout=2s")
            with pytest.raises(DBAPIError) as busy:
                command.downgrade(config, SUPPORT)
        assert isinstance(busy.value.orig, psycopg.errors.LockNotAvailable)
        assert busy.value.statement and "NOWAIT" in busy.value.statement
        assert reader.scalar(text("SELECT version_num FROM alembic_version")) == AUDIT
        assert _snapshot(reader, archive) == archive

    command.downgrade(config, SUPPORT)
    with migration_engine.connect() as conn:
        assert conn.scalar(text("SELECT version_num FROM alembic_version")) == SUPPORT
        assert set(inspect(conn).get_table_names()) == baseline | {"alembic_version"}
        assert (
            conn.scalar(text("SELECT to_regprocedure('protect_audit_logs()')")) is None
        )
        assert _snapshot(conn, baseline) == original

    command.upgrade(config, "head")
    command.check(config)
    with migration_engine.begin() as conn:
        assert conn.scalar(text("SELECT count(*) FROM audit_logs")) == 0
        conn.execute(
            text("""
            INSERT INTO audit_logs
            SELECT * FROM jsonb_populate_recordset(NULL::audit_logs, CAST(:rows AS jsonb))
        """),
            {"rows": archive["audit_logs"]},
        )
        _check_schema(conn)
        assert _snapshot(conn, archive) == archive
        assert _snapshot(conn, baseline) == original


def test_audit_check_constraints(migration_engine: Engine) -> None:
    command.upgrade(Config("alembic.ini"), "head")
    actor = uuid4()
    anonymous = {
        "action": "auth.recovery_request",
        "resource_type": "auth",
        "summary": "找回申请",
        "detail_json": {"source": "anonymous"},
    }
    user = {
        "action": "item.create",
        "resource_type": "item",
        "resource_id": uuid4(),
        "summary": "创建个人条目",
        "detail_json": {"source": "user"},
        "actor_id": actor,
        "actor_email": "ops@example.test",
        "actor_role": "operator",
    }
    login = {
        **user,
        "action": "auth.login_success",
        "resource_type": "auth",
        "resource_id": actor,
    }
    with migration_engine.begin() as conn:

        def append(row: dict[str, Any]) -> None:
            conn.execute(
                text("""
                INSERT INTO audit_logs (id,actor_id,actor_email,actor_role,action,
                                        resource_type,resource_id,summary,detail_json,ip_address)
                SELECT gen_random_uuid(),actor_id,actor_email,actor_role,action,
                       resource_type,resource_id,summary,detail_json,ip_address
                FROM jsonb_populate_record(NULL::audit_logs, CAST(:row AS jsonb))
            """),
                {"row": json.dumps(row, default=str)},
            )

        def reject(constraint: str, row: dict[str, Any]) -> None:
            with pytest.raises(IntegrityError) as error, conn.begin_nested():
                append(row)
            assert isinstance(error.value.orig, psycopg.errors.CheckViolation)
            assert (
                error.value.orig.diag.constraint_name == f"ck_audit_logs_{constraint}"
            )

        for valid in (login, user, anonymous):
            append(valid)
        for summary in ("", " \t", "a\rb", "a\nb"):
            reject("summary", {**anonymous, "summary": summary})
        for action in ("auth", "auth.WRONG", "auth.1", "auth.extra.dot", "other.valid"):
            reject("action", {**anonymous, "action": action})
        for invalid in (
            {**anonymous, "resource_id": uuid4()},
            {**user, "resource_id": None},
            {**user, "action": "audit_log.export", "resource_type": "audit_log"},
            {**login, "resource_id": None},
            {**login, "resource_id": uuid4()},
            {**anonymous, "action": "auth.login_success", "resource_id": actor},
        ):
            reject("resource", invalid)
        for field in ("actor_id", "actor_email", "actor_role"):
            reject("actor", {**user, field: None})
            reject("actor", {**anonymous, field: user[field]})
        reject("actor", {**user, "actor_email": " \t"})
        reject("actor", {**user, "actor_role": "guest"})
        invalid_details: tuple[object, ...] = (
            [],
            "anonymous",
            {},
            {"source": None},
            {"source": "guest"},
        )
        for invalid_detail in invalid_details:
            reject("detail", {**anonymous, "detail_json": invalid_detail})
        # PostgreSQL JSONB text includes spaces and the limit counts UTF-8 bytes.
        detail = {"source": "anonymous", "padding": "字" * 1300}
        remaining = 4096 - len(json.dumps(detail, ensure_ascii=False).encode())
        detail["padding"] += "a" * remaining
        append({**anonymous, "detail_json": detail})
        detail["padding"] += "a"
        reject("detail", {**anonymous, "detail_json": detail})
        for network in ("192.0.2.1/24", "2001:db8::1/64"):
            reject("ip", {**anonymous, "ip_address": network})
        for source in ("worker", "system"):
            reject(
                "ip",
                {
                    **anonymous,
                    "detail_json": {"source": source},
                    "ip_address": "192.0.2.1",
                },
            )


def test_api_and_worker_least_privilege(migration_engine: Engine) -> None:
    command.upgrade(Config("alembic.ini"), "head")
    api, worker = (f"pytest_audit_{uuid4().hex}" for _ in range(2))
    statements: list[str] = []

    def observe(_conn: Connection, _cursor: Any, statement: str, *_args: Any) -> None:
        if statement.startswith("INSERT INTO audit_logs"):
            statements.append(statement)

    # No commit: NOLOGIN roles and grants are invisible outside this transaction.
    with migration_engine.connect() as conn, Session(conn) as session:
        event.listen(conn, "before_cursor_execute", observe)
        for role, privileges in ((api, "INSERT, SELECT"), (worker, "INSERT")):
            conn.exec_driver_sql(f"CREATE ROLE {role} NOLOGIN")
            conn.exec_driver_sql(f"GRANT {role} TO CURRENT_USER WITH SET TRUE")
            conn.exec_driver_sql(f"GRANT {privileges} ON audit_logs TO {role}")
            conn.exec_driver_sql(f"SET LOCAL ROLE {role}")
            for statement in MUTATIONS:
                with pytest.raises(DBAPIError) as error, conn.begin_nested():
                    conn.exec_driver_sql(statement)
                assert isinstance(
                    error.value.orig, psycopg.errors.InsufficientPrivilege
                )
            if role == api:
                append_audit(
                    session,
                    AuditContext("anonymous"),
                    "auth.recovery_request",
                    None,
                    {},
                )
                assert conn.scalar(text("SELECT count(*) FROM audit_logs")) == 1
            else:
                append_audit(
                    session,
                    WORKER,
                    "selection_run.enqueue",
                    uuid4(),
                    {"task_id": uuid4(), "trigger": "scheduled"},
                )
                with pytest.raises(DBAPIError) as denied, conn.begin_nested():
                    conn.exec_driver_sql("SELECT * FROM audit_logs")
                assert isinstance(
                    denied.value.orig, psycopg.errors.InsufficientPrivilege
                )
            conn.exec_driver_sql("RESET ROLE")
        assert len(statements) == 2
        assert all("RETURNING" not in sql.upper() for sql in statements)
        assert conn.scalar(text("SELECT count(*) FROM audit_logs")) == 2
    with migration_engine.connect() as conn:
        assert (
            conn.scalar(
                text("SELECT count(*) FROM pg_roles WHERE rolname IN (:api,:worker)"),
                {"api": api, "worker": worker},
            )
            == 0
        )
        assert conn.scalar(text("SELECT count(*) FROM audit_logs")) == 0
