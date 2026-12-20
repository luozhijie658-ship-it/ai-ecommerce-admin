"""HTTP contract, consistent reads, CSV safety and delivery-time authorization."""

import asyncio
import csv
import json
import re
from collections.abc import Generator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from io import StringIO
from ipaddress import IPv6Address
from tempfile import TemporaryFile
from typing import IO, Any
from unittest.mock import Mock
from uuid import UUID, uuid4

import jwt
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import Connection, event
from sqlmodel import Session, col, select
from starlette.requests import ClientDisconnect
from starlette.types import Message, Scope

from app.api.routes import audit_logs
from app.audit import ACTIONS, AuditError
from app.audit_query import RESOURCES, AuditLogFilters, AuditLogPublic
from app.core.config import settings
from app.core.security import create_access_token
from app.main import app
from app.models import AuditLog, User, UserRole
from tests.conftest import temporary_database
from tests.utils.utils import random_email, random_lower_string

LIST = f"{settings.API_V1_STR}/audit-logs"
EXPORT = f"{LIST}/export"
HEADER = (
    "id,actor_id,actor_email,actor_role,action,resource_type,resource_id,"
    "summary,detail_json,ip_address,created_at"
)
EMAIL = "+Ops+Demo@example.test"
DAY = datetime(2001, 1, 3, tzinfo=UTC)
ORDER = uuid4()
DETAIL = {
    "source": "user",
    "order_source": "manual",
    "from_status": "paid",
    "to_status": "canceled",
    "total_quantity": 2,
    "version": 3,
}
FILTERS = {
    "action": " order.cancel ",
    "resource_type": "order",
    "actor_email": f" {EMAIL.lower()} ",
    "start_date": "2001-01-03",
    "end_date": "2001-01-03",
    "keyword": " 取消 ",
}


def _token(identity: UUID) -> dict[str, str]:
    token = create_access_token(identity, timedelta(minutes=5))
    return {"Authorization": f"Bearer {token}"}


@dataclass
class History:
    db: Session
    admin: dict[str, str]
    ids: list[str]

    def account(self, role: UserRole = UserRole.ADMIN, active: bool = True) -> UUID:
        user = User(
            email=random_email(),
            hashed_password=random_lower_string(),
            role=role,
            is_active=active,
        )
        identity = user.id
        self.db.add(user)
        self.db.commit()
        return identity

    def events(self, action: str) -> list[AuditLog]:
        rows = self.db.exec(
            select(AuditLog)
            .where(AuditLog.action == action)
            .order_by(col(AuditLog.created_at).desc(), col(AuditLog.id).desc())
        )
        return list(rows)


@pytest.fixture(scope="module")
def history() -> Generator[History]:
    # Keep fixed audit rows out of other modules without ever truncating history.
    with temporary_database() as engine, Session(engine) as db:
        command.upgrade(Config("alembic.ini"), "head")
        data = History(db, {}, [])
        data.admin = _token(data.account())
        actor_id = uuid4()
        ids = sorted((uuid4() for _ in range(501)), reverse=True)
        data.ids = [str(identity) for identity in ids]
        for i, identity in enumerate(ids):
            db.add(
                AuditLog(
                    id=identity,
                    actor_id=actor_id,
                    actor_email=EMAIL,
                    actor_role=UserRole.OPERATOR,
                    action="order.cancel",
                    resource_type="order",
                    resource_id=ORDER if i == 0 else uuid4(),
                    summary=' =取消,"A%_\\/B"' if i == 0 else "取消订单，退回 2 件",
                    detail_json=DETAIL,
                    ip_address=IPv6Address("2001:db8::1"),
                    created_at=DAY + timedelta(days=1, microseconds=-1)
                    if i == 0
                    else DAY,
                )
            )
        for stamp in (DAY - timedelta(microseconds=1), DAY + timedelta(days=1)):
            db.add(
                AuditLog(
                    action="auth.login_failure",
                    resource_type="auth",
                    summary="登录失败",
                    detail_json={
                        "source": "anonymous",
                        "reason_code": "LOGIN_REJECTED",
                    },
                    created_at=stamp,
                )
            )
        db.commit()
        yield data


