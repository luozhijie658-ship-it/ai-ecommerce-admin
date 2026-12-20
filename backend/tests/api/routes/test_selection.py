import secrets
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier
from typing import Any
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import event
from sqlmodel import Session, col, select

from app import providers, selection
from app.core.config import settings
from app.models import SelectionCandidate, SelectionCandidateKey
from app.worker import run_once
from tests.utils.products import QUEUE, approve_product, queue_entry
from tests.utils.user import authentication_token_from_email
from tests.utils.utils import random_email, random_lower_string

BASE = f"{settings.API_V1_STR}/selection"
TASKS = f"{BASE}/tasks/"
RUNS = f"{BASE}/runs/"
CANDIDATES = f"{BASE}/candidates/"
PRODUCTS = f"{settings.API_V1_STR}/products/"
ME = f"{settings.API_V1_STR}/users/me"

type Headers = dict[str, str]
type Record = dict[str, Any]


def create_task(client: TestClient, headers: Headers, **changes: object) -> Record:
    response = client.post(
        TASKS, headers=headers, json={"name": "  热销榜 ", **changes}
    )
    assert response.status_code == 200
    data = response.json()
    assert isinstance(data, dict)
    return data


def trigger(client: TestClient, headers: Headers, task: Record) -> str:
    response = client.post(f"{TASKS}{task['id']}/runs", headers=headers)
    assert response.status_code == 202
    run_id = response.json()["run_id"]
    assert isinstance(run_id, str)
    assert response.json() == {"run_id": run_id, "status": "queued"}
    return run_id


def run_task(client: TestClient, db: Session, headers: Headers, task: Record) -> Record:
    run_id = trigger(client, headers, task)
    run_once(db.get_bind())
    data = client.get(RUNS + run_id, headers=headers).json()
    assert isinstance(data, dict)
    return data


def sample() -> Record:
    return {
        "name": f"{random_lower_string()} Tea Cup",
        "category": "Tea Sets",
        "source_platform": "1688",
        "external_id": random_lower_string(),
        "image_url": "https://example.org/cup.webp",
        "cost_price": "10.50",
        "sale_price": "30.00",
    }


def test_selection_permissions_and_unknown_ids(
    client: TestClient,
    superuser_token_headers: Headers,
    normal_user_token_headers: Headers,
) -> None:
    missing = str(uuid.uuid4())
    admin, operator = superuser_token_headers, normal_user_token_headers
    for url in (TASKS, RUNS, CANDIDATES, RUNS + missing):
        assert client.get(url).status_code == 401
    for url in (TASKS, f"{TASKS}{missing}/runs", f"{CANDIDATES}{missing}/import"):
        assert client.post(url).status_code == 401
    assert client.patch(TASKS + missing, json={}).status_code == 401
    assert client.post(TASKS, headers=operator, json={"name": "x"}).status_code == 403
    change = {"enabled": False}
    assert (
        client.patch(TASKS + missing, headers=operator, json=change).status_code == 403
    )
    for value, code in ((missing, 404), ("bad", 422)):
        assert (
            client.patch(TASKS + value, headers=admin, json=change).status_code == code
        )
        assert client.get(RUNS + value, headers=operator).status_code == code
        assert client.post(f"{TASKS}{value}/runs", headers=operator).status_code == code
        assert (
            client.post(f"{CANDIDATES}{value}/import", headers=operator).status_code
            == code
        )


@pytest.mark.parametrize(
    "changes",
    [
        {"name": None},
        {"name": "   "},
        {"name": "a" * 101},
        {"name": "\x00"},
        {"category": " "},
        {"category": "a" * 101},
        {"provider": None},
        {"provider": "unknown"},
        {"fetch_limit": None},
        {"fetch_limit": True},
        {"fetch_limit": 0},
        {"fetch_limit": 101},
        {"interval_minutes": 0},
        {"interval_minutes": 10081},
        {"interval_minutes": 1.5},
        {"enabled": None},
        {"created_by": str(uuid.uuid4())},
        {"next_run_at": None},
        {"url": "https://example.org"},
    ],
)
def test_invalid_task_payloads(
    client: TestClient, superuser_token_headers: Headers, changes: Record
) -> None:
    headers = superuser_token_headers
    response = client.post(TASKS, headers=headers, json={"name": "test", **changes})
    assert response.status_code == 422
    assert (
        client.patch(
            TASKS + str(uuid.uuid4()), headers=headers, json=changes
        ).status_code
        == 422
    )


