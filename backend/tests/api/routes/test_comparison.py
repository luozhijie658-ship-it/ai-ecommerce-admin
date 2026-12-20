from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta
from threading import Barrier
from typing import Any
from unittest.mock import Mock
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app import providers
from app.core.config import settings
from app.models import ComparisonRun, ComparisonTarget, PriceSnapshot
from app.worker import run_once
from tests.utils.products import approve_product, queue_entry
from tests.utils.utils import random_lower_string

PRODUCTS = f"{settings.API_V1_STR}/products/"
PRODUCT = {
    "category": "杯具",
    "source_platform": "1688",
    "cost_price": "12.50",
    "sale_price": "29.90",
}
TAOBAO = {"platform": "taobao", "external_sku": "tb-cup-1"}
JD = {"platform": "jd", "external_sku": "jd-cup-2"}


@dataclass
class ComparisonAPI:
    client: TestClient
    db: Session
    product_url: str
    admin: dict[str, str]
    operator: dict[str, str]

    @property
    def url(self) -> str:
        return f"{self.product_url}/comparison"

    def bind(self, target: dict[str, str]) -> str:
        r = self.client.post(f"{self.url}/targets", headers=self.admin, json=target)
        assert r.status_code == 200
        data = r.json()
        assert data["enabled"] and data["created_at"] == data["updated_at"]
        return str(data["id"])

    def queue(self, *, as_admin: bool = False) -> str:
        headers = self.admin if as_admin else self.operator
        r = self.client.post(f"{self.url}/refresh", headers=headers)
        assert r.status_code == 202
        assert r.json()["status"] == "queued"
        return str(r.json()["run_id"])

    def finish(self, run_id: str) -> dict[str, Any]:
        run_once(self.db.get_bind())
        r = self.client.get(f"{self.url}/runs/{run_id}", headers=self.admin)
        assert r.status_code == 200
        data = r.json()
        assert isinstance(data, dict)
        assert data["id"] == run_id and data["started_at"] and data["finished_at"]
        assert data["quoted_count"] + data["failed_count"] == data["target_count"]
        return data

    def summary(self) -> dict[str, Any]:
        r = self.client.get(f"{self.url}/", headers=self.operator)
        assert r.status_code == 200
        data = r.json()
        assert isinstance(data, dict)
        entry = queue_entry(
            self.client, self.operator, self.product_url.rsplit("/", 1)[-1]
        )
        assert entry["comparison"] == {
            key: value
            for key, value in data.items()
            if key not in ("quotes", "sale_price", "product_id")
        }
        return data

    def history(self, **params: str | int) -> dict[str, Any]:
        r = self.client.get(f"{self.url}/history", headers=self.operator, params=params)
        assert r.status_code == 200
        data = r.json()
        assert isinstance(data, dict)
        return data


