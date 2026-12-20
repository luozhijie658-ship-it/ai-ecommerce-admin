"""Security events and pre-change identities, using real requests and transactions."""

import logging
from collections.abc import Generator
from typing import Any
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import Connection, Engine, event
from sqlmodel import Session, col, select

from app import audit, worker
from app.api import audit_http
from app.core.config import settings
from app.core.db import init_db
from app.main import app
from app.models import AuditLog, Item, User
from app.utils import generate_password_reset_token
from tests.conftest import temporary_database
from tests.test_support_migrations import SUPPORT, _seed_business
from tests.utils.audit import events
from tests.utils.user import user_authentication_headers
from tests.utils.utils import (
    get_superuser_token_headers,
    random_email,
    random_lower_string,
)

API = settings.API_V1_STR
USERS = f"{API}/users/"
ITEMS = f"{API}/items/"
SENTINEL = "PRIVATE_audit_marker"


@pytest.fixture(scope="module")
def history() -> Generator[Session]:
    with temporary_database() as engine, Session(engine) as session:
        command.upgrade(Config("alembic.ini"), "head")
        init_db(session)
        init_db(session)
        first = session.exec(select(AuditLog)).one()
        assert first.action == "user.create" and first.detail_json == {
            "source": "system"
        }
        assert first.actor_id is None and first.ip_address is None
        yield session


def rows(db: Session) -> list[AuditLog]:
    return list(
        db.exec(select(AuditLog).order_by(col(AuditLog.created_at), col(AuditLog.id)))
    )


def test_account_snapshots_and_separate_patch_events(
    client: TestClient, history: Session
) -> None:
    admin = get_superuser_token_headers(client)
    data = {
        "email": random_email(),
        "password": random_lower_string(),
        "full_name": SENTINEL,
    }
    with patch.object(settings, "SMTP_HOST", None):
        created = client.post(USERS, headers=admin, json=data)
    assert created.status_code == 200
    key = created.json()["id"]
    url = USERS + key
    auth = user_authentication_headers(
        client=client, email=data["email"], password=data["password"]
    )
    old = data["email"]
    email = random_email()
    for _ in range(2):
        assert (
            client.patch(USERS + "me", headers=auth, json={"email": email}).status_code
            == 200
        )
    body = {"current_password": data["password"], "new_password": random_lower_string()}
    assert (
        client.patch(USERS + "me/password", headers=auth, json=body).status_code == 200
    )
    update = {
        "email": random_email(),
        "full_name": "another" + SENTINEL,
        "role": "admin",
        "is_active": False,
        "password": random_lower_string(),
    }
    assert client.patch(url, headers=admin, json=update).status_code == 200
    assert (
        client.patch(
            url, headers=admin, json={"role": "admin", "is_active": False}
        ).status_code
        == 200
    )
    assert client.delete(url, headers=admin).status_code == 200
    entries = events(history, key)
    assert [r.action for r in entries] == [
        "user.create",
        "auth.login_success",
        "user.update",
        "user.password_change",
        "user.update",
        "user.role_change",
        "user.active_change",
        "user.password_change",
        "user.delete",
    ]
    assert entries[1].actor_id == entries[2].actor_id == UUID(key)
    assert entries[1].actor_email == entries[2].actor_email == old
    assert entries[3].actor_email == email
    assert all(
        r.actor_role == "admin" and r.actor_id == entries[0].actor_id
        for r in entries[4:]
    )
    assert entries[4].detail_json == {
        "source": "user",
        "changed_fields": ["email", "full_name"],
    }
    assert entries[5].detail_json == {
        "source": "user",
        "from_role": "operator",
        "to_role": "admin",
    }
    assert entries[6].detail_json == {
        "source": "user",
        "from_active": True,
        "to_active": False,
    }
    assert history.get(User, UUID(key)) is None
    for secret in (
        data["password"],
        update["password"],
        body["new_password"],
        SENTINEL,
        auth["Authorization"][7:],
    ):
        assert str(secret) not in str([r.model_dump() for r in entries])