def test_selection_filters_and_empty_patch(
    client: TestClient, superuser_token_headers: Headers
) -> None:
    headers = superuser_token_headers
    assert (
        client.post(
            TASKS + "?provider=real", headers=headers, json={"name": "x"}
        ).status_code
        == 422
    )
    assert (
        client.request(
            "GET", CANDIDATES, headers=headers, json={"imported": True}
        ).status_code
        == 422
    )
    assert (
        client.patch(TASKS + str(uuid.uuid4()), headers=headers, json={}).status_code
        == 422
    )
    cases: list[tuple[str, dict[str, str | int]]] = [
        (TASKS, {"provider": "unknown"}),
        (TASKS, {"limit": 101}),
        (RUNS, {"trigger": "auto"}),
        (RUNS, {"status": "partial"}),
        (RUNS, {"task_id": "invalid"}),
        (CANDIDATES, {"source_platform": " "}),
        (CANDIDATES, {"q": "a" * 256}),
        (CANDIDATES, {"imported": "maybe"}),
        (CANDIDATES, {"skip": -1}),
    ]
    for url, params in cases:
        assert client.get(url, headers=headers, params=params).status_code == 422


def test_manual_selection_freezes_configuration_and_preserves_first_origin(
    client: TestClient,
    db: Session,
    superuser_token_headers: Headers,
    normal_user_token_headers: Headers,
) -> None:
    admin, operator = superuser_token_headers, normal_user_token_headers
    task = create_task(client, admin, category=" 杯具 ")
    assert task == {
        "name": "热销榜",
        "provider": "mock",
        "enabled": True,
        "category": "杯具",
        "fetch_limit": 20,
        "interval_minutes": None,
        "next_run_at": None,
        "created_by": client.get(ME, headers=admin).json()["id"],
        "id": task["id"],
        "created_at": task["created_at"],
        "updated_at": task["created_at"],
    }
    url = TASKS + task["id"]
    assert (
        client.post(
            f"{url}/runs", headers=operator, json={"trigger": "manual"}
        ).status_code
        == 422
    )
    run_id = trigger(client, operator, task)
    assert client.post(f"{url}/runs", headers=admin).status_code == 409
    run = client.get(RUNS + run_id, headers=admin).json()
    assert run["requested_by"] == client.get(ME, headers=operator).json()["id"]
    assert run["trigger"] == "manual" and run["status"] == "queued"
    assert run["scheduled_for"] is run["started_at"] is run["finished_at"] is None
    changes = {"provider": "real", "category": None, "fetch_limit": 1, "enabled": False}
    disabled = client.patch(url, headers=admin, json=changes).json()
    assert disabled == {**task, **changes, "updated_at": disabled["updated_at"]}
    filters = {"enabled": "false", "provider": "real"}
    assert (
        disabled in client.get(TASKS, headers=operator, params=filters).json()["data"]
    )
    assert client.post(f"{url}/runs", headers=operator).status_code == 409
    run_once(db.get_bind())
    completed = client.get(RUNS + run_id, headers=operator).json()
    assert completed == {
        **run,
        "status": "succeeded",
        "fetched_count": 2,
        "inserted_count": 1,
        "duplicate_count": 1,
        "invalid_count": 0,
        "error": None,
        "started_at": completed["started_at"],
        "finished_at": completed["finished_at"],
    }
    assert (
        datetime.fromisoformat(completed["created_at"])
        <= datetime.fromisoformat(completed["started_at"])
        <= datetime.fromisoformat(completed["finished_at"])
    )
    logged = {"task_id": task["id"], "trigger": "manual", "status": "succeeded"}
    assert client.get(RUNS, headers=operator, params=logged).json() == {
        "data": [completed],
        "count": 1,
    }

    again = run_task(client, db, admin, create_task(client, admin, category="杯具"))
    assert again["inserted_count"] == 0 and again["duplicate_count"] == 2
    result = client.get(
        CANDIDATES,
        headers=operator,
        params={"task_id": task["id"], "first_run_id": run_id},
    ).json()
    assert result["count"] == 1
    candidate = result["data"][0]
    assert (
        candidate["source_platform"] == "1688" and candidate["external_id"] == "cup-001"
    )
    assert candidate["cost_price"] == "12.50" and candidate["sale_price"] == "29.90"
    assert candidate["first_run_id"] == run_id and not candidate["imported"]
    assert (
        client.get(
            CANDIDATES, headers=admin, params={"task_id": again["task_id"]}
        ).json()["count"]
        == 0
    )


