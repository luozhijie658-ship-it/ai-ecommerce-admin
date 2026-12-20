"""Reconcile committed business records with immutable audit snapshots."""

from collections.abc import Generator
from datetime import timedelta
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from psycopg.errors import SerializationFailure
from sqlalchemy import event
from sqlalchemy.exc import OperationalError
from sqlmodel import Session, select

from app import rpa_worker
from app.audit import AuditError
from app.core.config import settings
from app.core.db import init_db
from app.models import AuditLog, Order, RpaToken, get_datetime_utc
from tests.api.routes import test_orders as orders
from tests.api.routes import test_rpa as rpa
from tests.api.routes import test_support as docs
from tests.api.routes import test_support_sessions as support
from tests.api.routes.test_inventory import ALERTS, STOCKS, keyed
from tests.conftest import temporary_database
from tests.utils.audit import events
from tests.utils.user import authentication_token_from_email
from tests.utils.utils import get_superuser_token_headers

type Headers = dict[str, str]
type Operations = tuple[Session, Headers, Headers]


@pytest.fixture(scope="module")
def operations(client: TestClient) -> Generator[Operations]:
    # Keep both the worker queue and the available support evidence isolated.
    with temporary_database() as engine, Session(engine) as db:
        command.upgrade(Config("alembic.ini"), "head")
        init_db(db)
        admin = get_superuser_token_headers(client)
        operator = authentication_token_from_email(
            client=client, email=settings.EMAIL_TEST_USER, db=db
        )
        yield db, admin, operator


def stock_events(db: Session, product_id: str) -> list[AuditLog]:
    return [row for row in events(db, product_id) if row.resource_type == "inventory"]


def test_order_audit_reconciles_paid_cancellation(
    operations: Operations, client: TestClient
) -> None:
    db, admin, operator = operations
    pid = orders.listed(client, admin, 7)
    key = str(uuid4())
    order = orders.submit(client, operator, {pid: 2}, key=key).json()
    assert orders.submit(client, operator, {pid: 2}, key=key).json() == order
    oid = order["id"]
    path = f"{orders.ORDERS}/{oid}"
    client.patch(
        f"{path}/status", headers=operator, json={"status": "paid"}
    ).raise_for_status()
    first, second = orders.race(
        lambda: client.post(f"{path}/cancel", headers=operator),
        lambda: client.post(f"{path}/cancel", headers=operator),
    )
    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()
    rows = events(db, oid)
    assert [row.action for row in rows] == [
        "order.create",
        "order.status_change",
        "order.cancel",
    ]
    base = {"source": "user", "order_source": "manual", "total_quantity": 2}
    assert [row.detail_json for row in rows] == [
        {**base, "version": 1, "to_status": "pending"},
        {**base, "version": 2, "from_status": "pending", "to_status": "paid"},
        {**base, "version": 3, "from_status": "paid", "to_status": "canceled"},
    ]
    assert rows[-1].summary == "取消订单，退回 2 件"
    _, debit, refund = stock_events(db, pid)
    assert (
        debit.action == "inventory.order_debit"
        and refund.action == "inventory.order_return"
    )
    for row, receipt, before, delta, after in (
        (debit, order, 7, -2, 5),
        (refund, first.json(), 5, 2, 7),
    ):
        assert row.detail_json == {
            "source": "user",
            "inventory_log_id": receipt["inventory_logs"][0]["id"],
            "order_id": oid,
            "quantity_before": before,
            "delta": delta,
            "quantity_after": after,
        }
    assert all(
        row.actor_role == "operator" and str(row.actor_id) == order["requested_by"]
        for row in [*rows, debit, refund]
    )