def test_read_only_openapi(client: TestClient, history: History) -> None:
    paths = app.openapi()["paths"]
    assert {path for path in paths if path.startswith(LIST)} == {LIST, EXPORT}
    for path in (LIST, EXPORT):
        assert set(paths[path]) == {"get"}
        endpoint = paths[path]["get"]
        assert endpoint["security"]
        filters = {field["name"]: field["schema"] for field in endpoint["parameters"]}
        assert set(filters) == set(FILTERS) | (
            {"skip", "limit"} if path == LIST else set()
        )
        for name, options in (("action", ACTIONS), ("resource_type", RESOURCES)):
            assert filters[name]["anyOf"][0]["enum"] == sorted(options)
        for code in ("400", "401", "403", "404", "422", "503"):
            assert "application/json" in endpoint["responses"][code]["content"]
        for method in ("POST", "PUT", "PATCH", "DELETE"):
            assert client.request(method, path, headers=history.admin).status_code in (
                404,
                405,
            )
    assert paths[EXPORT]["get"]["responses"]["200"]["content"] == {
        "text/csv": {"schema": {"type": "string", "format": "binary"}}
    }


@pytest.mark.parametrize(
    ("path", "operation"), [(LIST, "audit_list"), (EXPORT, "audit_export")]
)
def test_denied_before_validation(
    client: TestClient, history: History, path: str, operation: str
) -> None:
    operator = history.account(UserRole.OPERATOR)
    inactive = history.account(active=False)
    for headers, status, reason in (
        ({}, 401, "MISSING_AUTH"),
        ({"Authorization": "Bearer invalid"}, 403, "INVALID_AUTH"),
        (_token(uuid4()), 404, "INVALID_AUTH"),
        (_token(inactive), 400, "INACTIVE"),
        (_token(operator), 403, "FORBIDDEN"),
    ):
        before = len(history.events("auth.access_denied"))
        response = client.request(
            "GET", path + "?action=a&action=b", json={}, headers=headers
        )
        assert response.status_code == status
        assert response.headers["cache-control"] == "private, no-store"
        assert "content-disposition" not in response.headers
        after = history.events("auth.access_denied")
        assert len(after) == before + 1
        assert after[0].detail_json == {
            "source": "user" if reason == "FORBIDDEN" else "anonymous",
            "reason_code": reason,
            "operation": operation,
        }
        if reason == "FORBIDDEN":
            assert response.json() == {
                "detail": "The user doesn't have enough privileges"
            }
            assert after[0].actor_id == operator
        else:
            assert after[0].actor_id is None
            assert after[0].actor_role is None
            assert after[0].actor_email is None


def test_rejects_bad_filters_without_echo(client: TestClient, history: History) -> None:
    for path in (LIST, EXPORT):
        bad = [
            "unknown=secret-sentinel",
            "secret-sentinel=value",
            "action=secret-sentinel",
            "resource_type=secret-sentinel",
            "action=user.create&action=user.create",
            "keyword=x&keyword=y",
            "keyword=" + "x" * 101,
            "actor_email=" + "x" * 256,
            "start_date=2024-01-01T00:00:00Z",
            "end_date=1234567890",
            "start_date=2024-02-01&end_date=2024-01-01",
            "end_date=2023-02-29",
            "end_date=9999-12-31",
            "start_date=2024-1-2",
            "keyword=%00",
        ]
        if path == LIST:
            bad.extend(
                ["skip=-1", "limit=0", "limit=101", "limit=1.0", "skip=1&skip=2"]
            )
        else:
            bad.extend(["limit=1", "skip=0"])
        for query in bad:
            response = client.get(f"{path}?{query}", headers=history.admin)
            assert response.status_code == 422, query
            assert "secret-sentinel" not in response.text
            assert isinstance(response.json()["detail"], str)
            assert "content-disposition" not in response.headers
            assert response.headers["cache-control"] == "private, no-store"
        body = client.request(
            "GET", path, headers=history.admin, json={"secret-sentinel": 1}
        )
        assert body.status_code == 422 and "secret-sentinel" not in body.text


