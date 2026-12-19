"""Offline samples and server-configured HTTP sources for the automation worker."""

import asyncio
from contextlib import closing
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Annotated

import httpx
from pydantic import (
    BaseModel,
    ConfigDict,
    SecretStr,
    StrictBool,
    StringConstraints,
    field_validator,
)

from app.core.config import settings
from app.models import Price, ProductCreate

HTTP_TIMEOUT = 10.0
# Leave 100 ms of the overall budget for timer scheduling and connection cleanup.
REQUEST_TIMEOUT = HTTP_TIMEOUT - 0.1


class ProviderError(Exception):
    """Safe to show in a run log or snapshot. Never include upstream text."""


class HotItem(ProductCreate):
    external_id: Annotated[str, StringConstraints(max_length=128)] | None = None

    @field_validator("external_id", mode="before")
    @classmethod
    def strip_external_id(cls, value: object) -> object:
        return (value.strip() or None) if isinstance(value, str) else value

    @field_validator("source_platform")
    @classmethod
    def normalize_platform(cls, value: str) -> str:
        match value.casefold():
            case "taobao" | "tb" | "淘宝" | "taobao.com":
                return "taobao"
            case "pinduoduo" | "pdd" | "拼多多":
                return "pinduoduo"
            case "jd" | "京东" | "jd.com" | "jingdong":
                return "jd"
            case "1688" | "1688.com" | "阿里巴巴" | "alibaba":
                return "1688"
            case _:
                raise ValueError("不支持的选品平台")


def validate_hot_item(raw: object) -> HotItem:
    # Validate independently so one bad row cannot discard an otherwise valid batch.
    if isinstance(raw, HotItem):
        raw = raw.model_dump()
    if not isinstance(raw, dict):
        raise ValueError("无效的商品格式")
    for value in raw.values():
        if isinstance(value, str) and b"\0" in value.encode("utf-8"):
            raise ValueError("商品字段包含空字符")
    if "title" in raw and "name" not in raw:
        raw = raw.copy()
        raw["name"] = raw.pop("title")
    return HotItem.model_validate(raw)


class Quote(BaseModel):
    model_config = ConfigDict(extra="forbid")

    platform: str
    external_sku: str
    currency: str
    unit_price: Price
    spec_changed: StrictBool = False


HOT_ITEMS = (
    {
        "source_platform": "1688",
        "external_id": "cup-001",
        "name": "白瓷马克杯",
        "category": "杯具",
        "image_url": None,
        "cost_price": "12.50",
        "sale_price": "29.90",
    },
    {
        "source_platform": "jd",
        "external_id": "jd-002",
        "name": " 白瓷马克杯 ",
        "category": "杯具",
        "image_url": None,
        "cost_price": "13.00",
        "sale_price": "30.00",
    },
)

# Named examples take precedence over the per-platform demo series for other SKUs.
MOCK_PRICES = {
    ("taobao", "tb-cup-1"): ("24.90", "12.45", "24.90"),
    ("jd", "jd-cup-2"): ("32.00",),
}
PLATFORM_PRICES = {
    "taobao": ("24.90", "25.00"),
    "jd": ("32.00", "31.90"),
    "pinduoduo": ("23.50", "22.90"),
    "1688": ("18.00", "18.50"),
}


@dataclass(frozen=True)
class MockProvider:
    round_number: int = 1

    def fetch_hot(self, category: str | None, limit: int) -> list[object]:
        matches: list[object] = [
            row.copy()
            for row in HOT_ITEMS
            if category is None or row["category"] == category
        ]
        return matches[:limit]

    def get_quote(self, platform: str, external_sku: str) -> object:
        prices = MOCK_PRICES.get((platform, external_sku)) or PLATFORM_PRICES.get(
            platform
        )
        if not prices:
            raise ProviderError("该平台没有模拟报价")
        return {
            "platform": platform,
            "external_sku": external_sku,
            "currency": "CNY",
            "unit_price": prices[(self.round_number - 1) % len(prices)],
        }


