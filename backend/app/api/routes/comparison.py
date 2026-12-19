from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal, Self
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StringConstraints,
    field_validator,
    model_validator,
)
from sqlmodel import Session, col, func, or_, select

from app.api.automation import (
    NO_INPUT,
    PageParams,
    Platform,
    Provider,
    Queued,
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
from app.api.routes.products import _get_product
from app.comparison import PriceMetrics, price_metrics
from app.core.config import settings
from app.models import (
    ComparisonRun,
    ComparisonTarget,
    PriceSnapshot,
    get_datetime_utc,
)

router = APIRouter(
    prefix="/products/{product_id}/comparison",
    tags=["comparison"],
    dependencies=[Depends(get_current_user)],
)
ACTIVE = ("queued", "running")
FinalStatus = Literal["succeeded", "partial", "failed"]
QuoteState = Literal["ok", "anomaly", "failed"]


class TargetCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    platform: Platform
    external_sku: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, min_length=1, max_length=128, pattern=r"^[^\x00]+$"
        ),
    ]


class TargetUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: StrictBool


class TargetPublic(TargetCreate):
    id: UUID
    product_id: UUID
    enabled: bool
    created_at: datetime
    updated_at: datetime


class TargetFilters(PageParams):
    platform: Platform | None = None
    enabled: bool | None = None


class TargetsPublic(BaseModel):
    data: list[TargetPublic]
    count: int


class ComparisonRunPublic(BaseModel):
    id: UUID
    product_id: UUID
    provider: Provider
    requested_by: UUID | None
    status: Literal["queued", "running"] | FinalStatus
    sale_price_at_run: Decimal
    target_count: int
    quoted_count: int
    failed_count: int
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    error: str | None


class QuotePublic(BaseModel):
    target_id: UUID
    platform: Platform
    external_sku: str
    checked_at: datetime
    price: Decimal | None
    reference_price: Decimal | None
    state: QuoteState
    error: str | None


class ComparisonSummary(PriceMetrics):
    product_id: UUID
    sale_price: Decimal
    provider: Provider
    run_id: UUID | None
    run_status: FinalStatus | None
    refreshed_at: datetime | None
    active_run_id: UUID | None
    quotes: list[QuotePublic]


class HistoryEntry(QuotePublic):
    id: UUID
    run_id: UUID
    provider: Provider
    sale_price_at_run: Decimal


class PriceHistory(BaseModel):
    data: list[HistoryEntry]
    count: int


class HistoryFilters(PageParams):
    platform: Platform | None = None
    provider: Provider | None = None
    state: QuoteState | None = None
    target_id: UUID | None = None
    run_id: UUID | None = None
    start: AwareDatetime | None = Field(None, alias="from")
    end: AwareDatetime | None = Field(None, alias="to")

    @field_validator("start", "end", mode="before")
    @classmethod
    def require_iso_datetime(cls, value: object) -> object:
        # Epoch strings otherwise pass AwareDatetime without supplying a time zone.
        return datetime.fromisoformat(value) if isinstance(value, str) else value

    @model_validator(mode="after")
    def validate_range(self) -> Self:
        if self.start and self.end and self.start >= self.end:
            raise ValueError("from must be earlier than to")
        return self


def _ensure_idle(session: Session, product_id: UUID) -> None:
    active = session.exec(
        select(ComparisonRun.id).where(
            ComparisonRun.product_id == product_id,
            col(ComparisonRun.status).in_(ACTIVE),
        )
    ).first()
    if active:
        raise HTTPException(409, "该商品已有未结束的比价")


def _save_target(session: Session, target: ComparisonTarget) -> TargetPublic:
    session.add(target)
    session.flush()
    result = TargetPublic.model_validate(target, from_attributes=True)
    session.commit()
    return result


