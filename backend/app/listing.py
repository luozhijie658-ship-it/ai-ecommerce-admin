"""Listing submissions and manual retries. The caller owns the transaction."""

from collections.abc import Sequence
from uuid import UUID

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import tuple_
from sqlmodel import Session, col, func, or_, select

from app.audit import append_audit, context_for
from app.core.config import settings
from app.models import (
    ListingAttempt,
    ListingTask,
    Product,
    ProductCreate,
    ProductStatus,
    get_datetime_utc,
)

RETRY_CONFLICT = "任务已重试或商品审批版本已变化，请刷新"


def ensure_available(
    session: Session, products: UUID | list[UUID], *, retrying: UUID | None = None
) -> None:
    """Check occupancy *after* locking all affected products, across all platforms."""
    ids = [products] if isinstance(products, UUID) else products
    query = select(ListingTask.id).where(
        col(ListingTask.product_id).in_(ids),
        or_(
            col(ListingTask.status).in_(("queued", "running")),
            col(ListingTask.outcome_unknown),
        ),
    )
    if retrying is not None:
        query = query.where(ListingTask.id != retrying)
    if session.exec(query.limit(1)).first() is not None:
        raise HTTPException(409, "商品有在途或结果待确认的上架任务，请先核对任务")


def _queue_attempt(session: Session, task: ListingTask, user_id: UUID) -> None:
    attempt = ListingAttempt(
        task_id=task.id,
        attempt_no=task.attempt_no,
        requested_by=user_id,
        queued_at=task.queued_at,
    )
    session.add(attempt)
    append_audit(
        session,
        context_for(session),
        "listing_task.enqueue" if task.attempt_no == 1 else "listing_task.retry",
        task.id,
        {"product_id": task.product_ref, "attempt_no": task.attempt_no},
    )


def _payload(product: Product) -> dict[str, str | None]:
    # Pre-migration approvals can predate validation in the current API.
    try:
        data = ProductCreate.model_validate(product)
    except ValidationError:
        raise HTTPException(409, "商品资料不符合上架要求，请修改后重新审核") from None
    return {
        "name": data.name,
        "category": data.category,
        "image_url": data.image_url,
        "sale_price": f"{data.sale_price:.2f}",
    }


def submit(
    session: Session,
    *,
    batch_id: UUID,
    product_ids: list[UUID],
    platform: str,
    user_id: UUID,
) -> Sequence[ListingTask]:
    # A collision in the 64-bit lock space only serializes unrelated requests.
    # Under READ COMMITTED the next statement sees a preceding submitter's commit.
    lock_id = int.from_bytes(batch_id.bytes[-8:], signed=True)
    session.exec(select(func.pg_advisory_xact_lock(lock_id))).one()
    ids = sorted(product_ids)
    existing = session.exec(
        select(ListingTask)
        .where(ListingTask.batch_id == batch_id)
        .order_by(col(ListingTask.product_ref))
    ).all()
    if existing:
        if [task.product_ref for task in existing] != ids or any(
            task.requested_by != user_id or task.platform != platform
            for task in existing
        ):
            raise HTTPException(409, "该幂等键已用于其他上架请求")
        return existing

    products = session.exec(
        select(Product)
        .where(col(Product.id).in_(ids))
        .order_by(col(Product.id))
        .with_for_update()
        .execution_options(populate_existing=True)
    ).all()
    if len(products) != len(ids):
        raise HTTPException(404, "商品不存在")
    if any(p.status != ProductStatus.APPROVED for p in products):
        raise HTTPException(409, "只有审核通过的商品可以上架")
    ensure_available(session, ids)

    duplicate = session.exec(
        select(ListingTask.id)
        .where(
            ListingTask.platform == platform,
            tuple_(col(ListingTask.product_ref), col(ListingTask.approved_version)).in_(
                [(p.id, p.version) for p in products]
            ),
        )
        .limit(1)
    ).first()
    if duplicate is not None:
        raise HTTPException(409, "该审批版本已有上架任务，请查看原任务")

    now = get_datetime_utc()
    tasks = [
        ListingTask(
            batch_id=batch_id,
            product_id=p.id,
            product_ref=p.id,
            approved_version=p.version,
            platform=platform,
            provider=settings.LISTING_PROVIDER,
            payload=_payload(p),
            requested_by=user_id,
            created_at=now,
            queued_at=now,
        )
        for p in products
    ]
    session.add_all(tasks)
    session.flush()
    for task in tasks:
        _queue_attempt(session, task, user_id)
    return tasks


def retry(
    session: Session, task_id: UUID, failed_attempt_no: int, user_id: UUID
) -> ListingTask:
    # Read only the immutable reference before taking the product lock.
    ref = session.exec(
        select(ListingTask.product_ref).where(ListingTask.id == task_id)
    ).one_or_none()
    if ref is None:
        raise HTTPException(404, "上架任务不存在")
    product = session.get(Product, ref, with_for_update=True, populate_existing=True)
    task = session.get(
        ListingTask, task_id, with_for_update=True, populate_existing=True
    )
    if (
        product is None
        or task is None
        or task.product_id != product.id
        or task.status != "failed"
        or task.attempt_no != failed_attempt_no
        or product.status != ProductStatus.APPROVED
        or product.version != task.approved_version
    ):
        raise HTTPException(409, RETRY_CONFLICT)
    previous = session.get(
        ListingAttempt,
        (task_id, task.attempt_no),
        with_for_update=True,
        populate_existing=True,
    )
    if (
        previous is None
        or previous.status != "failed"
        or previous.outcome_unknown != task.outcome_unknown
    ):
        raise HTTPException(409, RETRY_CONFLICT)
    ensure_available(session, product.id, retrying=task.id)
    task.attempt_no += 1
    task.status = "queued"
    task.outcome_unknown = False
    task.queued_at = get_datetime_utc()
    _queue_attempt(session, task, user_id)
    return task
