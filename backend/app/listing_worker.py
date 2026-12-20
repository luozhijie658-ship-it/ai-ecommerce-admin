"""Claim one listing, publish outside database transactions, then reconcile."""

import logging
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Literal
from uuid import UUID

import httpx
from sqlmodel import Session, col, select

from app import listing_adapters as adapters
from app.audit import WORKER, append_audit
from app.listing_adapters import ListingResult
from app.models import RUN_TIMEOUT, ListingAttempt, ListingTask, Product, ProductStatus

if TYPE_CHECKING:
    from app.worker import Bind, Clock

logger = logging.getLogger(__name__)
type ErrorCode = Literal[
    "PLATFORM_REJECTED",
    "ADAPTER_UNAVAILABLE",
    "PRODUCT_CHANGED",
    "PLATFORM_TIMEOUT",
    "WORKER_TIMEOUT",
    "RESULT_UNKNOWN",
]
ERRORS: dict[ErrorCode, str] = {
    "PLATFORM_REJECTED": "平台暂时拒绝发布，已确认未创建商品，可重试。",
    "ADAPTER_UNAVAILABLE": "平台适配器未接入或配置不可用，请联系管理员后重试。",
    "PRODUCT_CHANGED": "发布前商品状态或审批版本已变化，请重新审核。",
    "PLATFORM_TIMEOUT": "平台发布请求超时，重试将先核对平台结果。",
    "WORKER_TIMEOUT": "上架执行超过 5 分钟，重试将先核对平台结果。",
    "RESULT_UNKNOWN": "无法确认或保存上架结果，重试将先核对平台结果。",
}


@dataclass(frozen=True)
class Job:
    task: ListingTask  # Detached at claim time. Never merge on completion.
    started_at: datetime
    reconcile: bool
    approved: bool


def _approved(product: Product, task: ListingTask) -> bool:
    return (
        product.status == ProductStatus.APPROVED
        and product.version == task.approved_version
    )


def _lock_attempt(
    session: Session, product: Product, task_id: UUID, attempt_no: int, status: str
) -> tuple[ListingTask, ListingAttempt] | None:
    # The caller holds the product lock. A concurrent worker may have advanced
    # this task since the queue scan, even if the product itself didn't change.
    task = session.get(ListingTask, task_id, with_for_update=True)
    if (
        task is None
        or task.product_id != product.id
        or task.attempt_no != attempt_no
        or task.status != status
    ):
        return None
    attempt = session.get(ListingAttempt, (task_id, attempt_no), with_for_update=True)
    if attempt is None or attempt.status != status:
        return None
    return task, attempt


def _audit_finish(session: Session, task: ListingTask, attempt: ListingAttempt) -> None:
    facts: dict[str, object] = {
        "product_id": task.product_ref,
        "attempt_no": task.attempt_no,
        "to_status": task.status,
        "outcome_unknown": task.outcome_unknown,
    }
    if attempt.error_code is not None:
        facts["error_code"] = attempt.error_code
    append_audit(session, WORKER, "listing_task.finish", task.id, facts)


def _fail(
    session: Session,
    task: ListingTask,
    attempt: ListingAttempt,
    now: datetime,
    code: ErrorCode,
) -> None:
    task.status = attempt.status = "failed"
    task.outcome_unknown = attempt.outcome_unknown = code in (
        "PLATFORM_TIMEOUT",
        "WORKER_TIMEOUT",
        "RESULT_UNKNOWN",
    )
    attempt.finished_at = now
    attempt.error_code = code
    attempt.error_message = ERRORS[code]
    _audit_finish(session, task, attempt)


def recover(session: Session, now: datetime) -> None:
    cutoff = now - RUN_TIMEOUT
    rows = session.exec(
        select(Product, ListingAttempt.task_id, ListingAttempt.attempt_no)
        .select_from(Product)
        .join(ListingTask, col(ListingTask.product_id) == Product.id)
        .join(ListingAttempt, col(ListingAttempt.task_id) == ListingTask.id)
        .where(
            ListingAttempt.status == "running",
            col(ListingAttempt.started_at) < cutoff,
        )
        .order_by(col(Product.id))
        .with_for_update(of=Product, skip_locked=True)
    )
    for product, task_id, attempt_no in rows:
        current = _lock_attempt(session, product, task_id, attempt_no, "running")
        if current:
            task, attempt = current
            if attempt.started_at and attempt.started_at < cutoff:
                _fail(session, task, attempt, now, "WORKER_TIMEOUT")


