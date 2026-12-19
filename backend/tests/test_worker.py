"""Transaction boundaries of the persistent queues on the isolated test database."""

import secrets
from datetime import datetime, timedelta
from decimal import Decimal
from unittest.mock import Mock
from uuid import UUID, uuid4

import pytest
from sqlalchemy import event
from sqlmodel import Session, select

from app import providers, selection, worker
from app.models import (
    RUN_TIMEOUT,
    ComparisonRun,
    ComparisonTarget,
    PriceSnapshot,
    Product,
    SelectionCandidate,
    SelectionCandidateKey,
    SelectionRun,
    SelectionTask,
    get_datetime_utc,
)


def enqueue_selection(db: Session) -> UUID:
    task = SelectionTask(name="test", category="worker tests")
    db.add(task)
    db.flush()
    job = SelectionRun(
        task_id=task.id, provider="mock", category=task.category, trigger="manual"
    )
    db.add(job)
    db.commit()
    return job.id


def enqueue_comparison(db: Session) -> UUID:
    product = Product(
        name=str(uuid4()),
        category="茶具",
        source_platform="jd",
        cost_price=Decimal("5.00"),
        sale_price=Decimal("29.90"),
    )
    db.add(product)
    db.flush()
    for platform in ("taobao", "jd"):
        db.add(
            ComparisonTarget(
                product_id=product.id, platform=platform, external_sku="01"
            )
        )
    job = ComparisonRun(
        product_id=product.id,
        provider="mock",
        sale_price_at_run=product.sale_price,
        target_count=2,
    )
    db.add(job)
    db.commit()
    return job.id


