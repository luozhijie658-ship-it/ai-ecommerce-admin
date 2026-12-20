"""Order snapshots and transitions. All writes run inside inventory.transact."""

from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID, uuid4

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlmodel import Session, col, func, or_, select

from app import inventory
from app.audit import append_audit, context_for
from app.inventory import LogPublic
from app.models import InventoryLog, Order, OrderItem, OrderReplay, get_datetime_utc

OrderSource = Literal["manual", "external_sync"]
OrderStatus = Literal["pending", "paid", "shipped", "completed", "canceled"]
NEXT_STATUS = {"pending": "paid", "paid": "shipped", "shipped": "completed"}


class ItemPublic(BaseModel, from_attributes=True):
    product_id: UUID
    product_name: str = Field(validation_alias="product_name_snapshot")
    unit_price: Decimal
    quantity: int
    line_total: Decimal


class OrderPublic(BaseModel, from_attributes=True):
    id: UUID
    order_no: str
    source: OrderSource
    external_order_id: str | None
    status: OrderStatus
    total_amount: Decimal
    requested_by: UUID | None
    version: int
    created_at: datetime
    updated_at: datetime
    paid_at: datetime | None
    shipped_at: datetime | None
    completed_at: datetime | None
    canceled_at: datetime | None


class OrderDetail(OrderPublic):
    items: list[ItemPublic]
    inventory_logs: list[LogPublic]


def _items(session: Session, order_id: UUID) -> Sequence[OrderItem]:
    return session.exec(
        select(OrderItem)
        .where(OrderItem.order_id == order_id)
        .order_by(col(OrderItem.product_id))
    ).all()


def _get_order(session: Session, order_id: UUID, *, write: bool) -> Order:
    # A shared lock keeps the status and the ledger consistent across the detail queries.
    order = session.exec(
        select(Order)
        .where(Order.id == order_id)
        .with_for_update(read=not write)
        .execution_options(populate_existing=True)
    ).one_or_none()
    if order is None:
        raise HTTPException(404, "订单不存在")
    return order


def _audit_order(
    session: Session,
    order: Order,
    action: str,
    items: Sequence[OrderItem],
    previous: str | None = None,
) -> None:
    facts: dict[str, object] = {
        "order_source": order.source,
        "to_status": order.status,
        "total_quantity": sum(line.quantity for line in items),
        "version": order.version,
    }
    if previous is not None:
        facts["from_status"] = previous
    append_audit(session, context_for(session), action, order.id, facts)


def _detail(
    session: Session, order: Order, items: Sequence[OrderItem], kind: str | None = None
) -> OrderDetail:
    query = select(InventoryLog).where(InventoryLog.order_id == order.id)
    if kind:
        query = query.where(InventoryLog.kind == kind)
    logs = session.exec(
        query.order_by(col(InventoryLog.created_at), col(InventoryLog.product_ref))
    )
    return OrderDetail(
        **OrderPublic.model_validate(order).model_dump(),
        items=[ItemPublic.model_validate(item) for item in items],
        inventory_logs=[LogPublic.model_validate(log) for log in logs],
    )


def detail(session: Session, order_id: UUID) -> OrderDetail:
    order = _get_order(session, order_id, write=False)
    return _detail(session, order, _items(session, order_id))


def _previous(
    session: Session, key: UUID, external_order_id: str | None
) -> tuple[Order | None, bool]:
    # Serialize both identities before looking up rows, including a not-yet-inserted
    # order. PostgreSQL's one- and two-argument advisory locks use disjoint spaces.
    lock_id = int.from_bytes(key.bytes[-8:], signed=True)
    session.exec(select(func.pg_advisory_xact_lock(lock_id))).one()
    if external_order_id is not None:
        session.exec(
            select(
                func.pg_advisory_xact_lock(
                    func.hashtext("orders"), func.hashtext(external_order_id)
                )
            )
        ).one()

    query = select(Order).with_for_update(read=True)
    replay = (
        select(OrderReplay.order_id)
        .where(OrderReplay.idempotency_key == key)
        .scalar_subquery()
    )
    existing = session.exec(
        query.where(or_(col(Order.idempotency_key) == key, col(Order.id) == replay))
    ).one_or_none()
    if existing is not None or external_order_id is None:
        return existing, False
    existing = session.exec(
        query.where(
            Order.source == "external_sync",
            Order.external_order_id == external_order_id,
        )
    ).one_or_none()
    return existing, existing is not None


