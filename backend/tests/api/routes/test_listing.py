"""Listing API and cross-request transaction tests on PostgreSQL."""

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event
from typing import Any
from unittest.mock import Mock
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy import event
from sqlmodel import Session

from app import worker
from app.core.config import settings
from app.listing_adapters import (
    ListingResult,
    LookupStatus,
    MockAdapter,
    PlatformRejected,
)
from app.models import ListingAttempt, ListingTask, Product
from tests.utils.products import PRODUCT, PRODUCTS, approve_product, create_approved
from tests.utils.user import authentication_token_from_email
from tests.utils.utils import random_email

TASKS = f"{settings.API_V1_STR}/listing/tasks/"
ME = f"{settings.API_V1_STR}/users/me"
type Headers = dict[str, str]


def submit(
    client: TestClient,
    headers: Headers,
    ids: list[str],
    platform: str = "jd",
    key: str | None = None,
) -> Response:
    return client.post(
        TASKS,
        headers={**headers, "Idempotency-Key": key or str(uuid4())},
        json={"platform": platform, "product_ids": ids},
    )


def retry(client: TestClient, headers: Headers, task: str, number: int = 1) -> Response:
    return client.post(
        f"{TASKS}{task}/retry", headers=headers, json={"failed_attempt_no": number}
    )


def details(client: TestClient, headers: Headers, task: str) -> dict[str, Any]:
    response = client.get(TASKS + task, headers=headers)
    assert response.status_code == 200
    data = response.json()
    assert isinstance(data, dict)
    return data


def race(*requests: Callable[[], Response]) -> list[Response]:
    barrier = Barrier(len(requests), timeout=10)

    def send(request: Callable[[], Response]) -> Response:
        barrier.wait()
        return request()

    with ThreadPoolExecutor(max_workers=len(requests)) as pool:
        return list(pool.map(send, requests))


def test_permissions_and_task_ids(
    client: TestClient, normal_user_token_headers: Headers
) -> None:
    headers = normal_user_token_headers
    task = str(uuid4())
    for path in (TASKS, TASKS + task, f"{TASKS}{task}/attempts"):
        assert client.get(path).status_code == 401
    assert client.post(TASKS).status_code == 401
    assert client.post(f"{TASKS}{task}/retry").status_code == 401
    for value, code in ((task, 404), ("invalid", 422)):
        assert client.get(TASKS + value, headers=headers).status_code == code
        assert (
            client.get(f"{TASKS}{value}/attempts", headers=headers).status_code == code
        )
        assert retry(client, headers, value).status_code == code
    for query in (
        {"limit": 101},
        {"status": "listed"},
        {"provider": "invalid"},
        {"password": "x"},
    ):
        assert client.get(TASKS, params=query, headers=headers).status_code == 422


def test_invalid_input(client: TestClient, normal_user_token_headers: Headers) -> None:
    headers = normal_user_token_headers
    pid = str(uuid4())
    body = {"platform": "jd", "product_ids": [pid]}
    assert client.post(TASKS, headers=headers, json=body).status_code == 422
    assert submit(client, headers, [pid], key="invalid").status_code == 422
    keyed = {**headers, "Idempotency-Key": str(uuid4())}
    for invalid in (
        {},
        {"product_ids": [pid]},
        {"platform": "jd"},
        {"platform": "jd", "product_ids": []},
        {**body, "product_ids": [pid, pid.upper()]},
        {**body, "product_ids": [str(uuid4()) for _ in range(101)]},
        {**body, "platform": "unknown"},
        {**body, "provider": "real"},
        {**body, "account": "x"},
        {**body, "url": "https://example.org/"},
    ):
        assert client.post(TASKS, headers=keyed, json=invalid).status_code == 422
    for invalid_retry in (
        {},
        {"failed_attempt_no": 0},
        {"failed_attempt_no": True},
        {"failed_attempt_no": 1, "platform": "jd"},
    ):
        assert (
            client.post(
                f"{TASKS}{pid}/retry", headers=headers, json=invalid_retry
            ).status_code
            == 422
        )


