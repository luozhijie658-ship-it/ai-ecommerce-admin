"""Frozen RPA tasks and the shared client/mock protocol.

The caller commits each operation before returning a receipt to the executor.
"""

import hashlib
import json
import re
from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import Annotated, Any, Literal, Self
from urllib.parse import parse_qsl, urlsplit
from uuid import UUID

from fastapi import HTTPException
from pydantic import (
    AfterValidator,
    AnyHttpUrl,
    AwareDatetime,
    BaseModel,
    Field,
    ValidationError,
    model_validator,
)
from sqlmodel import Session, col, func, or_, select

from app import rpa_reports
from app.api.automation import Platform
from app.audit import append_audit, context_for
from app.core.config import settings
from app.models import (
    ImageUrl,
    Price,
    Product,
    ProductCreate,
    ProductLabel,
    ProductName,
    ProductStatus,
    RpaCallback,
    RpaExecutionLog,
    RpaTask,
    RpaToken,
    get_datetime_utc,
)

type Clock = Callable[[], datetime]
Provider = Literal["mock", "yingdao"]
Scenario = Literal["listing_form", "report_export"]
TaskStatus = Literal["queued", "dispatched", "running", "succeeded", "failed"]
# Avoid persisting a token accidentally supplied instead of a device identifier.
_CREDENTIAL = re.compile(
    r"rpa_[A-Za-z0-9_-]{32,}|eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+"
)


def _identifier(value: str) -> str:
    if _CREDENTIAL.search(value):
        raise ValueError("执行器和设备标识不能包含凭证")
    return value