@router.get("/targets", dependencies=[Depends(require_empty_body)])
def list_targets(
    session: SessionDep,
    product_id: UUID,
    filters: Annotated[TargetFilters, Query()],
) -> TargetsPublic:
    _get_product(session, product_id)
    statement = select(ComparisonTarget).where(
        ComparisonTarget.product_id == product_id
    )
    if filters.platform:
        statement = statement.where(ComparisonTarget.platform == filters.platform)
    if filters.enabled is not None:
        statement = statement.where(ComparisonTarget.enabled == filters.enabled)
    statement = statement.order_by(
        col(ComparisonTarget.created_at).desc(), col(ComparisonTarget.id).desc()
    )
    rows, count = paginate(session, statement, filters)
    return TargetsPublic(
        data=[TargetPublic.model_validate(t, from_attributes=True) for t in rows],
        count=count,
    )


@router.post(
    "/targets",
    dependencies=[Depends(get_current_active_admin), Depends(require_no_query)],
)
def create_target(
    session: SessionDep, product_id: UUID, body: TargetCreate
) -> TargetPublic:
    _get_product(session, product_id, lock=True)
    _ensure_idle(session, product_id)
    duplicate = session.exec(
        select(ComparisonTarget.id).where(
            ComparisonTarget.product_id == product_id,
            ComparisonTarget.platform == body.platform,
            ComparisonTarget.external_sku == body.external_sku,
        )
    ).first()
    if duplicate:
        raise HTTPException(409, "该商品已绑定此平台和 SKU")
    now = get_datetime_utc()
    target = ComparisonTarget(
        product_id=product_id,
        platform=body.platform,
        external_sku=body.external_sku,
        created_at=now,
        updated_at=now,
    )
    return _save_target(session, target)


@router.patch(
    "/targets/{target_id}",
    dependencies=[Depends(get_current_active_admin), Depends(require_no_query)],
)
def update_target(
    session: SessionDep,
    product_id: UUID,
    target_id: UUID,
    body: TargetUpdate,
) -> TargetPublic:
    _get_product(session, product_id, lock=True)
    target = session.get(ComparisonTarget, target_id)
    if target is None or target.product_id != product_id:
        raise HTTPException(404, "比价目标不存在")
    _ensure_idle(session, product_id)
    if target.enabled != body.enabled:
        target.enabled = body.enabled
        target.updated_at = get_datetime_utc()
    return _save_target(session, target)


@router.post("/refresh", status_code=202, dependencies=NO_INPUT)
def refresh_comparison(
    session: SessionDep, current_user: CurrentUser, product_id: UUID
) -> Queued:
    product = _get_product(session, product_id, lock=True)
    _ensure_idle(session, product_id)
    count = session.exec(
        select(func.count())
        .select_from(ComparisonTarget)
        .where(
            ComparisonTarget.product_id == product_id,
            col(ComparisonTarget.enabled).is_(True),
        )
    ).one()
    if not count:
        raise HTTPException(409, "该商品没有启用的比价目标")
    run = ComparisonRun(
        product_id=product_id,
        provider=settings.COMPARISON_PROVIDER,
        requested_by=current_user.id,
        sale_price_at_run=product.sale_price,
        target_count=count,
    )
    session.add(run)
    result = Queued(run_id=run.id)
    session.commit()
    return result


@router.get("/runs/{run_id}", dependencies=NO_INPUT)
def read_comparison_run(
    session: SessionDep, product_id: UUID, run_id: UUID
) -> ComparisonRunPublic:
    run = session.get(ComparisonRun, run_id)
    if not run or run.product_id != product_id:
        raise HTTPException(404, "比价记录不存在")
    return ComparisonRunPublic.model_validate(run, from_attributes=True)


