from typing import Annotated, Self
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query
from pydantic import BaseModel, Field, StringConstraints, model_validator
from sqlmodel import col, select

from app import orders
from app.api.automation import NO_INPUT, paginate, require_empty_body, require_no_query
from app.api.deps import CurrentUser, SessionDep, get_current_user
from app.api.routes.inventory import DateFilters, Page
from app.inventory import MAX_STOCK, transact
from app.models import Order
from app.orders import OrderDetail, OrderPublic, OrderSource, OrderStatus

router = APIRouter(
    prefix="/orders", tags=["orders"], dependencies=[Depends(get_current_user)]
)


class OrderFilters(DateFilters):
    status: OrderStatus | None = None
    source: OrderSource | None = None


class OrderLine(BaseModel, extra="forbid"):
    product_id: UUID
    quantity: int = Field(strict=True, gt=0, le=MAX_STOCK)


class OrderCreate(BaseModel, extra="forbid"):
    source: OrderSource
    external_order_id: (
        Annotated[
            str,
            StringConstraints(
                strip_whitespace=True,
                min_length=1,
                max_length=128,
                pattern=r"^[^\x00]+$",
            ),
        ]
        | None
    ) = None
    items: list[OrderLine] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_order(self) -> Self:
        if (self.source == "external_sync") != (self.external_order_id is not None):
            raise ValueError("只有外部同步订单需要外部订单号")
        if len({item.product_id for item in self.items}) != len(self.items):
            raise ValueError("请先合并重复商品")
        return self


class OrderTransition(BaseModel, extra="forbid"):
    status: OrderStatus
    expected_status: OrderStatus | None = None
    expected_version: int | None = Field(None, strict=True, ge=1)


@router.post("", status_code=201, dependencies=[Depends(require_no_query)])
def create_order(
    session: SessionDep,
    body: OrderCreate,
    current_user: CurrentUser,
    idempotency_key: Annotated[UUID, Header(alias="Idempotency-Key")],
) -> OrderDetail:
    return transact(
        session,
        lambda: orders.create(
            session,
            key=idempotency_key,
            actor_id=current_user.id,
            source=body.source,
            external_order_id=body.external_order_id,
            quantities={item.product_id: item.quantity for item in body.items},
        ),
    )


@router.get("", dependencies=[Depends(require_empty_body)])
def read_orders(
    session: SessionDep, filters: Annotated[OrderFilters, Query()]
) -> Page[OrderPublic]:
    query = select(Order)
    if filters.status:
        query = query.where(Order.status == filters.status)
    if filters.source:
        query = query.where(Order.source == filters.source)
    if filters.start:
        query = query.where(col(Order.created_at) >= filters.start)
    if filters.end:
        query = query.where(col(Order.created_at) < filters.end)
    query = query.order_by(col(Order.created_at).desc(), col(Order.id).desc())
    rows, count = paginate(session, query, filters)
    return Page(data=[OrderPublic.model_validate(row) for row in rows], count=count)


@router.get("/{order_id}", dependencies=NO_INPUT)
def read_order(session: SessionDep, order_id: UUID) -> OrderDetail:
    return orders.detail(session, order_id)


@router.patch("/{order_id}/status", dependencies=[Depends(require_no_query)])
def advance_order(
    session: SessionDep, order_id: UUID, body: OrderTransition
) -> OrderPublic:
    return transact(
        session,
        lambda: orders.advance(
            session, order_id, body.status, body.expected_status, body.expected_version
        ),
    )


@router.post("/{order_id}/cancel", dependencies=NO_INPUT)
def cancel_order(
    session: SessionDep, order_id: UUID, current_user: CurrentUser
) -> OrderDetail:
    return transact(session, lambda: orders.cancel(session, order_id, current_user.id))
