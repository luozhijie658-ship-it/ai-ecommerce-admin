"""Order API, PostgreSQL transaction isolation and inventory audit."""

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response
from psycopg.errors import DeadlockDetected, SerializationFailure
from sqlalchemy import event
from sqlalchemy.exc import OperationalError
from sqlmodel import Session, col, select

from app.core.config import settings
from app.models import InventoryLog, Order, OrderItem
from tests.utils.products import PRODUCTS, create_approved, create_product
from tests.utils.user import authentication_token_from_email
from tests.utils.utils import random_email

type Headers = dict[str, str]
ORDERS = f"{settings.API_V1_STR}/orders"
STOCKS = f"{settings.API_V1_STR}/inventory/stocks"
LOGS = f"{settings.API_V1_STR}/inventory/logs"


def listed(client: TestClient, admin: Headers, stock: int = 0) -> str:
    pid = str(create_approved(client, admin)["id"])
    client.patch(
        f"{PRODUCTS}{pid}/status", headers=admin, json={"status": "listed"}
    ).raise_for_status()
    if stock:
        inbound(client, admin, pid, stock)
    return pid


def inbound(client: TestClient, headers: Headers, pid: str, quantity: int) -> None:
    client.post(
        f"{STOCKS}/{pid}/inbound",
        headers={**headers, "Idempotency-Key": str(uuid4())},
        json={"quantity": quantity},
    ).raise_for_status()


def submit(
    client: TestClient,
    headers: Headers,
    quantities: dict[str, int],
    *,
    key: str | None = None,
    external: str | None = None,
) -> Response:
    body: dict[str, Any] = {
        "source": "manual",
        "items": [
            {"product_id": pid, "quantity": quantity}
            for pid, quantity in quantities.items()
        ],
    }
    if external is not None:
        body.update(source="external_sync", external_order_id=external)
    return client.post(
        ORDERS, headers={**headers, "Idempotency-Key": key or str(uuid4())}, json=body
    )


def race(a: Callable[[], Response], b: Callable[[], Response]) -> list[Response]:
    sync = Barrier(2, timeout=10)

    def send(call: Callable[[], Response]) -> Response:
        sync.wait()
        return call()

    with ThreadPoolExecutor(max_workers=2) as pool:
        return list(pool.map(send, (a, b)))


def test_order_unauthenticated_or_missing(
    client: TestClient, normal_user_token_headers: Headers
) -> None:
    headers = normal_user_token_headers
    path = f"{ORDERS}/{uuid4()}"
    assert client.get(ORDERS).status_code == 401
    assert client.post(ORDERS).status_code == 401
    assert client.get(path).status_code == 401
    assert client.patch(f"{path}/status").status_code == 401
    assert client.post(f"{path}/cancel").status_code == 401
    assert client.get(path, headers=headers).status_code == 404
    assert client.post(f"{path}/cancel", headers=headers).status_code == 404
    assert (
        client.patch(
            f"{path}/status", headers=headers, json={"status": "paid"}
        ).status_code
        == 404
    )
    assert (
        client.get(ORDERS, headers=headers, params={"status": "new"}).status_code == 422
    )
    assert client.get(ORDERS, headers=headers, params={"limit": 101}).status_code == 422


def test_reject_invalid_or_forged_fields(
    client: TestClient, normal_user_token_headers: Headers
) -> None:
    headers = normal_user_token_headers
    keyed = {**headers, "Idempotency-Key": str(uuid4())}
    item = {"product_id": str(uuid4()), "quantity": 1}
    valid = {"source": "manual", "items": [item]}
    assert client.post(ORDERS, headers=headers, json=valid).status_code == 422
    extra: dict[str, Any]
    for extra in (
        {"source": "external_sync"},
        {"source": "other"},
        {"external_order_id": "x"},
        {"source": "external_sync", "external_order_id": "  "},
        {"items": []},
        {"items": [item, item]},
        {"items": [{**item, "quantity": True}]},
        {"items": [{**item, "quantity": 0}]},
        {"items": [{**item, "quantity": "2"}]},
        {"items": [{**item, "line_total": "0.00"}]},
        {"items": [{**item, "unit_price": 0}]},
        {"total_amount": 0},
        {"status": "paid"},
        {"available_stock": 0},
        {"inventory_logs": []},
        {"paid_at": "2026-01-01T00:00:00Z"},
    ):
        assert (
            client.post(ORDERS, headers=keyed, json={**valid, **extra}).status_code
            == 422
        )
    path = f"{ORDERS}/{uuid4()}"
    for field in ("version", "shipped_at", "status_at", "expected_version"):
        assert (
            client.patch(
                f"{path}/status", headers=headers, json={"status": "paid", field: 0}
            ).status_code
            == 422
        )
    assert (
        client.post(f"{path}/cancel", headers=headers, json={"quantity": 1}).status_code
        == 422
    )