def test_order_audit_rollback_and_external_alias(
    operations: Operations, client: TestClient
) -> None:
    db, admin, operator = operations
    a, b = sorted(orders.listed(client, admin) for _ in range(2))
    orders.inbound(client, operator, a, 1)
    quantities = {a: 1, b: 2}
    external = f"private-{uuid4()}"
    assert (
        orders.submit(client, operator, quantities, external=external).status_code
        == 409
    )
    assert [row.action for row in stock_events(db, a)] == ["inventory.inbound"]
    orders.inbound(client, operator, b, 2)
    # The order event is written after both stock events. All must roll back.
    with patch("app.orders.append_audit", side_effect=AuditError):
        response = orders.submit(client, operator, quantities, external=external)
    assert response.status_code == 503
    assert (
        db.exec(select(Order).where(Order.external_order_id == external)).first()
        is None
    )
    for pid in (a, b):
        assert [row.action for row in stock_events(db, pid)] == ["inventory.inbound"]
    created = orders.submit(client, operator, quantities, external=external).json()
    assert (
        orders.submit(client, operator, quantities, external=external).json() == created
    )
    (row,) = events(db, created["id"])
    assert row.detail_json["order_source"] == "external_sync"
    assert row.detail_json["total_quantity"] == 3
    assert external not in row.summary + str(row.detail_json)
    for pid in (a, b):
        assert len(stock_events(db, pid)) == 2


def test_stock_audit_excludes_noop_counts_replays_and_notes(
    operations: Operations, client: TestClient
) -> None:
    db, admin, operator = operations
    pid = orders.listed(client, admin)
    path = f"{STOCKS}/{pid}"
    marker = f"note-{uuid4()}"
    headers = keyed(operator)
    for _ in range(2):
        client.post(
            f"{path}/inbound", headers=headers, json={"quantity": 7, "note": marker}
        ).raise_for_status()
        client.patch(
            f"{path}/threshold", headers=admin, json={"threshold": 5}
        ).raise_for_status()
    for count in (7, 3, 3):
        client.post(
            f"{path}/count", headers=keyed(operator), json={"counted_stock": count}
        ).raise_for_status()
    aid = client.get(path, headers=operator).json()["alert"]["id"]
    for _ in range(2):
        client.post(f"{ALERTS}/{aid}/acknowledge", headers=operator).raise_for_status()
    inbound, limit, adjusted = stock_events(db, pid)
    assert inbound.action == "inventory.inbound" and inbound.detail_json["delta"] == 7
    assert marker not in inbound.summary + str(inbound.detail_json)
    assert limit.action == "inventory.threshold_change" and limit.actor_role == "admin"
    assert limit.detail_json == {
        "source": "user",
        "from_threshold": 0,
        "to_threshold": 5,
    }
    assert adjusted.action == "inventory.adjust" and adjusted.detail_json["delta"] == -4
    (ack,) = events(db, aid)
    assert ack.action == "inventory_alert.acknowledge" and ack.actor_role == "operator"


def test_order_audit_retries_the_entire_transaction(
    operations: Operations, client: TestClient
) -> None:
    db, admin, operator = operations
    pid = orders.listed(client, admin, 4)
    attempts: list[str] = []

    def interrupt_first_commit(session: Session) -> None:
        # Both rows are already visible inside this uncommitted transaction.
        debit = stock_events(session, pid)[-1]
        oid = debit.detail_json["order_id"]
        assert [row.action for row in events(session, oid)] == ["order.create"]
        attempts.append(oid)
        if len(attempts) == 1:
            raise OperationalError("injected conflict", None, SerializationFailure())

    event.listen(Session, "before_commit", interrupt_first_commit)
    try:
        response = orders.submit(client, operator, {pid: 2})
    finally:
        event.remove(Session, "before_commit", interrupt_first_commit)
    assert response.status_code == 201
    aborted, committed = attempts
    assert not events(db, aborted)
    assert committed == response.json()["id"]
    assert len(events(db, committed)) == 1
    _, debit = stock_events(db, pid)
    assert debit.detail_json["order_id"] == committed and debit.actor_role == "operator"


