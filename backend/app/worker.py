"""PostgreSQL selection, price comparison, listing and RPA worker."""

import argparse
import logging
import time
from collections.abc import Callable
from datetime import datetime

from sqlalchemy import Connection, Engine
from sqlmodel import Session, col, select

from app import comparison, listing_worker, providers, rpa_worker, selection
from app.audit import WORKER, append_audit
from app.core.db import engine
from app.models import (
    RUN_TIMEOUT,
    ComparisonRun,
    PriceSnapshot,
    Product,
    SelectionRun,
    get_datetime_utc,
)

type Bind = Engine | Connection
type Clock = Callable[[], datetime]
type Run = SelectionRun | ComparisonRun
TIMEOUT_ERROR = "执行超过 5 分钟，请重新提交"
logger = logging.getLogger(__name__)


def _audit_finish(session: Session, run: Run) -> None:
    if isinstance(run, ComparisonRun):
        append_audit(
            session,
            WORKER,
            "comparison_run.finish",
            run.id,
            {
                "product_id": run.product_id,
                "to_status": run.status,
                "target_count": run.target_count,
                "quoted_count": run.quoted_count,
                "failed_count": run.failed_count,
            },
        )
    else:
        append_audit(
            session,
            WORKER,
            "selection_run.finish",
            run.id,
            {
                "task_id": run.task_id,
                "trigger": run.trigger,
                "to_status": run.status,
                "fetched_count": run.fetched_count,
                "inserted_count": run.inserted_count,
                "duplicate_count": run.duplicate_count,
                "invalid_count": run.invalid_count,
            },
        )


def _fail(session: Session, run: Run, now: datetime, reason: str) -> None:
    run.status = "failed"
    run.finished_at = now
    run.error = reason
    if isinstance(run, ComparisonRun):
        run.quoted_count = 0
        run.failed_count = run.target_count
    else:
        run.inserted_count = run.duplicate_count = 0
    _audit_finish(session, run)


def _recover[T: (SelectionRun, ComparisonRun)](
    session: Session, model: type[T], now: datetime
) -> None:
    expired = session.exec(
        select(model)
        .where(model.status == "running", col(model.started_at) < now - RUN_TIMEOUT)
        .with_for_update(skip_locked=True)
    )
    for run in expired:
        _fail(session, run, now, TIMEOUT_ERROR)


def _claim[T: (SelectionRun, ComparisonRun)](
    bind: Bind, model: type[T], clock: Clock
) -> T | None:
    # The detached object carries only frozen input. Do not merge it back on finish.
    with Session(bind, expire_on_commit=False) as session, session.begin():
        run = session.exec(
            select(model)
            .where(model.status == "queued")
            .order_by(col(model.created_at), col(model.id))
            .limit(1)
            .with_for_update(skip_locked=True)
        ).first()
        if run is not None:
            run.status = "running"
            run.started_at = clock()
        return run


def _locked_run[T: Run](session: Session, job: T) -> T | None:
    run = session.get(type(job), job.id, with_for_update=True)
    # A reaper may have completed this job, or the product may have been deleted.
    return run if run is not None and run.status == "running" else None


def _check_deadline(run: Run, now: datetime) -> None:
    assert run.started_at is not None
    if now - run.started_at > RUN_TIMEOUT:
        raise TimeoutError


def _select_products(bind: Bind, job: SelectionRun, clock: Clock) -> None:
    rows = providers.fetch_hot(job.provider, job.category, job.fetch_limit)
    job.fetched_count = len(rows)
    items = []
    for row in rows:
        try:
            items.append(providers.validate_hot_item(row))
        except ValueError:
            job.invalid_count += 1

    with Session(bind) as session, session.begin():
        run = _locked_run(session, job)
        if run is None:
            return
        now = clock()
        _check_deadline(run, now)
        # Accumulate on the detached job so a failed flush cannot expire the
        # confirmed counts (including conflicts detected by the key lookup).
        selection.store_candidates(session, job, items, now)
        if job.fetched_count and job.invalid_count == job.fetched_count:
            raise providers.ProviderError("全部选品数据无效，请检查商品字段及去重键")
        run.fetched_count, run.invalid_count = job.fetched_count, job.invalid_count
        run.inserted_count, run.duplicate_count = (
            job.inserted_count,
            job.duplicate_count,
        )
        run.finished_at = clock()
        _check_deadline(run, run.finished_at)
        run.status = "succeeded"
        _audit_finish(session, run)


