from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, field_validator

from app import dashboard
from app.api.automation import NO_INPUT, require_empty_body
from app.api.deps import SessionDep, get_current_user

router = APIRouter(
    prefix="/dashboard", tags=["dashboard"], dependencies=[Depends(get_current_user)]
)


class TrendParams(BaseModel, extra="forbid"):
    days: dashboard.Days = 7

    @field_validator("days", mode="before")
    @classmethod
    def parse_days(cls, value: object) -> object:
        # Literal integers need explicit conversion from query strings.
        return int(value) if isinstance(value, str) and value in ("7", "30") else value


@router.get("/summary", dependencies=NO_INPUT)
def read_summary(session: SessionDep) -> dashboard.Summary:
    return dashboard.summary(session)


@router.get("/order-trend", dependencies=[Depends(require_empty_body)])
def read_order_trend(
    session: SessionDep, filters: Annotated[TrendParams, Query()]
) -> dashboard.OrderTrend:
    return dashboard.order_trend(session, filters.days)
