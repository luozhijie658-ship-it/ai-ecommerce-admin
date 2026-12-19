from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, StrictBool, StringConstraints, model_validator
from pydantic_core import MISSING
from sqlmodel import col, select

from app import selection
from app.api.automation import (
    NO_INPUT,
    PageParams,
    Provider,
    Queued,
    paginate,
    require_empty_body,
    require_no_query,
)
from app.api.deps import (
    CurrentAdmin,
    CurrentUser,
    SessionDep,
    get_current_active_admin,
    get_current_user,
)
from app.models import (
    ProductBase,
    ProductLabel,
    ProductPublic,
    SelectionCandidate,
    SelectionRun,
    SelectionTask,
)

router = APIRouter(
    prefix="/selection", tags=["selection"], dependencies=[Depends(get_current_user)]
)

TaskLabel = Annotated[ProductLabel, StringConstraints(pattern=r"^[^\x00]+$")]
FetchLimit = Annotated[int, Field(strict=True, ge=1, le=100)]
Interval = Annotated[int, Field(strict=True, ge=1, le=10080)]
Trigger = Literal["manual", "scheduled"]
RunStatus = Literal["queued", "running", "succeeded", "failed"]


class TaskCreate(BaseModel, extra="forbid"):
    name: TaskLabel
    provider: Provider = "mock"
    category: TaskLabel | None = None
    fetch_limit: FetchLimit = 20
    enabled: StrictBool = True
    interval_minutes: Interval | None = None


