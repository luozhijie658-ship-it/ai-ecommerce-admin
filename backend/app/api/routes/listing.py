from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, Field, field_validator
from sqlmodel import and_, col, func, select

from app import listing
from app.api.automation import (
    NO_INPUT,
    PageParams,
    Platform,
    Provider,
    paginate,
    require_empty_body,
    require_no_query,
)
from app.api.deps import CurrentUser, SessionDep, get_current_user
from app.models import ListingAttempt, ListingTask

router = APIRouter(
    prefix="/listing/tasks", tags=["listing"], dependencies=[Depends(get_current_user)]
)
ListingStatus = Literal["queued", "running", "succeeded", "failed"]


class ListingCreate(BaseModel, extra="forbid"):
    platform: Platform
    product_ids: list[UUID] = Field(min_length=1, max_length=100)

    @field_validator("product_ids")
    @classmethod
    def unique_products(cls, value: list[UUID]) -> list[UUID]:
        if len(set(value)) != len(value):
            raise ValueError("商品 ID 不能重复")
        return value


class ListingRetry(BaseModel, extra="forbid"):
    failed_attempt_no: int = Field(strict=True, ge=1)


class ListingQueued(BaseModel):
    task_id: UUID
    attempt_no: int
    status: Literal["queued"] = "queued"


class ListingReceipt(ListingQueued):
    product_id: UUID


class ListingBatch(BaseModel):
    batch_id: UUID
    platform: Platform
    provider: Provider
    tasks: list[ListingReceipt]


class ListingFilters(PageParams):
    batch_id: UUID | None = None
    product_id: UUID | None = None
    platform: Platform | None = None
    provider: Provider | None = None
    status: ListingStatus | None = None


class ListingAttemptPublic(BaseModel, from_attributes=True):
    attempt_no: int
    requested_by: UUID | None
    queued_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    status: ListingStatus
    error_code: str | None
    error_message: str | None
    outcome_unknown: bool


class ListingTaskPublic(ListingAttemptPublic):
    id: UUID
    batch_id: UUID
    product_id: UUID | None
    product_ref: UUID
    approved_version: int
    platform: Platform
    provider: Provider
    created_at: datetime
    external_product_id: str | None
    external_url: str | None


class ListingPage[T](BaseModel):
    data: list[T]
    count: int


# Read the task and its current log in one snapshot. In particular, requested_by
# on a task is the original submitter even when another user initiated a retry.
CURRENT_TASKS = select(ListingTask, ListingAttempt).join(
    ListingAttempt,
    and_(
        ListingAttempt.task_id == ListingTask.id,
        ListingAttempt.attempt_no == ListingTask.attempt_no,
    ),
)


def _public(task: ListingTask, attempt: ListingAttempt) -> ListingTaskPublic:
    return ListingTaskPublic.model_validate(
        {
            **task.model_dump(exclude={"payload"}),
            "started_at": attempt.started_at,
            "finished_at": attempt.finished_at,
            "error_code": attempt.error_code,
            "error_message": attempt.error_message,
        }
    )


@router.post("/", status_code=202, dependencies=[Depends(require_no_query)])
def create_tasks(
    session: SessionDep,
    current_user: CurrentUser,
    body: ListingCreate,
    idempotency_key: Annotated[UUID, Header(alias="Idempotency-Key")],
) -> ListingBatch:
    tasks = listing.submit(
        session,
        batch_id=idempotency_key,
        product_ids=body.product_ids,
        platform=body.platform,
        user_id=current_user.id,
    )
    # A replay returns the original receipt, regardless of later retries or deletion.
    result = ListingBatch.model_validate(
        {
            "batch_id": idempotency_key,
            "platform": body.platform,
            "provider": tasks[0].provider,
            "tasks": [
                ListingReceipt(task_id=t.id, product_id=t.product_ref, attempt_no=1)
                for t in tasks
            ],
        }
    )
    session.commit()
    return result


@router.get("/", dependencies=[Depends(require_empty_body)])
def read_tasks(
    session: SessionDep, filters: Annotated[ListingFilters, Query()]
) -> ListingPage[ListingTaskPublic]:
    conditions = []
    if filters.batch_id is not None:
        conditions.append(ListingTask.batch_id == filters.batch_id)
    if filters.product_id is not None:
        conditions.append(ListingTask.product_ref == filters.product_id)
    if filters.platform is not None:
        conditions.append(ListingTask.platform == filters.platform)
    if filters.provider is not None:
        conditions.append(ListingTask.provider == filters.provider)
    if filters.status is not None:
        conditions.append(ListingTask.status == filters.status)
    count = session.exec(
        select(func.count()).select_from(ListingTask).where(*conditions)
    ).one()
    rows = session.exec(
        CURRENT_TASKS.where(*conditions)
        .order_by(col(ListingTask.created_at).desc(), col(ListingTask.id).desc())
        .offset(filters.skip)
        .limit(filters.limit)
    )
    return ListingPage(data=[_public(t, a) for t, a in rows], count=count)


@router.get("/{task_id}", dependencies=NO_INPUT)
def read_task(session: SessionDep, task_id: UUID) -> ListingTaskPublic:
    row = session.exec(CURRENT_TASKS.where(ListingTask.id == task_id)).one_or_none()
    if row is None:
        raise HTTPException(404, "上架任务不存在")
    return _public(*row)


@router.get("/{task_id}/attempts", dependencies=[Depends(require_empty_body)])
def read_attempts(
    session: SessionDep, task_id: UUID, page: Annotated[PageParams, Query()]
) -> ListingPage[ListingAttemptPublic]:
    if session.get(ListingTask, task_id) is None:
        raise HTTPException(404, "上架任务不存在")
    query = (
        select(ListingAttempt)
        .where(ListingAttempt.task_id == task_id)
        .order_by(col(ListingAttempt.attempt_no).desc())
    )
    rows, count = paginate(session, query, page)
    return ListingPage(
        data=[ListingAttemptPublic.model_validate(row) for row in rows], count=count
    )


@router.post(
    "/{task_id}/retry", status_code=202, dependencies=[Depends(require_no_query)]
)
def retry_task(
    session: SessionDep, task_id: UUID, body: ListingRetry, current_user: CurrentUser
) -> ListingQueued:
    task = listing.retry(session, task_id, body.failed_attempt_no, current_user.id)
    result = ListingQueued(task_id=task.id, attempt_no=task.attempt_no)
    session.commit()
    return result