def test_schedule_catch_up_and_configuration(
    client: TestClient,
    db: Session,
    superuser_token_headers: Headers,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    headers = superuser_token_headers
    start = datetime(2026, 12, 20, 8, tzinfo=UTC)
    now = start
    monkeypatch.setattr(selection, "get_datetime_utc", lambda: now)
    task = create_task(client, headers, interval_minutes=60, category="无样本")
    url = TASKS + task["id"]

    def patch(**fields: object) -> Record:
        response = client.patch(url, headers=headers, json=fields)
        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, dict)
        return data

    assert datetime.fromisoformat(task["next_run_at"]) == start + timedelta(hours=1)
    trigger(client, headers, task)
    bound = db.get_bind()
    run_once(bound, clock=lambda: now)
    now += timedelta(minutes=31)
    assert patch(enabled=True, interval_minutes=60) == task
    renamed = patch(name="新榜单")
    assert renamed["next_run_at"] == task["next_run_at"]
    now += timedelta(hours=2)
    ready = Barrier(2, timeout=10)

    def scan() -> int:
        with Session(bound) as session:
            ready.wait()
            count = selection.schedule_due(session, now)
            session.commit()
            return count

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(scan) for _ in range(2)]
        assert sorted(f.result() for f in futures) == [0, 1]
    assert datetime.fromisoformat(
        patch(enabled=True)["next_run_at"]
    ) == start + timedelta(hours=3)
    assert client.post(f"{url}/runs", headers=headers).status_code == 409
    params = {"trigger": "scheduled", "task_id": task["id"]}
    result = client.get(RUNS, headers=headers, params=params).json()
    assert result["count"] == 1
    scheduled = result["data"][0]
    assert (
        scheduled["requested_by"] is None
        and scheduled["scheduled_for"] == task["next_run_at"]
    )
    now = start + timedelta(hours=3)
    assert selection.schedule_due(db, now) == 0
    db.commit()
    assert datetime.fromisoformat(
        patch(enabled=True)["next_run_at"]
    ) == now + timedelta(hours=1)
    run_once(bound, clock=lambda: now)
    assert (
        client.get(RUNS + scheduled["id"], headers=headers).json()["status"]
        == "succeeded"
    )
    changed = patch(interval_minutes=10080)
    assert datetime.fromisoformat(changed["next_run_at"]) == now + timedelta(days=7)
    assert patch(enabled=False)["next_run_at"] is None
    assert client.post(f"{url}/runs", headers=headers).status_code == 409
    now += timedelta(minutes=1)
    assert datetime.fromisoformat(
        patch(enabled=True)["next_run_at"]
    ) == now + timedelta(days=7)
    assert patch(interval_minutes=None)["next_run_at"] is None


