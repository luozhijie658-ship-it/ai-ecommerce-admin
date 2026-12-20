from typing import Any

from fastapi.testclient import TestClient

from app.core.config import settings

PRODUCTS = f"{settings.API_V1_STR}/products/"
QUEUE = f"{settings.API_V1_STR}/reviews/queue/"
PRODUCT = {
    "name": "白瓷马克杯",
    "category": "杯具",
    "source_platform": "1688",
    "cost_price": "12.50",
    "sale_price": "29.90",
}


def create_product(
    client: TestClient, headers: dict[str, str], **changes: Any
) -> dict[str, Any]:
    response = client.post(PRODUCTS, headers=headers, json={**PRODUCT, **changes})
    assert response.status_code == 200
    data = response.json()
    assert isinstance(data, dict)
    return data


def queue_entry(
    client: TestClient, headers: dict[str, str], product_id: str
) -> dict[str, Any]:
    response = client.get(QUEUE, headers=headers, params={"product_id": product_id})
    assert response.status_code == 200 and response.json()["count"] == 1
    entry = response.json()["data"][0]
    assert isinstance(entry, dict) and entry["product_id"] == product_id
    return entry


def approve_product(
    client: TestClient, headers: dict[str, str], product_id: str
) -> dict[str, Any]:
    entry = queue_entry(client, headers, product_id)
    response = client.post(
        f"{PRODUCTS}{product_id}/reviews/",
        headers=headers,
        json={
            "queue_id": entry["queue_id"],
            "expected_version": entry["product_version"],
            "decision": "approved",
        },
    )
    assert response.status_code == 200
    data = response.json()
    assert isinstance(data, dict) and data["status"] == "approved"
    return data


def create_approved(
    client: TestClient, headers: dict[str, str], **changes: Any
) -> dict[str, Any]:
    product = create_product(client, headers, **changes)
    approve_product(client, headers, product["id"])
    data = client.get(PRODUCTS + product["id"], headers=headers).json()
    assert isinstance(data, dict) and data["status"] == "approved"
    return data
