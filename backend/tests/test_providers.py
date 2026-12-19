import asyncio
import secrets
from collections.abc import AsyncIterator
from decimal import Decimal
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from pydantic import SecretStr

from app import providers
from app.core.config import settings
from app.providers import ProviderError, fetch_hot, get_quote, validate_hot_item

QUOTE = {
    "platform": "jd",
    "external_sku": "00A",
    "currency": "CNY",
    "unit_price": "32.00",
}


@pytest.fixture
def upstream(monkeypatch: pytest.MonkeyPatch) -> Mock:
    client = AsyncMock(spec=httpx.AsyncClient)
    client.__aenter__.return_value = client
    monkeypatch.setattr(httpx, "AsyncClient", lambda: client)
    for module in ("SELECTION", "COMPARISON"):
        monkeypatch.setattr(
            settings, f"{module}_API_BASE_URL", f"https://{module.lower()}.test/v1/"
        )
        monkeypatch.setattr(
            settings, f"{module}_API_KEY", SecretStr(secrets.token_urlsafe())
        )
    get: AsyncMock = client.get
    return get


def test_request_deadline_cancels_slow_body(monkeypatch: pytest.MonkeyPatch) -> None:
    # Each chunk arrives well within the read timeout, but the body takes too long.
    cancelled = False

    class SlowBody(httpx.AsyncByteStream):
        async def __aiter__(self) -> AsyncIterator[bytes]:
            nonlocal cancelled
            try:
                for chunk in (b'{"data":', b"[", b"]", b"}"):
                    await asyncio.sleep(0.04)
                    yield chunk
            except asyncio.CancelledError:
                cancelled = True
                raise

    transport = httpx.MockTransport(lambda _: httpx.Response(200, stream=SlowBody()))
    client = httpx.AsyncClient(transport=transport)
    monkeypatch.setattr(httpx, "AsyncClient", lambda: client)
    monkeypatch.setattr(providers, "REQUEST_TIMEOUT", 0.1)
    monkeypatch.setattr(settings, "SELECTION_API_BASE_URL", "https://selection.test")
    monkeypatch.setattr(
        settings, "SELECTION_API_KEY", SecretStr(secrets.token_urlsafe())
    )
    with pytest.raises(ProviderError, match="请求数据源超时"):
        fetch_hot("real", None, 1)
    assert cancelled and client.is_closed


def test_offline_samples(monkeypatch: pytest.MonkeyPatch, upstream: Mock) -> None:
    cups = fetch_hot("mock", "杯具", 20)
    assert [validate_hot_item(row).external_id for row in cups] == ["cup-001", "jd-002"]
    assert fetch_hot("mock", "杯", 20) == []
    monkeypatch.setattr(
        providers, "HOT_ITEMS", ({"category": "碗"}, *providers.HOT_ITEMS)
    )
    assert fetch_hot("mock", "杯具", 1) == cups[:1]
    assert fetch_hot("mock", None, 1) == [{"category": "碗"}]
    assert [get_quote("mock", "taobao", "tb-cup-1", n) for n in range(1, 4)] == [
        Decimal("24.90"),
        Decimal("12.45"),
        Decimal("24.90"),
    ]
    for platform in ("taobao", "pinduoduo", "jd", "1688"):
        assert get_quote("mock", platform, "00A", 1) > 0
    upstream.assert_not_called()


def test_selection_http_parameters_and_mapping(upstream: Mock) -> None:
    row = dict(providers.HOT_ITEMS[0], source_platform=" 京东 ", external_id=" 00AB ")
    row["title"] = row.pop("name")
    upstream.return_value = httpx.Response(200, json={"data": [row, None]})
    first, invalid = fetch_hot("real", "杯具", 2)
    upstream.assert_called_once_with(
        httpx.URL("https://selection.test/v1/hot-products"),
        params={"category": "杯具", "limit": 2},
        headers={
            "Authorization": f"Bearer {settings.SELECTION_API_KEY.get_secret_value()}"
        },
        timeout=10.0,
        follow_redirects=False,
    )
    item = validate_hot_item(first)
    assert item.name == "白瓷马克杯"
    assert item.source_platform == "jd" and item.external_id == "00AB"
    with pytest.raises(ValueError):
        validate_hot_item(invalid)

    upstream.return_value = httpx.Response(200, json={"data": []})
    assert fetch_hot("real", None, 1) == []
    assert upstream.call_args.kwargs["params"] == {"limit": 1}


