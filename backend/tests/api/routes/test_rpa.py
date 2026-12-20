"""Management permissions and the independent signed Yingdao protocol."""

import csv
import hashlib
import hmac
import json
import secrets
import time
from collections.abc import Generator
from datetime import datetime, timedelta
from decimal import Decimal
from io import BytesIO, StringIO
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4
from xml.etree import ElementTree
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlmodel import Session, select

from app import rpa_reports, rpa_worker, worker
from app.core.config import settings
from app.models import Order, RpaRequestNonce, RpaTask, RpaToken, get_datetime_utc
from tests.api.routes.test_listing import race
from tests.utils.products import create_approved, create_product

type Headers = dict[str, str]
type Body = dict[str, Any]
RPA = f"{settings.API_V1_STR}/rpa"
TASKS = f"{RPA}/tasks"
TOKENS = f"{RPA}/tokens"
PULL = f"{RPA}/client/tasks/pull"
EXECUTOR = "yingdao-local-01"
PULL_BODY = json.dumps({"limit": 10, "executor_id": EXECUTOR}).encode()


@pytest.fixture(autouse=True)
def export_root(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(settings, "RPA_EXPORT_ROOT", tmp_path / "exports")
    monkeypatch.setattr(settings, "RPA_EXECUTOR", "mock")
    monkeypatch.setattr(settings, "RPA_CLIENT_URL", "https://yingdao.example.invalid")


def issue(client: TestClient, headers: Headers, **options: Any) -> Body:
    response = client.post(TOKENS, headers=headers, json=options)
    assert response.status_code == 201
    result = response.json()
    assert isinstance(result, dict) and result["token"] and result["token_id"]
    assert "token_hash" not in result
    return result


@pytest.fixture
def token(client: TestClient, superuser_token_headers: Headers) -> Generator[str]:
    issued = issue(client, superuser_token_headers)
    yield issued["token"]
    client.delete(f"{TOKENS}/{issued['token_id']}", headers=superuser_token_headers)


def sign(
    token: str,
    path: str = PULL,
    body: bytes = PULL_BODY,
    *,
    nonce: str | None = None,
    offset: int = 0,
    method: str = "POST",
) -> Headers:
    # Construct the wire signature independently of the server implementation.
    timestamp = str(int(time.time()) + offset)
    nonce = nonce or str(uuid4())
    message = "\n".join(
        (method, path, timestamp, nonce, hashlib.sha256(body).hexdigest())
    )
    return {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {token}",
        "X-RPA-Timestamp": timestamp,
        "X-RPA-Nonce": nonce,
        "X-RPA-Signature": hmac.digest(
            token.encode(), message.encode(), "sha256"
        ).hex(),
    }


def pull(client: TestClient, token: str) -> Response:
    return client.post(PULL, headers=sign(token), content=PULL_BODY)


def receipt(status: str, attempt: int = 1, **fields: Any) -> Body:
    return {
        "callback_id": str(uuid4()),
        "attempt_no": attempt,
        "status": status,
        **fields,
    }


def callback(client: TestClient, token: str, task: str, receipt: Body) -> Response:
    path = f"{RPA}/client/tasks/{task}/callback"
    body = json.dumps(receipt, ensure_ascii=False).encode()
    return client.post(path, headers=sign(token, path, body), content=body)


def report(fmt: str = "csv") -> Body:
    return {
        "scenario": "report_export",
        "payload": {
            "report_type": "sales",
            "format": fmt,
            "filters": {"from": "2026-12-01", "to": "2026-12-20"},
        },
    }


def listing(product: Body) -> Body:
    return {
        "scenario": "listing_form",
        "payload": {
            "schema_version": 1,
            "platform": "jd",
            "products": [
                {
                    "product_id": product["id"],
                    "product_version": product["version"],
                    **{
                        k: product[k]
                        for k in ("name", "category", "image_url", "sale_price")
                    },
                }
            ],
        },
    }


def submit(
    client: TestClient, headers: Headers, body: Body, key: str | None = None
) -> Response:
    return client.post(
        TASKS, headers={**headers, "Idempotency-Key": key or str(uuid4())}, json=body
    )


def enqueue(client: TestClient, headers: Headers, body: Body) -> str:
    response = submit(client, headers, body)
    assert response.status_code == 202
    data = response.json()
    assert data["status"] == "queued" and data["attempt_no"] == 1
    assert isinstance(data["id"], str)
    return data["id"]


def details(client: TestClient, headers: Headers, task: str) -> Body:
    response = client.get(f"{TASKS}/{task}", headers=headers)
    assert response.status_code == 200
    data = response.json()
    assert isinstance(data, dict)
    return data


def retry(client: TestClient, headers: Headers, task: str, number: int = 1) -> Response:
    return client.post(
        f"{TASKS}/{task}/retry",
        headers=headers,
        json={"failed_attempt_no": number},
    )


def test_management_permissions(
    client: TestClient, token: str, normal_user_token_headers: Headers
) -> None:
    task = str(uuid4())
    for path in (
        TOKENS,
        TASKS,
        f"{TASKS}/{task}",
        f"{TASKS}/{task}/logs",
        f"{TASKS}/{task}/download",
    ):
        assert client.get(path).status_code == 401
    assert client.post(TOKENS, json={}).status_code == 401
    assert client.post(TASKS, json=report()).status_code == 401
    assert retry(client, {}, task).status_code == 401
    assert client.get(
        TASKS, headers={"Authorization": f"Bearer {token}"}
    ).status_code in (401, 403)
    operator = normal_user_token_headers
    assert client.get(TOKENS, headers=operator).status_code == 403
    assert client.post(TOKENS, headers=operator, json={}).status_code == 403
    assert (
        client.post(
            TOKENS, headers=operator, json={"rotate_token_id": task}
        ).status_code
        == 403
    )
    assert client.delete(f"{TOKENS}/{task}", headers=operator).status_code == 403
    for suffix in ("", "/logs", "/download"):
        assert (
            client.get(f"{TASKS}/{task}{suffix}", headers=operator).status_code == 404
        )
    assert retry(client, operator, task).status_code == 404


def test_token_hash_rotation_revocation_and_expiry(
    client: TestClient, db: Session, superuser_token_headers: Headers
) -> None:
    admin = superuser_token_headers
    assert (
        client.post(TOKENS, headers=admin, json={"scopes": ["admin"]}).status_code
        == 422
    )
    issued = issue(client, admin)
    token_id, secret = issued["token_id"], issued["token"]
    assert pull(client, secret).status_code == 200
    stored = db.exec(select(RpaToken).where(RpaToken.token_id == token_id)).one()
    assert stored.token_hash == hashlib.sha256(secret.encode()).hexdigest()
    assert stored.last_used_at is not None
    assert secret not in stored.model_dump_json()
    page = client.get(TOKENS, headers=admin)
    assert page.status_code == 200 and page.json()["count"] >= 1
    assert (
        token_id in page.text
        and secret not in page.text
        and "token_hash" not in page.text
    )
    rotated = issue(client, admin, rotate_token_id=token_id)
    assert rotated["token"] != secret
    assert pull(client, secret).status_code == 401
    assert pull(client, rotated["token"]).status_code == 200
    assert (
        client.delete(f"{TOKENS}/{rotated['token_id']}", headers=admin).status_code
        == 204
    )
    assert pull(client, rotated["token"]).status_code == 401
    expiring = issue(
        client, admin, expires_at=(get_datetime_utc() + timedelta(days=1)).isoformat()
    )
    row = db.exec(
        select(RpaToken).where(RpaToken.token_id == expiring["token_id"])
    ).one()
    row.created_at = get_datetime_utc() - timedelta(days=2)
    row.expires_at = get_datetime_utc() - timedelta(days=1)
    db.commit()
    assert pull(client, expiring["token"]).status_code == 401


def test_manual_yingdao_pull_cannot_bypass_missing_callback_scope(
    client: TestClient, db: Session, superuser_token_headers: Headers
) -> None:
    admin = superuser_token_headers
    issued = issue(client, admin, scopes=["pull"])
    try:
        task = enqueue(client, admin, {**report(), "provider": "yingdao"})
        rejected = pull(client, issued["token"])
        assert rejected.status_code == 409
        assert rpa_worker.run_once(db.get_bind()) == 1
        failed = details(client, admin, task)
        assert failed["status"] == "failed"
        assert failed["error_code"] == "RPA_CONFIG_MISSING"
        assert failed["error_detail"] == rejected.json()["detail"]
        assert failed["current_attempt"]["executor_id"] is None
    finally:
        client.delete(f"{TOKENS}/{issued['token_id']}", headers=admin)


def test_check_scopes_before_claim_or_callback(
    client: TestClient,
    db: Session,
    superuser_token_headers: Headers,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "RPA_EXECUTOR", "yingdao")
    admin = superuser_token_headers
    pull_only = issue(client, admin, scopes=["pull"])
    callback_only = issue(client, admin, scopes=["callback"])
    task = enqueue(client, admin, report())
    # Both capabilities are available, even though no one token has both.
    assert rpa_worker.run_once(db.get_bind()) == 0
    assert details(client, admin, task)["status"] == "queued"
    assert pull(client, callback_only["token"]).status_code == 401
    claimed = pull(client, pull_only["token"])
    assert claimed.status_code == 200 and claimed.json()["data"][0]["task_id"] == task
    running = receipt("running", executor_id=EXECUTOR)
    assert callback(client, pull_only["token"], task, running).status_code == 401
    assert callback(client, callback_only["token"], task, running).status_code == 200
    done = receipt("succeeded", export_file_path="rpa/export.csv")
    result = callback(client, callback_only["token"], task, done)
    assert result.status_code == 200 and result.json()["status"] == "succeeded"
    for issued in (pull_only, callback_only):
        assert (
            client.delete(f"{TOKENS}/{issued['token_id']}", headers=admin).status_code
            == 204
        )


@pytest.mark.parametrize(
    "missing", ["Authorization", "X-RPA-Timestamp", "X-RPA-Nonce", "X-RPA-Signature"]
)
def test_all_client_headers_required(
    client: TestClient, token: str, missing: str
) -> None:
    headers = sign(token)
    del headers[missing]
    assert client.post(PULL, headers=headers, content=PULL_BODY).status_code == 401


def test_signature_covers_raw_body_path_method_and_time(
    client: TestClient, db: Session, token: str, superuser_token_headers: Headers
) -> None:
    login = superuser_token_headers["Authorization"].split()[1]
    assert pull(client, login).status_code == 401
    nonce = str(uuid4())
    valid = sign(token, nonce=nonce)
    for invalid in (
        sign(token, nonce=nonce, offset=-305),
        sign(token, nonce=nonce, offset=400),
        sign(token, nonce=nonce, method="GET"),
        sign(token, path="/rpa/client/tasks/pull", nonce=nonce),
        sign(token, body=PULL_BODY + b" ", nonce=nonce),
        {**valid, "X-RPA-Signature": secrets.token_hex(32)},
    ):
        assert client.post(PULL, headers=invalid, content=PULL_BODY).status_code == 401

    def send() -> Response:
        return client.post(PULL, headers=valid, content=PULL_BODY)

    # Failed signatures never reserve the nonce. Concurrent valid copies race
    # on the same unique key, so exactly one request may take effect.
    assert sorted(response.status_code for response in race(send, send)) == [200, 401]
    assert send().status_code == 401
    saved = db.exec(select(RpaRequestNonce).where(RpaRequestNonce.nonce == nonce)).one()
    assert saved.expires_at > saved.seen_at
    saved.seen_at -= timedelta(days=7)
    saved.expires_at = get_datetime_utc() - timedelta(seconds=1)
    db.commit()
    worker.run_once(db.get_bind())
    assert (
        db.exec(select(RpaRequestNonce).where(RpaRequestNonce.nonce == nonce)).first()
        is None
    )


def test_validate_frozen_payload_and_approval(
    client: TestClient, superuser_token_headers: Headers
) -> None:
    admin = superuser_token_headers
    pending = create_product(client, admin)
    assert submit(client, admin, listing(pending)).status_code == 409
    product = create_approved(client, admin)
    stale = listing({**product, "version": product["version"] - 1})
    assert submit(client, admin, stale).status_code == 409
    private = listing(product)
    private["payload"]["products"][0]["cost_price"] = "0.01"
    assert submit(client, admin, private).status_code == 422
    assert client.post(TASKS, headers=admin, json=report()).status_code == 422
    for invalid in (
        {"max_retries": -1},
        {"max_retries": 11},
        {"provider": "unregistered"},
        {"scenario": "unknown"},
        {"role": "admin"},
    ):
        assert submit(client, admin, {**report(), **invalid}).status_code == 422
    for bad_report in (
        {"report_type": "raw_query"},
        {"format": "html"},
        {"output_path": "../untrusted.csv"},
        {"template": "/tmp/file"},
        {"filters": {"sql": "SELECT 1"}},
        {"filters": {"from": "2026-01-01T00:00:00Z"}},
        {"filters": {"from": "2026-12-02", "to": "2026-12-01"}},
    ):
        body = report()
        body["payload"].update(bad_report)
        assert submit(client, admin, body).status_code == 422


def test_idempotent_creation_separate_queues_and_pagination(
    client: TestClient,
    db: Session,
    token: str,
    superuser_token_headers: Headers,
    normal_user_token_headers: Headers,
) -> None:
    admin, operator = superuser_token_headers, normal_user_token_headers
    key, body = str(uuid4()), report()

    def post() -> Response:
        return submit(client, operator, body, key)

    first, second = race(post, post)
    assert first.status_code == second.status_code == 202
    assert first.json() == second.json()
    assert submit(client, operator, report("xlsx"), key).status_code == 409
    ids = [first.json()["id"], enqueue(client, admin, body)]
    assert pull(client, token).json() == {"data": [], "count": 0}
    filters = {"provider": "mock", "status": "queued", "scenario": "report_export"}
    for index, task in enumerate(reversed(ids)):
        page = client.get(
            TASKS, headers=admin, params={**filters, "limit": 1, "skip": index}
        ).json()
        assert page["count"] == 2 and page["data"][0]["id"] == task
    cutoff = first.json()["created_at"]
    before = client.get(TASKS, headers=operator, params={**filters, "to": cutoff})
    assert before.json()["count"] == 0
    since = client.get(TASKS, headers=operator, params={**filters, "from": cutoff})
    assert since.json()["count"] == 2
    for task in ids:
        queued = details(client, operator, task)
        assert queued["payload"] == body["payload"]
        assert queued["max_retries"] == 2 and len(queued["payload_hash"]) == 64
        assert retry(client, operator, task).status_code == 409
        assert worker.run_once(db.get_bind()) >= 1
        assert details(client, admin, task)["status"] == "succeeded"
    assert post().json()["id"] == ids[0]


def test_signed_listing_callback_state_machine_and_replay(
    client: TestClient,
    token: str,
    superuser_token_headers: Headers,
    normal_user_token_headers: Headers,
) -> None:
    admin, operator = superuser_token_headers, normal_user_token_headers
    product = create_approved(client, admin)
    body: Body = {**listing(product), "provider": "yingdao"}
    # A client cannot override the approved product's name or price.
    body["payload"]["products"][0].update(name="other", sale_price="0.01")
    task = enqueue(client, operator, body)
    claimed = pull(client, token)
    assert claimed.status_code == 200 and claimed.json()["count"] == 1
    entry = claimed.json()["data"][0]
    assert entry["task_id"] == task and entry["attempt_no"] == 1
    assert entry["scenario"] == "listing_form" and entry["lease_until"]
    assert entry["callback_url"].endswith(f"{RPA}/client/tasks/{task}/callback")
    assert entry["payload"] == listing(product)["payload"]
    assert "cost_price" not in claimed.text and "Authorization" not in claimed.text
    assert details(client, admin, task)["status"] == "dispatched"
    assert pull(client, token).json()["count"] == 0
    success = receipt("succeeded", result={"submitted_count": 1}, duration_ms=4200)
    # A valid signature consumes its nonce even if the state transition fails.
    path = entry["callback_url"]
    wire = json.dumps(success).encode()
    signed = sign(token, path, wire)
    assert client.post(path, headers=signed, content=wire).status_code == 409
    assert client.post(path, headers=signed, content=wire).status_code == 401
    wrong = receipt("running", executor_id="another-client")
    assert callback(client, token, task, wrong).status_code == 409
    running = receipt("running", executor_id=EXECUTOR)
    assert (
        client.post(
            f"{RPA}/client/tasks/{task}/callback", headers=admin, json=running
        ).status_code
        == 401
    )
    started = callback(client, token, task, running)
    assert started.status_code == 200 and started.json()["status"] == "running"
    assert callback(client, token, task, running).json() == started.json()
    assert retry(client, admin, task).status_code == 409
    invalid = receipt(
        "succeeded", result={"submitted_count": 1}, export_file_path="wrong.csv"
    )
    assert callback(client, token, task, invalid).status_code == 422

    def finish() -> Response:
        return callback(client, token, task, success)

    first, duplicate = race(finish, finish)
    assert first.status_code == duplicate.status_code == 200
    assert first.json() == duplicate.json()
    assert (
        callback(client, token, task, {**success, "duration_ms": 7}).status_code == 409
    )
    assert (
        callback(
            client, token, task, {**success, "callback_id": str(uuid4())}
        ).status_code
        == 409
    )
    assert callback(client, token, task, running).json() == started.json()
    done = details(client, operator, task)
    assert done["status"] == "succeeded" and done["result"]["submitted_count"] == 1
    start, end = (
        datetime.fromisoformat(done[k]) for k in ("started_at", "finished_at")
    )
    elapsed_ms = int((end - start).total_seconds() * 1000)
    assert abs(done["duration_ms"] - elapsed_ms) <= 1
    assert retry(client, admin, task).status_code == 409
    assert client.get(f"{TASKS}/{task}/download", headers=admin).status_code == 409


def test_redacted_failure_and_retry_reject_old_attempts(
    client: TestClient,
    token: str,
    superuser_token_headers: Headers,
    normal_user_token_headers: Headers,
    caplog: pytest.LogCaptureFixture,
) -> None:
    operator, admin = normal_user_token_headers, superuser_token_headers
    task = enqueue(client, admin, {**report(), "provider": "yingdao"})
    assert pull(client, token).json()["data"][0]["task_id"] == task
    running = receipt("running", executor_id=EXECUTOR)
    assert callback(client, token, task, running).status_code == 200
    failed = receipt(
        "failed",
        error_code="RPA_FORM_VALIDATION_FAILED",
        error_detail=f"Authorization: Bearer {token}",
    )
    response = callback(client, token, task, failed)
    assert response.status_code == 200 and response.json()["status"] == "failed"
    logs_url = f"{TASKS}/{task}/logs"
    logs = client.get(logs_url, headers=operator)
    first = logs.json()["data"][0]
    assert first["error_code"] == failed["error_code"] and first["error_detail"]
    assert token not in response.text + logs.text + caplog.text
    assert retry(client, operator, task).status_code == 202
    assert pull(client, token).json()["data"][0]["attempt_no"] == 2
    old = receipt("running", executor_id=EXECUTOR)
    assert callback(client, token, task, old).status_code == 409
    assert (
        callback(
            client, token, task, receipt("running", 2, executor_id=EXECUTOR)
        ).status_code
        == 200
    )
    changed = {**failed, "attempt_no": 2}
    assert callback(client, token, task, changed).status_code == 409
    done = receipt("succeeded", 2, export_file_path="rpa/untrusted.csv")
    for path in (
        None,
        "rpa/wrong.xlsx",
        "../file.csv",
        r"..\file.csv",
        "/tmp/file.csv",
        "D:/file.csv",
        "https://example.invalid/x.csv",
    ):
        assert (
            callback(
                client, token, task, {**done, "export_file_path": path}
            ).status_code
            == 422
        )
    result = callback(client, token, task, done)
    assert result.status_code == 200 and result.json()["status"] == "succeeded"
    assert not (settings.RPA_EXPORT_ROOT / done["export_file_path"]).exists()
    assert (
        client.get(result.json()["download_url"], headers=operator).status_code == 200
    )
    assert client.get(
        logs_url, headers=admin, params={"skip": 1, "limit": 1}
    ).json() == {
        "count": 2,
        "data": [first],
    }


@pytest.mark.parametrize("fmt", ["csv", "xlsx"])
def test_mock_report_download_and_containment(
    client: TestClient,
    db: Session,
    superuser_token_headers: Headers,
    normal_user_token_headers: Headers,
    tmp_path: Path,
    fmt: str,
) -> None:
    admin, operator = superuser_token_headers, normal_user_token_headers
    task = enqueue(client, operator, report(fmt))
    url = f"{TASKS}/{task}/download"
    assert client.get(url, headers=admin).status_code == 409
    assert rpa_worker.run_once(db.get_bind()) == 1
    row = db.get(RpaTask, UUID(task))
    assert row and row.status == "succeeded" and row.export_file_path
    assert not Path(row.export_file_path).is_absolute()
    saved = settings.RPA_EXPORT_ROOT / row.export_file_path
    assert saved.resolve().is_relative_to(settings.RPA_EXPORT_ROOT.resolve())
    assert client.get(url).status_code == 401
    for headers in (admin, operator):
        response = client.get(url, headers=headers)
        assert response.status_code == 200 and response.content == saved.read_bytes()
        disposition = response.headers["content-disposition"]
        assert "attachment" in disposition and f".{fmt}" in disposition
        assert str(tmp_path) not in disposition
    if fmt == "csv":
        assert response.headers["content-type"].startswith("text/csv")
        rows = list(csv.reader(StringIO(response.content.decode("utf-8-sig"))))
        assert len(rows) >= 2 and all(len(row) == len(rows[0]) for row in rows)
    else:
        assert "spreadsheetml.sheet" in response.headers["content-type"]
        with ZipFile(BytesIO(response.content)) as archive:
            assert archive.testzip() is None
            for name in (
                "[Content_Types].xml",
                "xl/workbook.xml",
                "xl/worksheets/sheet1.xml",
            ):
                ElementTree.fromstring(archive.read(name))
    for query in (
        {"path": "../data.csv"},
        {"filename": "/tmp/file"},
        {"url": "https://example.invalid"},
    ):
        assert client.get(url, headers=admin, params=query).status_code == 422

    outside = tmp_path / f"private.{fmt}"
    outside.write_bytes(secrets.token_bytes(32))
    saved.rename(saved.with_suffix(".backup"))
    assert client.get(url, headers=admin).status_code == 404
    saved.symlink_to(outside)
    blocked = client.get(url, headers=admin)
    assert blocked.status_code == 422 and outside.read_bytes() not in blocked.content


def test_yingdao_sales_uses_paid_utc_dates_and_excludes_cancellations(
    db: Session,
) -> None:
    start = datetime.fromisoformat("2036-12-01T08:00:00+08:00")
    end = datetime.fromisoformat("2036-12-03T08:00:00+08:00")
    tick = timedelta(microseconds=1)
    body = report()["payload"]
    body["filters"] = {"from": "2036-12-01", "to": "2036-12-02"}
    digest = hashlib.sha256(json.dumps(body).encode()).hexdigest()
    task = RpaTask(
        provider="yingdao",
        scenario="report_export",
        payload=body,
        payload_hash=digest,
        request_hash=digest,
        idempotency_key=uuid4(),
    )
    # Reserve the date range only within this transaction, then roll back the
    # synthetic sales and ensure the corresponding export is removed as well.
    with Session(db.get_bind()) as session:
        for paid_at, status in (
            (start - tick, "paid"),
            (start, "paid"),
            (start + tick, "shipped"),
            (start, "canceled"),
            (end - tick, "completed"),
            (end, "paid"),
        ):
            session.add(
                Order(
                    order_no=uuid4().hex,
                    idempotency_key=uuid4(),
                    source="manual",
                    status=status,
                    total_amount=Decimal("10.55"),
                    created_at=start - timedelta(days=1),
                    updated_at=end,
                    paid_at=paid_at,
                    shipped_at=end if status in ("shipped", "completed") else None,
                    completed_at=end if status == "completed" else None,
                    canceled_at=end if status == "canceled" else None,
                )
            )
        session.flush()
        saved = settings.RPA_EXPORT_ROOT / rpa_reports.generate_report(session, task)
        rows = list(csv.reader(StringIO(saved.read_text(encoding="utf-8-sig"))))
        assert rows[1:] == [["2036-12-01", "2", "21.10"], ["2036-12-02", "1", "10.55"]]
        session.rollback()
        assert not saved.exists()


def test_later_transaction_rollback_keeps_published_report(db: Session) -> None:
    body = report()["payload"]
    digest = hashlib.sha256(json.dumps(body).encode()).hexdigest()
    task = RpaTask(
        provider="mock",
        scenario="report_export",
        payload=body,
        payload_hash=digest,
        request_hash=digest,
        idempotency_key=uuid4(),
    )
    with Session(db.get_bind()) as session:
        with session.begin():
            published = settings.RPA_EXPORT_ROOT / rpa_reports.generate_report(
                session, task
            )
        session.begin()
        task.attempt_no += 1
        pending = settings.RPA_EXPORT_ROOT / rpa_reports.generate_report(session, task)
        session.rollback()
        assert published.is_file()
        assert not pending.exists()
