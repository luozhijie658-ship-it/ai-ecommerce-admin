"""Read the frozen target set, obtain quotes outside a transaction and compare prices."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import literal
from sqlmodel import Session, col, func, or_, select

from app import providers
from app.models import (
    RUN_TIMEOUT,
    ComparisonRun,
    ComparisonTarget,
    PriceSnapshot,
)

ANOMALY_THRESHOLD = Decimal("0.50")
LOW_PRICE_THRESHOLD = Decimal("0.10")
ACTIVE = ("queued", "running")


@dataclass(frozen=True)
class QuoteRequest:
    product_id: UUID
    run_id: UUID
    target_id: UUID
    platform: str
    external_sku: str
    reference_price: Decimal | None
    round_number: int
    deadline: datetime


def prepare_quotes(session: Session, run: ComparisonRun) -> list[QuoteRequest]:
    """Load references in one query, without carrying ORM objects across the commit."""
    assert run.started_at is not None
    history = (
        select(col(PriceSnapshot.price))
        .select_from(PriceSnapshot)
        .join(ComparisonRun, col(PriceSnapshot.run_id) == ComparisonRun.id)
        .where(
            col(PriceSnapshot.target_id) == ComparisonTarget.id,
            col(ComparisonRun.provider) == run.provider,
        )
    )
    reference = (
        history.where(PriceSnapshot.state == "ok")
        .order_by(col(PriceSnapshot.checked_at).desc(), col(PriceSnapshot.id).desc())
        .limit(1)
        .scalar_subquery()
    )
    # Only the offline fixture has rounds. A real quote never needs a history count.
    rounds = (
        history.with_only_columns(func.count()).scalar_subquery()
        if run.provider == "mock"
        else literal(0)
    )
    statement = (
        select(ComparisonTarget, reference, rounds)
        .where(
            ComparisonTarget.product_id == run.product_id,
            col(ComparisonTarget.enabled).is_(True),
        )
        .order_by(col(ComparisonTarget.created_at), col(ComparisonTarget.id))
    )
    return [
        QuoteRequest(
            product_id=run.product_id,
            run_id=run.id,
            target_id=target.id,
            platform=target.platform,
            external_sku=target.external_sku,
            reference_price=price,
            round_number=count + 1,
            deadline=run.started_at + RUN_TIMEOUT,
        )
        for target, price, count in session.exec(statement)
    ]


def collect_quotes(
    provider: str, requests: list[QuoteRequest], *, clock: Callable[[], datetime]
) -> list[PriceSnapshot]:
    snapshots = []
    for request in requests:
        if clock() > request.deadline:
            raise TimeoutError
        reference = request.reference_price
        price, error, state = None, None, "failed"
        try:
            price = providers.get_quote(
                provider, request.platform, request.external_sku, request.round_number
            )
        except providers.ProviderError as exc:
            error = str(exc)
        except TimeoutError:
            error = "报价服务请求超时"
        else:
            anomaly = (
                reference is not None
                and abs(price - reference) >= reference * ANOMALY_THRESHOLD
            )
            state = "anomaly" if anomaly else "ok"
        snapshots.append(
            PriceSnapshot(
                product_id=request.product_id,
                run_id=request.run_id,
                target_id=request.target_id,
                checked_at=clock(),
                price=price,
                reference_price=reference,
                state=state,
                error=error,
            )
        )
    return snapshots


class PriceMetrics(BaseModel):
    min_price: Decimal | None = None
    max_price: Decimal | None = None
    price_diff: Decimal | None = None
    price_diff_pct: Decimal | None = None
    low_price_alert: bool = False
    has_anomaly: bool


@dataclass
class CurrentComparison:
    latest: ComparisonRun | None = None
    active_id: UUID | None = None
    rows: list[tuple[PriceSnapshot, ComparisonTarget]] = field(default_factory=list)


def current_comparisons(
    session: Session, product_ids: Sequence[UUID], provider: str
) -> dict[UUID, CurrentComparison]:
    """Load each product's latest finished and active run together, then page quotes."""
    comparisons = {product_id: CurrentComparison() for product_id in product_ids}
    if not comparisons:
        return comparisons
    latest_ids = (
        select(ComparisonRun.id)
        .distinct(col(ComparisonRun.product_id))
        .where(
            col(ComparisonRun.product_id).in_(product_ids),
            ComparisonRun.provider == provider,
            col(ComparisonRun.finished_at).is_not(None),
        )
        .order_by(
            col(ComparisonRun.product_id),
            col(ComparisonRun.created_at).desc(),
            col(ComparisonRun.id).desc(),
        )
        .correlate(None)
    )
    runs = session.exec(
        select(ComparisonRun).where(
            col(ComparisonRun.product_id).in_(product_ids),
            or_(
                col(ComparisonRun.status).in_(ACTIVE),
                col(ComparisonRun.id).in_(latest_ids),
            ),
        )
    )
    finished = []
    for run in runs:
        comparison = comparisons[run.product_id]
        if run.status in ACTIVE:
            comparison.active_id = run.id
        else:
            comparison.latest = run
            finished.append(run.id)
    if finished:
        rows = session.exec(
            select(PriceSnapshot, ComparisonTarget)
            .join(ComparisonTarget, col(PriceSnapshot.target_id) == ComparisonTarget.id)
            .where(
                col(PriceSnapshot.run_id).in_(finished),
                col(ComparisonTarget.enabled).is_(True),
            )
            .order_by(col(ComparisonTarget.created_at), col(ComparisonTarget.id))
        )
        for snapshot, target in rows:
            comparisons[snapshot.product_id].rows.append((snapshot, target))
    return comparisons


def price_metrics(
    sale_price: Decimal, snapshots: Sequence[PriceSnapshot]
) -> PriceMetrics:
    prices = [s.price for s in snapshots if s.state == "ok" and s.price is not None]
    anomaly = any(s.state == "anomaly" for s in snapshots)
    if not prices:
        return PriceMetrics(has_anomaly=anomaly)
    lowest = min(prices)
    diff = sale_price - lowest
    return PriceMetrics(
        min_price=lowest,
        max_price=max(prices),
        price_diff=diff,
        price_diff_pct=(diff * 100 / lowest).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        ),
        low_price_alert=diff >= lowest * LOW_PRICE_THRESHOLD,
        has_anomaly=anomaly,
    )
