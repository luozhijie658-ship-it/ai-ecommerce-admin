"""Dashboard acceptance tests against fresh PostgreSQL databases."""

from collections.abc import Generator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from unittest.mock import Mock
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import Connection, Engine, text
from sqlmodel import Session

from app import dashboard, listing_worker, rpa_worker, support_llm
from app.core.config import settings
from app.core.db import init_db
from app.listing_adapters import MockAdapter, PlatformRejected
from app.models import (
    ComparisonRun,
    ComparisonTarget,
    Order,
    PriceSnapshot,
    Product,
    get_datetime_utc,
)
from tests.api.routes import test_listing as listing
from tests.api.routes import test_orders as orders
from tests.api.routes import test_rpa as rpa
from tests.utils.products import (
    PRODUCT,
    PRODUCTS,
    approve_product,
    create_approved,
    create_product,
    queue_entry,
)
from tests.utils.user import authentication_token_from_email
from tests.utils.utils import get_superuser_token_headers

SUMMARY = f"{settings.API_V1_STR}/dashboard/summary"
TREND = f"{settings.API_V1_STR}/dashboard/order-trend"
type Headers = dict[str, str]
type Body = dict[str, Any]


@dataclass
class Board:
    client: TestClient
    db: Session
    admin: Headers
    operator: Headers

    def read(self, url: str = SUMMARY, *, admin: bool = False) -> Body:
        response = self.client.get(url, headers=self.admin if admin else self.operator)
        assert response.status_code == 200
        result = response.json()
        assert isinstance(result, dict)
        return result