def test_recovery_and_anonymous_registration(
    client: TestClient, history: Session
) -> None:
    admin = get_superuser_token_headers(client)
    email = random_email()
    start = len(rows(history))
    created = client.post(
        f"{API}/private/users/",
        json={"email": email, "password": random_lower_string(), "full_name": SENTINEL},
    )
    key = created.json()["id"]
    with patch("app.api.routes.login.send_email") as send:
        for target in (email, random_email()):
            assert client.post(f"{API}/password-recovery/{target}").status_code == 200
        send.assert_called_once()
    assert (
        client.post(
            f"{API}/password-recovery-html-content/{email}", headers=admin
        ).status_code
        == 200
    )
    token = generate_password_reset_token(email=email)
    assert (
        client.post(
            f"{API}/reset-password/",
            json={"token": token, "new_password": random_lower_string()},
        ).status_code
        == 200
    )
    entries = rows(history)[start:]
    assert [r.action for r in entries] == [
        "user.create",
        "auth.recovery_request",
        "auth.recovery_request",
        "user.recovery_preview",
        "user.password_reset",
    ]
    assert all(
        r.detail_json == {"source": "anonymous"} and r.actor_email is None
        for r in entries[:3] + entries[4:]
    )
    assert entries[3].actor_role == "admin" and entries[3].detail_json == {
        "source": "user"
    }
    assert entries[3].resource_id == entries[4].resource_id == UUID(key)
    text = str([r.model_dump() for r in entries])
    assert email not in text and token not in text and SENTINEL not in text


def test_item_noop_and_self_delete(client: TestClient, history: Session) -> None:
    email, password = random_email(), random_lower_string()
    key = client.post(
        f"{API}/private/users/",
        json={"email": email, "password": password, "full_name": "demo"},
    ).json()["id"]
    auth = user_authentication_headers(client=client, email=email, password=password)
    item = client.post(ITEMS, headers=auth, json={"title": SENTINEL}).json()["id"]
    for _ in range(2):
        assert (
            client.put(
                ITEMS + item, headers=auth, json={"description": SENTINEL}
            ).status_code
            == 200
        )
    assert client.delete(ITEMS + item, headers=auth).status_code == 200
    assert client.delete(USERS + "me", headers=auth).status_code == 200
    changes = events(history, item)
    assert [r.action for r in changes] == ["item.create", "item.update", "item.delete"]
    assert all(
        r.detail_json == {"source": "user"} and r.actor_email == email for r in changes
    )
    deleted = events(history, key)[-1]
    assert deleted.actor_email == email and deleted.action == "user.delete"
    assert SENTINEL not in str([r.model_dump() for r in changes])


@pytest.mark.parametrize("peer", ["192.0.2.10", "2001:db8::1", "testclient"])
def test_failed_identity_requests_ignore_proxy_headers(
    history: Session, peer: str
) -> None:
    before = len(rows(history))
    with TestClient(
        app,
        client=(peer, 1234),
        headers={
            "X-Forwarded-For": "203.0.113.1",
            "Cookie": "id=" + SENTINEL,
            "X-API-Key": SENTINEL,
            "X-RPA-Signature": SENTINEL,
            "Authorization": "Bearer " + SENTINEL,
        },
    ) as client:
        assert (
            client.post(
                f"{API}/login/access-token",
                data={"username": SENTINEL, "password": SENTINEL},
            ).status_code
            == 400
        )
        assert (
            client.post(
                f"{API}/reset-password/",
                json={"token": SENTINEL, "new_password": SENTINEL},
            ).status_code
            == 400
        )
        assert client.get(USERS + "me").status_code == 403
    failed = rows(history)[before:]
    assert [(r.action, r.detail_json["reason_code"]) for r in failed] == [
        ("auth.login_failure", "LOGIN_REJECTED"),
        ("auth.reset_failure", "RESET_REJECTED"),
        ("auth.access_denied", "INVALID_AUTH"),
    ]
    for row in failed:
        assert row.actor_email is None and row.actor_role is None
        assert row.actor_id is None and row.resource_id is None
        assert row.detail_json["source"] == "anonymous"
        assert (
            str(row.ip_address) == peer
            if peer != "testclient"
            else row.ip_address is None
        )
        assert SENTINEL not in str(row.model_dump())


def test_independent_refusal_does_not_commit_business(
    client: TestClient, history: Session
) -> None:
    before = len(rows(history))

    def reject(*, session: Session, email: str, password: str) -> None:
        session.add(User(email=email, hashed_password=password))
        session.flush()
        return None

    email = random_email()
    with patch("app.api.routes.login.crud.authenticate", reject):
        response = client.post(
            f"{API}/login/access-token", data={"username": email, "password": SENTINEL}
        )
    assert response.status_code == 400
    assert history.exec(select(User).where(User.email == email)).first() is None
    assert [r.action for r in rows(history)[before:]] == ["auth.login_failure"]