@pytest.mark.parametrize("role", ["admin", "operator"])
def test_order_states_snapshot_and_history(
    client: TestClient,
    superuser_token_headers: Headers,
    normal_user_token_headers: Headers,
    role: str,
) -> None:
    admin = superuser_token_headers
    headers = admin if role == "admin" else normal_user_token_headers
    pid = listed(client, admin, 3)
    response = submit(client, headers, {pid: 2})
    assert response.status_code == 201
    order = response.json()
    assert order["status"] == "pending" and order["version"] == 1
    assert order["total_amount"] == "59.80" and order["order_no"]
    assert order["items"] == [
        {
            "product_id": pid,
            "product_name": "白瓷马克杯",
            "unit_price": "29.90",
            "quantity": 2,
            "line_total": "59.80",
        }
    ]
    (log,) = order["inventory_logs"]
    assert log["kind"] == "order_created" and log["delta"] == -2
    assert log["quantity_before"] == 3 and log["quantity_after"] == 1
    assert log["operation_key"] == log["order_id"] == order["id"]
    path = f"{ORDERS}/{order['id']}"
    product = PRODUCTS + pid
    client.patch(
        f"{product}/status", headers=headers, json={"status": "delisted"}
    ).raise_for_status()
    client.put(
        product, headers=headers, json={"name": "改名", "sale_price": "35.50"}
    ).raise_for_status()
    assert client.get(path, headers=headers).json() == order
    assert client.delete(product, headers=admin).status_code == 409
    assert client.delete(product, headers=normal_user_token_headers).status_code == 403
    params = {
        "source": "manual",
        "status": "pending",
        "from": order["created_at"],
        "limit": 1,
    }
    page = client.get(ORDERS, headers=headers, params=params).json()
    assert page["count"] == 1 and page["data"][0]["id"] == order["id"]
    assert client.get(ORDERS, headers=headers, params={**params, "skip": 1}).json() == {
        "data": [],
        "count": 1,
    }
    assert (
        client.get(
            ORDERS, headers=headers, params={**params, "to": order["created_at"]}
        ).status_code
        == 422
    )

    def change(status: str, **conditions: Any) -> Response:
        return client.patch(
            f"{path}/status", headers=headers, json={"status": status, **conditions}
        )

    for invalid in ("pending", "shipped", "completed", "canceled"):
        assert change(invalid).status_code == 409
    assert change("paid", expected_status="paid").status_code == 409
    assert change("paid", expected_version=2).status_code == 409
    paid = change("paid", expected_status="pending", expected_version=1).json()
    assert paid["paid_at"] and paid["version"] == 2
    assert change("paid").status_code == 409
    assert change("shipped", expected_version=1).status_code == 409
    shipped = change("shipped", expected_status="paid").json()
    assert shipped["shipped_at"] and shipped["version"] == 3
    assert client.post(f"{path}/cancel", headers=headers).status_code == 409
    completed = change("completed", expected_version=3).json()
    assert completed["completed_at"] and completed["version"] == 4
    assert client.post(f"{path}/cancel", headers=headers).status_code == 409
    assert change("completed").status_code == 409
    assert client.delete(product, headers=admin).status_code == 409