def test_filters_sort_pagination_and_csv(client: TestClient, history: History) -> None:
    def read(**params: Any) -> dict[str, Any]:
        response = client.get(LIST, headers=history.admin, params=params)
        assert response.status_code == 200
        assert response.headers["cache-control"] == "private, no-store"
        body = response.json()
        assert isinstance(body, dict)
        return body

    for params in (
        {"action": "order.cancel"},
        {"resource_type": "order"},
        {"actor_email": EMAIL.swapcase()},
        {"keyword": " 取消 "},
        FILTERS,
        {**FILTERS, "action": "  ", "resource_type": "  ", "keyword": " "},
    ):
        assert read(**params)["count"] == len(history.ids)
    assert (
        read(start_date=FILTERS["start_date"], action="auth.login_failure")["count"]
        == 1
    )
    assert read(end_date=FILTERS["end_date"], action="auth.login_failure")["count"] == 1
    assert read(action="order.cancel", resource_type="auth") == {"data": [], "count": 0}
    assert read(actor_email=EMAIL[1:])["count"] == 0
    assert read(keyword="manual")["count"] == 0
    for keyword in (str(ORDER).upper(), "a%_\\/b", "%", "_", "\\", "/"):
        page = read(keyword=keyword, resource_type="order")
        assert page["count"] == 1
        assert page["data"][0]["id"] == history.ids[0]

    data = []
    for offset in range(0, len(history.ids), 100):
        page = read(**FILTERS, skip=offset)
        assert page["count"] == len(history.ids)
        assert len(page["data"]) == min(len(history.ids) - offset, 100)
        data.extend(page["data"])
    assert [row["id"] for row in data] == history.ids
    assert read(**FILTERS, skip=501, limit=20) == {"data": [], "count": 501}
    first = data[0]
    assert first["created_at"] == "2001-01-03T23:59:59.999999Z"
    assert first["actor_email"] == EMAIL and first["ip_address"] == "2001:db8::1"
    assert first["summary"].startswith(" =") and first["detail_json"] == DETAIL
    assert set(first) == set(HEADER.split(","))
    assert data[-1]["created_at"] == "2001-01-03T00:00:00Z"

    response = client.get(EXPORT, headers=history.admin, params=FILTERS)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "private, no-store"
    assert response.headers["content-type"] == "text/csv; charset=utf-8"
    assert re.fullmatch(
        r'attachment; filename="audit-logs-[0-9]{8}T[0-9]{6}Z.csv"',
        response.headers["content-disposition"],
    )
    assert response.content.startswith(("\ufeff" + HEADER + '\r\n"').encode())
    assert response.content.endswith(b'"\r\n')
    assert b"\n" not in response.content.replace(b"\r\n", b"")
    rows = list(csv.DictReader(StringIO(response.content.decode("utf-8-sig"))))
    for index, (row, original) in enumerate(zip(rows, data, strict=True)):
        assert row["detail_json"] == json.dumps(
            original["detail_json"], ensure_ascii=False, separators=(",", ":")
        )
        assert row == {
            **original,
            "actor_email": "'" + EMAIL,
            "detail_json": row["detail_json"],
            "summary": ("'" if index == 0 else "") + original["summary"],
        }
    assert history.events("audit_log.export")[0].detail_json == {
        "source": "user",
        "row_count": 501,
    }