@pytest.mark.parametrize(
    ("alias", "platform"),
    [("TB", "taobao"), ("Pdd", "pinduoduo"), ("JD.com", "jd"), ("1688", "1688")],
)
def test_selection_blank_id_and_aliases(alias: str, platform: str) -> None:
    raw = dict(providers.HOT_ITEMS[0], source_platform=alias, external_id=" \n")
    item = validate_hot_item(raw)
    assert item.source_platform == platform and item.external_id is None


@pytest.mark.parametrize(
    "change",
    [
        {"external_id": "0" * 129},
        {"name": "bad\0value"},
        {"name": " "},
        {"category": "\ud800"},
        {"source_platform": "unsupported"},
        {"image_url": "file:///bad"},
        {"cost_price": None},
        {"sale_price": "1.000"},
        {"sale_price": "-0.01"},
        {"status": "approved"},
    ],
)
def test_invalid_item(change: dict[str, str | None]) -> None:
    with pytest.raises(ValueError):
        validate_hot_item({**providers.HOT_ITEMS[0], **change})


@pytest.mark.parametrize("field", ["cost_price", "sale_price"])
def test_missing_price_is_not_zero(field: str) -> None:
    raw = providers.HOT_ITEMS[0].copy()
    del raw[field]
    with pytest.raises(ValueError):
        validate_hot_item(raw)


@pytest.mark.parametrize("body", [[], {}, {"data": {}}, {"data": [1, 2]}])
def test_bad_envelope_or_excess_results(upstream: Mock, body: object) -> None:
    upstream.return_value = httpx.Response(200, json=body)
    with pytest.raises(ProviderError):
        fetch_hot("real", None, 1)


def test_quote_http_and_exact_numeric_scale(upstream: Mock) -> None:
    upstream.return_value = httpx.Response(200, json=QUOTE)
    assert get_quote("real", "jd", "00A", 1) == Decimal("32.00")
    upstream.assert_called_once_with(
        httpx.URL("https://comparison.test/v1/quote"),
        params={"platform": "jd", "external_sku": "00A"},
        headers={
            "Authorization": f"Bearer {settings.COMPARISON_API_KEY.get_secret_value()}"
        },
        timeout=10.0,
        follow_redirects=False,
    )
    upstream.return_value = httpx.Response(
        200,
        content=b'{"platform":"jd","external_sku":"00A","currency":"CNY","unit_price":32.000}',
    )
    with pytest.raises(ProviderError):
        get_quote("real", "jd", "00A", 1)


@pytest.mark.parametrize(
    "change",
    [
        {"platform": "taobao"},
        {"external_sku": "00a"},
        {"spec_changed": True},
        {"currency": "USD"},
        {"unit_price": None},
        {"unit_price": 0},
        {"unit_price": "-1"},
        {"unit_price": "NaN"},
        {"unit_price": "Infinity"},
        {"unit_price": "10000000000"},
        {"unit_price": "1.001"},
    ],
)
def test_invalid_quote(upstream: Mock, change: dict[str, object]) -> None:
    upstream.return_value = httpx.Response(200, json={**QUOTE, **change})
    with pytest.raises(ProviderError):
        get_quote("real", "jd", "00A", 1)


@pytest.mark.parametrize(
    "url",
    ["", "http://example.test", "https://invalid host", "https://example.test?q=x"],
)
def test_configuration_checked_before_sending(
    upstream: Mock, monkeypatch: pytest.MonkeyPatch, url: str
) -> None:
    monkeypatch.setattr(settings, "SELECTION_API_BASE_URL", url)
    monkeypatch.setattr(settings, "COMPARISON_API_KEY", SecretStr(""))
    with pytest.raises(ProviderError, match="配置"):
        fetch_hot("real", None, 20)
    with pytest.raises(ProviderError, match="配置"):
        get_quote("real", "jd", "00A", 1)
    upstream.assert_not_called()


@pytest.mark.parametrize("failure", ["timeout", "connection", "http", "invalid_json"])
def test_failure_is_sanitized_without_mock_fallback(
    upstream: Mock, caplog: pytest.LogCaptureFixture, failure: str
) -> None:
    secret = settings.SELECTION_API_KEY.get_secret_value()
    if failure == "timeout":
        upstream.side_effect = httpx.ReadTimeout(secret)
    elif failure == "connection":
        upstream.side_effect = httpx.ConnectError(secret)
    else:
        status = 403 if failure == "http" else 200
        upstream.return_value = httpx.Response(status, text=f"private: {secret}")
    with pytest.raises(ProviderError) as selection:
        fetch_hot("real", None, 20)
    with pytest.raises(ProviderError) as comparison:
        get_quote("real", "jd", "00A", 1)
    assert upstream.call_count == 2
    assert secret not in caplog.text + str(selection.value) + str(comparison.value)