def test_rollback_after_inserting_rows_preserves_only_failure_logs(
    db: Session, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    external_id = uuid4().hex
    item = dict(providers.HOT_ITEMS[0], name=external_id, external_id=external_id)
    other = dict(item, name=uuid4().hex, external_id=uuid4().hex)
    conflict = dict(other, external_id=external_id)
    monkeypatch.setattr(
        providers, "fetch_hot", Mock(return_value=[item, item, other, conflict, {}])
    )
    selection_id = enqueue_selection(db)
    comparison_id = enqueue_comparison(db)
    private = secrets.token_urlsafe()
    failure = Mock(side_effect=RuntimeError(private))
    event.listen(SelectionCandidateKey, "after_insert", failure)
    event.listen(PriceSnapshot, "after_insert", failure)
    try:
        assert worker.run_once(db.get_bind()) == 2
    finally:
        event.remove(SelectionCandidateKey, "after_insert", failure)
        event.remove(PriceSnapshot, "after_insert", failure)

    assert failure.call_count == 2
    first = db.get(SelectionRun, selection_id)
    second = db.get(ComparisonRun, comparison_id)
    assert first and second and first.status == second.status == "failed"
    assert (
        first.error
        and second.error
        and private not in first.error + second.error + caplog.text
    )
    assert first.fetched_count == 5 and first.invalid_count == 2
    assert first.inserted_count == first.duplicate_count == 0
    assert second.quoted_count == 0 and second.failed_count == 2
    assert not db.exec(
        select(SelectionCandidate).where(SelectionCandidate.first_run_id == first.id)
    ).all()
    assert not db.exec(
        select(SelectionCandidateKey).where(SelectionCandidateKey.key_b == external_id)
    ).all()
    assert not db.exec(
        select(PriceSnapshot).where(PriceSnapshot.run_id == second.id)
    ).all()

    task = db.get(SelectionTask, first.task_id)
    assert task
    retry = SelectionRun(task_id=task.id, provider="mock", trigger="manual")
    db.add(retry)
    db.commit()
    worker.run_once(db.get_bind())
    assert retry.id != first.id and retry.status == "succeeded"
    assert retry.inserted_count == 2 and retry.duplicate_count == 1
    assert retry.invalid_count == 2


def test_reaper_releases_both_queues_and_rejects_late_writes(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    selection_id = enqueue_selection(db)
    comparison_id = enqueue_comparison(db)
    bind = db.get_bind()
    start = get_datetime_utc()
    first = worker._claim(bind, SelectionRun, lambda: start)
    second = worker._claim(bind, ComparisonRun, lambda: start)
    assert first and first.id == selection_id and second and second.id == comparison_id

    # At exactly five minutes the rows are still running. Neither can be reclaimed.
    deadline = start + RUN_TIMEOUT
    assert worker.run_once(bind, clock=lambda: deadline) == 0
    with Session(bind) as session:
        assert (
            session.exec(
                select(SelectionRun.status).where(SelectionRun.id == first.id)
            ).one()
            == "running"
        )
        assert (
            session.exec(
                select(ComparisonRun.status).where(ComparisonRun.id == second.id)
            ).one()
            == "running"
        )
    after = deadline + timedelta(microseconds=1)
    assert worker.run_once(bind, clock=lambda: after) == 0

    # Simulate the two original workers receiving responses after another worker
    # has committed the timeout. A late exception must not replace the error either.
    worker._execute(bind, first, lambda: deadline)
    worker._execute(bind, second, lambda: deadline)
    monkeypatch.setattr(providers, "fetch_hot", Mock(side_effect=TimeoutError))
    worker._execute(bind, first, lambda: deadline)
    with Session(bind) as session:
        failed_task = session.get(SelectionRun, first.id)
        failed_quote = session.get(ComparisonRun, second.id)
        assert failed_task and failed_quote
        assert failed_task.status == failed_quote.status == "failed"
        assert failed_task.finished_at == failed_quote.finished_at == after
        assert failed_task.error == failed_quote.error == worker.TIMEOUT_ERROR
        assert failed_task.fetched_count == failed_task.inserted_count == 0
        assert failed_quote.failed_count == 2 and failed_quote.quoted_count == 0
        assert not session.exec(
            select(SelectionCandidate).where(
                SelectionCandidate.first_run_id == first.id
            )
        ).all()
        assert not session.exec(
            select(PriceSnapshot).where(PriceSnapshot.run_id == second.id)
        ).all()


def test_timeout_during_local_write_rolls_back_without_a_second_worker(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    job_id = enqueue_selection(db)
    now = get_datetime_utc()
    store = selection.store_candidates
    item = dict(providers.HOT_ITEMS[0], name=uuid4().hex, external_id=uuid4().hex)
    monkeypatch.setattr(providers, "fetch_hot", Mock(return_value=[item, item]))

    def slow_write(
        session: Session,
        run: SelectionRun,
        items: list[providers.HotItem],
        at: datetime,
    ) -> None:
        nonlocal now
        store(session, run, items, at)
        now += RUN_TIMEOUT + timedelta(seconds=1)

    monkeypatch.setattr(selection, "store_candidates", slow_write)
    worker.run_once(db.get_bind(), clock=lambda: now)
    job = db.get(SelectionRun, job_id)
    assert job and job.status == "failed" and job.error == worker.TIMEOUT_ERROR
    assert job.fetched_count == 2 and job.inserted_count == job.duplicate_count == 0
    assert not db.exec(
        select(SelectionCandidate).where(SelectionCandidate.first_run_id == job_id)
    ).all()


def test_product_deleted_during_collection_discards_entire_batch(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    job_id = enqueue_comparison(db)
    bind = db.get_bind()
    seen: list[str] = []

    def quote(_provider: str, platform: str, _sku: str, _round: int) -> Decimal:
        if not seen:
            with Session(bind) as session, session.begin():
                session.connection().exec_driver_sql("SET LOCAL lock_timeout = '1s'")
                job = session.get(ComparisonRun, job_id, with_for_update=True)
                assert job and job.status == "running" and job.started_at
                product = session.get(Product, job.product_id)
                assert product
                session.delete(product)
        seen.append(platform)
        return Decimal("24.90")

    monkeypatch.setattr(providers, "get_quote", quote)
    worker.run_once(bind)
    assert seen and db.get(ComparisonRun, job_id) is None
    assert not db.exec(
        select(PriceSnapshot).where(PriceSnapshot.run_id == job_id)
    ).all()


def test_comparison_times_out_on_last_quote_and_can_retry(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    job_id = enqueue_comparison(db)
    now = get_datetime_utc()
    calls = 0

    def quote(*_args: object) -> Decimal:
        nonlocal calls, now
        calls += 1
        if calls == 2:
            now += RUN_TIMEOUT + timedelta(seconds=1)
        return Decimal("23.00")

    monkeypatch.setattr(providers, "get_quote", quote)
    worker.run_once(db.get_bind(), clock=lambda: now)
    failed = db.get(ComparisonRun, job_id)
    assert failed and failed.status == "failed" and failed.error == worker.TIMEOUT_ERROR
    assert failed.failed_count == 2 and failed.quoted_count == 0
    assert not db.exec(
        select(PriceSnapshot).where(PriceSnapshot.run_id == job_id)
    ).all()

    retry = ComparisonRun(
        product_id=failed.product_id,
        provider="mock",
        target_count=2,
        sale_price_at_run=failed.sale_price_at_run,
        created_at=now,
    )
    db.add(retry)
    db.commit()
    worker.run_once(db.get_bind(), clock=lambda: now)
    assert retry.status == "succeeded" and retry.id != job_id
    snapshots = db.exec(
        select(PriceSnapshot).where(PriceSnapshot.run_id == retry.id)
    ).all()
    assert len(snapshots) == 2
    assert all(s.checked_at == now and s.reference_price is None for s in snapshots)


def test_skip_locked_oldest_job_and_claim_once(db: Session) -> None:
    first_id = enqueue_selection(db)
    second_id = enqueue_selection(db)
    bind = db.get_bind()
    with Session(bind) as session, session.begin():
        locked = session.get(SelectionRun, first_id, with_for_update=True)
        assert locked and locked.status == "queued"
        assert worker.run_once(bind) == 1
        assert worker.run_once(bind) == 0
        next_job = session.get(SelectionRun, second_id)
        assert next_job and next_job.status == "succeeded"
    assert worker.run_once(bind) == 1
    first = db.get(SelectionRun, first_id)
    assert first and first.status == "succeeded"
