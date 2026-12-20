"""Review state transitions. Callers lock existing products and own the commit."""

from typing import Literal
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlmodel import Session, col, select

from app.audit import append_audit, context_for
from app.models import (
    Product,
    ProductCreate,
    ProductStatus,
    ProductUpdate,
    ReviewQueue,
    ReviewRecord,
    get_datetime_utc,
)

Decision = Literal["approved", "rejected"]


def _snapshot(product: Product) -> dict[str, str | None]:
    # Compare only the six business fields, independently of status and timestamps.
    data = ProductCreate.model_validate(product).model_dump(mode="json")
    data.update(
        cost_price=f"{product.cost_price:.2f}", sale_price=f"{product.sale_price:.2f}"
    )
    return data


def _lock_queue(session: Session, product: Product) -> ReviewQueue | None:
    return session.exec(
        select(ReviewQueue)
        .where(ReviewQueue.product_id == product.id)
        .with_for_update()
    ).one_or_none()


def _enqueue(session: Session, product: Product, user_id: UUID) -> ReviewQueue:
    entry = ReviewQueue(
        product_id=product.id,
        product_version=product.version,
        submitted_by=user_id,
        submitted_at=product.updated_at,
    )
    session.add(entry)
    return entry


def create_product(
    session: Session,
    data: ProductCreate,
    user_id: UUID,
    *,
    candidate_id: UUID | None = None,
) -> Product:
    product = Product.model_validate(data)
    session.add(product)
    session.flush()
    _enqueue(session, product, user_id)
    facts: dict[str, object] = {
        "version": product.version,
        "to_status": product.status.value,
    }
    if candidate_id is not None:
        facts["candidate_id"] = candidate_id
    append_audit(
        session,
        context_for(session),
        "product.import" if candidate_id is not None else "product.create",
        product.id,
        facts,
    )
    return product


def change_status(
    session: Session,
    product: Product,
    status: ProductStatus,
    action: str,
    **facts: object,
) -> None:
    previous = product.status
    product.status = status
    product.version += 1
    product.updated_at = get_datetime_utc()
    append_audit(
        session,
        context_for(session),
        action,
        product.id,
        {
            "from_status": previous.value,
            "to_status": status.value,
            "version": product.version,
            **facts,
        },
    )


def edit_product(
    session: Session, product: Product, data: ProductUpdate, user_id: UUID
) -> None:
    changes = {
        key: value
        for key, value in data.model_dump(exclude_unset=True).items()
        if getattr(product, key) != value
    }
    if not changes:
        return
    entry = (
        _lock_queue(session, product)
        if product.status == ProductStatus.PENDING_REVIEW
        else None
    )
    product.sqlmodel_update(changes)
    status = (
        ProductStatus.REJECTED
        if product.status == ProductStatus.REJECTED
        else ProductStatus.PENDING_REVIEW
    )
    change_status(
        session, product, status, "product.update", changed_fields=sorted(changes)
    )
    if status == ProductStatus.REJECTED:
        return
    if entry is None:
        _enqueue(session, product, user_id)
    else:
        entry.product_version = product.version
        entry.submitted_by = user_id
        entry.submitted_at = product.updated_at


def submit(
    session: Session, product: Product, expected_version: int, user_id: UUID
) -> ReviewQueue:
    if product.version != expected_version or product.status not in (
        ProductStatus.DELISTED,
        ProductStatus.REJECTED,
    ):
        raise HTTPException(409, "商品状态或版本已变化，请刷新后再提交")

    if product.status == ProductStatus.REJECTED:
        latest = session.exec(
            select(ReviewRecord)
            .where(ReviewRecord.product_ref == product.id)
            .order_by(col(ReviewRecord.product_version).desc())
            .limit(1)
        ).first()
        if (
            not latest
            or latest.decision != "rejected"
            or latest.product_snapshot == _snapshot(product)
        ):
            raise HTTPException(409, "请根据驳回意见修改商品资料后再提交")

    change_status(
        session, product, ProductStatus.PENDING_REVIEW, "product.submit_review"
    )
    return _enqueue(session, product, user_id)


def decide(
    session: Session,
    product: Product,
    *,
    queue_id: UUID,
    expected_version: int,
    decision: Decision,
    comment: str | None,
    reviewer_id: UUID,
) -> ReviewRecord:
    entry = _lock_queue(session, product)
    if (
        product.status != ProductStatus.PENDING_REVIEW
        or product.version != expected_version
        or entry is None
        or entry.id != queue_id
        or entry.product_version != expected_version
    ):
        raise HTTPException(409, "待审资料已变化或已处理，请刷新审核队列")

    review_id = uuid4()
    change_status(
        session,
        product,
        ProductStatus(decision),
        "product.approve" if decision == "approved" else "product.reject",
        review_id=review_id,
    )
    record = ReviewRecord(
        id=review_id,
        queue_id=entry.id,
        product_id=product.id,
        product_ref=product.id,
        product_version=entry.product_version,
        product_snapshot=_snapshot(product),
        submitted_by=entry.submitted_by,
        submitted_at=entry.submitted_at,
        reviewed_by=reviewer_id,
        reviewer_ref=reviewer_id,
        reviewed_at=product.updated_at,
        decision=decision,
        comment=comment,
    )
    session.add(record)
    session.delete(entry)
    return record