@pytest.mark.parametrize("paid", [False, True])
def test_concurrent_cancel_once_and_automatic_alert_resolution(
    client: TestClient,
    superuser_token_headers: Headers,
    normal_user_token_headers: Headers,
    paid: bool,
) -> None:
    admin, operator = superuser_token_headers, normal_user_token_headers
    a, b = [listed(client, admin, 5) for _ in range(2)]
    client.patch(
        f"{STOCKS}/{a}/threshold", headers=admin, json={"threshold": 5}
    ).raise_for_status()
    order = submit(client, operator, {a: 1, b: 2}).json()
    assert (
        client.get(f"{STOCKS}/{a}", headers=admin).json()["alert"]["status"] == "open"
    )
    path = f"{ORDERS}/{order['id']}"
    if paid:
        client.patch(
            f"{path}/status", headers=operator, json={"status": "paid"}
        ).raise_for_status()
    client.patch(
        f"{PRODUCTS}{a}/status", headers=admin, json={"status": "delisted"}
    ).raise_for_status()
    cancel = f"{path}/cancel"
    first, second = race(
        lambda: client.post(cancel, headers=admin),
        lambda: client.post(cancel, headers=operator),
    )
    assert first.status_code == second.status_code == 200
    receipt = first.json()
    assert receipt == second.json() == client.post(cancel, headers=operator).json()
    assert receipt["version"] == (3 if paid else 2) and receipt["status"] == "canceled"
    assert receipt["canceled_at"] and bool(receipt["paid_at"]) == paid
    assert (
        client.patch(
            f"{path}/status", headers=admin, json={"status": "paid"}
        ).status_code
        == 409
    )
    assert client.delete(PRODUCTS + a, headers=admin).status_code == 409
    restored = {row["product_id"]: row for row in receipt["inventory_logs"]}
    for pid, delta in ((a, 1), (b, 2)):
        log = restored[pid]
        assert log["kind"] == "order_canceled" and log["delta"] == delta
        assert log["quantity_after"] == 5 and log["quantity_before"] == 5 - delta
        stock = client.get(f"{STOCKS}/{pid}", headers=operator).json()
        assert stock["available_stock"] == 5 and stock["alert"] is None
    logs = client.get(LOGS, headers=operator, params={"order_id": order["id"]}).json()
    assert logs["count"] == 4
    assert len(client.get(path, headers=operator).json()["inventory_logs"]) == 4


def test_concurrent_orders_never_oversell(
    client: TestClient,
    superuser_token_headers: Headers,
    normal_user_token_headers: Headers,
) -> None:
    admin, operator = superuser_token_headers, normal_user_token_headers
    a, b = [listed(client, admin, 1) for _ in range(2)]
    results = race(
        lambda: submit(client, admin, {a: 1, b: 1}),
        lambda: submit(client, operator, {b: 1, a: 1}),
    )
    assert sorted(result.status_code for result in results) == [201, 409]
    for pid in (a, b):
        assert (
            client.get(f"{STOCKS}/{pid}", headers=admin).json()["available_stock"] == 0
        )
        assert (
            client.get(
                LOGS,
                headers=operator,
                params={"product_id": pid, "kind": "order_created"},
            ).json()["count"]
            == 1
        )


@pytest.mark.parametrize("mode", ["manual", "external_sync"])
def test_concurrent_idempotent_submissions(
    client: TestClient,
    superuser_token_headers: Headers,
    normal_user_token_headers: Headers,
    mode: str,
) -> None:
    admin, operator = superuser_token_headers, normal_user_token_headers
    a, b = [listed(client, admin, 3) for _ in range(2)]
    key = str(uuid4())
    external = "mock-20261220-0007" if mode == "external_sync" else None
    other_key = str(uuid4()) if external else key
    first, second = race(
        lambda: submit(client, operator, {a: 1, b: 2}, key=key, external=external),
        lambda: submit(
            client, operator, {b: 2, a: 1}, key=other_key, external=external
        ),
    )
    assert first.status_code == second.status_code == 201
    assert first.json() == second.json()
    assert (
        submit(client, operator, {a: 1, b: 2}, key=key, external=external).json()
        == first.json()
    )
    assert (
        submit(client, operator, {a: 1, b: 1}, key=key, external=external).status_code
        == 409
    )
    assert (
        submit(client, admin, {a: 1, b: 2}, key=key, external=external).status_code
        == 409
    )
    assert client.get(f"{STOCKS}/{b}", headers=admin).json()["available_stock"] == 1
    if external:
        for used_key in (key, other_key):
            # Neither the original key nor the additional key may identify another order.
            assert (
                submit(
                    client, operator, {a: 1}, key=used_key, external="different"
                ).status_code
                == 409
            )
            assert submit(client, operator, {a: 1}, key=used_key).status_code == 409
    else:
        assert (
            submit(
                client, operator, {a: 1, b: 2}, key=key, external="other"
            ).status_code
            == 409
        )


def test_order_rejects_not_listed(
    client: TestClient, superuser_token_headers: Headers
) -> None:
    headers = superuser_token_headers
    for create in (create_product, create_approved):
        pid = create(client, headers)["id"]
        inbound(client, headers, pid, 2)
        assert submit(client, headers, {pid: 1}).status_code == 409
        assert (
            client.get(f"{STOCKS}/{pid}", headers=headers).json()["available_stock"]
            == 2
        )