def test_switch_to_real_provider_and_retry_errors(
    client: TestClient,
    db: Session,
    superuser_token_headers: Headers,
    normal_user_token_headers: Headers,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    admin, operator = superuser_token_headers, normal_user_token_headers
    item = sample()
    task = create_task(client, admin, category=item["category"], fetch_limit=2)
    changed = client.patch(TASKS + task["id"], headers=admin, json={"provider": "real"})
    assert changed.json()["provider"] == "real"
    monkeypatch.setattr(settings, "SELECTION_API_BASE_URL", "https://upstream.test")
    monkeypatch.setattr(settings, "SELECTION_API_KEY", SecretStr(""))
    upstream = AsyncMock()
    monkeypatch.setattr(httpx.AsyncClient, "get", upstream)
    missing = run_task(client, db, operator, task)
    assert missing["status"] == "failed" and missing["error"]
    upstream.assert_not_called()

    token = secrets.token_urlsafe()
    monkeypatch.setattr(settings, "SELECTION_API_KEY", SecretStr(token))
    upstream.side_effect = httpx.ReadTimeout(token)
    timed_out = run_task(client, db, operator, task)
    assert timed_out["status"] == "failed" and token not in timed_out["error"]
    upstream.side_effect = None
    upstream.return_value = httpx.Response(200, json={"data": [{}, None]})
    invalid = run_task(client, db, operator, task)
    assert invalid["status"] == "failed" and invalid["error"]
    assert invalid["fetched_count"] == invalid["invalid_count"] == 2
    upstream.return_value = httpx.Response(
        200, json={"data": [{**item, "source_platform": "京东"}, None]}
    )
    success = run_task(client, db, operator, task)
    assert success["provider"] == "real" and success["status"] == "succeeded"
    assert success["inserted_count"] == success["invalid_count"] == 1
    assert upstream.call_args.kwargs["params"] == {
        "category": item["category"],
        "limit": 2,
    }
    response = client.get(CANDIDATES, headers=operator, params={"task_id": task["id"]})
    assert response.json()["count"] == 1
    assert response.json()["data"][0]["source_platform"] == "jd"


def test_concurrent_manual_submission_and_requester_deletion(
    client: TestClient, db: Session, superuser_token_headers: Headers
) -> None:
    admin = superuser_token_headers
    operator = authentication_token_from_email(
        client=client, db=db, email=random_email()
    )
    task = create_task(client, admin, category="无样本")
    ready = Barrier(2, timeout=10)

    def submit() -> tuple[int, str | None]:
        ready.wait()
        response = client.post(f"{TASKS}{task['id']}/runs", headers=operator)
        return response.status_code, response.json().get("run_id")

    with ThreadPoolExecutor(max_workers=2) as pool:
        submissions = [pool.submit(submit) for _ in range(2)]
        results = [f.result() for f in submissions]
    assert sorted(code for code, _ in results) == [202, 409]
    run_id = next(rid for code, rid in results if code == 202)
    assert run_id is not None
    assert client.delete(ME, headers=operator).status_code == 200
    run_once(db.get_bind())
    run = client.get(RUNS + run_id, headers=admin).json()
    assert run["status"] == "succeeded" and run["requested_by"] is None
    assert run["fetched_count"] == run["inserted_count"] == 0


def test_batch_dedup_aliases_conflicts_and_pagination(
    client: TestClient,
    db: Session,
    superuser_token_headers: Headers,
    normal_user_token_headers: Headers,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    admin, operator = superuser_token_headers, normal_user_token_headers
    task = create_task(client, admin)
    item = sample()
    name = item["name"] + "%_"
    item["name"] = name
    alias = {
        **item,
        "external_id": "  Ab-" + item["external_id"] + "  ",
        "source_platform": "京东",
    }
    other = sample()
    # The second row gives the first candidate another external key. The next
    # row in turn gives it a second title, even though the stored data is fixed.
    renamed = f"{name} New"
    rows = [
        item,
        alias,
        {**alias, "name": renamed},
        {
            **item,
            "name": renamed.upper().replace(" ", "\t \n"),
            "external_id": "  ",
            "category": "tea  SETS",
        },
        other,
        {**other, "name": name},
        {**item, "category": "Cups", "external_id": None},
        {**alias, "name": name + "case", "external_id": alias["external_id"].lower()},
        {**item, "sale_price": None},
    ]
    monkeypatch.setattr(providers, "fetch_hot", lambda *_args, **_kwargs: rows)
    run = run_task(client, db, admin, task)
    assert run["status"] == "succeeded"
    assert (
        run["fetched_count"],
        run["inserted_count"],
        run["duplicate_count"],
        run["invalid_count"],
    ) == (9, 4, 3, 2)
    params = {
        "q": "  " + name.upper() + " ",
        "task_id": task["id"],
        "imported": "false",
    }
    page = client.get(CANDIDATES, headers=operator, params=params).json()
    assert page["count"] == 3
    assert [c["id"] for c in page["data"]] == sorted(
        (c["id"] for c in page["data"]), reverse=True
    )
    for i in range(4):
        result = client.get(
            CANDIDATES, headers=admin, params={**params, "skip": i, "limit": 1}
        ).json()
        assert result == {"count": 3, "data": page["data"][i : i + 1]}
    filters = {**params, "category": " Tea Sets ", "source_platform": " 1688 "}
    first = client.get(CANDIDATES, headers=operator, params=filters).json()
    assert first["count"] == 1
    assert {k: first["data"][0][k] for k in item} == item
    rows[:] = [{**alias, "name": other["name"]}]
    invalid = run_task(client, db, operator, task)
    assert invalid["status"] == "failed" and invalid["invalid_count"] == 1
    assert (
        invalid["error"]
        and invalid["duplicate_count"] == invalid["inserted_count"] == 0
    )


def test_concurrent_batches_with_reversed_key_order(
    client: TestClient,
    db: Session,
    superuser_token_headers: Headers,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    headers = superuser_token_headers
    items = [sample(), sample()]
    ready = Barrier(2, timeout=10)

    def fetch(provider: str, category: str | None, limit: int) -> list[Record]:
        assert provider == "mock" and limit == 20
        ready.wait()
        return items if category == "A" else items[::-1]

    monkeypatch.setattr(providers, "fetch_hot", fetch)
    ids = [
        trigger(client, headers, create_task(client, headers, category=c))
        for c in ("A", "B")
    ]
    bound = db.get_bind()
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(run_once, bound) for _ in ids]
        for future in futures:
            future.result()
    results = [client.get(RUNS + run_id, headers=headers).json() for run_id in ids]
    assert sorted((r["inserted_count"], r["duplicate_count"]) for r in results) == [
        (0, 2),
        (2, 0),
    ]
    candidates = db.exec(
        select(SelectionCandidate).where(
            col(SelectionCandidate.first_run_id).in_([uuid.UUID(i) for i in ids])
        )
    ).all()
    assert len(candidates) == 2
    for candidate in candidates:
        keys = db.exec(
            select(SelectionCandidateKey.kind).where(
                SelectionCandidateKey.candidate_id == candidate.id
            )
        ).all()
        assert sorted(keys) == ["external", "title"]


@pytest.fixture
def candidate(
    client: TestClient,
    db: Session,
    superuser_token_headers: Headers,
    monkeypatch: pytest.MonkeyPatch,
) -> Record:
    headers = superuser_token_headers
    item = sample()
    monkeypatch.setattr(providers, "fetch_hot", lambda *_args, **_kwargs: [item])
    task = create_task(client, headers)
    run = run_task(client, db, headers, task)
    result = client.get(
        CANDIDATES, headers=headers, params={"first_run_id": run["id"]}
    ).json()
    assert result["count"] == 1
    data = result["data"][0]
    assert isinstance(data, dict)
    return data


def test_concurrent_import_retries_and_review_lifecycle(
    client: TestClient,
    db: Session,
    candidate: Record,
    superuser_token_headers: Headers,
    normal_user_token_headers: Headers,
) -> None:
    admin, operator = superuser_token_headers, normal_user_token_headers
    url = f"{CANDIDATES}{candidate['id']}/import"
    ready = Barrier(2, timeout=10)

    def attempt(headers: Headers) -> Record:
        ready.wait()
        response = client.post(url, headers=headers)
        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, dict)
        return data

    assert (
        client.post(url, headers=operator, json={"status": "approved"}).status_code
        == 422
    )
    with ThreadPoolExecutor(max_workers=2) as pool:
        product, retry = pool.map(attempt, [admin, operator])
    assert product == retry and product["status"] == "pending_review"
    entry = queue_entry(client, operator, product["id"])
    assert entry["product_version"] == product["version"] == 1
    assert client.post(url, headers=operator).json() == product
    assert queue_entry(client, operator, product["id"]) == entry
    for field in (
        "name",
        "category",
        "image_url",
        "source_platform",
        "cost_price",
        "sale_price",
    ):
        assert product[field] == candidate[field]
    params = {"q": candidate["name"]}
    assert client.get(PRODUCTS, headers=admin, params=params).json()["count"] == 1
    repeat = run_task(client, db, operator, create_task(client, admin))
    assert repeat["duplicate_count"] == 1 and repeat["inserted_count"] == 0
    assert (
        client.get(
            CANDIDATES, headers=operator, params={**params, "imported": "false"}
        ).json()["count"]
        == 0
    )
    product_url = PRODUCTS + product["id"]
    status_url = product_url + "/status"
    assert (
        client.patch(
            status_url, headers=operator, json={"status": "approved"}
        ).status_code
        == 403
    )
    assert (
        client.patch(
            status_url, headers=operator, json={"status": "listed"}
        ).status_code
        == 409
    )
    approve_product(client, admin, product["id"])
    approved = client.get(product_url, headers=admin).json()
    assert (
        approved["status"] == "approved"
        and client.post(url, headers=operator).json() == approved
    )
    assert client.get(QUEUE, headers=admin, params=params).json()["count"] == 0
    for status in ("listed", "delisted"):
        current = client.patch(
            status_url, headers=operator, json={"status": status}
        ).json()
        assert current["status"] == status
        assert client.post(url, headers=operator).json() == current
    changed = client.put(
        product_url, headers=operator, json={"sale_price": "12.34"}
    ).json()
    assert changed["status"] == "pending_review"
    assert client.post(url, headers=admin).json() == changed
    assert queue_entry(client, operator, product["id"])["queue_id"] != entry["queue_id"]
    assert client.delete(product_url, headers=admin).status_code == 200
    assert client.get(QUEUE, headers=operator, params=params).json()["count"] == 0
    assert client.post(url, headers=operator).status_code == 409
    deleted = client.get(
        CANDIDATES, headers=operator, params={**params, "imported": "true"}
    ).json()["data"][0]
    assert (
        deleted["imported"] and deleted["imported_at"] and deleted["product_id"] is None
    )


def test_same_product_import_conflict_still_allows_manual_duplicates(
    client: TestClient,
    candidate: Record,
    normal_user_token_headers: Headers,
) -> None:
    headers = normal_user_token_headers
    body = {
        key: candidate[key] for key in ("cost_price", "sale_price", "source_platform")
    }
    body.update(
        name=candidate["name"].upper().replace(" ", " \n "), category="tea\tsets"
    )
    response = client.post(PRODUCTS, headers=headers, json=body)
    assert response.status_code == 200
    assert (
        client.post(
            f"{CANDIDATES}{candidate['id']}/import", headers=headers
        ).status_code
        == 409
    )
    duplicate = client.post(PRODUCTS, headers=headers, json=body)
    assert (
        duplicate.status_code == 200 and duplicate.json()["id"] != response.json()["id"]
    )


def test_import_revalidates_stored_product_fields(
    client: TestClient,
    db: Session,
    candidate: Record,
    normal_user_token_headers: Headers,
) -> None:
    stored = db.get(SelectionCandidate, uuid.UUID(candidate["id"]))
    assert stored is not None
    stored.image_url = "invalid-image"
    db.commit()
    try:
        response = client.post(
            f"{CANDIDATES}{candidate['id']}/import", headers=normal_user_token_headers
        )
        assert response.status_code == 409 and "invalid-image" not in response.text
        db.refresh(stored)
        assert stored.imported_at is None and stored.product_id is None
    finally:
        stored.image_url = candidate["image_url"]
        db.commit()


def test_import_rolls_back_on_link_failure_and_survives_user_deletion(
    client: TestClient, db: Session, candidate: Record, superuser_token_headers: Headers
) -> None:
    headers = authentication_token_from_email(
        client=client, db=db, email=random_email()
    )
    url = f"{CANDIDATES}{candidate['id']}/import"

    def fail(*_args: object) -> None:
        raise RuntimeError("simulated linkage failure")

    event.listen(SelectionCandidate, "before_update", fail)
    try:
        with pytest.raises(RuntimeError, match="simulated linkage failure"):
            client.post(url, headers=headers)
    finally:
        event.remove(SelectionCandidate, "before_update", fail)
    params = {"q": candidate["name"]}
    assert client.get(PRODUCTS, headers=headers, params=params).json()["count"] == 0
    assert client.get(QUEUE, headers=headers, params=params).json()["count"] == 0
    assert client.get(CANDIDATES, headers=headers, params=params).json()["data"] == [
        candidate
    ]
    product = client.post(url, headers=headers).json()
    assert product["status"] == "pending_review"
    assert queue_entry(client, headers, product["id"])["submitted_by"] is not None
    assert client.delete(ME, headers=headers).status_code == 200
    assert (
        queue_entry(client, superuser_token_headers, product["id"])["submitted_by"]
        is None
    )
    saved = client.get(
        CANDIDATES, headers=superuser_token_headers, params=params
    ).json()["data"][0]
    assert saved["imported_by"] is None and saved["product_id"] == product["id"]
    assert client.post(url, headers=superuser_token_headers).json() == product