@pytest.fixture
def api(
    client: TestClient,
    db: Session,
    superuser_token_headers: dict[str, str],
    normal_user_token_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> ComparisonAPI:
    monkeypatch.setattr(settings, "COMPARISON_PROVIDER", "mock")
    result = client.post(
        PRODUCTS,
        headers=normal_user_token_headers,
        json={**PRODUCT, "name": random_lower_string()},
    )
    assert result.status_code == 200
    return ComparisonAPI(
        client,
        db,
        PRODUCTS + result.json()["id"],
        superuser_token_headers,
        normal_user_token_headers,
    )


def assert_no_prices(summary: dict[str, Any]) -> None:
    assert not summary["low_price_alert"]
    for field in ("min_price", "max_price", "price_diff", "price_diff_pct"):
        assert summary[field] is None


def test_comparison_requires_login(client: TestClient) -> None:
    url = f"{PRODUCTS}{uuid4()}/comparison"
    for suffix in ("/", "/targets", f"/runs/{uuid4()}", "/history"):
        assert client.get(url + suffix).status_code == 401
    assert client.post(f"{url}/targets", json=TAOBAO).status_code == 401
    assert (
        client.patch(f"{url}/targets/{uuid4()}", json={"enabled": True}).status_code
        == 401
    )
    assert client.post(f"{url}/refresh").status_code == 401


def test_target_permissions_and_identity(api: ComparisonAPI) -> None:
    client, admin, operator = api.client, api.admin, api.operator
    targets = f"{api.url}/targets"
    assert client.post(f"{api.url}/refresh", headers=operator).status_code == 409
    assert client.post(targets, headers=operator, json=JD).status_code == 403
    binding = {"platform": "1688", "external_sku": " 00Ab "}
    target_url = f"{targets}/{api.bind(binding)}"
    disabled = {"enabled": False}
    assert client.patch(target_url, headers=operator, json=disabled).status_code == 403
    target = client.get(targets, headers=operator).json()["data"][0]
    assert target["external_sku"] == "00Ab" and target["enabled"]
    assert (
        client.patch(target_url, headers=admin, json={"enabled": True}).json() == target
    )
    assert client.patch(target_url, headers=admin, json=disabled).status_code == 200
    assert client.post(f"{api.url}/refresh", headers=admin).status_code == 409
    assert (
        client.post(
            targets, headers=admin, json={**binding, "external_sku": "00Ab"}
        ).status_code
        == 409
    )
    api.bind({**binding, "external_sku": "00ab"})
    api.bind({**binding, "platform": "pinduoduo"})
    page = client.get(
        targets, headers=operator, params={"platform": "1688", "enabled": False}
    ).json()
    assert page["count"] == 1 and page["data"][0]["id"] == target["id"]
    assert page["data"][0]["updated_at"] != target["updated_at"]
    assert client.get(targets, headers=admin, params={"skip": 3}).json() == {
        "data": [],
        "count": 3,
    }
    reenabled = client.patch(target_url, headers=admin, json={"enabled": True})
    assert reenabled.status_code == 200 and reenabled.json()["enabled"]


def test_invalid_writes(api: ComparisonAPI) -> None:
    client, admin = api.client, api.admin
    targets = f"{api.url}/targets"
    assert (
        client.post(targets + "?enabled=true", headers=admin, json=JD).status_code
        == 422
    )
    assert (
        client.post(f"{api.url}/refresh?provider=real", headers=admin).status_code
        == 422
    )
    assert client.get(f"{api.url}/?provider=real", headers=admin).status_code == 422
    assert (
        client.request(
            "GET", f"{api.url}/history", headers=admin, json={"price": "1.00"}
        ).status_code
        == 422
    )
    for change in (
        {"platform": "amazon"},
        {"external_sku": 1},
        {"external_sku": "  "},
        {"external_sku": "x" * 129},
        {"external_sku": "x\0y"},
        {"enabled": False},
        {"price": "1"},
        {"product_id": str(uuid4())},
    ):
        assert (
            client.post(targets, headers=admin, json={**JD, **change}).status_code
            == 422
        )
    target_url = f"{targets}/{api.bind(JD)}"
    for body in ({}, {"enabled": None}, {"enabled": "true"}, {"enabled": False, **JD}):
        assert client.patch(target_url, headers=admin, json=body).status_code == 422
    for body in ({"provider": "mock"}, {"price": "1.00"}, {"status": "queued"}):
        assert (
            client.post(f"{api.url}/refresh", headers=admin, json=body).status_code
            == 422
        )


@pytest.mark.parametrize(
    "params",
    [
        {"limit": 0},
        {"limit": 101},
        {"skip": -1},
        {"platform": "unknown"},
        {"state": "unknown"},
        {"provider": "self"},
        {"run_id": "invalid"},
        {"target_id": "bad"},
        {"from": "2026-12-20T00:00:00"},
        {"to": "123456"},
        {"from": "2026-12-20T00:00:00Z", "to": "2026-12-20T08:00:00+08:00"},
        {"from": "2026-12-20T00:00:00Z", "to": "2026-12-19T00:00:00Z"},
    ],
)
def test_invalid_parameters(api: ComparisonAPI, params: dict[str, str | int]) -> None:
    r = api.client.get(f"{api.url}/history", headers=api.admin, params=params)
    assert r.status_code == 422


def test_missing_or_foreign_resource(api: ComparisonAPI) -> None:
    client, admin = api.client, api.admin
    target = api.bind(JD)
    run_id = api.queue()
    api.finish(run_id)
    missing = f"{PRODUCTS}{uuid4()}/comparison"
    for suffix in ("/", "/targets", f"/runs/{run_id}", "/history"):
        assert client.get(missing + suffix, headers=admin).status_code == 404
    assert client.post(f"{missing}/refresh", headers=admin).status_code == 404
    assert client.post(f"{missing}/targets", headers=admin, json=JD).status_code == 404
    other = client.post(
        PRODUCTS, headers=admin, json={**PRODUCT, "name": random_lower_string()}
    ).json()
    url = f"{PRODUCTS}{other['id']}/comparison"
    assert client.get(f"{url}/runs/{run_id}", headers=admin).status_code == 404
    assert (
        client.patch(
            f"{url}/targets/{target}", headers=admin, json={"enabled": False}
        ).status_code
        == 404
    )
    assert client.post(f"{url}/targets", headers=admin, json=JD).status_code == 200
    assert client.get(f"{url}/history", headers=admin).json() == {
        "data": [],
        "count": 0,
    }


def test_concurrent_refresh_freezes_targets_and_sale_price(api: ComparisonAPI) -> None:
    target = api.bind(TAOBAO)
    empty = api.summary()
    assert_no_prices(empty)
    assert empty["quotes"] == [] and not empty["has_anomaly"]
    assert empty["run_id"] is empty["run_status"] is empty["refreshed_at"] is None
    ready = Barrier(2, timeout=10)
    client, admin = api.client, api.admin

    def submit(headers: dict[str, str]) -> int:
        ready.wait()
        return client.post(f"{api.url}/refresh", headers=headers).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(submit, [admin, api.operator])) == [202, 409]
    run_id = api.summary()["active_run_id"]
    queued = client.get(f"{api.url}/runs/{run_id}", headers=api.operator).json()
    assert queued["status"] == "queued" and queued["target_count"] == 1
    assert queued["started_at"] is queued["finished_at"] is queued["error"] is None
    assert client.post(f"{api.url}/targets", headers=admin, json=JD).status_code == 409
    assert (
        client.patch(
            f"{api.url}/targets/{target}", headers=admin, json={"enabled": False}
        ).status_code
        == 409
    )
    assert (
        client.put(
            api.product_url, headers=admin, json={"sale_price": "25.00"}
        ).status_code
        == 200
    )
    assert api.finish(run_id)["sale_price_at_run"] == "29.90"
    assert api.history()["data"][0]["sale_price_at_run"] == "29.90"
    summary = api.summary()
    assert summary["sale_price"] == "25.00" and summary["price_diff"] == "0.10"
    assert not summary["low_price_alert"]