@pytest.mark.parametrize(
    "status", ["pending_review", "rejected", "listed", "delisted", "missing"]
)
def test_mixed_batch_is_atomic(
    client: TestClient, db: Session, superuser_token_headers: Headers, status: str
) -> None:
    headers = superuser_token_headers
    valid = create_approved(client, headers)
    key = str(uuid4())
    other = str(uuid4())
    if status != "missing":
        db.add(Product.model_validate({**PRODUCT, "id": other, "status": status}))
        db.commit()
    response = submit(client, headers, [valid["id"], other], key=key)
    assert response.status_code == (404 if status == "missing" else 409)
    assert client.get(TASKS, headers=headers, params={"batch_id": key}).json() == {
        "data": [],
        "count": 0,
    }


def test_legacy_approval_with_invalid_image_never_reaches_worker(
    client: TestClient, db: Session, superuser_token_headers: Headers
) -> None:
    legacy = Product.model_validate({**PRODUCT, "status": "approved"})
    legacy.image_url = "invalid"
    db.add(legacy)
    db.commit()
    try:
        pid = str(legacy.id)
        assert submit(client, superuser_token_headers, [pid]).status_code == 409
        page = client.get(
            TASKS, headers=superuser_token_headers, params={"product_id": pid}
        )
        assert page.json() == {"data": [], "count": 0}
        fixed = client.put(
            PRODUCTS + pid, headers=superuser_token_headers, json={"image_url": None}
        )
        assert fixed.status_code == 200 and fixed.json()["status"] == "pending_review"
    finally:
        # This fixture bypassed the API to insert an otherwise unreadable image URL.
        db.delete(legacy)
        db.commit()


def test_max_batch_pagination(
    client: TestClient,
    db: Session,
    superuser_token_headers: Headers,
    normal_user_token_headers: Headers,
) -> None:
    products = [
        Product.model_validate({**PRODUCT, "status": "approved"}) for _ in range(100)
    ]
    ids = [str(p.id) for p in products]
    db.add_all(products)
    db.commit()
    result = submit(client, superuser_token_headers, ids, "1688")
    assert result.status_code == 202
    batch = result.json()
    assert [row["product_id"] for row in batch["tasks"]] == sorted(ids)
    filters = {
        "batch_id": batch["batch_id"],
        "status": "queued",
        "platform": "1688",
        "provider": "mock",
    }
    for skip in (0, 90, 100):
        page = client.get(
            TASKS,
            headers=normal_user_token_headers,
            params={**filters, "skip": skip, "limit": 17},
        ).json()
        assert page["count"] == 100
        assert [row["id"] for row in page["data"]] == sorted(
            [task["task_id"] for task in batch["tasks"]], reverse=True
        )[skip : skip + 17]
    for _ in ids:
        worker.run_once(db.get_bind())
    assert (
        client.get(TASKS, headers=superuser_token_headers, params=filters).json()[
            "count"
        ]
        == 0
    )
    filters["status"] = "succeeded"
    assert (
        client.get(TASKS, headers=superuser_token_headers, params=filters).json()[
            "count"
        ]
        == 100
    )


def assert_busy(client: TestClient, headers: Headers, pid: str) -> None:
    path = PRODUCTS + pid
    assert submit(client, headers, [pid], "pinduoduo").status_code == 409
    assert (
        client.patch(
            f"{path}/status", headers=headers, json={"status": "listed"}
        ).status_code
        == 409
    )
    assert (
        client.put(path, headers=headers, json={"sale_price": "11.50"}).status_code
        == 409
    )
    assert client.delete(path, headers=headers).status_code == 409