def test_empty_anonymous_and_export_self_exclusion(
    client: TestClient, history: History
) -> None:
    empty = client.get(
        EXPORT, headers=history.admin, params={"keyword": "secret-sentinel"}
    )
    assert empty.content == ("\ufeff" + HEADER + "\r\n").encode()
    before = history.events("audit_log.export")
    assert before[0].detail_json == {"source": "user", "row_count": 0}
    assert "secret-sentinel" not in before[0].summary
    current = client.get(
        EXPORT, headers=history.admin, params={"action": "audit_log.export"}
    )
    rows = csv.DictReader(StringIO(current.content.decode("utf-8-sig")))
    assert [row["id"] for row in rows] == [str(entry.id) for entry in before]
    assert len(history.events("audit_log.export")) == len(before) + 1
    anonymous = client.get(
        EXPORT, headers=history.admin, params={"action": "auth.login_failure"}
    )
    row = next(csv.DictReader(StringIO(anonymous.content.decode("utf-8-sig"))))
    for field in ("actor_id", "actor_email", "actor_role", "resource_id", "ip_address"):
        assert row[field] == ""


@pytest.mark.parametrize(
    "value",
    [
        "=1+1",
        "+ops@example.test",
        "-1",
        "@user",
        "\tfoo",
        "\rbar",
        "\nbaz",
        "\ufeff +value",
        "\u200b\u2060  =value",
        "\x01\x7f@sum",
        "\u00a0 -value",
    ],
)
def test_formula_prefixes(value: str) -> None:
    assert audit_logs._csv_cell(value) == "'" + value
    assert audit_logs._csv_cell("普通单元格" + value) == "普通单元格" + value


def test_untrusted_detail_never_reaches_json_or_csv() -> None:
    event = AuditLog(
        action="auth.login_failure",
        resource_type="auth",
        summary="登录失败",
        detail_json={
            "source": "anonymous",
            "reason_code": "LOGIN_REJECTED",
            "extra": {"CoOkIe": "secret-sentinel"},
        },
    )
    with pytest.raises(AuditError):
        AuditLogPublic.model_validate(event)


def test_list_count_and_page_share_snapshot(
    client: TestClient, history: History
) -> None:
    engine = history.db.get_bind()
    phrase = uuid4().hex

    def append() -> None:
        with Session(engine) as writer:
            writer.add(
                AuditLog(
                    action="auth.recovery_request",
                    resource_type="auth",
                    summary=phrase,
                    detail_json={"source": "anonymous"},
                )
            )
            writer.commit()

    append()

    def concurrent_write(
        conn: Connection,
        _cursor: Any,
        statement: str,
        *_args: Any,
    ) -> None:
        if statement.startswith("SELECT count(") and "audit_logs" in statement:
            assert (
                conn.exec_driver_sql("SHOW transaction_isolation").scalar_one()
                == "repeatable read"
            )
            assert (
                conn.exec_driver_sql("SHOW transaction_read_only").scalar_one() == "on"
            )
            append()

    event.listen(engine, "after_cursor_execute", concurrent_write)
    try:
        result = client.get(
            LIST, headers=history.admin, params={"keyword": phrase}
        ).json()
        assert result["count"] == len(result["data"]) == 1
    finally:
        event.remove(engine, "after_cursor_execute", concurrent_write)
    assert (
        client.get(LIST, headers=history.admin, params={"keyword": phrase}).json()[
            "count"
        ]
        == 2
    )


@pytest.fixture
def files(monkeypatch: pytest.MonkeyPatch) -> list[IO[str]]:
    opened: list[IO[str]] = []

    def record(**kwargs: Any) -> IO[str]:
        file = TemporaryFile(**kwargs)
        opened.append(file)
        return file

    monkeypatch.setattr(audit_logs, "TemporaryFile", record)
    return opened


