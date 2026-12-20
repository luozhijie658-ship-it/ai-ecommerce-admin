"""Publishing integrations used only by the listing worker."""

import asyncio
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from contextlib import closing
from dataclasses import dataclass
from enum import Enum
from inspect import iscoroutinefunction
from threading import Lock
from typing import Any, ClassVar, Protocol
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field, field_validator

from app.providers import HTTP_TIMEOUT


class PlatformRejected(Exception):
    """Only for confirmed rejections with no pending or completed publication."""


class AdapterUnavailable(Exception):
    """No configured publishing integration. No request was sent."""


class ListingResult(BaseModel):
    model_config = ConfigDict(
        extra="forbid", frozen=True, revalidate_instances="always"
    )

    external_product_id: str = Field(min_length=1, max_length=128)
    external_url: str = Field(max_length=2048)

    @field_validator("external_product_id")
    @classmethod
    def check_id(cls, value: str) -> str:
        if not value.strip() or not value.isprintable():
            raise ValueError("Invalid external product ID")
        return value

    @field_validator("external_url")
    @classmethod
    def check_url(cls, value: str) -> str:
        parts = urlsplit(value)
        if (
            parts.scheme != "https"
            or not parts.hostname
            or parts.username is not None
            or "\\" in value
            or not value.isprintable()
            or any(char.isspace() for char in value)
        ):
            raise ValueError("Expected an absolute public HTTPS URL")
        AnyHttpUrl(value)
        return value


class LookupStatus(Enum):
    ABSENT = "absent"  # Confirmed absent, including no requests in flight.
    UNKNOWN = "unknown"


# The offline platform has no external side effects. If this bounded receipt
# cache is lost, publishing the same SKU still resolves to the same product.
_receipts: OrderedDict[tuple[str, UUID], ListingResult] = OrderedDict()
_receipt_lock = Lock()


@dataclass(frozen=True)
class MockAdapter:
    platform: str
    attempt_no: int

    # Tests and local demonstrations can install deterministic outcomes keyed by
    # the immutable task id and attempt number. The default stays successful.
    failures: ClassVar[dict[tuple[UUID, int], Exception]] = {}
    lookups: ClassVar[dict[UUID, ListingResult | LookupStatus]] = {}

    def publish(
        self, payload: dict[str, Any], merchant_sku: UUID, idempotency_key: UUID
    ) -> ListingResult:
        failure = self.failures.get((idempotency_key, self.attempt_no))
        if failure is not None:
            raise failure
        key = (self.platform, idempotency_key)
        with _receipt_lock:
            if key not in _receipts:
                _receipts[key] = ListingResult(
                    external_product_id=f"mock-{self.platform}-{merchant_sku}",
                    external_url=f"https://mock.example.invalid/{self.platform}/{merchant_sku}",
                )
                if len(_receipts) > 1024:
                    _receipts.popitem(last=False)
            return _receipts[key]

    def lookup(self, idempotency_key: UUID) -> ListingResult | LookupStatus:
        configured = self.lookups.get(idempotency_key)
        if configured is not None:
            return configured
        with _receipt_lock:
            return _receipts.get((self.platform, idempotency_key), LookupStatus.ABSENT)


class RealAdapter(Protocol):
    """Use worker-side configuration and upsert by SKU with a stable request key."""

    async def publish(
        self, payload: dict[str, Any], merchant_sku: UUID, idempotency_key: UUID
    ) -> ListingResult: ...

    async def lookup(self, idempotency_key: UUID) -> ListingResult | LookupStatus: ...


# Register only authorized integrations supporting both operations. The factory
# validates credentials and configuration locally, before making any request.
REAL_ADAPTERS: dict[str, Callable[[], RealAdapter]] = {}


def _request[T](operation: Awaitable[T]) -> T:
    async def call() -> T:
        async with asyncio.timeout(HTTP_TIMEOUT):
            return await operation

    with closing(asyncio.new_event_loop()) as loop:
        return loop.run_until_complete(call())


@dataclass(frozen=True)
class RealClient:
    adapter: RealAdapter

    def publish(
        self, payload: dict[str, Any], merchant_sku: UUID, idempotency_key: UUID
    ) -> ListingResult:
        return _request(self.adapter.publish(payload, merchant_sku, idempotency_key))

    def lookup(self, idempotency_key: UUID) -> ListingResult | LookupStatus:
        return _request(self.adapter.lookup(idempotency_key))


def get_adapter(
    provider: str, platform: str, attempt_no: int
) -> MockAdapter | RealClient:
    if provider == "mock":
        return MockAdapter(platform, attempt_no)
    if provider == "real" and platform in REAL_ADAPTERS:
        adapter = REAL_ADAPTERS[platform]()
        # Check both methods before sending, including the first attempt.
        if iscoroutinefunction(adapter.publish) and iscoroutinefunction(adapter.lookup):
            return RealClient(adapter)
    raise AdapterUnavailable
