"""Shared filters, snapshot and public projection for audit history and exports."""

import re
from collections.abc import Generator
from contextlib import contextmanager
from datetime import UTC, date, datetime, time, timedelta
from ipaddress import IPv4Address, IPv6Address
from typing import Annotated, Any, Self
from uuid import UUID

from pydantic import BaseModel, Field, JsonValue, field_validator, model_validator
from sqlalchemy import String, cast, func, or_
from sqlmodel import Session, col, select
from sqlmodel.sql.expression import SelectOfScalar

from app.api.automation import PageParams
from app.audit import ACTIONS, safe_detail
from app.models import AuditLog, UserRole

RESOURCES = frozenset(action.partition(".")[0] for action in ACTIONS)
Action = Annotated[
    str,
    Field(max_length=64, json_schema_extra={"enum": list[JsonValue](sorted(ACTIONS))}),
]
Resource = Annotated[
    str,
    Field(
        max_length=32, json_schema_extra={"enum": list[JsonValue](sorted(RESOURCES))}
    ),
]


class AuditLogFilters(BaseModel, extra="forbid"):
    action: Action | None = None
    resource_type: Resource | None = None
    actor_email: str | None = Field(default=None, max_length=255)
    start_date: date | None = None
    end_date: date | None = None
    keyword: str | None = Field(default=None, min_length=1, max_length=100)

    @field_validator("action", "resource_type", "actor_email", "keyword", mode="before")
    @classmethod
    def normalize_text(cls, value: str | None) -> str | None:
        if value is not None and "\x00" in value:
            raise ValueError("查询参数含非法字符")
        return (value or "").strip() or None

    @field_validator("start_date", "end_date", mode="before")
    @classmethod
    def require_date(cls, value: object) -> object:
        # Dates must not be coerced from Unix timestamps or midnight datetimes.
        if isinstance(value, str) and not re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value
        ):
            raise ValueError("日期格式应为 YYYY-MM-DD")
        return value

    @model_validator(mode="after")
    def validate_filters(self) -> Self:
        if self.action and self.action not in ACTIONS:
            raise ValueError("未知审计动作")
        if self.resource_type and self.resource_type not in RESOURCES:
            raise ValueError("未知资源类型")
        if self.end_date == date.max:
            raise ValueError("end_date 超出范围")
        if self.start_date and self.end_date and self.start_date > self.end_date:
            raise ValueError("start_date 不能晚于 end_date")
        return self


class AuditLogPage(AuditLogFilters, PageParams):
    @field_validator("skip", "limit", mode="before")
    @classmethod
    def require_integer(cls, value: object) -> object:
        if isinstance(value, str) and not re.fullmatch("[0-9]+", value):
            raise ValueError("分页参数必须为整数")
        return value


class AuditLogPublic(BaseModel, from_attributes=True):
    id: UUID
    actor_id: UUID | None
    actor_email: str | None
    actor_role: UserRole | None
    action: Action
    resource_type: Resource
    resource_id: UUID | None
    summary: str
    detail_json: dict[str, Any]
    ip_address: IPv4Address | IPv6Address | None
    created_at: datetime

    @model_validator(mode="after")
    def project(self) -> Self:
        self.detail_json = safe_detail(self.action, self.detail_json)
        self.created_at = self.created_at.astimezone(UTC)
        return self


class AuditLogsPublic(BaseModel):
    data: list[AuditLogPublic]
    count: int


@contextmanager
def snapshot(session: Session) -> Generator[None]:
    # End the authentication transaction before selecting a fresh read snapshot.
    session.rollback()
    with session.begin():
        session.connection().exec_driver_sql(
            "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"
        )
        yield


def audit_query(filters: AuditLogFilters) -> SelectOfScalar[AuditLog]:
    query = select(AuditLog)
    if filters.action:
        query = query.where(AuditLog.action == filters.action)
    if filters.resource_type:
        query = query.where(AuditLog.resource_type == filters.resource_type)
    if filters.actor_email:
        query = query.where(
            func.lower(col(AuditLog.actor_email)) == func.lower(filters.actor_email)
        )
    if filters.start_date:
        start = datetime.combine(filters.start_date, time.min, UTC)
        query = query.where(col(AuditLog.created_at) >= start)
    if filters.end_date:
        stop = datetime.combine(filters.end_date + timedelta(days=1), time.min, UTC)
        query = query.where(col(AuditLog.created_at) < stop)
    if filters.keyword:
        query = query.where(
            or_(
                col(AuditLog.summary).icontains(filters.keyword, autoescape=True),
                cast(col(AuditLog.resource_id), String).icontains(
                    filters.keyword, autoescape=True
                ),
            )
        )
    return query.order_by(col(AuditLog.created_at).desc(), col(AuditLog.id).desc())
