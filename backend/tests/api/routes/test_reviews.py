from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from threading import Barrier
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlmodel import Session, col, select

from app.core.config import settings
from app.models import ReviewQueue, ReviewRecord, get_datetime_utc
from app.worker import run_once
from tests.utils.products import PRODUCT, PRODUCTS, QUEUE, create_product, queue_entry
from tests.utils.user import authentication_token_from_email
from tests.utils.utils import random_email, random_lower_string

USERS = f"{settings.API_V1_STR}/users/"
type Headers = dict[str, str]
type Record = dict[str, Any]


@dataclass
class ReviewAPI:
    client: TestClient
    product_id: str
    operator: Headers
    admin: Headers

    @property
    def url(self) -> str:
        return PRODUCTS + self.product_id

    @property
    def history(self) -> str:
        return f"{self.url}/reviews/"

    @property
    def submit(self) -> str:
        return f"{self.url}/submit-review"

    def entry(self) -> Record:
        return queue_entry(self.client, self.operator, self.product_id)

    def body(self, **changes: Any) -> Record:
        entry = self.entry()
        return {
            "queue_id": entry["queue_id"],
            "expected_version": entry["product_version"],
            "decision": "approved",
            **changes,
        }

    def decide(self, **changes: Any) -> Record:
        result = self.client.post(
            self.history, headers=self.admin, json=self.body(**changes)
        )
        assert result.status_code == 200
        data = result.json()
        assert isinstance(data, dict)
        return data

    def assert_not_pending(self) -> None:
        result = self.client.get(
            QUEUE, headers=self.operator, params={"product_id": self.product_id}
        )
        assert result.json() == {"count": 0, "data": []}


@pytest.fixture
def api(
    client: TestClient,
    normal_user_token_headers: Headers,
    superuser_token_headers: Headers,
) -> ReviewAPI:
    product = create_product(client, normal_user_token_headers)
    return ReviewAPI(
        client, product["id"], normal_user_token_headers, superuser_token_headers
    )


def test_review_permissions_and_missing_products(api: ReviewAPI) -> None:
    client = api.client
    body = api.body()
    assert client.get(QUEUE).status_code == 401
    assert client.get(api.history).status_code == 401
    assert client.post(api.history, json=body).status_code == 401
    assert client.post(api.submit, json={"expected_version": 1}).status_code == 401
    assert (
        client.post(
            api.submit, headers=api.operator, json={"expected_version": 1}
        ).status_code
        == 409
    )
    assert (
        client.post(
            api.submit,
            headers=api.operator,
            json={"expected_version": 1, "status": "approved"},
        ).status_code
        == 422
    )
    for decision in ("approved", "rejected"):
        assert (
            client.post(
                api.history,
                headers=api.operator,
                json={**body, "decision": decision, "comment": "意见"},
            ).status_code
            == 403
        )
        for headers, error in ((api.operator, 403), (api.admin, 409)):
            assert (
                client.patch(
                    api.url + "/status", headers=headers, json={"status": decision}
                ).status_code
                == error
            )
    assert client.get(api.history, headers=api.operator).json() == {
        "count": 0,
        "data": [],
    }
    assert (
        client.get(
            api.history, headers=api.operator, params={"decision": "listed"}
        ).status_code
        == 422
    )
    missing = PRODUCTS + str(uuid4())
    assert client.get(missing + "/reviews/", headers=api.admin).status_code == 404
    assert (
        client.post(missing + "/reviews/", headers=api.admin, json=body).status_code
        == 404
    )
    assert (
        client.post(
            missing + "/submit-review",
            headers=api.operator,
            json={"expected_version": 1},
        ).status_code
        == 404
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"decision": "rejected"},
        {"decision": "rejected", "comment": None},
        {"decision": "rejected", "comment": " \n\t　 "},
        {"decision": "rejected", "comment": "字" * 501},
        {"decision": "listed"},
        {"comment": ""},
        {"comment": "a\x00b"},
        {"reviewed_by": str(uuid4())},
        {"reviewed_at": "2026-01-01T10:00:00Z"},
        {"status": "approved"},
        {"expected_version": 0},
        {"expected_version": True},
        {"queue_id": "invalid"},
    ],
)
def test_invalid_review(api: ReviewAPI, changes: Record) -> None:
    entry = api.entry()
    result = api.client.post(api.history, headers=api.admin, json=api.body(**changes))
    assert result.status_code == 422
    assert api.entry() == entry