def test_export_rechecks_authorization(
    client: TestClient,
    history: History,
    monkeypatch: pytest.MonkeyPatch,
    files: list[IO[str]],
) -> None:
    identity = history.account()
    headers = _token(identity)
    before = len(history.events("audit_log.export"))
    write = audit_logs._write_csv

    def demote(session: Session, filters: AuditLogFilters, file: IO[str]) -> int:
        count = write(session, filters, file)
        assert not session.in_transaction()
        with Session(session.get_bind()) as writer:
            user = writer.get(User, identity)
            assert user is not None
            user.role = UserRole.OPERATOR
            writer.commit()
        return count

    monkeypatch.setattr(audit_logs, "_write_csv", demote)
    response = client.get(EXPORT, headers=headers)
    assert response.status_code == 403
    assert "content-disposition" not in response.headers
    assert len(files) == 1 and files[0].closed
    assert len(history.events("audit_log.export")) == before
    denied = history.events("auth.access_denied")[0]
    assert denied.actor_id == identity and denied.actor_role == "operator"
    assert denied.detail_json["operation"] == "audit_export"
    for path in (LIST, EXPORT):
        assert client.get(path, headers=headers).status_code == 403


def test_expiry_during_export_discards_file_and_identity(
    client: TestClient,
    history: History,
    monkeypatch: pytest.MonkeyPatch,
    files: list[IO[str]],
) -> None:
    write = audit_logs._write_csv
    before = len(history.events("audit_log.export"))

    def expired(*_args: Any, **_kwargs: Any) -> None:
        raise jwt.ExpiredSignatureError

    def expire(session: Session, filters: AuditLogFilters, file: IO[str]) -> int:
        count = write(session, filters, file)
        monkeypatch.setattr(jwt, "decode", expired)
        return count

    monkeypatch.setattr(audit_logs, "_write_csv", expire)
    response = client.get(EXPORT, headers=history.admin)
    assert response.status_code == 403 and "content-disposition" not in response.headers
    assert len(files) == 1 and files[0].closed
    assert len(history.events("audit_log.export")) == before
    denied = history.events("auth.access_denied")[0]
    assert denied.actor_id is None and denied.detail_json == {
        "operation": "audit_export",
        "reason_code": "INVALID_AUTH",
        "source": "anonymous",
    }


@pytest.mark.parametrize(
    ("path", "fail"),
    [
        (LIST, "audit_query"),
        (EXPORT, "_csv_cell"),
        (EXPORT, "append_audit"),
    ],
)
def test_sensitive_failures(
    client: TestClient,
    history: History,
    monkeypatch: pytest.MonkeyPatch,
    files: list[IO[str]],
    path: str,
    fail: str,
) -> None:
    before = len(history.events("audit_log.export"))
    error = AuditError() if fail == "append_audit" else OSError("secret-sentinel")
    monkeypatch.setattr(audit_logs, fail, Mock(side_effect=error))
    response = client.get(path, headers=history.admin)
    assert response.status_code == 503
    assert response.headers["cache-control"] == "private, no-store"
    assert response.json() == {"detail": "审计服务暂不可用，请稍后重试"}
    assert "content-disposition" not in response.headers
    assert len(files) == (1 if path == EXPORT else 0)
    assert all(file.closed for file in files)
    assert len(history.events("audit_log.export")) == before


def test_file_cleanup_on_success_and_disconnect(
    client: TestClient,
    history: History,
    files: list[IO[str]],
) -> None:
    before = len(history.events("audit_log.export"))
    assert client.get(EXPORT, headers=history.admin).status_code == 200
    assert len(files) == 1 and files[0].closed

    scope: Scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.4"},
        "method": "GET",
        "path": EXPORT,
        "scheme": "http",
        "http_version": "1.1",
        "query_string": b"",
        "client": ("192.0.2.1", 1234),
        "server": ("testserver", 80),
        "headers": [(b"authorization", history.admin["Authorization"].encode())],
    }

    async def receive() -> Message:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: Message) -> None:
        if message["type"] == "http.response.start":
            assert message["status"] == 200
        if message["type"] == "http.response.body":
            assert not files[1].closed
            raise OSError("client disconnected")

    with pytest.raises(ClientDisconnect):
        asyncio.run(app(scope, receive, send))
    assert len(files) == 2 and files[1].closed
    assert len(history.events("audit_log.export")) == before + 2
