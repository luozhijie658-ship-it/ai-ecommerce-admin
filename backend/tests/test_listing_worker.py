"""Exercise listing recovery and remote calls against the isolated PostgreSQL DB."""

import asyncio
import secrets
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from typing import Any
from unittest.mock import AsyncMock, Mock
from uuid import UUID, uuid4

import pytest
from sqlalchemy import event
from sqlmodel import Session, select

from app import listing, listing_adapters, listing_worker, worker
from app.core.config import settings
from app.listing_adapters import (
    REAL_ADAPTERS,
    ListingResult,
    LookupStatus,
    MockAdapter,
)
from app.models import (
    RUN_TIMEOUT,
    ComparisonRun,
    ListingAttempt,
    ListingTask,
    Product,
    ProductCreate,
    ProductStatus,
    SelectionRun,
    User,
    get_datetime_utc,
)
from app.providers import HTTP_TIMEOUT
from tests.test_worker import enqueue_comparison, enqueue_selection
from tests.utils.products import PRODUCT


def enqueue(db: Session) -> UUID:
    user_id = db.exec(
        select(User.id).where(User.email == settings.FIRST_SUPERUSER)
    ).one()
    product = Product.model_validate(ProductCreate.model_validate(PRODUCT))
    product.status = ProductStatus.APPROVED
    db.add(product)
    db.flush()
    tasks = listing.submit(
        db, batch_id=uuid4(), product_ids=[product.id], platform="jd", user_id=user_id
    )
    task_id = tasks[0].id
    db.commit()
    return task_id


def state(db: Session, task_id: UUID) -> tuple[Product, ListingTask, ListingAttempt]:
    db.expire_all()
    task = db.get(ListingTask, task_id)
    assert task
    product = db.get(Product, task.product_ref)
    attempt = db.get(ListingAttempt, (task_id, task.attempt_no))
    assert product and attempt
    assert task.status == attempt.status
    assert task.queued_at == attempt.queued_at
    assert task.outcome_unknown == attempt.outcome_unknown
    return product, task, attempt


def retry(db: Session, task: ListingTask) -> None:
    assert task.requested_by
    listing.retry(db, task.id, task.attempt_no, task.requested_by)
    db.commit()


@pytest.mark.parametrize("once", [True, False])
def test_three_queues_in_both_worker_modes(
    db: Session, monkeypatch: pytest.MonkeyPatch, once: bool
) -> None:
    selection = enqueue_selection(db)
    comparison = enqueue_comparison(db)
    first, second = enqueue(db), enqueue(db)
    run = worker.run_once
    rounds = []

    def run_isolated() -> int:
        count = run(db.get_bind())
        rounds.append(count)
        return count

    monkeypatch.setattr(sys, "argv", ["worker", "--once"] if once else ["worker"])
    monkeypatch.setattr(worker, "run_once", run_isolated)
    if once:
        worker.main()
        assert rounds == [3]
        assert state(db, second)[1].status == "queued"
        assert run(db.get_bind()) == 1
    else:
        monkeypatch.setattr(
            worker, "time", Mock(sleep=Mock(side_effect=KeyboardInterrupt))
        )
        with pytest.raises(KeyboardInterrupt):
            worker.main()
        assert rounds == [3, 1, 0]
    assert state(db, first)[1].status == state(db, second)[1].status == "succeeded"
    selection_job, comparison_job = (
        db.get(SelectionRun, selection),
        db.get(ComparisonRun, comparison),
    )
    assert selection_job and comparison_job
    assert selection_job.status == comparison_job.status == "succeeded"


