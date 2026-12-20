import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from threading import Barrier
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from app.core.config import settings
from app.models import Product, ProductStatus, get_datetime_utc
from tests.utils.products import PRODUCT, PRODUCTS, approve_product, queue_entry
from tests.utils.user import authentication_token_from_email
from tests.utils.utils import random_email, random_lower_string


@pytest.fixture
def product_url(client: TestClient, superuser_token_headers: dict[str, str]) -> str:
    response = client.post(PRODUCTS, headers=superuser_token_headers, json=PRODUCT)
    assert response.status_code == 200
    product_id = response.json()["id"]
    assert isinstance(product_id, str)
    return PRODUCTS + product_id


def test_products_require_login(client: TestClient) -> None:
    url = PRODUCTS + str(uuid.uuid4())
    assert client.get(PRODUCTS).status_code == 401
    assert client.post(PRODUCTS, json=PRODUCT).status_code == 401
    assert client.get(url).status_code == 401
    assert client.put(url, json=PRODUCT).status_code == 401
    assert client.patch(f"{url}/status", json={"status": "listed"}).status_code == 401
    assert client.delete(url).status_code == 401


def test_shared_product_lifecycle(
    client: TestClient,
    superuser_token_headers: dict[str, str],
    normal_user_token_headers: dict[str, str],
) -> None:
    admin, operator = superuser_token_headers, normal_user_token_headers
    name = random_lower_string()
    data = {
        **PRODUCT,
        "name": f" {name} ",
        "category": " 杯具 ",
        "source_platform": " 1688 ",
    }
    response = client.post(PRODUCTS, headers=operator, json=data)
    assert response.status_code == 200
    product = response.json()
    url = PRODUCTS + product["id"]
    assert uuid.UUID(product["id"])
    assert product["status"] == "pending_review"
    assert product["version"] == 1
    assert product["image_url"] is None
    assert product["created_at"] == product["updated_at"]
    assert datetime.fromisoformat(product["created_at"]).utcoffset() == timedelta(0)
    assert {key: product[key] for key in PRODUCT} == {**PRODUCT, "name": name}
    params = {"q": name, "status": "pending_review"}
    assert client.get(PRODUCTS, headers=admin, params=params).json() == {
        "data": [product],
        "count": 1,
    }

    status_url = f"{url}/status"
    denied = client.patch(status_url, headers=operator, json={"status": "approved"})
    assert denied.status_code == 403
    assert client.delete(url, headers=operator).status_code == 403
    assert client.get(url, headers=admin).json() == product

    for target in (
        "approved",
        "listed",
        "delisted",
        "pending_review",
        "approved",
        "listed",
        "delisted",
    ):
        if target == "approved":
            approve_product(client, admin, product["id"])
            response = client.get(url, headers=admin)
        elif target == "pending_review":
            assert (
                client.patch(
                    status_url, headers=operator, json={"status": "listed"}
                ).status_code
                == 409
            )
            response = client.post(
                f"{url}/submit-review",
                headers=operator,
                json={"expected_version": product["version"]},
            )
            assert response.status_code == 200
            response = client.get(url, headers=operator)
        else:
            response = client.patch(
                status_url, headers=operator, json={"status": target}
            )
        assert response.status_code == 200
        updated = response.json()
        assert updated["status"] == target
        assert updated["version"] == product["version"] + 1
        assert updated["created_at"] == product["created_at"]
        assert datetime.fromisoformat(updated["updated_at"]) > datetime.fromisoformat(
            product["updated_at"]
        )
        if target == "listed":
            for actor in (admin, operator):
                edit = client.put(url, headers=actor, json={"name": "new"})
                assert edit.status_code == 409
            assert client.delete(url, headers=admin).status_code == 409
        assert client.get(url, headers=admin).json() == updated
        assert client.get(url, headers=operator).json() == updated
        product = updated

    response = client.delete(url, headers=admin)
    assert response.status_code == 200
    assert response.json()["message"]
    assert client.get(url, headers=operator).status_code == 404


def test_product_survives_creator_deletion(
    client: TestClient, db: Session, superuser_token_headers: dict[str, str]
) -> None:
    headers = authentication_token_from_email(
        client=client, db=db, email=random_email()
    )
    product = client.post(PRODUCTS, headers=headers, json=PRODUCT).json()
    response = client.delete(f"{settings.API_V1_STR}/users/me", headers=headers)
    assert response.status_code == 200
    url = PRODUCTS + product["id"]
    assert client.get(url, headers=superuser_token_headers).json() == product