@pytest.fixture
def board(
    client: TestClient,
    migration_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[Board]:
    # The dashboard has no user or time filter for totals. Isolate each test
    # instead of relying on the session-wide fixture's other modules being empty.
    monkeypatch.setattr(settings, "COMPARISON_PROVIDER", "mock")
    monkeypatch.setattr(settings, "SUPPORT_LLM_PROVIDER", "mock")
    command.upgrade(Config("alembic.ini"), "head")
    with Session(migration_engine) as session:
        init_db(session)
        admin = get_superuser_token_headers(client)
        operator = authentication_token_from_email(
            client=client, email=settings.EMAIL_TEST_USER, db=session
        )
        yield Board(client, session, admin, operator)


def test_empty_dashboard_roles_and_invalid_parameters(board: Board) -> None:
    for url in (SUMMARY, TREND):
        assert board.client.get(url).status_code == 401
        assert board.client.get(url + "?user=1", headers=board.admin).status_code == 422
        assert (
            board.client.request(
                "GET", url, headers=board.operator, json={}
            ).status_code
            == 422
        )
    for value in ("14", "30.0", "7.0", "true", "abc", ""):
        assert (
            board.client.get(f"{TREND}?days={value}", headers=board.admin).status_code
            == 422
        )
    assert board.client.get(SUMMARY + "?days=7", headers=board.admin).status_code == 422

    for admin in (True, False):
        result = board.read(admin=admin)
        assert datetime.fromisoformat(result.pop("as_of")).tzinfo == UTC
        assert result == {
            "products_by_status": {
                "pending_review": 0,
                "approved": 0,
                "rejected": 0,
                "listed": 0,
                "delisted": 0,
            },
            "comparison_provider": "mock",
            "comparison_alert_count": 0,
            "order_count": 0,
            "effective_gmv": "0.00",
            "low_stock_alert_count": 0,
            "listing": {"succeeded": 0, "failed": 0, "success_rate_pct": None},
            "rpa": {"succeeded": 0, "failed": 0, "success_rate_pct": None},
            "support": {
                "question_count": 0,
                "answered_count": 0,
                "handoff_count": 0,
                "hit_rate_pct": None,
                "handoff_rate_pct": None,
            },
        }
        trend = board.read(TREND, admin=admin)
        assert trend["days"] == len(trend["data"]) == 7
        assert all(
            p["order_count"] == 0 and p["effective_gmv"] == "0.00"
            for p in trend["data"]
        )


def test_repeatable_read_and_sanitized_errors(
    board: Board, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = dashboard._transaction_time

    def concurrent_write(conn: Connection) -> datetime:
        stamp = clock(conn)
        assert (
            conn.exec_driver_sql("SHOW transaction_isolation").scalar_one()
            == "repeatable read"
        )
        assert conn.exec_driver_sql("SHOW transaction_read_only").scalar_one() == "on"
        with Session(conn.engine) as writer:
            writer.add(Product.model_validate(PRODUCT))
            writer.commit()
        return stamp

    with monkeypatch.context() as m:
        m.setattr(dashboard, "_transaction_time", concurrent_write)
        assert board.read()["products_by_status"]["pending_review"] == 0
    board.db.add(Product.model_validate(PRODUCT))
    board.db.flush()
    assert board.read()["products_by_status"]["pending_review"] == 1
    board.db.rollback()
    assert board.read()["products_by_status"]["pending_review"] == 1

    for query, url in (("_SUMMARY", SUMMARY), ("_TREND", TREND)):
        monkeypatch.setattr(
            dashboard, query, text("SELECT * FROM private_missing_table")
        )
        response = board.client.get(url, headers=board.admin)
        assert response.status_code == 503
        assert response.json() == {"detail": "看板查询失败，请稍后重试"}


def test_product_lifecycle_and_active_alerts(board: Board) -> None:
    client, admin = board.client, board.admin

    def check(current: str | None) -> None:
        counts = board.read()["products_by_status"]
        assert sum(counts.values()) == int(current is not None)
        if current:
            assert counts[current] == 1

    pid = create_product(client, admin)["id"]
    check("pending_review")
    queue = queue_entry(client, admin, pid)
    client.post(
        f"{PRODUCTS}{pid}/reviews/",
        headers=admin,
        json={
            "queue_id": queue["queue_id"],
            "expected_version": queue["product_version"],
            "decision": "rejected",
            "comment": "需更新售价",
        },
    ).raise_for_status()
    check("rejected")
    client.put(
        PRODUCTS + pid, headers=admin, json={"sale_price": "20.00"}
    ).raise_for_status()
    client.post(
        f"{PRODUCTS}{pid}/submit-review", headers=admin, json={"expected_version": 3}
    ).raise_for_status()
    approve_product(client, admin, pid)
    check("approved")
    for status in ("listed", "delisted"):
        client.patch(
            f"{PRODUCTS}{pid}/status", headers=admin, json={"status": status}
        ).raise_for_status()
        check(status)
    stock = f"{orders.STOCKS}/{pid}"
    client.patch(
        f"{stock}/threshold", headers=admin, json={"threshold": 3}
    ).raise_for_status()
    alert = board.read(stock)["alert"]
    assert alert["status"] == "open" and board.read()["low_stock_alert_count"] == 1
    client.post(
        f"{settings.API_V1_STR}/inventory/alerts/{alert['id']}/acknowledge",
        headers=board.operator,
    ).raise_for_status()
    assert board.read()["low_stock_alert_count"] == 1
    orders.inbound(client, admin, pid, 3)
    assert board.read()["low_stock_alert_count"] == 0
    client.delete(PRODUCTS + pid, headers=admin).raise_for_status()
    check(None)


def test_current_comparison_by_provider_and_product(
    board: Board, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = board.db
    product = Product.model_validate({**PRODUCT, "sale_price": "1100.00"})
    targets = [
        ComparisonTarget(product_id=product.id, platform="jd", external_sku=str(i))
        for i in range(3)
    ]
    db.add(product)
    db.flush()
    db.add_all(targets)
    db.flush()
    stamp = get_datetime_utc()
    completed = ComparisonRun(
        product_id=product.id,
        sale_price_at_run=Decimal("10.00"),
        provider="mock",
        status="succeeded",
        target_count=3,
        quoted_count=3,
        created_at=stamp,
        started_at=stamp,
        finished_at=stamp,
    )
    db.add(completed)
    db.flush()
    for i, target in enumerate(targets):
        db.add(
            PriceSnapshot(
                product_id=product.id,
                target_id=target.id,
                run_id=completed.id,
                checked_at=stamp,
                state="anomaly" if i == 2 else "ok",
                price=Decimal(5 if i == 2 else 1000),
                reference_price=Decimal(1000) if i == 2 else None,
            )
        )
    db.commit()

    def alerts() -> int:
        response = board.read()
        assert response["comparison_provider"] == settings.COMPARISON_PROVIDER
        return int(response["comparison_alert_count"])

    assert alerts() == 1
    product.sale_price = Decimal("1099.99")  # 9.999%, rounds to 10.00%
    db.commit()
    assert alerts() == 0
    product.sale_price = Decimal("1100.00")
    targets[0].enabled = targets[1].enabled = False
    db.commit()
    assert alerts() == 0
    targets[0].enabled = True
    latest = ComparisonRun(
        product_id=product.id,
        provider="mock",
        sale_price_at_run=product.sale_price,
        status="running",
        target_count=2,
        created_at=stamp + timedelta(seconds=1),
        started_at=stamp + timedelta(seconds=2),
    )
    db.add(latest)
    db.commit()
    assert alerts() == 1
    with monkeypatch.context() as m:
        m.setattr(settings, "COMPARISON_PROVIDER", "real")
        assert alerts() == 0
    latest.status = "failed"
    latest.finished_at = stamp + timedelta(seconds=3)
    latest.failed_count = 2
    latest.error = "未取得报价"
    db.commit()
    assert alerts() == 0


def test_order_example_and_cross_day_cancel(
    board: Board, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, admin, db = board.client, board.admin, board.db
    stamp = datetime(2026, 12, 20, 10, tzinfo=UTC)
    monkeypatch.setattr(dashboard, "_transaction_time", lambda _: stamp)
    a, b = [orders.listed(client, admin, stock=10) for _ in range(2)]
    key = str(uuid4())
    order = orders.submit(
        client, admin, {a: 1, b: 1}, external="sync-1", key=key
    ).json()
    for replay in (key, str(uuid4())):
        assert (
            orders.submit(
                client, admin, {a: 1, b: 1}, external="sync-1", key=replay
            ).json()
            == order
        )
    path = f"{orders.ORDERS}/{order['id']}"
    client.patch(
        f"{path}/status", headers=admin, json={"status": "paid"}
    ).raise_for_status()
    client.patch(
        f"{PRODUCTS}{a}/status", headers=admin, json={"status": "delisted"}
    ).raise_for_status()
    client.put(
        PRODUCTS + a, headers=admin, json={"sale_price": "99.99"}
    ).raise_for_status()
    start = datetime(2026, 12, 14, tzinfo=UTC)
    paid = db.get(Order, UUID(order["id"]))
    assert paid
    paid.created_at = paid.paid_at = paid.updated_at = start
    for day, status, amount in (
        (0, "pending", "80.00"),
        (2, "shipped", "26.90"),
        (5, "canceled", "40.00"),
        (6, "completed", "13.30"),
    ):
        when = start + timedelta(days=day)
        db.add(
            Order(
                order_no=uuid4().hex,
                idempotency_key=uuid4(),
                source="manual",
                status=status,
                total_amount=Decimal(amount),
                created_at=when,
                updated_at=when,
                paid_at=when if status != "pending" else None,
                shipped_at=when if status in ("shipped", "completed") else None,
                canceled_at=when if status == "canceled" else None,
                completed_at=when if status == "completed" else None,
            )
        )
    db.commit()
    summary = board.read()
    assert summary["order_count"] == 5 and summary["effective_gmv"] == "100.00"
    before = board.read(TREND)
    assert before["start_date"] == "2026-12-14" and before["timezone"] == "UTC"
    assert [(p["order_count"], p["effective_gmv"]) for p in before["data"]] == [
        (2, "59.80"),
        (0, "0.00"),
        (1, "26.90"),
        (0, "0.00"),
        (0, "0.00"),
        (1, "0.00"),
        (1, "13.30"),
    ]
    monkeypatch.setattr("app.orders.get_datetime_utc", lambda: stamp)
    client.post(path + "/cancel", headers=admin).raise_for_status()
    after = board.read()
    assert after["order_count"] == 5 and after["effective_gmv"] == "40.20"
    before["data"][0]["effective_gmv"] = "0.00"
    assert board.read(TREND, admin=True) == before


def test_utc_boundaries_large_totals_and_sql_reconciliation(
    board: Board,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stamp = datetime(2027, 1, 3, 2, 30, tzinfo=UTC)
    tick = timedelta(microseconds=1)
    today = stamp.replace(hour=0, minute=0)
    start7, start30 = today - timedelta(days=6), today - timedelta(days=29)

    def non_utc_session(conn: Connection) -> datetime:
        conn.exec_driver_sql("SET LOCAL TIME ZONE 'Asia/Shanghai'")
        return stamp

    monkeypatch.setattr(dashboard, "_transaction_time", non_utc_session)
    for when in (
        start30 - tick,
        start30,
        start7 - tick,
        start7,
        today - tick,
        today,
        stamp - tick,
        stamp,
    ):
        board.db.add(
            Order(
                order_no=uuid4().hex,
                idempotency_key=uuid4(),
                source="manual",
                status="paid",
                total_amount=Decimal("9999999999.99"),
                created_at=when,
                updated_at=when,
                paid_at=when,
            )
        )
    board.db.commit()
    assert board.read()["effective_gmv"] == "79999999999.92"
    assert board.read(TREND)["data"][-1]["effective_gmv"] == "19999999999.98"
    for days, start, n in ((7, start7, 4), (30, start30, 6)):
        points = board.read(f"{TREND}?days={days}")["data"]
        assert len(points) == days
        assert sum(p["order_count"] for p in points) == n
        for offset, point in enumerate(points):
            since = start + timedelta(days=offset)
            until = min(since + timedelta(days=1), stamp)
            count, total = (
                board.db.connection()
                .execute(
                    text("""
                SELECT count(*), coalesce(sum(total_amount),0)
                FROM orders WHERE created_at >= :lo AND created_at < :hi
            """),
                    {"lo": since, "hi": until},
                )
                .one()
            )
            assert point == {
                "date": since.date().isoformat(),
                "order_count": count,
                "effective_gmv": f"{total:.2f}",
            }


def test_worker_outcomes_and_retries(
    board: Board, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, admin, engine = board.client, board.admin, board.db.get_bind()

    def enqueue_listing() -> UUID:
        pid = create_approved(client, admin)["id"]
        return UUID(listing.submit(client, admin, [pid]).json()["tasks"][0]["task_id"])

    def rates(expected: str | None) -> None:
        data = board.read()
        assert (
            data["listing"]["success_rate_pct"]
            == data["rpa"]["success_rate_pct"]
            == expected
        )

    task = enqueue_listing()
    report = rpa.enqueue(client, admin, rpa.report())
    rates(None)
    monkeypatch.setitem(MockAdapter.failures, (task, 1), PlatformRejected())
    listing_worker.run_once(engine, get_datetime_utc)
    rpa_worker.run_once(engine, faults={UUID(report): "fail"})
    rates("0.00")
    listing.retry(client, admin, str(task)).raise_for_status()
    rpa.retry(client, admin, report).raise_for_status()
    rates(None)
    listing_worker.run_once(engine, get_datetime_utc)
    rpa_worker.run_once(engine)
    rates("100.00")
    enqueue_listing()
    listing_worker.run_once(engine, get_datetime_utc)
    unknown = enqueue_listing()
    monkeypatch.setitem(MockAdapter.failures, (unknown, 1), TimeoutError())
    listing_worker.run_once(engine, get_datetime_utc)
    assert listing.details(client, admin, str(unknown))["outcome_unknown"]
    report = rpa.enqueue(client, admin, rpa.report())
    rpa_worker.run_once(engine, faults={UUID(report): "fail"})
    metrics = board.read()
    assert metrics["listing"] == {
        "succeeded": 2,
        "failed": 1,
        "success_rate_pct": "66.67",
    }
    assert metrics["rpa"] == {"succeeded": 1, "failed": 1, "success_rate_pct": "50.00"}


def test_only_committed_support_turns_count(
    board: Board, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, admin = board.client, board.admin
    base = f"{settings.API_V1_STR}/support"
    doc = client.post(
        f"{base}/documents",
        headers=admin,
        json={
            "title": "发货时间",
            "kind": "policy",
            "body": "普通订单付款后 48 小时内发货。预售商品按商品页标注的日期发货。",
        },
    ).json()
    pid = create_product(client, admin)["id"]
    chat = client.post(f"{base}/sessions", headers=admin, json={"title": "咨询"}).json()
    url = f"{base}/sessions/{chat['id']}/messages"
    keyed = {**admin, "Idempotency-Key": str(uuid4())}
    product = {"question": "售价和库存，普通订单发货时间？", "product_id": pid}
    first = client.post(url, headers=keyed, json=product).json()
    assert len(first["answer"]["citations"]) == 2

    for question, outcome in (
        ("普通订单发货时间？", "answered"),
        ("拆封能退货吗？", "handoff"),
    ):
        result = client.post(
            url,
            headers={**admin, "Idempotency-Key": str(uuid4())},
            json={"question": question},
        )
        assert result.json()["answer"]["outcome"] == outcome
    expected = {
        "question_count": 3,
        "answered_count": 2,
        "handoff_count": 1,
        "hit_rate_pct": "66.67",
        "handoff_rate_pct": "33.33",
    }
    assert board.read()["support"] == expected
    monkeypatch.setattr(support_llm, "select_ids", Mock(side_effect=HTTPException(504)))
    timeout = client.post(
        url, headers={**admin, "Idempotency-Key": str(uuid4())}, json=product
    )
    assert timeout.status_code == 504
    client.delete(
        f"{base}/documents/{doc['id']}?expected_version=1", headers=admin
    ).raise_for_status()
    assert client.post(url, headers=keyed, json=product).json() == first
    assert board.read()["support"] == expected