def _claim(bind: Bind, clock: Clock) -> Job | None:
    with Session(bind, expire_on_commit=False) as session, session.begin():
        row = session.exec(
            select(Product, ListingTask.id, ListingTask.attempt_no)
            .join(ListingTask, col(ListingTask.product_id) == Product.id)
            .where(ListingTask.status == "queued")
            .order_by(col(ListingTask.queued_at), col(ListingTask.id))
            .limit(1)
            .with_for_update(of=Product, skip_locked=True)
        ).first()
        if row is None:
            return None
        product, task_id, attempt_no = row
        current = _lock_attempt(session, product, task_id, attempt_no, "queued")
        if current is None:
            return None
        task, attempt = current
        reconcile = False
        if attempt_no > 1:
            previous = session.get(ListingAttempt, (task_id, attempt_no - 1))
            reconcile = previous is None or previous.outcome_unknown
        task.status = attempt.status = "running"
        attempt.started_at = max(clock(), attempt.queued_at)
        return Job(task, attempt.started_at, reconcile, _approved(product, task))


def _current(
    session: Session, job: Job
) -> tuple[Product, ListingTask, ListingAttempt] | None:
    product = session.get(Product, job.task.product_ref, with_for_update=True)
    if product is None:
        return None
    current = _lock_attempt(
        session, product, job.task.id, job.task.attempt_no, "running"
    )
    if current is None:
        return None
    return product, *current


def _publish(bind: Bind, job: Job, clock: Clock) -> ListingResult | ErrorCode:
    task = job.task
    if not job.approved:
        return "RESULT_UNKNOWN" if job.reconcile else "PRODUCT_CHANGED"
    try:
        adapter = adapters.get_adapter(task.provider, task.platform, task.attempt_no)
    except Exception:
        return "RESULT_UNKNOWN" if job.reconcile else "ADAPTER_UNAVAILABLE"

    if job.reconcile:
        try:
            receipt = adapter.lookup(task.id)
            if receipt is not adapters.LookupStatus.ABSENT:
                if receipt is adapters.LookupStatus.UNKNOWN:
                    return "RESULT_UNKNOWN"
                return ListingResult.model_validate(receipt)
        except Exception:
            return "RESULT_UNKNOWN"
    # A timeout or retry during adapter setup or lookup must not authorize an
    # old attempt to send a request. Release the locks before the actual call.
    with Session(bind) as session:
        current = _current(session, job)
        if current is None:
            return "RESULT_UNKNOWN"
        if not _approved(current[0], current[1]):
            return "PRODUCT_CHANGED"
    if clock() - job.started_at > RUN_TIMEOUT:
        return "WORKER_TIMEOUT"
    try:
        result = adapter.publish(task.payload, task.product_ref, task.id)
        return ListingResult.model_validate(result)
    except adapters.PlatformRejected:
        return "PLATFORM_REJECTED"
    except adapters.AdapterUnavailable:
        return "ADAPTER_UNAVAILABLE"
    except TimeoutError, httpx.TimeoutException:
        return "PLATFORM_TIMEOUT"
    except Exception:
        # Includes malformed receipts and failures after a possible send.
        return "RESULT_UNKNOWN"


def _finish(
    bind: Bind, job: Job, result: ListingResult | ErrorCode, clock: Clock
) -> None:
    with Session(bind) as session, session.begin():
        current = _current(session, job)
        if current is None:
            return
        product, task, attempt = current
        assert attempt.started_at is not None
        now = max(clock(), attempt.started_at)
        if now - attempt.started_at > RUN_TIMEOUT:
            _fail(session, task, attempt, now, "WORKER_TIMEOUT")
            return
        if result != "PRODUCT_CHANGED" and not _approved(product, task):
            result = "RESULT_UNKNOWN"
        if isinstance(result, ListingResult):
            task.status = attempt.status = "succeeded"
            task.external_product_id = result.external_product_id
            task.external_url = result.external_url
            attempt.finished_at = now
            product.status = ProductStatus.LISTED
            product.version += 1
            product.updated_at = now
            append_audit(
                session,
                WORKER,
                "product.list",
                product.id,
                {
                    "from_status": ProductStatus.APPROVED.value,
                    "to_status": product.status.value,
                    "version": product.version,
                    "listing_task_id": task.id,
                },
            )
            _audit_finish(session, task, attempt)
        else:
            _fail(session, task, attempt, now, result)
        session.flush()
        if clock() - attempt.started_at > RUN_TIMEOUT:
            raise TimeoutError


def run_once(bind: Bind, clock: Clock) -> int:
    job = _claim(bind, clock)
    if job is None:
        return 0
    try:
        result = _publish(bind, job, clock)
        _finish(bind, job, result, clock)
    except Exception:
        # Never log SQL parameters, upstream text or exception details. A failed
        # commit may have succeeded on the server. Re-lock and check first.
        logger.error("Could not persist listing result for task %s", job.task.id)
        _finish(bind, job, "RESULT_UNKNOWN", clock)
    return 1