class TaskUpdate(BaseModel, extra="forbid"):
    name: TaskLabel | MISSING = MISSING
    provider: Provider | MISSING = MISSING
    category: TaskLabel | None = None
    fetch_limit: FetchLimit | MISSING = MISSING
    enabled: StrictBool | MISSING = MISSING
    interval_minutes: Interval | None = None

    @model_validator(mode="after")
    def check_changes(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("请至少提供一项任务配置")
        return self


class TaskPublic(BaseModel, from_attributes=True):
    id: UUID
    name: str
    provider: Provider
    category: str | None
    fetch_limit: int
    enabled: bool
    interval_minutes: int | None
    created_by: UUID | None
    created_at: datetime
    updated_at: datetime
    next_run_at: datetime | None


class SelectionRunPublic(BaseModel, from_attributes=True):
    id: UUID
    task_id: UUID
    requested_by: UUID | None
    trigger: Trigger
    scheduled_for: datetime | None
    provider: Provider
    category: str | None
    fetch_limit: int
    status: RunStatus
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    fetched_count: int
    inserted_count: int
    duplicate_count: int
    invalid_count: int
    error: str | None


class CandidatePublic(ProductBase):
    id: UUID
    first_run_id: UUID
    external_id: str | None
    created_at: datetime
    imported: bool
    imported_at: datetime | None
    imported_by: UUID | None
    product_id: UUID | None


class SelectionPage[T](BaseModel):
    data: list[T]
    count: int


class TaskFilters(PageParams):
    enabled: bool | None = None
    provider: Provider | None = None


class RunFilters(PageParams):
    task_id: UUID | None = None
    trigger: Trigger | None = None
    status: RunStatus | None = None


class CandidateFilters(PageParams):
    q: (
        Annotated[
            str,
            StringConstraints(
                strip_whitespace=True, max_length=255, pattern=r"^[^\x00]*$"
            ),
        ]
        | None
    ) = None
    category: TaskLabel | None = None
    source_platform: TaskLabel | None = None
    imported: bool | None = None
    task_id: UUID | None = None
    first_run_id: UUID | None = None


@router.get("/tasks/", dependencies=[Depends(require_empty_body)])
def read_tasks(
    session: SessionDep, filters: Annotated[TaskFilters, Query()]
) -> SelectionPage[TaskPublic]:
    query = select(SelectionTask)
    if filters.enabled is not None:
        query = query.where(col(SelectionTask.enabled) == filters.enabled)
    if filters.provider is not None:
        query = query.where(col(SelectionTask.provider) == filters.provider)
    query = query.order_by(
        col(SelectionTask.created_at).desc(), col(SelectionTask.id).desc()
    )
    tasks, count = paginate(session, query, filters)
    return SelectionPage(
        data=[TaskPublic.model_validate(t) for t in tasks], count=count
    )


@router.post("/tasks/", dependencies=[Depends(require_no_query)])
def create_task(
    session: SessionDep, current_user: CurrentAdmin, body: TaskCreate
) -> TaskPublic:
    task = selection.create_task(session, body, current_user.id)
    result = TaskPublic.model_validate(task)
    session.commit()
    return result


@router.patch(
    "/tasks/{task_id}",
    dependencies=[Depends(get_current_active_admin), Depends(require_no_query)],
)
def update_task(session: SessionDep, task_id: UUID, body: TaskUpdate) -> TaskPublic:
    task = selection.update_task(session, task_id, body)
    result = TaskPublic.model_validate(task)
    session.commit()
    return result


@router.post("/tasks/{task_id}/runs", status_code=202, dependencies=NO_INPUT)
def submit_run(session: SessionDep, current_user: CurrentUser, task_id: UUID) -> Queued:
    run = selection.submit_manual(session, task_id, current_user.id)
    result = Queued(run_id=run.id)
    session.commit()
    return result


@router.get("/runs/", dependencies=[Depends(require_empty_body)])
def read_runs(
    session: SessionDep, filters: Annotated[RunFilters, Query()]
) -> SelectionPage[SelectionRunPublic]:
    query = select(SelectionRun)
    if filters.task_id is not None:
        query = query.where(col(SelectionRun.task_id) == filters.task_id)
    if filters.trigger is not None:
        query = query.where(col(SelectionRun.trigger) == filters.trigger)
    if filters.status is not None:
        query = query.where(col(SelectionRun.status) == filters.status)
    query = query.order_by(
        col(SelectionRun.created_at).desc(), col(SelectionRun.id).desc()
    )
    runs, count = paginate(session, query, filters)
    return SelectionPage(
        data=[SelectionRunPublic.model_validate(r) for r in runs], count=count
    )


@router.get("/runs/{run_id}", dependencies=NO_INPUT)
def read_run(session: SessionDep, run_id: UUID) -> SelectionRunPublic:
    run = session.get(SelectionRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="选品执行记录不存在")
    return SelectionRunPublic.model_validate(run)


@router.get("/candidates/", dependencies=[Depends(require_empty_body)])
def read_candidates(
    session: SessionDep, filters: Annotated[CandidateFilters, Query()]
) -> SelectionPage[CandidatePublic]:
    query = select(SelectionCandidate)
    if filters.q:
        query = query.where(
            col(SelectionCandidate.name).icontains(filters.q, autoescape=True)
        )
    if filters.category is not None:
        query = query.where(col(SelectionCandidate.category) == filters.category)
    if filters.source_platform is not None:
        query = query.where(
            col(SelectionCandidate.source_platform) == filters.source_platform
        )
    if filters.first_run_id is not None:
        query = query.where(
            col(SelectionCandidate.first_run_id) == filters.first_run_id
        )
    if filters.task_id is not None:
        query = query.join(SelectionRun).where(
            col(SelectionRun.task_id) == filters.task_id
        )
    if filters.imported is not None:
        imported_at = col(SelectionCandidate.imported_at)
        query = query.where(
            imported_at.is_not(None) if filters.imported else imported_at.is_(None)
        )
    query = query.order_by(
        col(SelectionCandidate.created_at).desc(), col(SelectionCandidate.id).desc()
    )
    rows, count = paginate(session, query, filters)
    return SelectionPage(
        data=[
            CandidatePublic.model_validate(
                row, update={"imported": row.imported_at is not None}
            )
            for row in rows
        ],
        count=count,
    )


@router.post("/candidates/{candidate_id}/import", dependencies=NO_INPUT)
def import_candidate(
    session: SessionDep, current_user: CurrentUser, candidate_id: UUID
) -> ProductPublic:
    product = selection.import_candidate(session, candidate_id, current_user.id)
    result = ProductPublic.model_validate(product)
    session.commit()
    return result