def test_skip_locked_and_publish_once_across_workers(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    first, second = enqueue(db), enqueue(db)
    bind = db.get_bind()
    with Session(bind) as session, session.begin():
        session.get(Product, state(db, first)[0].id, with_for_update=True)
        assert worker.run_once(bind) == 1
        assert state(db, second)[1].status == "succeeded"
        assert state(db, first)[1].status == "queued"

    barrier = Barrier(2, timeout=10)
    sent = []
    publish = MockAdapter.publish

    def checked_publish(
        self: MockAdapter, payload: dict[str, Any], sku: UUID, key: UUID
    ) -> ListingResult:
        # Claim committed and all locks released before the adapter call.
        with Session(bind) as session, session.begin():
            for model, identity in (
                (Product, sku),
                (ListingTask, key),
                (ListingAttempt, (key, 1)),
            ):
                session.get(model, identity, with_for_update={"nowait": True})
            product, task, attempt = state(session, key)
            assert product.id == sku and key == first
            assert (
                task.status == "running"
                and attempt.started_at
                and not attempt.finished_at
            )
            assert payload == task.payload
        sent.append(key)
        return publish(self, payload, sku, key)

    def compete() -> int:
        barrier.wait()
        return worker.run_once(bind)

    monkeypatch.setattr(MockAdapter, "publish", checked_publish)
    with ThreadPoolExecutor(max_workers=2) as pool:
        workers = [pool.submit(compete) for _ in range(2)]
        assert sorted(w.result(timeout=10) for w in workers) == [0, 1]
    assert sent == [first]
    product, task, _ = state(db, first)
    assert task.status == "succeeded" and product.status == ProductStatus.LISTED


@pytest.mark.parametrize("lost_response", [True, False])
def test_remote_success_then_timeout_or_db_rollback_reuses_receipt(
    db: Session,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    lost_response: bool,
) -> None:
    key = enqueue(db)
    private = secrets.token_urlsafe()
    publish = MockAdapter.publish
    sent = []

    def send(
        self: MockAdapter, payload: dict[str, Any], sku: UUID, key: UUID
    ) -> ListingResult:
        sent.append(key)
        result = publish(self, payload, sku, key)
        if lost_response:
            raise TimeoutError(private)
        return result

    monkeypatch.setattr(MockAdapter, "publish", send)
    problem = Mock(side_effect=RuntimeError(private))
    if not lost_response:
        event.listen(Product, "after_update", problem)
    try:
        assert worker.run_once(db.get_bind()) == 1
    finally:
        if not lost_response:
            event.remove(Product, "after_update", problem)
            problem.assert_called_once()

    product, task, attempt = state(db, key)
    assert task.status == "failed" and task.outcome_unknown
    assert attempt.error_code == (
        "PLATFORM_TIMEOUT" if lost_response else "RESULT_UNKNOWN"
    )
    assert attempt.error_message and private not in attempt.error_message + caplog.text
    assert product.status == ProductStatus.APPROVED and product.version == 1
    assert not task.external_product_id and not task.external_url

    # An inconclusive lookup on attempt two must not trigger another publish.
    retry(db, task)
    with monkeypatch.context() as m:
        m.setitem(MockAdapter.lookups, key, LookupStatus.UNKNOWN)
        assert worker.run_once(db.get_bind()) == 1
    _, task, attempt = state(db, key)
    assert attempt.error_code == "RESULT_UNKNOWN" and task.outcome_unknown

    retry(db, task)
    assert worker.run_once(db.get_bind()) == 1
    product, task, attempt = state(db, key)
    assert sent == [key]
    assert task.status == "succeeded" and task.attempt_no == 3
    assert task.external_product_id == f"mock-jd-{product.id}"
    assert product.version == 2 and product.updated_at == attempt.finished_at
    for number in (1, 2):
        prior = db.get(ListingAttempt, (key, number))
        assert prior and prior.outcome_unknown and prior.status == "failed"


def test_only_confirmed_absence_allows_sending_same_key_again(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    key = enqueue(db)
    monkeypatch.setitem(MockAdapter.failures, (key, 1), TimeoutError())
    calls = []
    publish = MockAdapter.publish

    def send(
        self: MockAdapter, payload: dict[str, Any], sku: UUID, key: UUID
    ) -> ListingResult:
        calls.append(("publish", key))
        return publish(self, payload, sku, key)

    def lookup(_self: MockAdapter, key: UUID) -> LookupStatus:
        calls.append(("lookup", key))
        return LookupStatus.ABSENT

    monkeypatch.setattr(MockAdapter, "publish", send)
    monkeypatch.setattr(MockAdapter, "lookup", lookup)
    assert worker.run_once(db.get_bind()) == 1
    _, task, attempt = state(db, key)
    assert attempt.error_code == "PLATFORM_TIMEOUT" and task.outcome_unknown
    retry(db, task)
    assert worker.run_once(db.get_bind()) == 1
    assert state(db, key)[1].status == "succeeded"
    assert calls == [("publish", key), ("lookup", key), ("publish", key)]


def test_crash_recovery_and_late_result_cannot_override_new_attempt(
    db: Session,
) -> None:
    key = enqueue(db)
    bind = db.get_bind()
    first = listing_worker._claim(bind, get_datetime_utc)
    assert first
    deadline = first.started_at + RUN_TIMEOUT
    assert worker.run_once(bind, clock=lambda: deadline) == 0
    assert state(db, key)[1].status == "running"

    after = deadline + timedelta(microseconds=1)
    assert worker.run_once(bind, clock=lambda: after) == 0
    _, task, attempt = state(db, key)
    assert task.outcome_unknown and attempt.error_code == "WORKER_TIMEOUT"
    assert attempt.finished_at == after
    retry(db, task)
    second = listing_worker._claim(bind, lambda: after)
    assert second and second.reconcile and second.task.attempt_no == 2
    late = ListingResult(
        external_product_id="late", external_url="https://example.invalid/late"
    )
    listing_worker._finish(bind, first, late, lambda: after)
    assert state(db, key)[1].status == "running"
    result = listing_worker._publish(bind, second, lambda: after)
    listing_worker._finish(bind, second, result, lambda: after)
    listing_worker._finish(bind, first, "RESULT_UNKNOWN", lambda: after)
    product, task, _ = state(db, key)
    assert (
        task.status == "succeeded"
        and task.external_product_id == f"mock-jd-{product.id}"
    )


@pytest.mark.parametrize("overdue", [True, False])
def test_finish_deadline_includes_database_flush(db: Session, overdue: bool) -> None:
    key = enqueue(db)
    now = get_datetime_utc()

    def delay_flush(*_args: object) -> None:
        nonlocal now
        now += RUN_TIMEOUT + timedelta(microseconds=int(overdue))

    event.listen(Product, "after_update", delay_flush)
    try:
        assert worker.run_once(db.get_bind(), clock=lambda: now) == 1
    finally:
        event.remove(Product, "after_update", delay_flush)
    product, task, attempt = state(db, key)
    if overdue:
        assert product.status == ProductStatus.APPROVED and product.version == 1
        assert attempt.error_code == "WORKER_TIMEOUT" and task.outcome_unknown
        assert not task.external_product_id and not task.external_url
    else:
        assert product.status == ProductStatus.LISTED and task.status == "succeeded"


def test_late_absent_lookup_cannot_trigger_another_publish(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    key = enqueue(db)
    bind = db.get_bind()
    monkeypatch.setitem(MockAdapter.failures, (key, 1), TimeoutError())
    assert worker.run_once(bind) == 1
    retry(db, state(db, key)[1])
    now = get_datetime_utc()

    def late_lookup(_self: MockAdapter, _key: UUID) -> LookupStatus:
        after = now + RUN_TIMEOUT + timedelta(seconds=1)
        worker.run_once(bind, clock=lambda: after)
        return LookupStatus.ABSENT

    send = Mock()
    monkeypatch.setattr(MockAdapter, "lookup", late_lookup)
    monkeypatch.setattr(MockAdapter, "publish", send)
    assert worker.run_once(bind, clock=lambda: now) == 1
    _, task, attempt = state(db, key)
    assert task.outcome_unknown and attempt.error_code == "WORKER_TIMEOUT"
    send.assert_not_called()


@pytest.mark.parametrize("before", [True, False])
def test_check_approved_version_before_publish_and_on_response(
    db: Session, monkeypatch: pytest.MonkeyPatch, before: bool
) -> None:
    key = enqueue(db)
    product, _, _ = state(db, key)
    publish = MockAdapter.publish
    sent = []

    def invalidate() -> None:
        product.version += 1
        db.commit()

    def send(
        self: MockAdapter, payload: dict[str, Any], sku: UUID, key: UUID
    ) -> ListingResult:
        sent.append(key)
        invalidate()
        return publish(self, payload, sku, key)

    monkeypatch.setattr(MockAdapter, "publish", send)
    if before:
        invalidate()
    assert worker.run_once(db.get_bind()) == 1
    product, task, attempt = state(db, key)
    assert product.status == ProductStatus.APPROVED and task.status == "failed"
    assert task.outcome_unknown is not before
    assert attempt.error_code == ("PRODUCT_CHANGED" if before else "RESULT_UNKNOWN")
    assert sent == ([] if before else [key])


@pytest.mark.parametrize(
    ("external_id", "url"),
    [
        ("  ", "https://example.invalid/1"),
        ("123", "http://example.invalid/1"),
        ("123", "https:///missing-host"),
        ("123", "https://username@example.invalid/1"),
    ],
)
def test_invalid_receipt_never_releases_product(
    db: Session, monkeypatch: pytest.MonkeyPatch, external_id: str, url: str
) -> None:
    key = enqueue(db)
    monkeypatch.setattr(
        MockAdapter,
        "publish",
        Mock(return_value={"external_product_id": external_id, "external_url": url}),
    )
    assert worker.run_once(db.get_bind()) == 1
    product, task, attempt = state(db, key)
    assert product.status == ProductStatus.APPROVED and task.outcome_unknown
    assert attempt.error_code == "RESULT_UNKNOWN" and not task.external_url


def test_real_registration_timeout_and_missing_lookup_config(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    with monkeypatch.context() as m:
        m.setattr(settings, "LISTING_PROVIDER", "real")
        key = enqueue(db)
    mock_send = Mock()
    monkeypatch.setattr(MockAdapter, "publish", mock_send)
    assert worker.run_once(db.get_bind()) == 1
    product, task, attempt = state(db, key)
    assert attempt.error_code == "ADAPTER_UNAVAILABLE" and not task.outcome_unknown
    # A partially registered integration without lookup must fail before sending.
    partial = Mock(publish=AsyncMock(), lookup=None)
    retry(db, task)
    with monkeypatch.context() as m:
        m.setitem(REAL_ADAPTERS, "jd", Mock(return_value=partial))
        assert worker.run_once(db.get_bind()) == 1
    _, task, attempt = state(db, key)
    assert attempt.error_code == "ADAPTER_UNAVAILABLE" and not task.outcome_unknown
    partial.publish.assert_not_called()
    calls = []

    class Registered:
        async def publish(
            self, payload: dict[str, Any], merchant_sku: UUID, idempotency_key: UUID
        ) -> ListingResult:
            calls.append((merchant_sku, idempotency_key))
            await asyncio.sleep(1)
            raise AssertionError("Request deadline not enforced")

        async def lookup(self, idempotency_key: UUID) -> ListingResult:
            assert idempotency_key == key
            return ListingResult(
                external_product_id="42", external_url="https://example.invalid/42"
            )

    retry(db, task)
    assert HTTP_TIMEOUT == 10
    with monkeypatch.context() as m:
        m.setitem(REAL_ADAPTERS, "jd", Registered)
        m.setattr(listing_adapters, "HTTP_TIMEOUT", 0.01)
        assert worker.run_once(db.get_bind()) == 1
    _, task, attempt = state(db, key)
    assert attempt.error_code == "PLATFORM_TIMEOUT" and task.outcome_unknown
    retry(db, task)
    assert worker.run_once(db.get_bind()) == 1
    _, task, attempt = state(db, key)
    assert attempt.error_code == "RESULT_UNKNOWN" and task.outcome_unknown
    retry(db, task)
    monkeypatch.setitem(REAL_ADAPTERS, "jd", Registered)
    assert worker.run_once(db.get_bind()) == 1
    _, task, _ = state(db, key)
    assert task.external_product_id == "42" and task.provider == "real"
    assert calls == [(product.id, key)]
    mock_send.assert_not_called()