def test_audit_failure_rolls_back_but_never_grants_access(
    client: TestClient, history: Session, caplog: pytest.LogCaptureFixture
) -> None:
    auth = get_superuser_token_headers(client)
    before = len(rows(history))

    def fail(_conn: Connection, _cursor: Any, statement: str, *_args: Any) -> None:
        if statement.startswith("INSERT INTO audit_logs"):
            raise RuntimeError(SENTINEL)

    bind = history.get_bind()
    event.listen(bind, "before_cursor_execute", fail)
    try:
        error = client.post(ITEMS, headers=auth, json={"title": SENTINEL})
        assert error.status_code == 503 and error.json() == {
            "detail": audit.UNAVAILABLE
        }
        denied = client.get(USERS)
        assert denied.status_code == 401
        assert SENTINEL not in caplog.text
        assert "Request remains denied" in caplog.text
    finally:
        event.remove(bind, "before_cursor_execute", fail)
    assert history.exec(select(Item).where(Item.title == SENTINEL)).first() is None
    assert len(rows(history)) == before


def test_service_rejects_non_whitelisted_details(
    history: Session, caplog: pytest.LogCaptureFixture
) -> None:
    assert (
        len(audit.ACTIONS) == 61
        and len({key.split(".")[0] for key in audit.ACTIONS}) == 18
    )
    context = audit.AuditContext("user", uuid4(), random_email(), "operator")
    before = len(rows(history))
    bad: list[tuple[str, dict[str, Any]]] = [
        ("user.update", {"changed_fields": ["email", {"Cookie": SENTINEL}]}),
        ("user.update", {"changed_fields": ["password"]}),
        ("user.update", {"changed_fields": ["email\n"]}),
        ("user.update", {"changed_fields": ["email", "email"]}),
        ("user.update", {"changed_fields": ["email"], "source": "user"}),
        ("support_session.ask", {"turn_no": True, "outcome": "answered"}),
        ("support_session.ask", {"turn_no": 2**64, "outcome": "answered"}),
        ("support_session.ask", {"turn_no": 1, "outcome": SENTINEL}),
        ("user.active_change", {"from_active": 0, "to_active": True}),
        ("user.password_reset", {"token": SENTINEL}),
        ("item.unknown", {}),
        ("order.cancel", {}),
    ]
    for key in (
        "PaSSworD",
        "password_hash",
        "access_token",
        "Authorization",
        "API_KEY",
        "cookie",
        "signature",
        "nonce",
        "query",
        "prompt",
        "remark",
        "upstream_error",
    ):
        bad.append(("item.create", {key: SENTINEL}))
    for action, facts in bad:
        with pytest.raises(audit.AuditError):
            audit.append_audit(history, context, action, uuid4(), facts)
    assert len(rows(history)) == before
    assert SENTINEL not in caplog.text


def test_missing_table_blocks_worker_and_successful_login(
    migration_engine: Engine, client: TestClient
) -> None:
    command.upgrade(Config("alembic.ini"), SUPPORT)
    _seed_business(migration_engine)
    with pytest.raises(RuntimeError, match="alembic upgrade head"):
        worker.run_once(migration_engine)
    with migration_engine.connect() as conn:
        assert (
            conn.exec_driver_sql("SELECT status FROM listing_tasks").scalar_one()
            == "queued"
        )
    response = client.post(
        f"{API}/login/access-token",
        data={
            "username": settings.FIRST_SUPERUSER,
            "password": settings.FIRST_SUPERUSER_PASSWORD,
        },
    )
    assert response.status_code == 503 and response.json() == {
        "detail": audit.UNAVAILABLE
    }


def test_monitoring_excludes_queries_and_bearer() -> None:
    path = f"{API}/audit-logs/export"
    logger = logging.getLogger("uvicorn.access")
    record = logger.makeRecord(
        logger.name,
        logging.INFO,
        __file__,
        1,
        "%s %s %s %s %s",
        ("client", "GET", path + "?keyword=" + SENTINEL, "1.1", 200),
        None,
    )
    assert logger.filter(record)
    assert SENTINEL not in record.getMessage()
    assert (
        audit_http.filter_monitoring(
            {
                "request": {
                    "url": "https://example.test" + path,
                    "query_string": SENTINEL,
                }
            },
            {},
        )
        is None
    )