def _store_prices(
    session: Session, run: ComparisonRun, snapshots: list[PriceSnapshot]
) -> None:
    if len(snapshots) != run.target_count:
        raise RuntimeError("Target set changed during comparison")
    session.add_all(snapshots)
    session.flush()
    run.failed_count = sum(s.state == "failed" for s in snapshots)
    run.quoted_count = run.target_count - run.failed_count
    if not run.failed_count:
        run.status = "succeeded"
    else:
        run.status = "partial" if run.quoted_count else "failed"
        run.error = f"{run.failed_count} 个目标报价失败，请查看本批次明细"


def _compare_prices(bind: Bind, job: ComparisonRun, clock: Clock) -> None:
    with Session(bind) as session:
        requests = comparison.prepare_quotes(session, job)
    snapshots = comparison.collect_quotes(job.provider, requests, clock=clock)
    with Session(bind) as session, session.begin():
        # Take the parent lock before locking the run and referencing its targets.
        # This matches the order of a concurrent cascading product deletion.
        product = session.exec(
            select(Product.id)
            .where(Product.id == job.product_id)
            .with_for_update(read=True, key_share=True)
        ).first()
        if product is None:
            return
        run = _locked_run(session, job)
        if run is None:
            return
        _check_deadline(run, clock())
        _store_prices(session, run, snapshots)
        run.finished_at = clock()
        _check_deadline(run, run.finished_at)
        _audit_finish(session, run)


def _execute(bind: Bind, job: Run, clock: Clock) -> None:
    try:
        if isinstance(job, SelectionRun):
            _select_products(bind, job, clock)
        else:
            _compare_prices(bind, job, clock)
        return
    except providers.ProviderError as exc:
        reason = str(exc)
    except TimeoutError:
        reason = "数据源请求超时，请重试"
    except Exception as exc:
        # Preserve the exception class for operations without logging payloads,
        # credentials, SQL parameters or third-party response text.
        logger.error("Run %s failed (%s)", job.id, type(exc).__name__)
        reason = "执行中断，结果未保存，请重试或联系管理员"

    # The result transaction has rolled back. Never overwrite a terminal row.
    with Session(bind) as session, session.begin():
        run = _locked_run(session, job)
        if run is None:
            return
        now = clock()
        assert run.started_at is not None
        if now - run.started_at > RUN_TIMEOUT:
            reason = TIMEOUT_ERROR
        if isinstance(run, SelectionRun) and isinstance(job, SelectionRun):
            run.fetched_count = job.fetched_count
            run.invalid_count = job.invalid_count
        _fail(session, run, now, reason)


def run_once(bind: Bind = engine, *, clock: Clock = get_datetime_utc) -> int:
    """Recover, schedule and process at most one job per queue, oldest first."""
    with Session(bind) as session, session.begin():
        # Fail before a claim can commit or an external publish can start.
        if (
            not session.connection()
            .exec_driver_sql(
                "SELECT has_table_privilege(to_regclass('audit_logs'), 'INSERT')"
            )
            .scalar_one()
        ):
            raise RuntimeError(
                "Run alembic upgrade head and grant INSERT on audit_logs"
            )
        now = clock()
        _recover(session, SelectionRun, now)
        _recover(session, ComparisonRun, now)
        listing_worker.recover(session, now)
        selection.schedule_due(session, now)

    selection_job = _claim(bind, SelectionRun, clock)
    if selection_job is not None:
        _execute(bind, selection_job, clock)
    comparison_job = _claim(bind, ComparisonRun, clock)
    if comparison_job is not None:
        _execute(bind, comparison_job, clock)
    listed = listing_worker.run_once(bind, clock)
    automated = rpa_worker.run_once(bind, clock)
    return (
        int(selection_job is not None)
        + int(comparison_job is not None)
        + listed
        + automated
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true", help="process a single round")
    if parser.parse_args().once:
        run_once()
        return
    while True:
        if not run_once():
            time.sleep(1)


if __name__ == "__main__":
    main()
