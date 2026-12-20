"""Inventory writes, including the stock side of order transitions."""

import hashlib
import json
from collections.abc import Callable, Sequence
from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel
from sqlalchemy import update
from sqlalchemy.exc import DBAPIError
from sqlmodel import Session, col, select

from app.audit import append_audit, context_for
from app.models import (
    InventoryAlert,
    InventoryLog,
    InventoryOperation,
    Product,
    ProductStatus,
    get_datetime_utc,
)

MAX_STOCK = 2**31 - 1
ACTIVE = ("open", "acknowledged")
ManualKind = Literal["inbound", "count_adjustment"]
LogKind = Literal[ManualKind, "order_created", "order_canceled"]
AlertStatus = Literal["open", "acknowledged", "resolved"]
_STOCK_ACTIONS = {
    "inbound": "inventory.inbound",
    "count_adjustment": "inventory.adjust",
    "order_created": "inventory.order_debit",
    "order_canceled": "inventory.order_return",
}


class LogPublic(BaseModel, from_attributes=True):
    id: UUID
    product_id: UUID | None
    product_ref: UUID
    order_id: UUID | None
    kind: LogKind
    delta: int
    quantity_before: int
    quantity_after: int
    operation_key: UUID
    note: str | None
    actor_id: UUID | None
    created_at: datetime


class AlertPublic(BaseModel, from_attributes=True):
    id: UUID
    product_id: UUID | None
    product_ref: UUID
    threshold: int
    stock_at_trigger: int
    status: AlertStatus
    triggered_at: datetime
    acknowledged_at: datetime | None
    acknowledged_by: UUID | None
    resolved_at: datetime | None
    created_at: datetime


class StockPublic(BaseModel):
    product_id: UUID
    product_name: str
    available_stock: int
    low_stock_threshold: int
    low_stock: bool
    stock_updated_at: datetime
    alert: AlertPublic | None


class StockChange(StockPublic):
    inventory_log: LogPublic | None


def transact[T](session: Session, operation: Callable[[], T]) -> T:
    """Retry the whole transaction, never just one item of an order."""
    for attempt in range(3):
        try:
            result = operation()
            session.commit()
            return result
        except DBAPIError as exc:
            session.rollback()
            if getattr(exc.orig, "sqlstate", None) not in {"40001", "40P01"}:
                raise
            if attempt == 2:
                raise HTTPException(409, "并发写入冲突，请重试") from None
    raise AssertionError("unreachable")


def lock_products(session: Session, ids: Sequence[UUID]) -> Sequence[Product]:
    products = session.exec(
        select(Product)
        .where(col(Product.id).in_(ids))
        .order_by(col(Product.id))
        .with_for_update()
        .execution_options(populate_existing=True)
    ).all()
    if len(products) != len(ids):
        raise HTTPException(404, "商品不存在")
    return products


def stock(product: Product, alert: InventoryAlert | None) -> StockPublic:
    return StockPublic(
        product_id=product.id,
        product_name=product.name,
        available_stock=product.available_stock,
        low_stock_threshold=product.low_stock_threshold,
        low_stock=product.available_stock < product.low_stock_threshold,
        stock_updated_at=product.stock_updated_at,
        alert=AlertPublic.model_validate(alert) if alert else None,
    )


def _active_alert(session: Session, product_id: UUID) -> InventoryAlert | None:
    return session.exec(
        select(InventoryAlert)
        .where(
            InventoryAlert.product_ref == product_id,
            col(InventoryAlert.status).in_(ACTIVE),
        )
        .with_for_update()
    ).one_or_none()


def resolve_before_delete(session: Session, product_id: UUID) -> None:
    # A deleted product cannot be replenished. Keep its event as history only.
    alert = _active_alert(session, product_id)
    if alert:
        alert.status = "resolved"
        alert.resolved_at = get_datetime_utc()


def _sync_alert(
    session: Session, product: Product, now: datetime
) -> InventoryAlert | None:
    alert = _active_alert(session, product.id)
    if product.available_stock >= product.low_stock_threshold:
        if alert is not None:
            alert.status = "resolved"
            alert.resolved_at = now
        return None
    if alert is None:
        alert = InventoryAlert(
            product_ref=product.id,
            product_id=product.id,
            threshold=product.low_stock_threshold,
            stock_at_trigger=product.available_stock,
            status="open",
            triggered_at=now,
            created_at=now,
        )
        session.add(alert)
    return alert