@pytest.mark.parametrize(
    ("current", "allowed"),
    [
        ("pending_review", None),
        ("rejected", None),
        ("approved", "listed"),
        ("listed", "delisted"),
        ("delisted", None),
    ],
)
def test_admin_transition_matrix(
    client: TestClient,
    db: Session,
    superuser_token_headers: dict[str, str],
    current: str,
    allowed: str | None,
) -> None:
    product = Product.model_validate({**PRODUCT, "status": current})
    url = PRODUCTS + str(product.id)
    db.add(product)
    db.commit()
    headers = superuser_token_headers
    original = client.get(url, headers=headers).json()
    assert original["status"] == current
    for status in ProductStatus:
        if status != allowed:
            response = client.patch(
                f"{url}/status", headers=headers, json={"status": status}
            )
            assert response.status_code == 409
            assert client.get(url, headers=headers).json() == original
    if allowed:
        response = client.patch(
            f"{url}/status", headers=headers, json={"status": allowed}
        )
        assert response.status_code == 200
        assert response.json()["status"] == allowed


@pytest.mark.parametrize(
    ("current", "change"),
    [
        ("approved", {"category": "茶具"}),
        ("approved", {"image_url": None}),
        ("approved", {"cost_price": "0.00"}),
        ("delisted", {"name": "新款"}),
        ("delisted", {"source_platform": "自营"}),
        ("delisted", {"sale_price": "9999999999.99"}),
    ],
)
def test_actual_edits_require_new_review(
    client: TestClient,
    product_url: str,
    superuser_token_headers: dict[str, str],
    normal_user_token_headers: dict[str, str],
    current: str,
    change: dict[str, str | None],
) -> None:
    admin, operator = superuser_token_headers, normal_user_token_headers
    status_url = f"{product_url}/status"
    image = {"image_url": "https://example.com/cup.png"}
    pending = client.put(product_url, headers=admin, json=image).json()
    assert pending["status"] == "pending_review"
    assert pending["image_url"] == image["image_url"]
    assert pending["updated_at"] != pending["created_at"]
    approve_product(client, admin, pending["id"])
    if current == "delisted":
        for target in ("listed", "delisted"):
            assert (
                client.patch(
                    status_url, headers=admin, json={"status": target}
                ).status_code
                == 200
            )
    before = client.get(product_url, headers=admin).json()
    assert before["status"] == current

    headers = operator if current == "approved" else admin
    same = {"name": f" {PRODUCT['name']} ", "cost_price": "12.5"}
    assert client.put(product_url, headers=headers, json=same).json() == before
    response = client.put(product_url, headers=headers, json=change)
    assert response.status_code == 200
    updated = response.json()
    assert updated["updated_at"] != before["updated_at"]
    assert updated == {
        **before,
        **change,
        "status": "pending_review",
        "version": before["version"] + 1,
        "updated_at": updated["updated_at"],
    }
    assert (
        queue_entry(client, headers, updated["id"])["product_version"]
        == updated["version"]
    )
    attempt = client.patch(status_url, headers=operator, json={"status": "listed"})
    assert attempt.status_code == 409
    assert client.get(product_url, headers=admin).json() == updated


def test_concurrent_listing_only_succeeds_once(
    client: TestClient,
    product_url: str,
    superuser_token_headers: dict[str, str],
    normal_user_token_headers: dict[str, str],
) -> None:
    url = f"{product_url}/status"
    approve_product(client, superuser_token_headers, product_url.rsplit("/", 1)[-1])
    ready = Barrier(2, timeout=10)

    def list_product(headers: dict[str, str]) -> tuple[int, dict[str, Any]]:
        ready.wait()
        response = client.patch(url, headers=headers, json={"status": "listed"})
        return response.status_code, response.json()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(
            pool.map(list_product, [superuser_token_headers, normal_user_token_headers])
        )
    assert sorted(code for code, _ in results) == [200, 409]
    saved = next(data for code, data in results if code == 200)
    assert saved["status"] == "listed"
    assert client.get(product_url, headers=normal_user_token_headers).json() == saved


