"""Request and pagination conventions shared by selection and comparison."""

from collections.abc import Sequence
from typing import Literal
from uuid import UUID

from fastapi import Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlmodel import Session, func, select
from sqlmodel.sql.expression import SelectOfScalar

Provider = Literal["mock", "real"]
Platform = Literal["taobao", "pinduoduo", "jd", "1688"]


class PageParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    skip: int = Field(default=0, ge=0)
    limit: int = Field(default=100, ge=1, le=100)


def paginate[T](
    session: Session, statement: SelectOfScalar[T], params: PageParams
) -> tuple[Sequence[T], int]:
    filtered = statement.order_by(None).subquery()
    count = session.exec(select(func.count()).select_from(filtered)).one()
    if params.skip >= count:
        return [], count
    page = session.exec(statement.offset(params.skip).limit(params.limit)).all()
    return page, count


class Queued(BaseModel):
    run_id: UUID
    status: Literal["queued"] = "queued"


async def require_empty_body(request: Request) -> None:
    if await request.body():
        raise HTTPException(status_code=422, detail="此操作不接受请求体")


async def require_no_query(request: Request) -> None:
    if request.query_params:
        raise HTTPException(status_code=422, detail="此操作不接受查询参数")


NO_INPUT = (Depends(require_empty_body), Depends(require_no_query))