async def _get(
    url: httpx.URL, token: str, params: dict[str, str | int]
) -> httpx.Response:
    # HTTPX resets its timeout for each operation, including each body read.
    async with asyncio.timeout(REQUEST_TIMEOUT), httpx.AsyncClient() as client:
        return await client.get(
            url,
            params=params,
            headers={"Authorization": f"Bearer {token}"},
            timeout=HTTP_TIMEOUT,
            follow_redirects=False,
        )


def _request(
    base: str, key: SecretStr, endpoint: str, params: dict[str, str | int]
) -> object:
    token = key.get_secret_value().strip()
    try:
        url = httpx.URL(base.strip())
        if (
            not token
            or url.scheme != "https"
            or not url.host
            or "%" in url.host
            or "\\" in url.host
            or (url.port is not None and not 1 <= url.port <= 65535)
            or url.userinfo
            or url.query
            or url.fragment
        ):
            raise ProviderError("请检查数据源 HTTPS 地址及凭证配置")
        url = url.copy_with(path=f"{url.path.rstrip('/')}/{endpoint}")
        # Unlike asyncio.run(), loop.close() won't wait for a stalled DNS lookup
        # in the default executor after the request has been cancelled.
        with closing(asyncio.new_event_loop()) as loop:
            response = loop.run_until_complete(_get(url, token, params))
    except httpx.InvalidURL, UnicodeError:
        raise ProviderError("数据源配置无效") from None
    except TimeoutError, httpx.TimeoutException:
        raise ProviderError("请求数据源超时，请稍后重试") from None
    except httpx.HTTPError:
        raise ProviderError("无法访问数据源，请检查网络或配置") from None

    if not response.is_success:
        raise ProviderError(f"数据源请求失败（HTTP {response.status_code}）")
    try:
        # Keep the exact scale even for numeric JSON amounts such as 1.000.
        return response.json(parse_float=Decimal)
    except InvalidOperation, ValueError, RecursionError:
        raise ProviderError("数据源响应不是有效 JSON") from None


class HttpProvider:
    def fetch_hot(self, category: str | None, limit: int) -> list[object]:
        params: dict[str, str | int] = {"limit": limit}
        if category is not None:
            params["category"] = category
        body = _request(
            settings.SELECTION_API_BASE_URL,
            settings.SELECTION_API_KEY,
            "hot-products",
            params,
        )
        rows = body.get("data") if isinstance(body, dict) else None
        if not isinstance(rows, list):
            raise ProviderError("选品响应缺少 data 数组")
        if len(rows) > limit:
            raise ProviderError("选品返回条数超出抓取上限")
        return rows

    def get_quote(self, platform: str, external_sku: str) -> object:
        return _request(
            settings.COMPARISON_API_BASE_URL,
            settings.COMPARISON_API_KEY,
            "quote",
            {"platform": platform, "external_sku": external_sku},
        )


def _provider(provider: str, round_number: int = 1) -> MockProvider | HttpProvider:
    if provider == "real":
        return HttpProvider()
    if provider == "mock":
        return MockProvider(round_number)
    raise ProviderError("不支持的数据源")


def fetch_hot(provider: str, category: str | None, limit: int) -> list[object]:
    return _provider(provider).fetch_hot(category, limit)


def get_quote(
    provider: str, platform: str, external_sku: str, round_number: int
) -> Decimal:
    raw = _provider(provider, round_number).get_quote(platform, external_sku)
    try:
        quote = Quote.model_validate(raw)
    except ValueError:
        raise ProviderError("请检查报价格式及单件价精度") from None
    if quote.platform != platform or quote.external_sku != external_sku:
        raise ProviderError("返回的平台或 SKU 与目标不符")
    if quote.spec_changed:
        raise ProviderError("商品规格已变更，请重新核对目标")
    if quote.currency != "CNY":
        raise ProviderError("报价币种与结算币种不符")
    if quote.unit_price <= 0:
        raise ProviderError("单件价必须大于零")
    return quote.unit_price
