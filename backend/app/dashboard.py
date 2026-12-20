"""Team dashboard. Each request uses one short, read-only PostgreSQL snapshot."""

from collections.abc import Generator
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel
from sqlalchemy import Connection, Date, DateTime, bindparam, text
from sqlalchemy.exc import SQLAlchemyError
from sqlmodel import Session

from app.core.config import settings
from app.models import ProductStatus

type Days = Literal[7, 30]


class ProductsByStatus(BaseModel):
    pending_review: int
    approved: int
    rejected: int
    listed: int
    delisted: int


class TaskMetrics(BaseModel):
    succeeded: int
    failed: int
    success_rate_pct: str | None


class SupportMetrics(BaseModel):
    question_count: int
    answered_count: int
    handoff_count: int
    hit_rate_pct: str | None
    handoff_rate_pct: str | None


class Summary(BaseModel):
    as_of: datetime
    products_by_status: ProductsByStatus
    comparison_provider: Literal["mock", "real"]
    comparison_alert_count: int
    order_count: int
    effective_gmv: str
    low_stock_alert_count: int
    listing: TaskMetrics
    rpa: TaskMetrics
    support: SupportMetrics


class OrderPoint(BaseModel):
    date: date
    order_count: int
    effective_gmv: str


class OrderTrend(BaseModel):
    as_of: datetime
    timezone: Literal["UTC"] = "UTC"
    days: Days
    start_date: date
    data: list[OrderPoint]


def _transaction_time(conn: Connection) -> datetime:
    timestamp: datetime = conn.exec_driver_sql(
        "SELECT transaction_timestamp()"
    ).scalar_one()
    return timestamp.astimezone(UTC)


@contextmanager
def _snapshot(session: Session) -> Generator[tuple[Connection, datetime]]:
    try:
        # Release the authentication transaction before acquiring our snapshot.
        session.rollback()
        with session.begin():
            conn = session.connection()
            conn.exec_driver_sql(
                "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"
            )
            yield conn, _transaction_time(conn)
    except SQLAlchemyError:
        raise HTTPException(503, "看板查询失败，请稍后重试") from None


def _percentage(numerator: int, denominator: int) -> str | None:
    if denominator == 0:
        return None
    value = Decimal(100 * numerator) / denominator
    return str(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _tasks(succeeded: int, failed: int) -> TaskMetrics:
    return TaskMetrics(
        succeeded=succeeded,
        failed=failed,
        success_rate_pct=_percentage(succeeded, succeeded + failed),
    )


# Both views count order headers, with GMV determined by their current status.
_ORDER_TOTALS = """
    count(*) AS order_count,
    coalesce(sum(total_amount) FILTER (
        WHERE status IN ('paid', 'shipped', 'completed')
    ), 0.00) AS effective_gmv
"""

# Reduce each source independently. The final cross joins are all one row each.
# Select the last terminal run *before* excluding failures and disabled targets.
_SUMMARY = text(f"""
    WITH latest AS (
        SELECT DISTINCT ON (product_id) product_id, id
        FROM comparison_runs
        WHERE provider = :provider AND finished_at IS NOT NULL
        ORDER BY product_id DESC, created_at DESC, id DESC
    ), prices AS (
        SELECT l.product_id, min(s.price) AS min_price
        FROM latest l
        JOIN price_snapshots s ON s.run_id = l.id
        JOIN comparison_targets t ON t.id = s.target_id
        WHERE t.enabled AND s.state = 'ok'
        GROUP BY l.product_id
    ), distribution AS (
        SELECT status, count(*) AS n FROM products GROUP BY status
    ), orders_total AS (
        SELECT {_ORDER_TOTALS} FROM orders
    ), listing AS (
        SELECT count(*) FILTER (WHERE status = 'succeeded') AS listing_succeeded,
               count(*) FILTER (WHERE status = 'failed') AS listing_failed
        FROM listing_tasks
    ), rpa AS (
        SELECT count(*) FILTER (WHERE status = 'succeeded') AS rpa_succeeded,
               count(*) FILTER (WHERE status = 'failed') AS rpa_failed
        FROM rpa_tasks
    ), support AS (
        SELECT count(*) FILTER (WHERE role = 'user') AS questions,
               count(*) FILTER (WHERE role = 'assistant' AND outcome = 'answered') AS answered,
               count(*) FILTER (WHERE role = 'assistant' AND outcome = 'handoff') AS handoffs
        FROM support_messages
    )
    SELECT (SELECT coalesce(jsonb_object_agg(status, n), '{{}}'::jsonb)
            FROM distribution) AS products_by_status,
           (SELECT count(*) FROM prices JOIN products p ON p.id = prices.product_id
            WHERE p.sale_price - min_price >= min_price * 0.10) AS comparison_alert_count,
           (SELECT count(*) FROM inventory_alerts
            WHERE status IN ('open', 'acknowledged')) AS low_stock_alert_count,
           orders_total.*, listing.*, rpa.*, support.*
    FROM orders_total CROSS JOIN listing CROSS JOIN rpa CROSS JOIN support
""")


def summary(session: Session) -> Summary:
    provider = settings.COMPARISON_PROVIDER
    with _snapshot(session) as (conn, as_of):
        row = conn.execute(_SUMMARY, {"provider": provider}).mappings().one()
    distribution = dict.fromkeys(ProductStatus, 0)
    distribution.update(row["products_by_status"])
    return Summary(
        as_of=as_of,
        products_by_status=ProductsByStatus.model_validate(distribution),
        comparison_provider=provider,
        comparison_alert_count=row["comparison_alert_count"],
        low_stock_alert_count=row["low_stock_alert_count"],
        order_count=row["order_count"],
        effective_gmv=f"{row['effective_gmv']:.2f}",
        listing=_tasks(row["listing_succeeded"], row["listing_failed"]),
        rpa=_tasks(row["rpa_succeeded"], row["rpa_failed"]),
        support=SupportMetrics(
            question_count=row["questions"],
            answered_count=row["answered"],
            handoff_count=row["handoffs"],
            hit_rate_pct=_percentage(row["answered"], row["questions"]),
            handoff_rate_pct=_percentage(row["handoffs"], row["questions"]),
        ),
    )


_TREND = text(f"""
    WITH daily AS (
        SELECT (created_at AT TIME ZONE 'UTC')::date AS day, {_ORDER_TOTALS}
        FROM orders
        WHERE created_at >= (CAST(:start_date AS timestamp) AT TIME ZONE 'UTC')
          AND created_at < :as_of
        GROUP BY 1
    ), calendar AS (
        SELECT :start_date + n AS day FROM generate_series(0, :days - 1) AS g(n)
    )
    SELECT day, coalesce(order_count, 0) AS order_count,
           coalesce(effective_gmv, 0.00) AS effective_gmv
    FROM calendar LEFT JOIN daily USING (day)
    ORDER BY day
""").bindparams(
    bindparam("start_date", type_=Date()),
    bindparam("as_of", type_=DateTime(timezone=True)),
)


def order_trend(session: Session, days: Days) -> OrderTrend:
    with _snapshot(session) as (conn, as_of):
        start = as_of.date() - timedelta(days=days - 1)
        rows = conn.execute(
            _TREND, {"start_date": start, "as_of": as_of, "days": days}
        ).all()
    return OrderTrend(
        as_of=as_of,
        days=days,
        start_date=start,
        data=[
            OrderPoint(
                date=row.day,
                order_count=row.order_count,
                effective_gmv=f"{row.effective_gmv:.2f}",
            )
            for row in rows
        ],
    )