def test_three_rounds_and_history(api: ComparisonAPI) -> None:
    tb = api.bind(TAOBAO)
    api.bind(JD)
    first_run = api.finish(api.queue())
    assert first_run["status"] == "succeeded" and first_run["quoted_count"] == 2
    operator_id = api.client.get(
        f"{settings.API_V1_STR}/users/me", headers=api.operator
    ).json()["id"]
    assert first_run["requested_by"] == operator_id
    first = api.summary()
    assert first["run_id"] == first_run["id"] and first["active_run_id"] is None
    assert first["refreshed_at"] == first_run["finished_at"]
    assert first["min_price"] == "24.90" and first["max_price"] == "32.00"
    assert first["price_diff"] == "5.00" and first["price_diff_pct"] == "20.08"
    assert first["low_price_alert"] and not first["has_anomaly"]
    second_id = api.queue(as_admin=True)
    assert api.summary() == {**first, "active_run_id": second_id}
    second_run = api.finish(second_id)
    assert second_run["status"] == "succeeded" and second_run["quoted_count"] == 2
    second = api.summary()
    assert second["min_price"] == second["max_price"] == "32.00"
    assert second["price_diff"] == "-2.10" and second["price_diff_pct"] == "-6.56"
    assert not second["low_price_alert"] and second["has_anomaly"]
    anomaly = next(q for q in second["quotes"] if q["target_id"] == tb)
    assert anomaly["state"] == "anomaly" and anomaly["price"] == "12.45"
    assert anomaly["reference_price"] == "24.90"
    api.finish(api.queue())
    third = api.summary()
    assert not third["has_anomaly"]
    assert (
        next(q["reference_price"] for q in third["quotes"] if q["target_id"] == tb)
        == "24.90"
    )
    page = api.history()
    assert page["count"] == len(page["data"]) == 6
    assert api.history(skip=1, limit=2) == {"data": page["data"][1:3], "count": 6}
    assert api.history(skip=6) == {"data": [], "count": 6}
    start = datetime.fromisoformat(anomaly["checked_at"])
    filters = {
        "target_id": tb,
        "platform": "taobao",
        "provider": "mock",
        "run_id": second_id,
        "state": "anomaly",
    }
    match = api.history(
        **filters,
        **{
            "from": start.isoformat(),
            "to": (start + timedelta(microseconds=1)).isoformat(),
        },
    )
    assert match["count"] == 1
    assert all(match["data"][0][k] == v for k, v in anomaly.items())
    assert api.history(**filters, to=start.isoformat())["count"] == 0
    assert api.history(**{**filters, "platform": "jd"})["count"] == 0
    assert (
        api.client.patch(
            f"{api.url}/targets/{tb}", headers=api.admin, json={"enabled": False}
        ).status_code
        == 200
    )
    assert api.summary()["min_price"] == "32.00"
    assert api.history(target_id=tb)["count"] == 3
    api.bind({"platform": "1688", "external_sku": "new"})
    assert len(api.summary()["quotes"]) == 1


