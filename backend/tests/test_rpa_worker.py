"""Independent worker sessions against the migrated PostgreSQL test database."""

import secrets
from concurrent.futures import ProcessPoolExecutor
from datetime import timedelta
from multiprocessing import get_context
from pathlib import Path
from typing import Literal
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy import event
from sqlmodel import Session, create_engine, select

from app import rpa_worker
from app.core.config import settings
from app.core.db import engine
from app.models import RpaCallback, RpaExecutionLog, RpaTask, get_datetime_utc
from tests.api.routes.test_listing import race
from tests.api.routes.test_rpa import (
    EXECUTOR,
    TASKS,
    TOKENS,
    Headers,
    callback,
    details,
    enqueue,
    issue,
    listing,
    pull,
    receipt,
    report,
    retry,
    submit,
)
from tests.utils.products import create_approved


@pytest.fixture(autouse=True)
def offline(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(settings, "RPA_EXECUTOR", "mock")
    monkeypatch.setattr(settings, "RPA_EXPORT_ROOT", tmp_path)


def state(db: Session, task_id: UUID) -> RpaTask:
    db.expire_all()
    task = db.get(RpaTask, task_id)
    assert task
    log = db.exec(
        select(RpaExecutionLog).where(
            RpaExecutionLog.task_id == task_id,
            RpaExecutionLog.attempt_no == task.attempt_no,
        )
    ).one()
    for field in (
        "status",
        "provider",
        "dispatched_at",
        "started_at",
        "finished_at",
        "duration_ms",
        "error_code",
        "error_detail",
        "result",
        "export_file_path",
    ):
        assert getattr(task, field) == getattr(log, field)
    return task


def _worker_process(database: str, root: Path) -> int:
    # Each child creates a fresh pool pointed at the test database.
    assert database.startswith("pytest_")
    child = create_engine(engine.url.set(database=database))
    try:
        settings.RPA_EXECUTOR = "mock"
        settings.RPA_EXPORT_ROOT = root
        return rpa_worker.run_once(child)
    finally:
        child.dispose()


def test_mock_workers_skip_locked_and_claim_only_once(
    client: TestClient, db: Session, normal_user_token_headers: Headers
) -> None:
    first, second = (
        UUID(enqueue(client, normal_user_token_headers, report())) for _ in range(2)
    )
    bind = db.get_bind()
    with Session(bind) as lock, lock.begin():
        lock.get(RpaTask, first, with_for_update=True)
        assert rpa_worker.run_once(bind) == 1
        assert state(db, second).status == "succeeded"
        assert state(db, first).status == "queued"

    database = bind.engine.url.database
    assert database
    ctx = get_context("spawn")
    barrier = ctx.Barrier(2, timeout=30)
    with ProcessPoolExecutor(
        max_workers=2, mp_context=ctx, initializer=barrier.wait
    ) as pool:
        workers = [
            pool.submit(_worker_process, database, settings.RPA_EXPORT_ROOT)
            for _ in range(2)
        ]
        assert sorted(job.result(timeout=45) for job in workers) == [0, 1]
    assert state(db, first).status == "succeeded"
    assert (
        len(db.exec(select(RpaCallback).where(RpaCallback.task_id == first)).all()) == 2
    )


def test_yingdao_parallel_pull_and_expired_dispatch(
    client: TestClient,
    db: Session,
    superuser_token_headers: Headers,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "RPA_CLIENT_URL", "https://yingdao.example.invalid")
    admin = superuser_token_headers
    clients = [issue(client, admin) for _ in range(2)]
    ids = {
        enqueue(client, admin, {**report(), "provider": "yingdao"}) for _ in range(4)
    }
    pulls = race(
        lambda: pull(client, clients[0]["token"]),
        lambda: pull(client, clients[1]["token"]),
    )
    assert all(r.status_code == 200 for r in pulls)
    assert sorted(row["task_id"] for r in pulls for row in r.json()["data"]) == sorted(
        ids
    )
    assert pull(client, clients[0]["token"]).json()["count"] == 0
    after = get_datetime_utc() + timedelta(seconds=settings.RPA_LEASE_SECONDS + 1)
    rpa_worker.run_once(db.get_bind(), clock=lambda: after)
    for task in ids:
        expired = state(db, UUID(task))
        assert expired.status == "failed" and expired.error_code == "RPA_LEASE_TIMEOUT"
        assert (
            expired.started_at
            and expired.finished_at == after
            and not expired.lease_until
        )
        late = receipt("running", executor_id=EXECUTOR)
        assert callback(client, clients[0]["token"], task, late).status_code == 409
        assert state(db, UUID(task)).status == "failed"
    for issued in clients:
        assert (
            client.delete(f"{TOKENS}/{issued['token_id']}", headers=admin).status_code
            == 204
        )


@pytest.mark.parametrize(
    ("fault", "error"),
    [
        ("fail", "RPA_FORM_VALIDATION_FAILED"),
        ("unavailable", "RPA_PLATFORM_UNAVAILABLE"),
        ("writeback", "RPA_WRITEBACK_FAILED"),
    ],
)
def test_mock_failure_retry_once_preserves_history_and_frozen_input(
    client: TestClient,
    db: Session,
    superuser_token_headers: Headers,
    normal_user_token_headers: Headers,
    fault: Literal["fail", "unavailable", "writeback"],
    error: str,
) -> None:
    admin, operator = superuser_token_headers, normal_user_token_headers
    product = create_approved(client, admin)
    body = listing(product)
    task = enqueue(client, operator, body)
    key, bind = UUID(task), db.get_bind()
    assert rpa_worker.run_once(bind, faults={key: fault}) == 1
    failed = state(db, key)
    assert (
        failed.status == "failed" and failed.error_code == error and failed.error_detail
    )
    assert failed.duration_ms is not None and failed.duration_ms >= 0
    logs = f"{TASKS}/{task}/logs"
    first = client.get(logs, headers=operator).json()["data"][0]

    def resubmit() -> Response:
        return retry(client, admin, task)

    outcomes = race(resubmit, resubmit)
    assert sorted(response.status_code for response in outcomes) == [202, 409]
    assert next(r.json() for r in outcomes if r.status_code == 202) == {
        "task_id": task,
        "attempt_no": 2,
        "status": "queued",
    }
    queued = state(db, key)
    assert queued.payload == body["payload"] and queued.provider == "mock"
    assert queued.attempt_no == 2 and queued.status == "queued"
    assert queued.started_at is queued.finished_at is queued.dispatched_at is None
    assert queued.last_heartbeat_at is queued.lease_until is None
    assert queued.duration_ms is None and queued.result is None
    assert queued.error_code is queued.error_detail is queued.export_file_path is None
    assert rpa_worker.run_once(bind, faults={key: "duplicate"}) == 1
    done = state(db, key)
    assert done.status == "succeeded" and done.result == {"submitted_count": 1}
    assert retry(client, operator, task, 2).status_code == 409
    history = client.get(logs, headers=admin).json()
    assert history["count"] == 2 and history["data"][1] == first
    assert history["data"][0]["attempt_no"] == 2


def test_timeout_needs_explicit_retry_and_obeys_retry_budget(
    client: TestClient, db: Session, normal_user_token_headers: Headers
) -> None:
    operator = normal_user_token_headers
    task = enqueue(client, operator, {**report(), "max_retries": 1})
    key, bind = UUID(task), db.get_bind()
    assert rpa_worker.run_once(bind, faults={key: "timeout"}) == 1
    active = state(db, key)
    assert active.status == "running" and active.lease_until
    assert retry(client, operator, task).status_code == 409
    after = active.lease_until + timedelta(seconds=1)
    rpa_worker.run_once(bind, clock=lambda: after)
    expired = state(db, key)
    assert expired.status == "failed" and expired.error_code == "RPA_LEASE_TIMEOUT"
    assert (
        expired.finished_at == after and expired.duration_ms and expired.duration_ms > 0
    )
    assert rpa_worker.run_once(bind) == 0
    assert retry(client, operator, task, 2).status_code == 409
    assert retry(client, operator, task, 1).status_code == 202
    assert rpa_worker.run_once(bind, faults={key: "unavailable"}) == 1
    assert state(db, key).status == "failed"
    assert retry(client, operator, task, 2).status_code == 409


def test_mock_delay_and_writeback_rollback_never_publish_raw_error(
    client: TestClient,
    db: Session,
    normal_user_token_headers: Headers,
    caplog: pytest.LogCaptureFixture,
) -> None:
    headers = normal_user_token_headers
    task = enqueue(client, headers, report())
    key, bind = UUID(task), db.get_bind()
    private = secrets.token_urlsafe()
    writes: list[UUID] = []

    def fail_commit(_mapper: object, _conn: object, row: RpaTask) -> None:
        if row.id == key and row.status == "succeeded":
            writes.append(row.id)
            raise RuntimeError(private)

    event.listen(RpaTask, "after_update", fail_commit)
    try:
        assert rpa_worker.run_once(bind, faults={key: "delay"}) == 1
    finally:
        event.remove(RpaTask, "after_update", fail_commit)
    assert writes == [key]
    failed = state(db, key)
    assert failed.status == "failed" and failed.error_code == "RPA_WRITEBACK_FAILED"
    assert not failed.export_file_path and failed.result is None
    assert not list(settings.RPA_EXPORT_ROOT.iterdir())
    assert private not in caplog.text + str(details(client, headers, task))
    assert retry(client, headers, task).status_code == 202
    assert rpa_worker.run_once(bind) == 1
    assert state(db, key).status == "succeeded"


def test_manual_yingdao_missing_config_fails_alongside_mock_and_can_retry(
    client: TestClient,
    db: Session,
    superuser_token_headers: Headers,
    normal_user_token_headers: Headers,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    admin, operator = superuser_token_headers, normal_user_token_headers
    bind = db.get_bind()
    task = enqueue(client, operator, {**report(), "provider": "yingdao"})
    mock = enqueue(client, operator, report())
    assert rpa_worker.run_once(bind) == 2
    assert state(db, UUID(mock)).status == "succeeded"
    failed = state(db, UUID(task))
    assert failed.provider == "yingdao" and failed.status == "failed"
    assert failed.error_code == "RPA_CONFIG_MISSING"
    assert failed.error_detail == "影刀客户端地址或签名令牌未配置"
    assert failed.lease_until is None
    assert failed.result is None
    assert failed.export_file_path is None
    first = details(client, operator, task)["current_attempt"]
    assert first["executor_id"] is None

    monkeypatch.setattr(settings, "RPA_CLIENT_URL", "https://yingdao.example.invalid")
    issued = issue(client, admin)
    try:
        assert retry(client, operator, task).status_code == 202
        assert rpa_worker.run_once(bind) == 0
        (job,) = pull(client, issued["token"]).json()["data"]
        assert job["task_id"] == task and job["attempt_no"] == 2
        running = receipt("running", 2, executor_id=EXECUTOR)
        assert callback(client, issued["token"], task, running).status_code == 200
        done = receipt("succeeded", 2, export_file_path="rpa/export.csv")
        assert callback(client, issued["token"], task, done).status_code == 200
        assert state(db, UUID(task)).status == "succeeded"
        logs = client.get(f"{TASKS}/{task}/logs", headers=operator).json()
        assert logs["count"] == 2 and logs["data"][1] == first
    finally:
        client.delete(f"{TOKENS}/{issued['token_id']}", headers=admin)


@pytest.mark.parametrize("client_url", ["", "https://yingdao.example.invalid"])
def test_yingdao_mode_missing_client_configuration_fails_closed(
    client: TestClient,
    db: Session,
    normal_user_token_headers: Headers,
    monkeypatch: pytest.MonkeyPatch,
    client_url: str,
) -> None:
    monkeypatch.setattr(settings, "RPA_EXECUTOR", "yingdao")
    monkeypatch.setattr(settings, "RPA_CLIENT_URL", client_url)
    headers = normal_user_token_headers
    assert submit(client, headers, {**report(), "provider": "mock"}).status_code == 422
    task = UUID(enqueue(client, headers, report()))
    rpa_worker.run_once(db.get_bind())
    failed = state(db, task)
    assert failed.provider == "yingdao" and failed.status == "failed"
    assert failed.error_code == "RPA_CONFIG_MISSING" and failed.error_detail
    assert not failed.result and not failed.export_file_path