def test_rpa_credentials_audited_by_internal_id_only(
    operations: Operations, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    db, admin, _ = operations
    monkeypatch.setattr(settings, "RPA_CLIENT_URL", "https://yingdao.example.invalid")
    first = rpa.issue(client, admin)
    second = rpa.issue(client, admin, rotate_token_id=first["token_id"])
    old, new = (
        db.exec(select(RpaToken).where(RpaToken.token_id == issued["token_id"])).one()
        for issued in (first, second)
    )
    signed = rpa.sign(second["token"])
    assert (
        client.post(rpa.PULL, headers=signed, content=rpa.PULL_BODY).status_code == 200
    )
    before = set(db.exec(select(AuditLog.id)))
    assert (
        client.post(rpa.PULL, headers=signed, content=rpa.PULL_BODY).status_code == 401
    )
    (denied,) = [row for row in db.exec(select(AuditLog)) if row.id not in before]
    assert (
        denied.action == "auth.rpa_denied"
        and denied.actor_id is denied.resource_id is None
    )
    assert denied.detail_json == {
        "source": "anonymous",
        "reason_code": "RPA_AUTH_REJECTED",
    }
    for _ in range(2):
        assert (
            client.delete(f"{rpa.TOKENS}/{new.token_id}", headers=admin).status_code
            == 204
        )
    (created,) = events(db, str(old.id))
    rotation, revoked = events(db, str(new.id))
    assert created.action == "rpa_token.create" and revoked.action == "rpa_token.revoke"
    assert rotation.action == "rpa_token.rotate" and rotation.actor_role == "admin"
    assert rotation.detail_json == {"source": "user", "previous_id": str(old.id)}
    data = str([row.model_dump() for row in (created, rotation, revoked, denied)])
    for private in (
        old.token_id,
        new.token_id,
        old.token_hash,
        new.token_hash,
        first["token"],
        second["token"],
        signed["X-RPA-Nonce"],
        signed["X-RPA-Signature"],
    ):
        assert private not in data


def test_rpa_claim_heartbeat_replay_and_recovery(
    operations: Operations, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    db, admin, operator = operations
    monkeypatch.setattr(settings, "RPA_CLIENT_URL", "https://yingdao.example.invalid")
    issued = rpa.issue(client, admin)
    token = issued["token"]
    body = {**rpa.report(), "provider": "yingdao"}
    a, b = (rpa.enqueue(client, operator, body) for _ in range(2))
    assert {job["task_id"] for job in rpa.pull(client, token).json()["data"]} == {a, b}
    assert rpa.pull(client, token).json()["count"] == 0
    # A failed business transaction rolls back the state change, not the
    # independent anti-replay nonce committed by SignedRequest.
    with patch("app.rpa.append_audit", side_effect=AuditError):
        response = rpa.callback(
            client, token, a, rpa.receipt("running", executor_id=rpa.EXECUTOR)
        )
    assert response.status_code == 503
    assert rpa.details(client, operator, a)["status"] == "dispatched"
    assert client.send(response.request).status_code == 401
    for _ in range(2):
        running = rpa.receipt("running", executor_id=rpa.EXECUTOR)
        assert rpa.callback(client, token, a, running).status_code == 200
    marker = f"untrusted-{uuid4()}"
    failed = rpa.receipt("failed", error_code=marker, error_detail=token)
    for _ in range(2):
        assert rpa.callback(client, token, a, failed).status_code == 200
    assert rpa.retry(client, operator, a).status_code == 202
    assert (
        client.delete(f"{rpa.TOKENS}/{issued['token_id']}", headers=admin).status_code
        == 204
    )
    after = get_datetime_utc() + timedelta(seconds=settings.RPA_LEASE_SECONDS + 1)
    rpa_worker.run_once(db.get_bind(), clock=lambda: after)
    enqueued, dispatched, started, failure, retried, unconfigured = events(db, a)
    assert enqueued.action == "rpa_task.enqueue" and enqueued.actor_role == "operator"
    assert dispatched.action == "rpa_task.dispatch" and dispatched.actor_id is None
    assert dispatched.detail_json == {
        "source": "rpa_client",
        "provider": "yingdao",
        "scenario": "report_export",
        "attempt_no": 1,
        "from_status": "queued",
        "to_status": "dispatched",
    }
    assert (
        started.action == "rpa_task.start"
        and started.detail_json["source"] == "rpa_client"
    )
    assert failure.action == "rpa_task.finish"
    assert failure.detail_json["error_code"] == "RPA_EXECUTION_FAILED"
    assert marker not in failure.summary + str(failure.detail_json)
    assert token not in failure.summary + str(failure.detail_json)
    assert retried.action == "rpa_task.retry" and retried.detail_json["attempt_no"] == 2
    assert (
        unconfigured.action == "rpa_task.finish"
        and unconfigured.detail_json["from_status"] == "queued"
    )
    assert unconfigured.detail_json["error_code"] == "RPA_CONFIG_MISSING"
    _, other_dispatch, expired = events(db, b)
    assert other_dispatch.detail_json == dispatched.detail_json
    assert (
        expired.action == "rpa_task.finish"
        and expired.detail_json["source"] == "worker"
    )
    assert expired.detail_json["from_status"] == "dispatched"
    assert expired.detail_json["error_code"] == "RPA_LEASE_TIMEOUT"


def test_mock_rpa_worker_audit_excludes_duplicate_callback(
    operations: Operations, client: TestClient
) -> None:
    db, _, operator = operations
    task = rpa.enqueue(client, operator, rpa.report())
    assert rpa_worker.run_once(db.get_bind(), faults={UUID(task): "duplicate"}) == 1
    _, *rows = events(db, task)
    assert [row.action for row in rows] == [
        "rpa_task.dispatch",
        "rpa_task.start",
        "rpa_task.finish",
    ]
    assert all(
        row.detail_json["source"] == "worker"
        and row.actor_id is None
        and row.ip_address is None
        for row in rows
    )
    assert rows[-1].detail_json["to_status"] == "succeeded"


def test_document_and_chat_audit_omit_content_and_replays(
    operations: Operations, client: TestClient
) -> None:
    db, admin, operator = operations
    doc = docs.create(client, admin, title="发货时间", body=support.SHIPPING)
    url = f"{docs.DOCUMENTS}/{doc['id']}"
    chat = support.chat(client, operator)
    key = str(uuid4())
    for _ in range(2):
        answer = support.ask(client, operator, chat, support.QUESTION, key=key)
        assert answer.json()["answer"]["outcome"] == "answered"
    marker = f"private-{uuid4()}"
    updated = client.patch(
        url,
        headers=admin,
        json={
            "expected_version": 1,
            "kind": "faq",
            "body": marker + "\n\n" + marker,
        },
    ).json()
    assert updated["chunk_count"] == 2
    assert (
        client.patch(
            url, headers=admin, json={"expected_version": 2, "kind": "faq"}
        ).json()
        == updated
    )
    docs.delete(client, admin, updated)
    with patch("app.support.append_audit", side_effect=AuditError):
        assert support.ask(client, operator, chat, marker).status_code == 503
    assert client.get(chat, headers=operator).json()["count"] == 2
    support.handoff(support.ask(client, operator, chat, marker))
    rows = events(db, doc["id"])
    assert [row.action for row in rows] == [
        "kb_document.upload",
        "kb_document.update",
        "kb_document.delete",
    ]
    assert all(row.actor_role == "admin" for row in rows)
    assert rows[0].detail_json == {
        "source": "user",
        "kind": "policy",
        "version": 1,
        "chunk_count": 1,
    }
    assert (
        rows[1].detail_json
        == rows[2].detail_json
        == {
            "source": "user",
            "kind": "faq",
            "version": 2,
            "chunk_count": 2,
        }
    )
    turns = events(db, chat.split("/")[-2])
    assert [row.action for row in turns] == [
        "support_session.create",
        "support_session.ask",
        "support_session.ask",
    ]
    assert all(row.actor_role == "operator" for row in turns)
    assert [row.detail_json for row in turns] == [
        {"source": "user"},
        {"source": "user", "turn_no": 1, "outcome": "answered"},
        {"source": "user", "turn_no": 2, "outcome": "handoff"},
    ]
    for row in rows + turns:
        for private in (marker, "订单咨询", support.SHIPPING, support.QUESTION, key):
            assert private not in row.summary + str(row.detail_json)