def set_threshold(session: Session, product_id: UUID, threshold: int) -> StockPublic:
    (product,) = lock_products(session, [product_id])
    now = get_datetime_utc()
    if product.low_stock_threshold != threshold:
        previous = product.low_stock_threshold
        product.low_stock_threshold = threshold
        product.stock_updated_at = now
        append_audit(
            session,
            context_for(session),
            "inventory.threshold_change",
            product.id,
            {"from_threshold": previous, "to_threshold": threshold},
        )
    return stock(product, _sync_alert(session, product, now))


def acknowledge(session: Session, alert_id: UUID, actor_id: UUID) -> AlertPublic:
    # Take the same locks in the same order as the stock update that resolves it.
    product_id = session.exec(
        select(InventoryAlert.product_ref).where(InventoryAlert.id == alert_id)
    ).one_or_none()
    if product_id is None:
        raise HTTPException(404, "库存告警不存在")
    lock_products(session, [product_id])
    alert = session.get(InventoryAlert, alert_id, with_for_update=True)
    if alert is None:
        raise HTTPException(404, "库存告警不存在")
    if alert.status == "resolved":
        raise HTTPException(409, "库存告警已解决")
    if alert.status == "open":
        alert.status = "acknowledged"
        alert.acknowledged_by = actor_id
        alert.acknowledged_at = get_datetime_utc()
        append_audit(
            session, context_for(session), "inventory_alert.acknowledge", alert.id, {}
        )
    return AlertPublic.model_validate(alert)


def move_stock(
    session: Session,
    product: Product,
    *,
    delta: int,
    kind: LogKind,
    key: UUID,
    actor_id: UUID,
    now: datetime,
    note: str | None = None,
) -> tuple[InventoryLog, InventoryAlert | None]:
    """The caller holds the product lock. Use the actual returned balance for audit."""
    if product.available_stock + delta > MAX_STOCK:
        raise HTTPException(409, "库存超过上限")
    quantity = col(Product.available_stock)
    statement = update(Product).where(col(Product.id) == product.id)
    if kind == "order_created":
        statement = statement.where(
            col(Product.status) == ProductStatus.LISTED, quantity >= -delta
        )
    after = session.exec(
        statement.values(available_stock=quantity + delta, stock_updated_at=now)
        .returning(quantity)
        .execution_options(synchronize_session="fetch")
    ).scalar_one_or_none()
    if after is None:
        raise HTTPException(409, "商品未上架或可售库存不足")
    log = InventoryLog(
        product_id=product.id,
        product_ref=product.id,
        order_id=key if kind in ("order_created", "order_canceled") else None,
        kind=kind,
        delta=delta,
        quantity_before=after - delta,
        quantity_after=after,
        operation_key=key,
        note=note,
        actor_id=actor_id,
        created_at=now,
    )
    session.add(log)
    alert = _sync_alert(session, product, now)
    facts: dict[str, object] = {
        "inventory_log_id": log.id,
        "quantity_before": log.quantity_before,
        "delta": log.delta,
        "quantity_after": log.quantity_after,
    }
    if log.order_id is not None:
        facts["order_id"] = log.order_id
    append_audit(
        session, context_for(session), _STOCK_ACTIONS[kind], log.product_ref, facts
    )
    return log, alert


def adjust(
    session: Session,
    product_id: UUID,
    *,
    kind: ManualKind,
    quantity: int,
    note: str | None,
    key: UUID,
    actor_id: UUID,
) -> StockChange:
    (product,) = lock_products(session, [product_id])
    digest = hashlib.sha256(
        json.dumps([str(actor_id), quantity, note]).encode()
    ).hexdigest()
    previous = session.get(
        InventoryOperation,
        {"kind": kind, "product_ref": product_id, "operation_key": key},
    )
    if previous:
        if previous.request_hash != digest:
            raise HTTPException(409, "该幂等键已用于其他库存请求")
        return StockChange.model_validate(previous.response)

    delta = quantity if kind == "inbound" else quantity - product.available_stock
    if delta:
        log, alert = move_stock(
            session,
            product,
            delta=delta,
            kind=kind,
            key=key,
            actor_id=actor_id,
            note=note,
            now=get_datetime_utc(),
        )
        public_log = LogPublic.model_validate(log)
    else:
        alert = _active_alert(session, product.id)
        public_log = None
    result = StockChange(**stock(product, alert).model_dump(), inventory_log=public_log)
    # A no-op count has no ledger entry, but must never become a write on replay.
    session.add(
        InventoryOperation(
            kind=kind,
            product_ref=product_id,
            operation_key=key,
            request_hash=digest,
            response=result.model_dump(mode="json"),
        )
    )
    return result