def test_search_filters_and_pagination(
    client: TestClient, db: Session, normal_user_token_headers: dict[str, str]
) -> None:
    keyword = random_lower_string()
    values = {**PRODUCT, "name": f"前缀{keyword}%_Cup后缀", "status": "approved"}
    now = get_datetime_utc()
    # Force timestamp ties across the page boundary to exercise the UUID tiebreaker.
    matches = [
        Product.model_validate({**values, "created_at": now - timedelta(days=i % 2)})
        for i in range(101)
    ]
    ordered = sorted(matches, key=lambda p: (p.created_at, p.id), reverse=True)
    expected_ids = [str(p.id) for p in ordered]
    db.add_all(matches)
    for mismatch in (
        {"name": f"{keyword}x_Cup"},
        {"name": f"{keyword}%xCup"},
        {"category": "杯具套装"},
        {"source_platform": "16880"},
        {"status": "pending_review"},
    ):
        db.add(Product.model_validate({**values, **mismatch}))
    db.commit()
    params = {
        "q": f" {keyword.upper()}%_cup ",
        "category": " 杯具 ",
        "source_platform": " 1688 ",
        "status": "approved",
    }

    def search(**changes: str | int) -> dict[str, Any]:
        response = client.get(
            PRODUCTS, headers=normal_user_token_headers, params={**params, **changes}
        )
        assert response.status_code == 200
        result = response.json()
        assert isinstance(result, dict)
        return result

    first, second = search(), search(skip=100, limit=1)
    assert first["count"] == second["count"] == 101
    assert len(first["data"]) == 100
    assert [p["id"] for p in first["data"] + second["data"]] == expected_ids
    assert search(skip=101) == {"data": [], "count": 101}
    assert search(q=random_lower_string()) == {"data": [], "count": 0}
    assert search(limit=1) == {"data": first["data"][:1], "count": 101}
    without_q = {key: value for key, value in params.items() if key != "q"}
    unfiltered = client.get(
        PRODUCTS, headers=normal_user_token_headers, params=without_q
    )
    assert search(q="   ") == unfiltered.json()


@pytest.mark.parametrize(
    "invalid",
    [
        {"name": "   "},
        {"name": "a" * 256},
        {"category": ""},
        {"category": "a" * 101},
        {"source_platform": "  "},
        {"source_platform": "a" * 101},
        {"image_url": "ftp://example.com/image.jpg"},
        {"image_url": "/image.jpg"},
        {"image_url": "https://example.com/" + "a" * 2048},
        {"cost_price": "-0.01"},
        {"sale_price": "10000000000"},
        {"sale_price": "0.001"},
        {"cost_price": "1.230"},
        {"cost_price": "NaN"},
        {"sale_price": "Infinity"},
        {"id": str(uuid.UUID(int=0))},
        {"status": "approved"},
        {"version": "1"},
        {"created_at": "2025-01-01T00:00:00Z"},
        {"updated_at": "2025-01-01T00:00:00Z"},
    ],
)
def test_reject_invalid_product_fields(
    client: TestClient,
    product_url: str,
    superuser_token_headers: dict[str, str],
    invalid: dict[str, str],
) -> None:
    headers = superuser_token_headers
    original = client.get(product_url, headers=headers).json()
    create = client.post(PRODUCTS, headers=headers, json={**PRODUCT, **invalid})
    assert create.status_code == 422
    assert client.put(product_url, headers=headers, json=invalid).status_code == 422
    assert client.get(product_url, headers=headers).json() == original


def test_required_product_fields(
    client: TestClient, product_url: str, normal_user_token_headers: dict[str, str]
) -> None:
    headers = normal_user_token_headers
    for key in PRODUCT:
        data = PRODUCT.copy()
        del data[key]
        assert client.post(PRODUCTS, headers=headers, json=data).status_code == 422
        assert (
            client.put(product_url, headers=headers, json={key: None}).status_code
            == 422
        )
    assert client.put(product_url, headers=headers, json={}).status_code == 422
    for body in ({}, {"status": "unknown"}, {"status": "listed", "name": "new"}):
        response = client.patch(f"{product_url}/status", headers=headers, json=body)
        assert response.status_code == 422


@pytest.mark.parametrize(
    "params",
    [
        {"limit": 0},
        {"limit": 101},
        {"skip": -1},
        {"q": "q" * 256},
        {"category": "a" * 101},
        {"source_platform": "a" * 101},
        {"status": "unknown"},
    ],
)
def test_invalid_product_filters(
    client: TestClient,
    normal_user_token_headers: dict[str, str],
    params: dict[str, str | int],
) -> None:
    response = client.get(PRODUCTS, headers=normal_user_token_headers, params=params)
    assert response.status_code == 422


def test_unknown_product(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    headers = superuser_token_headers
    for product_id, error in ((str(uuid.uuid4()), 404), ("invalid", 422)):
        url = PRODUCTS + product_id
        assert client.get(url, headers=headers).status_code == error
        assert client.put(url, headers=headers, json=PRODUCT).status_code == error
        response = client.patch(
            f"{url}/status", headers=headers, json={"status": "approved"}
        )
        assert response.status_code == error
        assert client.delete(url, headers=headers).status_code == error