def test_review_reject_edit_and_resubmit(
    api: ReviewAPI, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, admin, operator = api.client, api.admin, api.operator
    monkeypatch.setattr(settings, "COMPARISON_PROVIDER", "mock")
    assert (
        client.post(
            api.url + "/comparison/targets",
            headers=admin,
            json={"platform": "taobao", "external_sku": "tb-cup-1"},
        ).status_code
        == 200
    )
    assert (
        client.post(api.url + "/comparison/refresh", headers=operator).status_code
        == 202
    )
    run_once(db.get_bind())
    entry = api.entry()
    metrics = entry["comparison"]
    assert (entry["product_version"], entry["sale_price"], metrics["min_price"]) == (
        1,
        "29.90",
        "24.90",
    )
    assert metrics["price_diff_pct"] == "20.08" and metrics["low_price_alert"]
    old = api.body(decision="rejected", comment="  请调整售价\n")
    rejected = client.post(api.history, headers=admin, json=old).json()
    reason = rejected["review"]
    assert (rejected["status"], rejected["version"]) == ("rejected", 2)
    assert reason["product_version"] == 1 and reason["comment"] == "请调整售价"
    assert (
        reason["submitted_by"]
        == client.get(USERS + "me", headers=operator).json()["id"]
    )
    assert (
        reason["reviewed_by"]
        == reason["reviewer_ref"]
        == client.get(USERS + "me", headers=admin).json()["id"]
    )
    assert "product_snapshot" not in reason
    stored = db.get(ReviewRecord, UUID(reason["id"]))
    assert stored and stored.product_snapshot == {**PRODUCT, "image_url": None}
    assert client.post(api.history, headers=admin, json=old).status_code == 409
    assert (
        client.patch(
            api.url + "/status", headers=operator, json={"status": "listed"}
        ).status_code
        == 409
    )
    assert (
        client.post(
            api.submit, headers=operator, json={"expected_version": 2}
        ).status_code
        == 409
    )
    api.assert_not_pending()
    saved = client.put(api.url, headers=operator, json={"sale_price": "26.90"}).json()
    assert (saved["status"], saved["version"]) == ("rejected", 3)
    api.assert_not_pending()
    assert (
        client.post(
            api.submit, headers=operator, json={"expected_version": 2}
        ).status_code
        == 409
    )
    submitted = client.post(
        api.submit, headers=operator, json={"expected_version": 3}
    ).json()
    current = api.entry()
    assert submitted == {
        "product_id": api.product_id,
        "status": "pending_review",
        "version": 4,
        "queue_id": current["queue_id"],
    }
    assert current["queue_id"] != entry["queue_id"] and current["product_version"] == 4
    updated = current["comparison"]
    assert (
        updated["run_id"] == metrics["run_id"] and updated["price_diff_pct"] == "8.03"
    )
    assert not updated["low_price_alert"]
    assert (
        client.post(
            api.submit, headers=operator, json={"expected_version": 3}
        ).status_code
        == 409
    )
    assert (
        client.post(
            api.history, headers=admin, json={**old, "expected_version": 4}
        ).status_code
        == 409
    )
    approved = api.decide(comment="同意上架")
    assert (approved["status"], approved["version"]) == ("approved", 5)
    assert approved["review"]["product_version"] == 4
    api.assert_not_pending()
    assert client.get(api.history, headers=operator).json() == {
        "count": 2,
        "data": [approved["review"], reason],
    }
    assert client.get(
        api.history, headers=operator, params={"decision": "rejected"}
    ).json() == {"count": 1, "data": [reason]}
    assert client.get(
        api.history, headers=admin, params={"skip": 1, "limit": 1}
    ).json() == {"count": 2, "data": [reason]}


def test_reverting_all_edits_cannot_resubmit(
    api: ReviewAPI, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, operator = api.client, api.operator
    monkeypatch.setattr(settings, "COMPARISON_PROVIDER", "mock")
    rejected = api.decide(decision="rejected", comment=" " + "由" * 500 + " ")
    assert rejected["review"]["comment"] == "由" * 500
    assert (
        client.post(
            api.url + "/comparison/targets",
            headers=api.admin,
            json={"platform": "jd", "external_sku": "jd-cup-2"},
        ).status_code
        == 200
    )
    before = client.get(api.url, headers=operator).json()
    assert (
        client.post(api.url + "/comparison/refresh", headers=operator).status_code
        == 202
    )
    run_once(db.get_bind())
    assert client.get(api.url, headers=operator).json() == before
    assert (
        client.put(
            api.url,
            headers=operator,
            json={"name": " 白瓷马克杯 ", "sale_price": "29.9"},
        ).json()
        == before
    )
    assert (
        client.put(
            api.url,
            headers=operator,
            json={"image_url": "https://example.org/cup.png", "sale_price": "20"},
        ).json()["version"]
        == 3
    )
    assert (
        client.put(
            api.url, headers=operator, json={"image_url": None, "sale_price": "29.90"}
        ).json()["version"]
        == 4
    )
    assert (
        client.post(
            api.submit, headers=operator, json={"expected_version": 4}
        ).status_code
        == 409
    )
    api.assert_not_pending()
    assert (
        client.put(api.url, headers=operator, json={"name": "新版"}).json()["version"]
        == 5
    )
    assert (
        client.post(
            api.submit, headers=api.admin, json={"expected_version": 5}
        ).status_code
        == 200
    )
    api.decide(decision="rejected", comment="再次驳回")
    assert (
        client.post(
            api.submit, headers=operator, json={"expected_version": 7}
        ).status_code
        == 409
    )


def test_pending_edit_replaces_submission_in_place(api: ReviewAPI) -> None:
    client, admin = api.client, api.admin
    old = api.entry()
    stale = api.body()
    response = client.put(api.url, headers=admin, json={"name": "新款"})
    assert response.json()["version"] == 2
    current = api.entry()
    assert current["queue_id"] == old["queue_id"] and current["product_version"] == 2
    assert (
        current["submitted_by"] == client.get(USERS + "me", headers=admin).json()["id"]
    )
    assert current["submitted_at"] == response.json()["updated_at"]
    assert (
        client.put(api.url, headers=api.operator, json={"name": " 新款 "}).json()
        == response.json()
    )
    assert api.entry() == current
    other = create_product(client, admin)
    for invalid in (
        stale,
        api.body(queue_id=queue_entry(client, admin, other["id"])["queue_id"]),
    ):
        assert client.post(api.history, headers=admin, json=invalid).status_code == 409
    assert api.decide()["review"]["submitted_by"] == current["submitted_by"]


def test_simultaneous_resubmissions_enqueue_once(api: ReviewAPI) -> None:
    api.decide(decision="rejected", comment="请修改品名")
    edited = api.client.put(api.url, headers=api.operator, json={"name": "新款"})
    assert edited.json()["version"] == 3
    barrier = Barrier(2, timeout=10)

    def submit(headers: Headers) -> int:
        barrier.wait()
        return api.client.post(
            api.submit, headers=headers, json={"expected_version": 3}
        ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(submit, [api.operator, api.admin])) == [200, 409]
    assert api.entry()["product_version"] == 4


def test_failed_history_write_keeps_pending_state(api: ReviewAPI) -> None:
    entry = api.entry()
    original = api.client.get(api.url, headers=api.operator).json()

    def fail(*_args: object) -> None:
        raise RuntimeError("history write failed")

    event.listen(ReviewRecord, "after_insert", fail)
    try:
        with pytest.raises(RuntimeError, match="history write failed"):
            api.decide()
    finally:
        event.remove(ReviewRecord, "after_insert", fail)
    assert api.entry() == entry
    assert api.client.get(api.url, headers=api.admin).json() == original
    assert api.client.get(api.history, headers=api.operator).json()["count"] == 0


def test_two_administrators_cannot_consume_same_entry(
    api: ReviewAPI, db: Session
) -> None:
    client = api.client
    alternate = authentication_token_from_email(
        client=client, email=random_email(), db=db
    )
    user_url = USERS + client.get(USERS + "me", headers=alternate).json()["id"]
    assert (
        client.patch(user_url, headers=api.admin, json={"role": "admin"}).status_code
        == 200
    )
    barrier = Barrier(2, timeout=10)
    body = api.body()

    def attempt(headers: Headers) -> int:
        barrier.wait()
        return client.post(api.history, headers=headers, json=body).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(attempt, [api.admin, alternate])) == [200, 409]
    assert client.get(api.history, headers=api.operator).json()["count"] == 1
    api.assert_not_pending()
    assert client.delete(user_url, headers=api.admin).status_code == 200


def test_deleted_accounts_and_product_retain_history(
    api: ReviewAPI, db: Session
) -> None:
    client, admin = api.client, api.admin
    alternate = authentication_token_from_email(
        client=client, email=random_email(), db=db
    )
    reviewer_id = client.get(USERS + "me", headers=alternate).json()["id"]
    user_url = USERS + reviewer_id
    assert (
        client.patch(user_url, headers=admin, json={"role": "admin"}).status_code == 200
    )
    product = create_product(client, alternate)
    item = ReviewAPI(client, product["id"], api.operator, alternate)
    decision = item.decide()["review"]
    assert (
        client.patch(user_url, headers=admin, json={"role": "operator"}).status_code
        == 200
    )
    assert (
        client.post(api.history, headers=alternate, json=api.body()).status_code == 403
    )
    assert client.delete(user_url, headers=admin).status_code == 200
    assert client.delete(item.url, headers=admin).status_code == 200
    assert client.get(item.history, headers=api.operator).json() == {
        "count": 1,
        "data": [
            {
                **decision,
                "reviewed_by": None,
                "submitted_by": None,
                "reviewer_ref": reviewer_id,
            }
        ],
    }
    assert client.get(
        item.history, headers=admin, params={"decision": "rejected"}
    ).json() == {"count": 0, "data": []}
    record = db.get(ReviewRecord, UUID(decision["id"]))
    assert (
        record
        and record.product_id is None
        and record.product_ref == UUID(item.product_id)
    )


def test_queue_filters_pagination_and_batch_loading(
    api: ReviewAPI, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, headers = api.client, api.operator
    monkeypatch.setattr(settings, "COMPARISON_PROVIDER", "mock")
    name = random_lower_string()
    products = [
        create_product(client, headers, name=f"{name}%_Cup {i}") for i in range(4)
    ]
    create_product(client, headers, name=name + "xxCup")
    create_product(client, headers, name=name + "%_Cup", category="other")
    create_product(client, headers, name=name + "%_Cup", source_platform="other")
    ids = [UUID(product["id"]) for product in products]
    now = get_datetime_utc()
    entries = db.exec(
        select(ReviewQueue).where(col(ReviewQueue.product_id).in_(ids))
    ).all()
    ordered = sorted(str(entry.id) for entry in entries)
    product_ids = {str(entry.id): str(entry.product_id) for entry in entries}
    for entry in entries:
        entry.submitted_at = now
    db.commit()
    targets = [
        {"platform": "taobao", "external_sku": "tb-cup-1"},
        {"platform": "jd", "external_sku": "jd-cup-2"},
    ]
    for queue_id, target in zip(ordered[1:3], targets, strict=True):
        base = PRODUCTS + product_ids[queue_id] + "/comparison"
        assert (
            client.post(base + "/targets", headers=api.admin, json=target).status_code
            == 200
        )
        assert client.post(base + "/refresh", headers=headers).status_code == 202
        run_once(db.get_bind())
    params = {
        "q": " " + name.upper() + "%_cup ",
        "category": " 杯具 ",
        "source_platform": "1688",
    }
    queries = []

    def capture(_conn: object, _cursor: object, statement: str, *_args: object) -> None:
        if "comparison_runs" in statement or "price_snapshots" in statement:
            queries.append(statement)

    bind = db.get_bind()
    event.listen(bind, "before_cursor_execute", capture)
    try:
        page = client.get(
            QUEUE, headers=headers, params={**params, "skip": 1, "limit": 2}
        ).json()
    finally:
        event.remove(bind, "before_cursor_execute", capture)
    assert len(queries) == 2
    assert (
        page["count"] == 4 and [row["queue_id"] for row in page["data"]] == ordered[1:3]
    )
    assert [row["comparison"]["min_price"] for row in page["data"]] == [
        "24.90",
        "32.00",
    ]
    assert client.get(QUEUE, headers=headers, params={**params, "skip": 4}).json() == {
        "count": 4,
        "data": [],
    }
    for invalid in (
        {"skip": -1},
        {"limit": 101},
        {"product_id": "bad"},
        {"q": "q" * 256},
        {"status": "listed"},
    ):
        assert client.get(QUEUE, headers=headers, params=invalid).status_code == 422