Identifier = Annotated[
    str,
    Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,127}$"),
    AfterValidator(_identifier),
]
Day = Annotated[str, Field(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")]


class ListingProduct(BaseModel, extra="forbid"):
    product_id: UUID
    product_version: int = Field(strict=True, ge=1)
    # Accept a full client snapshot. Only the server's copy is dispatched.
    name: ProductName | None = None
    category: ProductLabel | None = None
    image_url: ImageUrl | None = None
    sale_price: Price | None = None


class ListingPayload(BaseModel, extra="forbid"):
    schema_version: int = Field(strict=True, ge=1, le=1)
    platform: Platform
    products: list[ListingProduct] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def unique_products(self) -> Self:
        if len({item.product_id for item in self.products}) != len(self.products):
            raise ValueError("商品 ID 不能重复")
        return self


class ReportFilters(BaseModel, extra="forbid"):
    from_: Day | None = Field(default=None, alias="from")
    to: Day | None = None

    @model_validator(mode="after")
    def check_range(self) -> Self:
        start = date.fromisoformat(self.from_) if self.from_ else date.min
        end = date.fromisoformat(self.to) if self.to else date.max
        if start > end:
            raise ValueError("报表开始日期不得晚于结束日期")
        return self


class ReportPayload(BaseModel, extra="forbid"):
    report_type: Literal["sales"]
    format: Literal["csv", "xlsx"]
    filters: ReportFilters = Field(default_factory=ReportFilters)


class TaskCreate(BaseModel, extra="forbid"):
    scenario: Scenario
    provider: Provider | None = None
    max_retries: int = Field(default=2, strict=True, ge=0, le=10)
    payload: ListingPayload | ReportPayload

    @model_validator(mode="after")
    def check_scenario(self) -> Self:
        if (self.scenario == "listing_form") != isinstance(
            self.payload, ListingPayload
        ):
            raise ValueError("任务场景与载荷不匹配")
        return self


class Dispatch(BaseModel):
    task_id: UUID
    attempt_no: int
    scenario: str
    payload: dict[str, Any]
    lease_until: datetime
    callback_url: str


class ProductReceipt(BaseModel, extra="forbid"):
    product_id: UUID
    status: Literal["submitted", "succeeded"]


class Receipt(BaseModel, extra="forbid"):
    submitted_count: int | None = Field(default=None, strict=True, ge=0)
    products: list[ProductReceipt] | None = Field(
        default=None, min_length=1, max_length=100
    )
    row_count: int | None = Field(default=None, strict=True, ge=0)


class Callback(BaseModel, extra="forbid"):
    callback_id: UUID
    attempt_no: int = Field(strict=True, ge=1)
    status: Literal["running", "succeeded", "failed"]
    executor_id: Identifier | None = None
    device_id: Identifier | None = None
    result: Receipt | None = None
    error_code: str | None = Field(default=None, min_length=1, max_length=64)
    error_detail: str | None = Field(default=None, min_length=1, max_length=1000)
    started_at: AwareDatetime | None = None
    finished_at: AwareDatetime | None = None
    duration_ms: int | None = Field(default=None, strict=True, ge=0)
    export_file_path: str | None = Field(default=None, max_length=2048)

    @model_validator(mode="after")
    def check_fields(self) -> Self:
        if self.status == "failed":
            if not self.error_code or not self.error_detail:
                raise ValueError("失败回执必须提供错误码和原因")
        elif self.error_code is not None or self.error_detail is not None:
            raise ValueError("只有失败回执可提交错误信息")
        if self.status != "succeeded" and (
            self.result is not None or self.export_file_path is not None
        ):
            raise ValueError("只有成功回执可提交执行结果")
        if self.status == "running" and (
            self.executor_id is None
            or self.finished_at is not None
            or self.duration_ms is not None
        ):
            raise ValueError("运行回执需标明执行器且不得有结束时间或耗时")
        if self.started_at and self.finished_at and self.started_at > self.finished_at:
            raise ValueError("结束时间早于开始时间")
        return self


class Summary(BaseModel, from_attributes=True):
    id: UUID
    scenario: Scenario
    provider: Provider
    status: TaskStatus
    attempt_no: int
    max_retries: int
    created_at: datetime
    dispatched_at: datetime | None
    started_at: datetime | None
    finished_at: datetime | None
    lease_until: datetime | None
    duration_ms: int | None
    error_code: str | None
    error_detail: str | None
    result: dict[str, Any] | None
    download_url: str | None = None

    @model_validator(mode="after")
    def add_download_url(self) -> Self:
        if self.scenario == "report_export" and self.status == "succeeded":
            self.download_url = f"{settings.API_V1_STR}/rpa/tasks/{self.id}/download"
        return self


# Never store a client error verbatim, including unknown error codes.
ERRORS = {
    "RPA_EXECUTION_FAILED": "影刀执行失败，请核对任务后重试",
    "RPA_FORM_VALIDATION_FAILED": "填表字段校验失败",
    "RPA_PLATFORM_UNAVAILABLE": "目标平台暂时不可用",
    "RPA_CONFIG_MISSING": "影刀客户端地址或签名令牌未配置",
    "RPA_LEASE_TIMEOUT": "执行租约超时，请核对执行结果后重试",
    "RPA_WRITEBACK_FAILED": "执行结果保存失败，请核对执行结果后重试",
}


def _digest(value: dict[str, Any]) -> str:
    data = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(data.encode()).hexdigest()


def _serialize(session: Session, key: UUID) -> None:
    # Serialize absent-key checks across processes until the insert commits.
    session.exec(
        select(func.pg_advisory_xact_lock(int.from_bytes(key.bytes[-8:], signed=True)))
    ).one()


def _freeze_listing(session: Session, payload: ListingPayload) -> dict[str, Any]:
    versions = {item.product_id: item.product_version for item in payload.products}
    products = session.exec(
        select(Product)
        .where(col(Product.id).in_(list(versions)))
        .order_by(col(Product.id))
        .with_for_update()
        .execution_options(populate_existing=True)
    ).all()
    if len(products) != len(versions):
        raise HTTPException(404, "商品不存在")
    frozen = []
    for product in products:
        if (
            product.status != ProductStatus.APPROVED
            or product.version != versions[product.id]
        ):
            raise HTTPException(409, "商品未经审核或审批版本已变化")
        # Legacy approvals may predate the current product validation rules.
        try:
            snapshot = ProductCreate.model_validate(product)
        except ValidationError:
            raise HTTPException(
                409, "商品资料不符合填表要求，请修改后重新审核"
            ) from None
        if any(
            _CREDENTIAL.search(field)
            for field in (snapshot.name, snapshot.category, snapshot.image_url or "")
        ):
            raise HTTPException(409, "商品信息不得包含凭证")
        if snapshot.image_url:
            url = urlsplit(snapshot.image_url)
            if url.username is not None or any(
                key.lower()
                in {
                    "token",
                    "access_token",
                    "authorization",
                    "password",
                    "api_key",
                    "jwt",
                    "auth",
                    "x-amz-security-token",
                }
                for key, _ in parse_qsl(url.query)
            ):
                raise HTTPException(409, "商品图片地址不得包含凭证")
        frozen.append(
            {
                "product_id": str(product.id),
                "product_version": product.version,
                "name": snapshot.name,
                "category": snapshot.category,
                "image_url": snapshot.image_url,
                "sale_price": f"{snapshot.sale_price:.2f}",
            }
        )
    return {"schema_version": 1, "platform": payload.platform, "products": frozen}


def _audit_task(
    session: Session, task: RpaTask, action: str, previous: str | None = None
) -> None:
    facts: dict[str, object] = {
        "attempt_no": task.attempt_no,
        "provider": task.provider,
        "scenario": task.scenario,
        "to_status": task.status,
    }
    if previous is not None:
        facts["from_status"] = previous
    if task.status == "failed":
        # _finish resolves untrusted callback codes against ERRORS first.
        facts["error_code"] = task.error_code
    append_audit(session, context_for(session), action, task.id, facts)


def _enqueue(session: Session, task: RpaTask) -> None:
    session.add(
        RpaExecutionLog(
            task_id=task.id,
            attempt_no=task.attempt_no,
            status="queued",
            provider=task.provider,
        )
    )


def submit(session: Session, user_id: UUID, key: UUID, body: TaskCreate) -> RpaTask:
    digest = _digest(body.model_dump(mode="json", by_alias=True))
    _serialize(session, key)
    existing = session.exec(
        select(RpaTask).where(
            RpaTask.requested_by == user_id, RpaTask.idempotency_key == key
        )
    ).one_or_none()
    if existing is not None:
        if existing.request_hash != digest:
            raise HTTPException(409, "幂等键已用于其他 RPA 请求")
        return existing

    if settings.RPA_EXECUTOR == "yingdao" and body.provider == "mock":
        raise HTTPException(422, "影刀模式下不能指定模拟执行器")
    if isinstance(body.payload, ListingPayload):
        payload = _freeze_listing(session, body.payload)
    else:
        payload = body.payload.model_dump(mode="json", by_alias=True, exclude_none=True)
    now = get_datetime_utc()
    task = RpaTask(
        scenario=body.scenario,
        provider=body.provider or settings.RPA_EXECUTOR,
        payload=payload,
        payload_hash=_digest(payload),
        request_hash=digest,
        requested_by=user_id,
        idempotency_key=key,
        max_retries=body.max_retries,
        created_at=now,
        queued_at=now,
    )
    session.add(task)
    session.flush()
    _enqueue(session, task)
    _audit_task(session, task, "rpa_task.enqueue")
    return task


def retry(session: Session, task_id: UUID, failed_attempt_no: int) -> RpaTask:
    task = session.get(RpaTask, task_id, with_for_update=True, populate_existing=True)
    if task is None:
        raise HTTPException(404, "RPA 任务不存在")
    now = get_datetime_utc()
    if (
        task.status != "failed"
        or task.attempt_no != failed_attempt_no
        or task.attempt_no > task.max_retries
        or (task.lease_until is not None and task.lease_until > now)
    ):
        raise HTTPException(409, "当前尝试不可重试或已达到重试上限")
    task.status = "queued"
    task.attempt_no += 1
    task.queued_at = task.next_retry_at = max(now, task.finished_at or now)
    task.dispatched_at = task.started_at = task.finished_at = None
    task.last_heartbeat_at = task.lease_until = None
    task.error_code = task.error_detail = task.export_file_path = None
    task.result = None
    task.duration_ms = None
    _enqueue(session, task)
    _audit_task(session, task, "rpa_task.retry", "failed")
    return task


# Join the current attempt in the same statement so reads cannot mix attempts.
CURRENT = select(RpaTask, RpaExecutionLog).join(
    RpaExecutionLog,
    (col(RpaTask.id) == col(RpaExecutionLog.task_id))
    & (col(RpaTask.attempt_no) == col(RpaExecutionLog.attempt_no)),
)


def _yingdao_ready(session: Session, now: datetime) -> bool:
    url = settings.RPA_CLIENT_URL
    if not url:
        return False
    try:
        parsed = AnyHttpUrl(url)
    except ValidationError:
        return False
    if parsed.username is not None or parsed.password is not None:
        return False
    # The puller and the callback sender may hold separate scoped credentials.
    granted = session.exec(
        select(RpaToken.scopes)
        .where(
            col(RpaToken.active),
            or_(col(RpaToken.expires_at).is_(None), col(RpaToken.expires_at) > now),
        )
        .distinct()
    )
    return {"pull", "callback"}.issubset(
        scope for scopes in granted for scope in scopes
    )


def _queued(
    session: Session, provider: Provider, limit: int
) -> list[tuple[RpaTask, RpaExecutionLog]]:
    rows = session.exec(
        CURRENT.where(RpaTask.status == "queued", RpaTask.provider == provider)
        .order_by(col(RpaTask.queued_at), col(RpaTask.id))
        .limit(limit)
        .with_for_update(skip_locked=True)
        .execution_options(populate_existing=True)
    )
    return [(task, log) for task, log in rows]


def claim(
    session: Session,
    *,
    provider: Provider,
    executor_id: str,
    limit: int,
    device_id: str | None = None,
    clock: Clock = get_datetime_utc,
) -> list[Dispatch]:
    if provider == "yingdao" and not _yingdao_ready(session, clock()):
        raise HTTPException(409, ERRORS["RPA_CONFIG_MISSING"])
    result = []
    for task, log in _queued(session, provider, limit):
        now = max(clock(), task.queued_at or task.created_at)
        task.status = log.status = "dispatched"
        task.dispatched_at = log.dispatched_at = now
        task.lease_until = now + timedelta(seconds=settings.RPA_LEASE_SECONDS)
        task.next_retry_at = None
        log.executor_id, log.device_id = executor_id, device_id
        _audit_task(session, task, "rpa_task.dispatch", "queued")
        result.append(
            Dispatch(
                task_id=task.id,
                attempt_no=task.attempt_no,
                scenario=task.scenario,
                payload=task.payload,
                lease_until=task.lease_until,
                callback_url=f"{settings.API_V1_STR}/rpa/client/tasks/{task.id}/callback",
            )
        )
    return result


def _finish(
    session: Session,
    task: RpaTask,
    log: RpaExecutionLog,
    now: datetime,
    *,
    error: str | None = None,
    result: dict[str, Any] | None = None,
    path: str | None = None,
) -> None:
    assert task.started_at is not None
    finished = max(now, task.last_heartbeat_at or task.started_at)
    previous = task.status
    task.status = log.status = "failed" if error else "succeeded"
    task.finished_at = log.finished_at = finished
    task.duration_ms = log.duration_ms = (finished - task.started_at) // timedelta(
        milliseconds=1
    )
    task.lease_until = None
    task.result = log.result = result
    task.export_file_path = log.export_file_path = path
    if error:
        code = error if error in ERRORS else "RPA_EXECUTION_FAILED"
        task.error_code = log.error_code = code
        task.error_detail = log.error_detail = ERRORS[code]
    _audit_task(session, task, "rpa_task.finish", previous)


def recover(session: Session, now: datetime) -> int:
    expired = session.exec(
        CURRENT.where(
            col(RpaTask.status).in_(("dispatched", "running")),
            col(RpaTask.lease_until) <= now,
        ).with_for_update(skip_locked=True)
    )
    for task, log in expired:
        # Without a running receipt the lease itself is the observable duration.
        if task.started_at is None:
            task.started_at = log.started_at = task.dispatched_at
        _finish(session, task, log, now, error="RPA_LEASE_TIMEOUT")

    # An explicit Yingdao task can be queued even when the default is mock.
    if not _yingdao_ready(session, now):
        for task, log in _queued(session, "yingdao", 1):
            # Record a failed dispatch check. No external or mock call was made.
            checked_at = max(now, task.queued_at or task.created_at)
            task.dispatched_at = log.dispatched_at = checked_at
            task.started_at = log.started_at = checked_at
            task.next_retry_at = None
            _finish(session, task, log, checked_at, error="RPA_CONFIG_MISSING")
            return 1
    return 0


def _success(
    session: Session, task: RpaTask, log: RpaExecutionLog, body: Callback, clock: Clock
) -> None:
    result = body.result or Receipt()
    path = None
    if task.scenario == "listing_form":
        if body.export_file_path is not None or result.row_count is not None:
            raise HTTPException(422, "填表回执不能包含报表信息")
        expected = {p["product_id"] for p in task.payload["products"]}
        if result.products is None and result.submitted_count is None:
            raise HTTPException(422, "填表成功回执必须包含提交数量或逐商品结果")
        if result.products is not None and (
            len(result.products) != len(expected)
            or {str(p.product_id) for p in result.products} != expected
        ):
            raise HTTPException(422, "回执商品与任务不符")
        if result.submitted_count is not None and result.submitted_count != len(
            expected
        ):
            raise HTTPException(422, "提交数量与任务不符")
    else:
        if result.products is not None or result.submitted_count is not None:
            raise HTTPException(422, "报表回执不能包含填表结果")
        # Check the protocol field, then use an independent server-owned name.
        if not body.export_file_path or not body.export_file_path.endswith(
            "." + task.payload["format"]
        ):
            raise HTTPException(422, "报表回执须包含与任务格式一致的相对路径")
        rpa_reports.validate_path(body.export_file_path)
        try:
            path = rpa_reports.generate_report(session, task)
        except OSError, HTTPException:
            _finish(session, task, log, clock(), error="RPA_WRITEBACK_FAILED")
            return
    finished = clock()
    if task.lease_until is None or finished >= task.lease_until:
        raise HTTPException(409, "执行租约已过期")
    _finish(
        session,
        task,
        log,
        finished,
        result=result.model_dump(mode="json", exclude_none=True),
        path=path,
    )


def callback(
    session: Session,
    task_id: UUID,
    body: Callback,
    *,
    provider: Provider,
    clock: Clock = get_datetime_utc,
) -> Summary:
    digest = _digest(body.model_dump(mode="json"))
    _serialize(session, body.callback_id)
    previous = session.get(RpaCallback, body.callback_id)
    if previous is not None:
        if (
            previous.task_id != task_id
            or previous.request_hash != digest
            or previous.response.get("provider") != provider
        ):
            raise HTTPException(409, "回执 ID 已用于其他内容")
        return Summary.model_validate(previous.response)

    row = session.exec(
        CURRENT.where(RpaTask.id == task_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).one_or_none()
    if row is None:
        raise HTTPException(404, "RPA 任务不存在")
    task, log = row
    now = clock()
    if (
        task.provider != provider
        or task.attempt_no != body.attempt_no
        or task.lease_until is None
        or task.lease_until <= now
        or task.status != log.status
        or (body.executor_id and body.executor_id != log.executor_id)
        or (body.device_id and log.device_id and body.device_id != log.device_id)
    ):
        raise HTTPException(409, "任务派发、尝试序号或执行租约已失效")
    assert task.dispatched_at is not None
    now = max(now, task.last_heartbeat_at or task.started_at or task.dispatched_at)
    if body.status == "running":
        if task.status not in {"dispatched", "running"}:
            raise HTTPException(409, "只有已领取的任务可报告运行状态")
        previous_status = task.status
        task.status = log.status = "running"
        task.started_at = log.started_at = task.started_at or now
        task.last_heartbeat_at = now
        task.lease_until = now + timedelta(seconds=settings.RPA_LEASE_SECONDS)
        log.device_id = body.device_id or log.device_id
        if previous_status == "dispatched":
            _audit_task(session, task, "rpa_task.start", previous_status)
    else:
        if task.status != "running":
            raise HTTPException(409, "必须先回报运行状态")
        if body.status == "failed":
            _finish(session, task, log, now, error=body.error_code)
        else:
            _success(session, task, log, body, clock)
        log.callback_id = body.callback_id
    response = Summary.model_validate(task)
    session.add(
        RpaCallback(
            callback_id=body.callback_id,
            task_id=task.id,
            attempt_no=body.attempt_no,
            request_hash=digest,
            response=response.model_dump(mode="json"),
        )
    )
    return response