def test_running_task_excludes_writes_and_other_batches(
    client: TestClient,
    db: Session,
    superuser_token_headers: Headers,
    normal_user_token_headers: Headers,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    admin, operator = superuser_token_headers, normal_user_token_headers
    product = create_approved(client, admin)
    pid, other = product["id"], create_approved(client, admin)["id"]
    task = submit(client, operator, [pid]).json()["tasks"][0]["task_id"]
    publishing, resume = Event(), Event()
    publish = MockAdapter.publish

    def wait_for_checks(
        adapter: MockAdapter, payload: dict[str, Any], sku: UUID, key: UUID
    ) -> ListingResult:
        publishing.set()
        assert resume.wait(timeout=15)
        return publish(adapter, payload, sku, key)

    monkeypatch.setattr(MockAdapter, "publish", wait_for_checks)
    with ThreadPoolExecutor(max_workers=1) as pool:
        running = pool.submit(worker.run_once, db.get_bind())
        try:
            assert publishing.wait(timeout=10)
            current = details(client, operator, task)
            assert current["status"] == "running" and current["started_at"]
            assert current["finished_at"] is None
            assert client.get(PRODUCTS + pid, headers=admin).json() == product
            assert_busy(client, admin, pid)
            assert retry(client, operator, task).status_code == 409
            assert submit(client, admin, [other, pid], "taobao").status_code == 409
            assert (
                client.get(
                    TASKS, headers=operator, params={"product_id": other}
                ).json()["count"]
                == 0
            )
        finally:
            resume.set()
        running.result(timeout=10)
    assert details(client, operator, task)["status"] == "succeeded"


def test_batch_partial_failure_retry_replay_and_relist(
    client: TestClient,
    db: Session,
    superuser_token_headers: Headers,
    normal_user_token_headers: Headers,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    admin, operator = superuser_token_headers, normal_user_token_headers
    products = [create_approved(client, admin) for _ in range(2)]
    ids = [p["id"] for p in products]
    pid = ids[0]
    key = str(uuid4())
    accepted = submit(client, operator, ids, key=key)
    assert accepted.status_code == 202
    batch = accepted.json()
    tasks = {t["product_id"]: t["task_id"] for t in batch["tasks"]}
    task = tasks[pid]
    assert batch == {
        "batch_id": key,
        "platform": "jd",
        "provider": "mock",
        "tasks": [
            {"product_id": p, "task_id": tasks[p], "attempt_no": 1, "status": "queued"}
            for p in sorted(ids)
        ],
    }
    assert retry(client, operator, task).status_code == 409
    assert submit(client, admin, ids, key=key).status_code == 409
    assert submit(client, operator, [pid], key=key).status_code == 409
    assert submit(client, operator, ids, "taobao", key).status_code == 409
    assert_busy(client, admin, pid)
    queued = details(client, admin, task)
    assert queued["status"] == "queued" and queued["approved_version"] == 2
    assert queued["started_at"] is queued["finished_at"] is None
    assert "payload" not in queued
    stored = db.get(ListingTask, UUID(task))
    assert stored and stored.payload == {
        "name": products[0]["name"],
        "category": products[0]["category"],
        "sale_price": products[0]["sale_price"],
        "image_url": None,
    }
    db.commit()
    monkeypatch.setitem(MockAdapter.failures, (UUID(task), 1), PlatformRejected())
    worker.run_once(db.get_bind())
    worker.run_once(db.get_bind())
    assert details(client, operator, tasks[ids[1]])["status"] == "succeeded"
    assert client.get(PRODUCTS + ids[1], headers=admin).json()["status"] == "listed"
    failed = details(client, operator, task)
    assert failed["status"] == "failed" and failed["error_code"] == "PLATFORM_REJECTED"
    assert failed["error_message"] and not failed["outcome_unknown"]
    assert failed["external_url"] is failed["external_product_id"] is None
    assert client.get(PRODUCTS + pid, headers=admin).json() == products[0]
    assert submit(client, operator, [pid]).status_code == 409
    assert retry(client, operator, task, 2).status_code == 409
    responses = race(
        lambda: retry(client, admin, task), lambda: retry(client, admin, task)
    )
    assert sorted(r.status_code for r in responses) == [202, 409]
    assert next(r for r in responses if r.status_code == 202).json() == {
        "task_id": task,
        "attempt_no": 2,
        "status": "queued",
    }
    assert details(client, operator, task)["error_code"] is None
    worker.run_once(db.get_bind())
    success = details(client, admin, task)
    assert success["attempt_no"] == 2 and success["status"] == "succeeded"
    assert success["external_product_id"] == f"mock-jd-{pid}"
    assert success["external_url"] == f"https://mock.example.invalid/jd/{pid}"
    assert success["requested_by"] == client.get(ME, headers=operator).json()["id"]
    assert retry(client, operator, task, 2).status_code == 409
    attempts = f"{TASKS}{task}/attempts"
    logs = client.get(attempts, headers=operator).json()
    assert logs["count"] == 2
    latest, first = logs["data"]
    assert latest["attempt_no"] == 2 and latest["status"] == "succeeded"
    assert latest["requested_by"] == client.get(ME, headers=admin).json()["id"]
    assert first == {field: failed[field] for field in first}
    assert client.get(
        attempts, headers=admin, params={"skip": 1, "limit": 1}
    ).json() == {
        "data": [first],
        "count": 2,
    }
    path = PRODUCTS + pid
    product = client.get(path, headers=operator).json()
    assert product["status"] == "listed" and product["version"] == 3
    assert product["updated_at"] == success["finished_at"]
    replay = submit(client, operator, ids[::-1], key=key)
    assert replay.status_code == 202 and replay.json() == batch
    assert (
        client.patch(
            f"{path}/status", headers=operator, json={"status": "delisted"}
        ).status_code
        == 200
    )
    assert submit(client, admin, [pid]).status_code == 409
    assert (
        client.post(
            f"{path}/submit-review", headers=operator, json={"expected_version": 4}
        ).status_code
        == 200
    )
    approve_product(client, admin, pid)
    new_task = submit(client, admin, [pid]).json()["tasks"][0]["task_id"]
    assert new_task != task
    worker.run_once(db.get_bind())
    assert (
        details(client, admin, new_task)["external_product_id"]
        == success["external_product_id"]
    )
    history = client.get(TASKS, params={"product_id": pid}, headers=operator).json()
    assert [row["id"] for row in history["data"]] == [new_task, task]


@pytest.mark.parametrize(
    "scenario", ["replay", "key_reuse", "platform", "overlap", "manual"]
)
def test_concurrent_submissions(
    client: TestClient,
    db: Session,
    normal_user_token_headers: Headers,
    superuser_token_headers: Headers,
    scenario: str,
) -> None:
    headers = normal_user_token_headers
    a, b, c, d = [
        create_approved(client, superuser_token_headers)["id"] for _ in range(4)
    ]
    key = str(uuid4())

    def second() -> Response:
        if scenario == "manual":
            return client.patch(
                f"{PRODUCTS}{a}/status", headers=headers, json={"status": "listed"}
            )
        if scenario == "platform":
            return submit(client, headers, [a], "taobao")
        if scenario == "overlap":
            return submit(client, headers, [d, c, b])
        return submit(
            client, headers, [c, b, a] if scenario == "replay" else [d], key=key
        )

    responses = race(lambda: submit(client, headers, [a, b, c], key=key), second)
    accepted = [r.json() for r in responses if r.status_code == 202]
    if scenario == "replay":
        assert len(accepted) == 2 and accepted[0] == accepted[1]
    else:
        assert sum(r.status_code == 409 for r in responses) == 1
        assert sum(r.status_code in (200, 202) for r in responses) == 1
    selected = {t["product_id"] for t in accepted[0]["tasks"]} if accepted else set()
    for pid in (a, b, c, d):
        page = client.get(TASKS, headers=headers, params={"product_id": pid}).json()
        assert page["count"] == int(pid in selected)
    for _ in selected:
        worker.run_once(db.get_bind())
    for pid in (a, b, c, d):
        after = client.get(PRODUCTS + pid, headers=headers).json()
        listed = pid in selected or (scenario == "manual" and pid == a)
        assert after["status"] == ("listed" if listed else "approved")
        assert after["version"] == (3 if listed else 2)


def test_unknown_outcome_blocks_until_original_task_reconciles(
    client: TestClient,
    db: Session,
    superuser_token_headers: Headers,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    headers = superuser_token_headers
    product = create_approved(client, headers)
    pid = product["id"]
    task = submit(client, headers, [pid]).json()["tasks"][0]["task_id"]
    monkeypatch.setitem(MockAdapter.failures, (UUID(task), 1), TimeoutError())
    worker.run_once(db.get_bind())
    result = details(client, headers, task)
    assert result["error_code"] == "PLATFORM_TIMEOUT" and result["outcome_unknown"]
    assert_busy(client, headers, pid)
    monkeypatch.setitem(MockAdapter.lookups, UUID(task), LookupStatus.UNKNOWN)
    assert retry(client, headers, task).status_code == 202
    worker.run_once(db.get_bind())
    result = details(client, headers, task)
    assert result["error_code"] == "RESULT_UNKNOWN" and result["outcome_unknown"]
    assert retry(client, headers, task).status_code == 409
    assert_busy(client, headers, pid)
    assert client.get(PRODUCTS + pid, headers=headers).json() == product
    monkeypatch.setitem(MockAdapter.lookups, UUID(task), LookupStatus.ABSENT)
    assert retry(client, headers, task, 2).status_code == 202
    worker.run_once(db.get_bind())
    assert details(client, headers, task)["status"] == "succeeded"
    logs = client.get(f"{TASKS}{task}/attempts", headers=headers).json()
    assert [a["outcome_unknown"] for a in logs["data"]] == [False, True, True]


@pytest.mark.parametrize("action", ["delete", "reapprove", "manual", "another_task"])
def test_retries_require_original_approval_and_exclusive_access(
    client: TestClient,
    db: Session,
    superuser_token_headers: Headers,
    monkeypatch: pytest.MonkeyPatch,
    action: str,
) -> None:
    headers = superuser_token_headers
    pid = create_approved(client, headers)["id"]
    path = PRODUCTS + pid
    key = str(uuid4())
    original = submit(client, headers, [pid], key=key).json()
    task = original["tasks"][0]["task_id"]
    monkeypatch.setitem(MockAdapter.failures, (UUID(task), 1), PlatformRejected())
    worker.run_once(db.get_bind())
    assert details(client, headers, task)["status"] == "failed"
    if action == "delete":
        assert client.delete(path, headers=headers).status_code == 200
        deleted = details(client, headers, task)
        assert deleted["product_id"] is None and deleted["product_ref"] == pid
        assert client.get(
            TASKS, params={"product_id": pid}, headers=headers
        ).json() == {
            "count": 1,
            "data": [deleted],
        }
        assert submit(client, headers, [pid], key=key).json() == original
    elif action == "reapprove":
        edited = client.put(path, headers=headers, json={"name": "改版"}).json()
        assert edited["status"] == "pending_review"
        assert retry(client, headers, task).status_code == 409
        approve_product(client, headers, pid)
    elif action == "manual":
        assert (
            client.patch(
                f"{path}/status", headers=headers, json={"status": "listed"}
            ).status_code
            == 200
        )
    else:
        assert submit(client, headers, [pid], "taobao").status_code == 202
    assert retry(client, headers, task).status_code == 409
    assert details(client, headers, task)["attempt_no"] == 1
    if action == "another_task":
        worker.run_once(db.get_bind())


def test_provider_frozen_and_deleted_submitter(
    client: TestClient,
    db: Session,
    superuser_token_headers: Headers,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    admin = superuser_token_headers
    operator = authentication_token_from_email(
        client=client, db=db, email=random_email()
    )
    pid = create_approved(client, admin)["id"]
    key = str(uuid4())
    monkeypatch.setattr(settings, "LISTING_PROVIDER", "real")
    batch = submit(client, operator, [pid], key=key).json()
    task = batch["tasks"][0]["task_id"]
    monkeypatch.setattr(settings, "LISTING_PROVIDER", "mock")
    assert submit(client, operator, [pid], key=key).json() == batch
    assert client.delete(ME, headers=operator).status_code == 200
    assert client.get(TASKS, headers=operator).status_code == 404
    assert submit(client, admin, [pid], key=key).status_code == 409
    worker.run_once(db.get_bind())
    result = details(client, admin, task)
    assert result["provider"] == "real" and result["requested_by"] is None
    assert result["error_code"] == "ADAPTER_UNAVAILABLE"
    assert retry(client, admin, task).status_code == 202
    worker.run_once(db.get_bind())
    assert details(client, admin, task)["error_code"] == "ADAPTER_UNAVAILABLE"
    logs = client.get(f"{TASKS}{task}/attempts", headers=admin).json()["data"]
    assert logs[0]["requested_by"] and logs[1]["requested_by"] is None


def test_attempt_insert_failure_rolls_back_entire_batch(
    client: TestClient, db: Session, superuser_token_headers: Headers
) -> None:
    headers = superuser_token_headers
    ids = [create_approved(client, headers)["id"] for _ in range(2)]
    key = str(uuid4())
    failure = Mock(side_effect=RuntimeError("injected attempt failure"))
    event.listen(ListingAttempt, "after_insert", failure)
    try:
        with pytest.raises(RuntimeError, match="injected attempt failure"):
            submit(client, headers, ids, key=key)
    finally:
        event.remove(ListingAttempt, "after_insert", failure)
    assert (
        client.get(TASKS, headers=headers, params={"batch_id": key}).json()["count"]
        == 0
    )
    assert submit(client, headers, ids, key=key).status_code == 202
    for _ in ids:
        worker.run_once(db.get_bind())