def test_atomic_rollback_and_external_resubmission(
    client: TestClient, superuser_token_headers: Headers, db: Session
) -> None:
    admin = superuser_token_headers
    a, b = sorted(listed(client, admin) for _ in range(2))
    inbound(client, admin, a, 1)
    client.patch(
        f"{STOCKS}/{a}/threshold", headers=admin, json={"threshold": 1}
    ).raise_for_status()
    key = str(uuid4())
    external = "mock-20261220-0008"
    assert (
        submit(
            client, admin, {a: 1, str(uuid4()): 1}, key=key, external=external
        ).status_code
        == 404
    )
    assert (
        submit(client, admin, {b: 1, a: 1}, key=key, external=external).status_code
        == 409
    )
    assert (
        db.exec(select(Order).where(Order.idempotency_key == UUID(key))).first() is None
    )
    assert (
        db.exec(
            select(OrderItem).where(col(OrderItem.product_id).in_([UUID(a), UUID(b)]))
        ).first()
        is None
    )
    state = client.get(f"{STOCKS}/{a}", headers=admin).json()
    assert state["available_stock"] == 1 and state["alert"] is None
    assert (
        client.get(LOGS, headers=admin, params={"product_id": a}).json()["count"] == 1
    )
    inbound(client, admin, b, 1)
    accepted = submit(client, admin, {a: 1, b: 1}, key=key, external=external)
    assert accepted.status_code == 201
    assert (
        submit(client, admin, {a: 1, b: 1}, key=key, external="changed").status_code
        == 409
    )
    assert (
        submit(client, admin, {b: 1, a: 1}, external=external).json() == accepted.json()
    )


@pytest.mark.parametrize("fault", [DeadlockDetected, SerializationFailure])
def test_retry_entire_order_after_first_ledger_insert(
    client: TestClient,
    superuser_token_headers: Headers,
    fault: type[DeadlockDetected] | type[SerializationFailure],
) -> None:
    admin = superuser_token_headers
    a, b = [listed(client, admin, 2) for _ in range(2)]
    attempts = 0

    def fail_once(*_args: Any) -> None:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise OperationalError("injected ledger conflict", None, fault())

    event.listen(InventoryLog, "after_insert", fail_once)
    try:
        response = submit(client, admin, {a: 1, b: 2}, external=f"mock-{uuid4()}")
    finally:
        event.remove(InventoryLog, "after_insert", fail_once)
    assert response.status_code == 201 and attempts == 3
    assert len(response.json()["inventory_logs"]) == 2
    for pid, expected in ((a, 1), (b, 0)):
        assert (
            client.get(f"{STOCKS}/{pid}", headers=admin).json()["available_stock"]
            == expected
        )
        assert (
            client.get(
                LOGS, headers=admin, params={"product_id": pid, "kind": "order_created"}
            ).json()["count"]
            == 1
        )


def test_user_removal_keeps_order_and_acknowledgment_history(
    client: TestClient, superuser_token_headers: Headers, db: Session
) -> None:
    admin = superuser_token_headers
    operator = authentication_token_from_email(
        client=client, db=db, email=random_email()
    )
    pid = listed(client, admin, 1)
    stock = f"{STOCKS}/{pid}"
    client.patch(
        f"{stock}/threshold", headers=admin, json={"threshold": 1}
    ).raise_for_status()
    key = str(uuid4())
    order = submit(client, operator, {pid: 1}, key=key).json()
    path = f"{ORDERS}/{order['id']}"
    alert = client.get(stock, headers=operator).json()["alert"]
    ack = f"{settings.API_V1_STR}/inventory/alerts/{alert['id']}/acknowledge"
    receipt = client.post(ack, headers=operator).json()
    assert receipt["acknowledged_by"] == order["requested_by"]
    client.delete(
        f"{settings.API_V1_STR}/users/me", headers=operator
    ).raise_for_status()
    detail = client.get(path, headers=admin).json()
    assert (
        detail["requested_by"] is None
        and detail["inventory_logs"][0]["actor_id"] is None
    )
    archived = client.get(stock, headers=admin).json()["alert"]
    assert archived["acknowledged_by"] is None
    assert archived["acknowledged_at"] == receipt["acknowledged_at"]
    assert submit(client, admin, {pid: 1}, key=key).status_code == 409
    assert client.post(f"{path}/cancel", headers=admin).status_code == 200
    assert client.get(stock, headers=admin).json()["alert"] is None