def create(
    session: Session,
    *,
    key: UUID,
    actor_id: UUID,
    source: OrderSource,
    external_order_id: str | None,
    quantities: dict[UUID, int],
) -> OrderDetail:
    existing, new_key = _previous(session, key, external_order_id)
    if existing is not None:
        items = _items(session, existing.id)
        if (
            existing.requested_by != actor_id
            or existing.source != source
            or existing.external_order_id != external_order_id
            or {line.product_id: line.quantity for line in items} != quantities
        ):
            raise HTTPException(409, "幂等键或外部订单号已用于其他订单请求")
        if new_key:
            # Even a deduplicated external request consumes its new request key.
            session.add(OrderReplay(idempotency_key=key, order_id=existing.id))
        return _detail(session, existing, items, "order_created")

    products = inventory.lock_products(session, list(quantities))
    now = get_datetime_utc()
    order_id = uuid4()
    lines = [
        OrderItem(
            order_id=order_id,
            product_id=p.id,
            product_ref=p.id,
            product_name_snapshot=p.name,
            unit_price=p.sale_price,
            quantity=quantities[p.id],
            line_total=p.sale_price * quantities[p.id],
            created_at=now,
        )
        for p in products
    ]
    total = sum((line.line_total for line in lines), Decimal("0.00"))
    if total >= Decimal("10000000000"):
        raise HTTPException(409, "订单金额超过上限")
    order = Order(
        id=order_id,
        order_no=f"SO{now:%Y%m%d}{order_id.hex[:22]}",
        source=source,
        external_order_id=external_order_id,
        status="pending",
        total_amount=total,
        requested_by=actor_id,
        idempotency_key=key,
        version=1,
        created_at=now,
        updated_at=now,
    )
    session.add(order)
    session.flush()
    session.add_all(lines)
    for product in products:
        inventory.move_stock(
            session,
            product,
            delta=-quantities[product.id],
            kind="order_created",
            key=order_id,
            actor_id=actor_id,
            now=now,
        )
    _audit_order(session, order, "order.create", lines)
    return _detail(session, order, lines, "order_created")


def advance(
    session: Session,
    order_id: UUID,
    status: OrderStatus,
    expected_status: OrderStatus | None,
    expected_version: int | None,
) -> OrderPublic:
    order = _get_order(session, order_id, write=True)
    if (
        (expected_status is not None and order.status != expected_status)
        or (expected_version is not None and order.version != expected_version)
        or NEXT_STATUS.get(order.status) != status
    ):
        raise HTTPException(409, "订单状态或版本不允许此操作")
    previous = order.status
    order.status = status
    order.updated_at = get_datetime_utc()
    order.version += 1
    if status == "paid":
        order.paid_at = order.updated_at
    elif status == "shipped":
        order.shipped_at = order.updated_at
    else:
        order.completed_at = order.updated_at
    _audit_order(
        session, order, "order.status_change", _items(session, order_id), previous
    )
    return OrderPublic.model_validate(order)


def cancel(session: Session, order_id: UUID, actor_id: UUID) -> OrderDetail:
    order = _get_order(session, order_id, write=True)
    if order.status not in {"pending", "paid", "canceled"}:
        raise HTTPException(409, "订单已发货或完成，不能取消")
    items = _items(session, order_id)
    if order.status != "canceled":
        quantities = {line.product_id: line.quantity for line in items}
        products = inventory.lock_products(session, list(quantities))
        now = get_datetime_utc()
        for product in products:
            inventory.move_stock(
                session,
                product,
                delta=quantities[product.id],
                kind="order_canceled",
                key=order_id,
                actor_id=actor_id,
                now=now,
            )
        previous = order.status
        order.status = "canceled"
        order.updated_at = order.canceled_at = now
        order.version += 1
        _audit_order(session, order, "order.cancel", items, previous)
    return _detail(session, order, items, "order_canceled")
