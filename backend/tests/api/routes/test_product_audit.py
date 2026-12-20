"""Reconcile product workflow events with the API and worker transactions."""

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from app import listing_worker, providers, worker
from app.audit import AuditError
from app.core.config import settings
from app.models import ListingAttempt, ListingTask
from tests.api.routes import test_listing as listing
from tests.api.routes import test_selection as selection
from tests.api.routes.test_comparison import TAOBAO, ComparisonAPI
from tests.api.routes.test_reviews import ReviewAPI
from tests.utils.audit import events
from tests.utils.products import PRODUCTS, create_approved, create_product

type Headers = dict[str, str]


def test_review_changes_noops_and_deletion(
    db: Session,
    client: TestClient,
    normal_user_token_headers: Headers,
    superuser_token_headers: Headers,
) -> None:
    operator, admin = normal_user_token_headers, superuser_token_headers
    pid = create_product(client, operator)["id"]
    api = ReviewAPI(client, pid, operator, admin)
    rejected = api.decide(decision="rejected", comment="PRIVATE_COMMENT")
    for _ in range(2):
        edited = client.put(
            api.url,
            headers=operator,
            json={"sale_price": "26.90", "name": "PRIVATE_NAME"},
        )
        assert edited.json()["version"] == 3
    assert (
        client.post(
            api.submit, headers=operator, json={"expected_version": 3}
        ).status_code
        == 200
    )
    approved = api.decide()
    for status in ("listed", "delisted"):
        assert (
            client.patch(
                api.url + "/status", headers=operator, json={"status": status}
            ).status_code
            == 200
        )
    assert client.delete(api.url, headers=admin).status_code == 200
    rows = events(db, pid)
    assert [(row.action, row.actor_role) for row in rows] == [
        ("product.create", "operator"),
        ("product.reject", "admin"),
        ("product.update", "operator"),
        ("product.submit_review", "operator"),
        ("product.approve", "admin"),
        ("product.list", "operator"),
        ("product.delist", "operator"),
        ("product.delete", "admin"),
    ]
    assert [row.detail_json["version"] for row in rows[:-1]] == list(range(1, 8))
    assert rows[1].detail_json["review_id"] == rejected["review"]["id"]
    assert rows[2].detail_json == {
        "source": "user",
        "from_status": "rejected",
        "to_status": "rejected",
        "version": 3,
        "changed_fields": ["name", "sale_price"],
    }
    assert rows[4].detail_json["review_id"] == approved["review"]["id"]
    assert all("PRIVATE_" not in row.summary + str(row.detail_json) for row in rows)


def test_selection_import_once_and_compare(
    db: Session,
    client: TestClient,
    normal_user_token_headers: Headers,
    superuser_token_headers: Headers,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    operator, admin = normal_user_token_headers, superuser_token_headers
    monkeypatch.setattr(settings, "COMPARISON_PROVIDER", "mock")
    sample = selection.sample()
    monkeypatch.setattr(providers, "fetch_hot", lambda *_args: [sample, sample])
    task = selection.create_task(client, admin, enabled=False)
    for _ in range(2):
        assert (
            client.patch(
                selection.TASKS + task["id"], headers=admin, json={"enabled": True}
            ).status_code
            == 200
        )
    run = selection.run_task(client, db, operator, task)
    assert [(e.action, e.detail_json["enabled"]) for e in events(db, task["id"])] == [
        ("selection_task.create", False),
        ("selection_task.update", True),
    ]
    queued, finished = events(db, run["id"])
    assert queued.action == "selection_run.enqueue" and queued.actor_role == "operator"
    assert finished.action == "selection_run.finish" and finished.actor_id is None
    assert finished.detail_json == {
        "source": "worker",
        "task_id": task["id"],
        "trigger": "manual",
        "to_status": "succeeded",
        "fetched_count": 2,
        "inserted_count": 1,
        "duplicate_count": 1,
        "invalid_count": 0,
    }
    page = client.get(
        selection.CANDIDATES, headers=operator, params={"first_run_id": run["id"]}
    )
    candidate = page.json()["data"][0]["id"]
    path = f"{selection.CANDIDATES}{candidate}/import"
    pid = client.post(path, headers=operator).json()["id"]
    assert client.post(path, headers=admin).json()["id"] == pid
    (imported,) = events(db, pid)
    assert imported.action == "product.import" and imported.actor_role == "operator"
    assert imported.detail_json["candidate_id"] == candidate

    api = ComparisonAPI(client, db, PRODUCTS + pid, admin, operator)
    target = api.bind(TAOBAO)
    batch = api.queue()
    api.finish(batch)
    for _ in range(2):
        assert (
            client.patch(
                f"{api.url}/targets/{target}", headers=admin, json={"enabled": False}
            ).status_code
            == 200
        )
    assert [(e.action, e.detail_json["enabled"]) for e in events(db, target)] == [
        ("comparison_target.create", True),
        ("comparison_target.update", False),
    ]
    queued, finished = events(db, batch)
    assert queued.action == "comparison_run.enqueue" and queued.actor_role == "operator"
    assert finished.action == "comparison_run.finish" and finished.actor_id is None
    assert finished.detail_json == {
        "source": "worker",
        "product_id": pid,
        "to_status": "succeeded",
        "target_count": 1,
        "quoted_count": 1,
        "failed_count": 0,
    }


def test_failed_listing_audit_rolls_back_product_and_retry_reconciles(
    db: Session,
    client: TestClient,
    normal_user_token_headers: Headers,
    superuser_token_headers: Headers,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    operator, admin = normal_user_token_headers, superuser_token_headers
    pid = create_approved(client, admin)["id"]
    key = str(uuid4())
    task = listing.submit(client, operator, [pid], key=key).json()["tasks"][0][
        "task_id"
    ]
    assert listing.submit(client, operator, [pid], key=key).status_code == 202
    finish = listing_worker._audit_finish

    def fail_finish(
        session: Session, task: ListingTask, attempt: ListingAttempt
    ) -> None:
        finish(session, task, attempt)
        if attempt.status == "succeeded":
            # Both success rows must roll back with the product and task.
            raise AuditError()

    with monkeypatch.context() as patch:
        patch.setattr(listing_worker, "_audit_finish", fail_finish)
        worker.run_once(db.get_bind())
    assert client.get(PRODUCTS + pid, headers=operator).json()["status"] == "approved"
    assert [e.action for e in events(db, pid)] == ["product.create", "product.approve"]
    assert listing.retry(client, admin, task).status_code == 202
    worker.run_once(db.get_bind())
    queued, failed, retried, succeeded = events(db, task)
    assert queued.action == "listing_task.enqueue" and queued.actor_role == "operator"
    assert retried.action == "listing_task.retry" and retried.actor_role == "admin"
    assert failed.action == succeeded.action == "listing_task.finish"
    assert failed.detail_json == {
        "source": "worker",
        "product_id": pid,
        "attempt_no": 1,
        "to_status": "failed",
        "error_code": "RESULT_UNKNOWN",
        "outcome_unknown": True,
    }
    assert succeeded.detail_json == {
        "source": "worker",
        "product_id": pid,
        "attempt_no": 2,
        "to_status": "succeeded",
        "outcome_unknown": False,
    }
    _, _, listed = events(db, pid)
    assert listed.action == "product.list" and listed.actor_id is None
    assert listed.detail_json == {
        "source": "worker",
        "from_status": "approved",
        "to_status": "listed",
        "version": 3,
        "listing_task_id": task,
    }