@router.get("/", dependencies=NO_INPUT)
def read_comparison(session: SessionDep, product_id: UUID) -> ComparisonSummary:
    product = _get_product(session, product_id)
    provider = settings.COMPARISON_PROVIDER
    # Read both IDs in one statement so completion during polling can't hide a run.
    latest_id = (
        select(ComparisonRun.id)
        .where(
            ComparisonRun.product_id == product_id,
            ComparisonRun.provider == provider,
            col(ComparisonRun.finished_at).is_not(None),
        )
        .order_by(col(ComparisonRun.created_at).desc(), col(ComparisonRun.id).desc())
        .limit(1)
        .correlate(None)
        .scalar_subquery()
    )
    runs = session.exec(
        select(ComparisonRun).where(
            ComparisonRun.product_id == product_id,
            or_(
                col(ComparisonRun.status).in_(ACTIVE),
                col(ComparisonRun.id) == latest_id,
            ),
        )
    ).all()
    active_id = next((r.id for r in runs if r.status in ACTIVE), None)
    latest = next((r for r in runs if r.finished_at), None)
    rows = []
    if latest:
        rows = list(
            session.exec(
                select(PriceSnapshot, ComparisonTarget)
                .join(
                    ComparisonTarget,
                    col(PriceSnapshot.target_id) == ComparisonTarget.id,
                )
                .where(
                    PriceSnapshot.run_id == latest.id,
                    col(ComparisonTarget.enabled).is_(True),
                )
                .order_by(col(ComparisonTarget.created_at), col(ComparisonTarget.id))
            )
        )
    metrics = price_metrics(product.sale_price, [s for s, _ in rows])
    return ComparisonSummary.model_validate(
        {
            **metrics.model_dump(),
            "product_id": product_id,
            "sale_price": product.sale_price,
            "provider": provider,
            "run_id": latest.id if latest else None,
            "run_status": latest.status if latest else None,
            "refreshed_at": latest.finished_at if latest else None,
            "active_run_id": active_id,
            "quotes": [
                {
                    **s.model_dump(),
                    "platform": t.platform,
                    "external_sku": t.external_sku,
                }
                for s, t in rows
            ],
        }
    )


@router.get("/history", dependencies=[Depends(require_empty_body)])
def read_price_history(
    session: SessionDep,
    product_id: UUID,
    filters: Annotated[HistoryFilters, Query()],
) -> PriceHistory:
    _get_product(session, product_id)
    statement = (
        select(PriceSnapshot, ComparisonTarget, ComparisonRun)
        .join(ComparisonTarget, col(PriceSnapshot.target_id) == ComparisonTarget.id)
        .join(ComparisonRun, col(PriceSnapshot.run_id) == ComparisonRun.id)
        .where(PriceSnapshot.product_id == product_id)
    )
    if filters.platform:
        statement = statement.where(ComparisonTarget.platform == filters.platform)
    if filters.provider:
        statement = statement.where(ComparisonRun.provider == filters.provider)
    if filters.state:
        statement = statement.where(PriceSnapshot.state == filters.state)
    if filters.target_id:
        statement = statement.where(PriceSnapshot.target_id == filters.target_id)
    if filters.run_id:
        statement = statement.where(PriceSnapshot.run_id == filters.run_id)
    if filters.start:
        statement = statement.where(col(PriceSnapshot.checked_at) >= filters.start)
    if filters.end:
        statement = statement.where(col(PriceSnapshot.checked_at) < filters.end)
    count = session.exec(select(func.count()).select_from(statement.subquery())).one()
    if filters.skip >= count:
        return PriceHistory(count=count, data=[])
    rows = session.exec(
        statement.order_by(
            col(PriceSnapshot.checked_at).desc(), col(PriceSnapshot.id).desc()
        )
        .offset(filters.skip)
        .limit(filters.limit)
    )
    return PriceHistory(
        count=count,
        data=[
            HistoryEntry.model_validate(
                {
                    **snapshot.model_dump(),
                    "platform": target.platform,
                    "external_sku": target.external_sku,
                    "provider": run.provider,
                    "sale_price_at_run": run.sale_price_at_run,
                }
            )
            for snapshot, target, run in rows
        ],
    )
