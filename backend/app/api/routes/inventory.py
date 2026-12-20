from datetime import datetime
from typing import Annotated, Self
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import AwareDatetime, BaseModel, Field, field_validator, model_validator
from sqlmodel import and_, col, func, select

from app import inventory
from app.api.automation import (
    NO_INPUT,
    PageParams,
    paginate,
    require_empty_body,
    require_no_query,
)
from app.api.deps import (
    CurrentUser,
    SessionDep,
    get_current_active_admin,
    get_current_user,
)
from app.inventory import (
    ACTIVE,
    MAX_STOCK,
    AlertPublic,
    AlertStatus,
    LogKind,
    LogPublic,
    StockChange,
    StockPublic,
    transact,
)
from app.models import InventoryAlert, InventoryLog, Product

router = APIRouter(
    prefix="/inventory", tags=["inventory"], dependencies=[Depends(get_current_user)]
)


class Page[T](BaseModel):
    data: list[T]
    count: int


class DateFilters(PageParams):
    start: AwareDatetime | None = Field(None, alias="from")
    end: AwareDatetime | None = Field(None, alias="to")

    @field_validator("start", "end", mode="before")
    @classmethod
    def require_iso_datetime(cls, value: object) -> object:
        return datetime.fromisoformat(value) if isinstance(value, str) else value

    @model_validator(mode="after")
    def validate_range(self) -> Self:
        if self.start and self.end and self.start >= self.end:
            raise ValueError("from must be earlier than to")
        return self


class StockFilters(PageParams):
    product_id: UUID | None = None
    low_stock: bool | None = None


class LogFilters(DateFilters):
    product_id: UUID | None = None
    order_id: UUID | None = None
    kind: LogKind | None = None


class AlertFilters(DateFilters):
    product_id: UUID | None = None
    status: AlertStatus | None = None


class Adjustment(BaseModel, extra="forbid"):
    note: str | None = Field(None, max_length=500, pattern=r"^[^\x00]*$")


class Inbound(Adjustment):
    quantity: int = Field(strict=True, gt=0, le=MAX_STOCK)


class Count(Adjustment):
    counted_stock: int = Field(strict=True, ge=0, le=MAX_STOCK)


class Threshold(BaseModel, extra="forbid"):
    threshold: int = Field(strict=True, ge=0, le=MAX_STOCK)


# Read the stock and its active event from the same statement snapshot.
STOCKS = select(Product, InventoryAlert).outerjoin(
    InventoryAlert,
    and_(
        col(Product.id) == col(InventoryAlert.product_ref),
        col(InventoryAlert.status).in_(ACTIVE),
    ),
)


@router.get("/stocks", dependencies=[Depends(require_empty_body)])
def read_stocks(
    session: SessionDep, filters: Annotated[StockFilters, Query()]
) -> Page[StockPublic]:
    conditions = []
    if filters.product_id:
        conditions.append(col(Product.id) == filters.product_id)
    if filters.low_stock is not None:
        low = col(Product.available_stock) < col(Product.low_stock_threshold)
        conditions.append(low if filters.low_stock else ~low)
    count = session.exec(
        select(func.count()).select_from(Product).where(*conditions)
    ).one()
    rows = session.exec(
        STOCKS.where(*conditions)
        .order_by(col(Product.stock_updated_at).desc(), col(Product.id).desc())
        .offset(filters.skip)
        .limit(filters.limit)
    )
    return Page(
        data=[inventory.stock(product, alert) for product, alert in rows], count=count
    )


@router.get("/stocks/{product_id}", dependencies=NO_INPUT)
def read_stock(session: SessionDep, product_id: UUID) -> StockPublic:
    row = session.exec(STOCKS.where(Product.id == product_id)).one_or_none()
    if row is None:
        raise HTTPException(404, "商品不存在")
    return inventory.stock(*row)


@router.post("/stocks/{product_id}/inbound", dependencies=[Depends(require_no_query)])
def inbound(
    session: SessionDep,
    product_id: UUID,
    body: Inbound,
    current_user: CurrentUser,
    idempotency_key: Annotated[UUID, Header(alias="Idempotency-Key")],
) -> StockChange:
    return transact(
        session,
        lambda: inventory.adjust(
            session,
            product_id,
            kind="inbound",
            quantity=body.quantity,
            note=body.note,
            key=idempotency_key,
            actor_id=current_user.id,
        ),
    )


@router.post("/stocks/{product_id}/count", dependencies=[Depends(require_no_query)])
def count_stock(
    session: SessionDep,
    product_id: UUID,
    body: Count,
    current_user: CurrentUser,
    idempotency_key: Annotated[UUID, Header(alias="Idempotency-Key")],
) -> StockChange:
    return transact(
        session,
        lambda: inventory.adjust(
            session,
            product_id,
            kind="count_adjustment",
            quantity=body.counted_stock,
            note=body.note,
            key=idempotency_key,
            actor_id=current_user.id,
        ),
    )


@router.patch(
    "/stocks/{product_id}/threshold",
    dependencies=[Depends(get_current_active_admin), Depends(require_no_query)],
)
def set_threshold(
    session: SessionDep, product_id: UUID, body: Threshold
) -> StockPublic:
    return transact(
        session, lambda: inventory.set_threshold(session, product_id, body.threshold)
    )


@router.get("/logs", dependencies=[Depends(require_empty_body)])
def read_logs(
    session: SessionDep, filters: Annotated[LogFilters, Query()]
) -> Page[LogPublic]:
    query = select(InventoryLog)
    if filters.product_id:
        query = query.where(InventoryLog.product_ref == filters.product_id)
    if filters.order_id:
        query = query.where(InventoryLog.order_id == filters.order_id)
    if filters.kind:
        query = query.where(InventoryLog.kind == filters.kind)
    if filters.start:
        query = query.where(col(InventoryLog.created_at) >= filters.start)
    if filters.end:
        query = query.where(col(InventoryLog.created_at) < filters.end)
    query = query.order_by(
        col(InventoryLog.created_at).desc(), col(InventoryLog.id).desc()
    )
    rows, count = paginate(session, query, filters)
    return Page(data=[LogPublic.model_validate(row) for row in rows], count=count)


@router.get("/alerts", dependencies=[Depends(require_empty_body)])
def read_alerts(
    session: SessionDep, filters: Annotated[AlertFilters, Query()]
) -> Page[AlertPublic]:
    query = select(InventoryAlert)
    if filters.product_id:
        query = query.where(InventoryAlert.product_ref == filters.product_id)
    if filters.status:
        query = query.where(InventoryAlert.status == filters.status)
    if filters.start:
        query = query.where(col(InventoryAlert.triggered_at) >= filters.start)
    if filters.end:
        query = query.where(col(InventoryAlert.triggered_at) < filters.end)
    query = query.order_by(
        col(InventoryAlert.triggered_at).desc(), col(InventoryAlert.id).desc()
    )
    rows, count = paginate(session, query, filters)
    return Page(data=[AlertPublic.model_validate(row) for row in rows], count=count)


@router.post("/alerts/{alert_id}/acknowledge", dependencies=NO_INPUT)
def acknowledge_alert(
    session: SessionDep,
    alert_id: UUID,
    current_user: CurrentUser,
) -> AlertPublic:
    return transact(
        session, lambda: inventory.acknowledge(session, alert_id, current_user.id)
    )
