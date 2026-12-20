"""Inventory API, durable idempotency receipts and alert lifecycle."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response

from app.core.config import settings
from tests.utils.products import PRODUCTS, create_product

type Headers = dict[str, str]
BASE = f"{settings.API_V1_STR}/inventory"
STOCKS = f"{BASE}/stocks"
LOGS = f"{BASE}/logs"
ALERTS = f"{BASE}/alerts"


def keyed(headers: Headers) -> Headers:
    return {**headers, "Idempotency-Key": str(uuid4())}


def test_inventory_permissions_and_unknown_ids(
    client: TestClient,
    normal_user_token_headers: Headers,
    superuser_token_headers: Headers,
) -> None:
    admin, operator = superuser_token_headers, normal_user_token_headers
    path = f"{STOCKS}/{uuid4()}"
    ack = f"{ALERTS}/{uuid4()}/acknowledge"
    for endpoint in (STOCKS, path, LOGS, ALERTS):
        assert client.get(endpoint).status_code == 401
    for endpoint in (f"{path}/inbound", f"{path}/count", ack):
        assert client.post(endpoint).status_code == 401
    threshold = f"{path}/threshold"
    assert client.patch(threshold).status_code == 401
    assert (
        client.patch(threshold, headers=operator, json={"threshold": 0}).status_code
        == 403
    )
    assert (
        client.patch(threshold, headers=admin, json={"threshold": 1}).status_code == 404
    )
    assert client.get(path, headers=admin).status_code == 404
    assert client.post(ack, headers=operator).status_code == 404
    assert (
        client.post(
            f"{path}/count", headers=keyed(operator), json={"counted_stock": 0}
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"{path}/inbound", headers=keyed(admin), json={"quantity": 1}
        ).status_code
        == 404
    )


@pytest.mark.parametrize(
    ("operation", "body"),
    [
        ("inbound", {"quantity": 0}),
        ("inbound", {"quantity": True}),
        ("inbound", {"quantity": 1, "available_stock": 5}),
        ("inbound", {"quantity": 1, "actor_id": str(uuid4())}),
        ("inbound", {"quantity": 1, "note": "n" * 501}),
        ("count", {"counted_stock": -1}),
        ("count", {"counted_stock": 2**31}),
        ("count", {"counted_stock": 1.5}),
        ("count", {"counted_stock": 1, "delta": 1}),
        ("count", {"counted_stock": 1, "quantity_before": 0}),
        ("threshold", {"threshold": -1}),
        ("threshold", {"threshold": 1, "status": "resolved"}),
    ],
)
def test_invalid_stock_writes(
    client: TestClient,
    superuser_token_headers: Headers,
    operation: str,
    body: dict[str, Any],
) -> None:
    submit = client.patch if operation == "threshold" else client.post
    assert (
        submit(
            f"{STOCKS}/{uuid4()}/{operation}",
            headers=keyed(superuser_token_headers),
            json=body,
        ).status_code
        == 422
    )


@pytest.mark.parametrize("role", ["admin", "operator"])
def test_inventory_ledger_and_replay(
    client: TestClient,
    normal_user_token_headers: Headers,
    superuser_token_headers: Headers,
    role: str,
) -> None:
    headers = superuser_token_headers if role == "admin" else normal_user_token_headers
    pid = create_product(client, headers)["id"]
    actor_id = client.get(f"{settings.API_V1_STR}/users/me", headers=headers).json()[
        "id"
    ]
    path = f"{STOCKS}/{pid}"
    before = client.get(path, headers=headers).json()
    assert before["available_stock"] == before["low_stock_threshold"] == 0
    assert not before["low_stock"] and before["alert"] is None
    inbound = f"{path}/inbound"
    body = {"quantity": 7, "note": "收货"}
    assert client.post(inbound, headers=headers, json=body).status_code == 422
    first_key = keyed(headers)
    first = client.post(inbound, headers=first_key, json=body).json()
    log = first["inventory_log"]
    assert log["quantity_before"] == 0 and log["delta"] == log["quantity_after"] == 7
    assert log["kind"] == "inbound" and log["actor_id"] == actor_id
    assert log["operation_key"] == first_key["Idempotency-Key"]
    assert log["note"] == "收货" and first["stock_updated_at"] == log["created_at"]
    assert (
        client.post(inbound, headers=first_key, json={"quantity": 7}).status_code == 409
    )
    count = f"{path}/count"
    noop_key = keyed(headers)
    noop = client.post(count, headers=noop_key, json={"counted_stock": 7}).json()
    assert noop["inventory_log"] is None
    assert noop["stock_updated_at"] == first["stock_updated_at"]

    count_key = keyed(headers)
    adjusted = client.post(count, headers=count_key, json={"counted_stock": 3}).json()
    changed = adjusted["inventory_log"]
    assert changed["kind"] == "count_adjustment" and changed["delta"] == -4
    assert changed["quantity_before"] == 7 and changed["quantity_after"] == 3
    assert changed["actor_id"] == actor_id and changed["note"] is None
    assert (
        client.post(count, headers=count_key, json={"counted_stock": 3}).json()
        == adjusted
    )
    assert client.post(inbound, headers=first_key, json=body).json() == first
    assert (
        client.post(count, headers=noop_key, json={"counted_stock": 7}).json() == noop
    )
    assert client.get(path, headers=headers).json()["available_stock"] == 3
    filters = {"product_id": pid, "limit": 1}
    page = client.get(LOGS, headers=headers, params=filters).json()
    assert page == {"count": 2, "data": [changed]}
    assert client.get(LOGS, headers=headers, params={**filters, "skip": 1}).json()[
        "data"
    ] == [log]
    assert client.get(
        LOGS,
        headers=headers,
        params={
            **filters,
            "kind": "inbound",
            "from": log["created_at"],
            "to": changed["created_at"],
        },
    ).json() == {"count": 1, "data": [log]}
    assert (
        client.get(LOGS, headers=headers, params={"from": "2026-01-01"}).status_code
        == 422
    )


def test_concurrent_inbound_only_once(
    client: TestClient, normal_user_token_headers: Headers
) -> None:
    headers = normal_user_token_headers
    pid = create_product(client, headers)["id"]
    path = f"{STOCKS}/{pid}/inbound"
    request_headers = keyed(headers)
    barrier = Barrier(2, timeout=10)

    def submit() -> Response:
        barrier.wait()
        return client.post(path, headers=request_headers, json={"quantity": 10})

    with ThreadPoolExecutor(max_workers=2) as pool:
        a, b = [pool.submit(submit) for _ in range(2)]
        first, second = a.result(), b.result()
    assert (
        first.status_code == second.status_code == 200 and first.json() == second.json()
    )
    assert (
        client.get(LOGS, headers=headers, params={"product_id": pid}).json()["count"]
        == 1
    )
    assert (
        client.get(f"{STOCKS}/{pid}", headers=headers).json()["available_stock"] == 10
    )


def test_threshold_and_alert_lifecycle(
    client: TestClient,
    normal_user_token_headers: Headers,
    superuser_token_headers: Headers,
) -> None:
    admin, operator = superuser_token_headers, normal_user_token_headers
    pid = create_product(client, operator)["id"]
    path = f"{STOCKS}/{pid}"
    threshold = f"{path}/threshold"
    params = {"product_id": pid}
    assert (
        client.patch(threshold, headers=operator, json={"threshold": 4}).status_code
        == 403
    )
    client.post(
        f"{path}/inbound", headers=keyed(admin), json={"quantity": 4}
    ).raise_for_status()
    boundary = client.patch(threshold, headers=admin, json={"threshold": 4}).json()
    assert boundary["low_stock"] is False and boundary["alert"] is None
    same = client.patch(threshold, headers=admin, json={"threshold": 4}).json()
    assert same == boundary

    low = client.post(
        f"{path}/count", headers=keyed(operator), json={"counted_stock": 3}
    ).json()
    alert = low["alert"]
    assert low["low_stock"] is True and alert["status"] == "open"
    assert alert["threshold"] == 4 and alert["stock_at_trigger"] == 3
    assert (
        client.get(
            STOCKS, headers=operator, params={**params, "low_stock": True}
        ).json()["data"][0]["alert"]
        == alert
    )
    assert (
        client.get(STOCKS, headers=admin, params={**params, "low_stock": False}).json()[
            "count"
        ]
        == 0
    )
    ack = f"{ALERTS}/{alert['id']}/acknowledge"
    assert (
        client.post(ack, headers=admin, json={"status": "resolved"}).status_code == 422
    )
    acknowledged = client.post(ack, headers=operator).json()
    assert acknowledged["status"] == "acknowledged" and acknowledged["acknowledged_at"]
    assert (
        acknowledged["acknowledged_by"]
        == client.get(f"{settings.API_V1_STR}/users/me", headers=operator).json()["id"]
    )
    assert client.post(ack, headers=admin).json() == acknowledged
    still_low = client.patch(threshold, headers=admin, json={"threshold": 5}).json()
    assert still_low["alert"] == acknowledged
    assert client.get(ALERTS, headers=admin, params=params).json() == {
        "count": 1,
        "data": [acknowledged],
    }

    restored = client.post(
        f"{path}/inbound", headers=keyed(operator), json={"quantity": 2}
    ).json()
    assert restored["alert"] is None and restored["low_stock"] is False
    assert client.post(ack, headers=operator).status_code == 409
    again = client.patch(threshold, headers=admin, json={"threshold": 6}).json()
    assert again["alert"]["id"] != alert["id"] and again["alert"]["status"] == "open"
    history = client.get(
        ALERTS,
        headers=operator,
        params={
            **params,
            "status": "resolved",
            "from": alert["triggered_at"],
            "to": again["alert"]["triggered_at"],
        },
    ).json()
    assert history["count"] == 1
    previous = history["data"][0]
    assert previous["id"] == alert["id"] and previous["resolved_at"]
    assert previous["acknowledged_at"] == acknowledged["acknowledged_at"]
    disabled = client.patch(threshold, headers=admin, json={"threshold": 0}).json()
    assert disabled["alert"] is None and not disabled["low_stock"]
    assert client.get(
        ALERTS, headers=operator, params={**params, "status": "resolved", "skip": 2}
    ).json() == {"data": [], "count": 2}


def test_delete_without_orders_keeps_product_reference(
    client: TestClient, superuser_token_headers: Headers
) -> None:
    headers = superuser_token_headers
    pid = create_product(client, headers)["id"]
    path = f"{STOCKS}/{pid}"
    client.post(
        f"{path}/inbound", headers=keyed(headers), json={"quantity": 1}
    ).raise_for_status()
    client.patch(
        f"{path}/threshold", headers=headers, json={"threshold": 2}
    ).raise_for_status()
    assert client.delete(PRODUCTS + pid, headers=headers).status_code == 200
    assert client.get(path, headers=headers).status_code == 404
    for endpoint in (LOGS, ALERTS):
        (row,) = client.get(
            endpoint, headers=headers, params={"product_id": pid}
        ).json()["data"]
        assert row["product_id"] is None and row["product_ref"] == pid
        if endpoint == ALERTS:
            assert row["status"] == "resolved"
