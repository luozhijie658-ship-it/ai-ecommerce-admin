"""JWT-protected task management and independent signed client endpoints."""

from datetime import datetime
from typing import Annotated, Any, Literal, Self
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import AwareDatetime, BaseModel, Field, model_validator
from sqlmodel import col, select

from app import rpa, rpa_auth, rpa_reports
from app.api.automation import (
    NO_INPUT,
    PageParams,
    paginate,
    require_empty_body,
    require_no_query,
)
from app.api.deps import CurrentUser, SessionDep, get_current_user
from app.models import RpaExecutionLog, RpaTask

router = APIRouter(prefix="/rpa", tags=["rpa"])
management = APIRouter(prefix="/tasks", dependencies=[Depends(get_current_user)])


class Page[T](BaseModel):
    data: list[T]
    count: int


class TaskFilters(PageParams):
    scenario: rpa.Scenario | None = None
    provider: rpa.Provider | None = None
    status: rpa.TaskStatus | None = None
    start: AwareDatetime | None = Field(default=None, alias="from")
    end: AwareDatetime | None = Field(default=None, alias="to")

    @model_validator(mode="after")
    def check_range(self) -> Self:
        if self.start and self.end and self.start >= self.end:
            raise ValueError("开始时间必须早于结束时间")
        return self


class Attempt(BaseModel, from_attributes=True):
    id: UUID
    task_id: UUID
    attempt_no: int
    provider: rpa.Provider
    status: rpa.TaskStatus
    executor_id: str | None
    device_id: str | None
    callback_id: UUID | None
    dispatched_at: datetime | None
    started_at: datetime | None
    finished_at: datetime | None
    duration_ms: int | None
    result: dict[str, Any] | None
    error_code: str | None
    error_detail: str | None
    export_file_path: str | None


class TaskDetail(rpa.Summary):
    payload: dict[str, Any]
    payload_hash: str
    requested_by: UUID | None
    queued_at: datetime | None
    last_heartbeat_at: datetime | None
    next_retry_at: datetime | None
    export_file_path: str | None
    current_attempt: Attempt


class Retry(BaseModel, extra="forbid"):
    failed_attempt_no: int = Field(strict=True, ge=1)


class Queued(BaseModel):
    task_id: UUID
    attempt_no: int
    status: Literal["queued"] = "queued"


class Pull(BaseModel, extra="forbid"):
    executor_id: rpa.Identifier
    device_id: rpa.Identifier | None = None
    limit: int = Field(default=1, strict=True, ge=1, le=100)


@management.post("", status_code=202, dependencies=[Depends(require_no_query)])
def create_task(
    session: SessionDep,
    current_user: CurrentUser,
    body: rpa.TaskCreate,
    idempotency_key: Annotated[UUID, Header(alias="Idempotency-Key")],
) -> rpa.Summary:
    task = rpa.submit(session, current_user.id, idempotency_key, body)
    response = rpa.Summary.model_validate(task)
    session.commit()
    return response


@management.get("", dependencies=[Depends(require_empty_body)])
def read_tasks(
    session: SessionDep, filters: Annotated[TaskFilters, Query()]
) -> Page[rpa.Summary]:
    query = select(RpaTask)
    if filters.provider is not None:
        query = query.where(RpaTask.provider == filters.provider)
    if filters.scenario is not None:
        query = query.where(RpaTask.scenario == filters.scenario)
    if filters.status is not None:
        query = query.where(RpaTask.status == filters.status)
    if filters.start is not None:
        query = query.where(col(RpaTask.created_at) >= filters.start)
    if filters.end is not None:
        query = query.where(col(RpaTask.created_at) < filters.end)
    rows, count = paginate(
        session,
        query.order_by(col(RpaTask.created_at).desc(), col(RpaTask.id).desc()),
        filters,
    )
    return Page(data=[rpa.Summary.model_validate(row) for row in rows], count=count)


@management.get("/{task_id}", dependencies=NO_INPUT)
def read_task(session: SessionDep, task_id: UUID) -> TaskDetail:
    row = session.exec(rpa.CURRENT.where(RpaTask.id == task_id)).one_or_none()
    if row is None:
        raise HTTPException(404, "RPA 任务不存在")
    task, log = row
    return TaskDetail.model_validate({**task.model_dump(), "current_attempt": log})


@management.get("/{task_id}/logs", dependencies=[Depends(require_empty_body)])
def read_logs(
    session: SessionDep, task_id: UUID, page: Annotated[PageParams, Query()]
) -> Page[Attempt]:
    if session.get(RpaTask, task_id) is None:
        raise HTTPException(404, "RPA 任务不存在")
    query = (
        select(RpaExecutionLog)
        .where(RpaExecutionLog.task_id == task_id)
        .order_by(col(RpaExecutionLog.attempt_no).desc())
    )
    rows, count = paginate(session, query, page)
    return Page(data=[Attempt.model_validate(row) for row in rows], count=count)


@management.post(
    "/{task_id}/retry", status_code=202, dependencies=[Depends(require_no_query)]
)
def retry_task(session: SessionDep, task_id: UUID, body: Retry) -> Queued:
    task = rpa.retry(session, task_id, body.failed_attempt_no)
    response = Queued(task_id=task.id, attempt_no=task.attempt_no)
    session.commit()
    return response


@management.get("/{task_id}/download", dependencies=NO_INPUT)
def download_task(session: SessionDep, task_id: UUID) -> StreamingResponse:
    task = session.get(RpaTask, task_id)
    if task is None:
        raise HTTPException(404, "RPA 任务不存在")
    if task.scenario != "report_export" or task.status != "succeeded":
        raise HTTPException(409, "当前任务没有可下载的报表")
    return rpa_reports.download_report(task)


@router.post(
    "/client/tasks/pull",
    dependencies=[Depends(rpa_auth.require_pull), Depends(require_no_query)],
)
def pull_tasks(session: SessionDep, body: Pull) -> Page[rpa.Dispatch]:
    jobs = rpa.claim(
        session,
        provider="yingdao",
        executor_id=body.executor_id,
        device_id=body.device_id,
        limit=body.limit,
    )
    session.commit()
    return Page(data=jobs, count=len(jobs))


@router.post(
    "/client/tasks/{task_id}/callback",
    dependencies=[Depends(rpa_auth.require_callback), Depends(require_no_query)],
)
def receive_callback(
    session: SessionDep, task_id: UUID, body: rpa.Callback
) -> rpa.Summary:
    # The signed request has already committed its nonce. Roll back the
    # callback and any file it produced together if the lease expires.
    with session.begin():
        return rpa.callback(session, task_id, body, provider="yingdao")


router.include_router(management)
router.include_router(rpa_auth.router)