@pytest.mark.parametrize(
    ("sale_price", "competitor", "percentage", "alert"),
    [
        ("110.00", "100.00", "10.00", True),
        ("1099.99", "1000.00", "10.00", False),
        ("100.00", "100.00", "0.00", False),
        ("0", "100.00", "-100.00", False),
        ("32.04", "32.00", "0.13", False),
        ("31.96", "32.00", "-0.13", False),
    ],
)
def test_thresholds_use_unrounded_values(
    api: ComparisonAPI,
    monkeypatch: pytest.MonkeyPatch,
    sale_price: str,
    competitor: str,
    percentage: str,
    alert: bool,
) -> None:
    monkeypatch.setitem(providers.MOCK_PRICES, ("jd", "jd-cup-2"), (competitor,))
    api.bind(JD)
    assert (
        api.client.put(
            api.product_url, headers=api.admin, json={"sale_price": sale_price}
        ).status_code
        == 200
    )
    api.finish(api.queue())
    summary = api.summary()
    assert summary["price_diff_pct"] == percentage
    assert summary["low_price_alert"] is alert


def test_all_anomalies_and_recovery(
    api: ComparisonAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(
        providers.MOCK_PRICES, ("jd", "jd-cup-2"), ("32.00", "48.00", "47.99")
    )
    api.bind(JD)
    api.bind(TAOBAO)
    api.finish(api.queue())
    run = api.finish(api.queue())
    assert run["quoted_count"] == 2 and run["status"] == "succeeded"
    summary = api.summary()
    assert_no_prices(summary)
    assert summary["has_anomaly"] and {q["state"] for q in summary["quotes"]} == {
        "anomaly"
    }
    api.finish(api.queue())
    latest = api.summary()
    assert latest["max_price"] == "47.99" and not latest["has_anomaly"]
    assert api.history(platform="jd")["data"][0]["reference_price"] == "32.00"


def test_partial_failure_then_all_failed(
    api: ComparisonAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    api.bind(TAOBAO)
    api.bind(JD)
    api.finish(api.queue())
    mock = Mock(
        side_effect=[
            TimeoutError("private upstream response"),
            {**JD, "currency": "CNY", "unit_price": "32.00"},
            {**TAOBAO, "currency": "CNY", "unit_price": "0.00"},
            {**JD, "currency": "CNY", "unit_price": "-1.00"},
        ]
    )
    monkeypatch.setattr(providers.MockProvider, "get_quote", mock)
    partial = api.finish(api.queue())
    assert partial["status"] == "partial" and partial["error"]
    assert partial["quoted_count"] == partial["failed_count"] == 1
    assert api.summary()["min_price"] == "32.00"
    failed = api.finish(api.queue())
    assert (
        failed["status"] == "failed" and failed["failed_count"] == 2 and failed["error"]
    )
    assert_no_prices(api.summary())
    failures = api.history(state="failed")
    assert failures["count"] == 3
    assert all(row["price"] is None and row["error"] for row in failures["data"])
    assert "private upstream response" not in str((partial, failed, failures))


def test_provider_isolation(
    api: ComparisonAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    api.bind(JD)
    first_id = api.queue()
    monkeypatch.setattr(settings, "COMPARISON_PROVIDER", "real")
    quote = Mock(return_value={**JD, "currency": "CNY", "unit_price": "1.00"})
    monkeypatch.setattr(providers.HttpProvider, "get_quote", quote)
    assert api.finish(first_id)["provider"] == "mock"
    quote.assert_not_called()
    assert api.summary()["quotes"] == []
    assert api.finish(api.queue())["provider"] == "real"
    real = api.summary()
    assert real["min_price"] == "1.00" and real["quotes"][0]["reference_price"] is None
    monkeypatch.setattr(settings, "COMPARISON_PROVIDER", "mock")
    assert api.summary()["min_price"] == "32.00"
    assert api.history()["count"] == 2
    assert api.history(provider="real")["count"] == 1


def test_product_lifecycle_and_cascade(api: ComparisonAPI) -> None:
    api.bind(JD)
    client, admin = api.client, api.admin
    for status in ("pending_review", "approved", "listed", "delisted"):
        if status == "approved":
            approve_product(client, admin, api.product_url.rsplit("/", 1)[-1])
        elif status != "pending_review":
            r = client.patch(
                f"{api.product_url}/status", headers=admin, json={"status": status}
            )
            assert r.status_code == 200
        original = client.get(api.product_url, headers=admin).json()
        assert original["status"] == status
        api.finish(api.queue(as_admin=status == "listed"))
        assert client.get(api.product_url, headers=admin).json() == original
        if status == "listed":
            assert client.delete(api.product_url, headers=admin).status_code == 409
    assert client.get(f"{api.url}/history", headers=admin).json()["count"] == 4
    assert client.delete(api.product_url, headers=admin).status_code == 200
    assert api.client.get(f"{api.url}/", headers=api.operator).status_code == 404
    product_id = UUID(api.product_url.rsplit("/", 1)[-1])
    for model in (ComparisonRun, ComparisonTarget, PriceSnapshot):
        assert (
            api.db.exec(select(model).where(model.product_id == product_id)).first()
            is None
        )
