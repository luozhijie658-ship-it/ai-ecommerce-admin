"""Shared queue and history, administrator decisions and operator resubmission."""

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal, Self
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, StringConstraints, model_validator
from sqlmodel import col, func, select

from app import reviews
from app.api.automation import (
    PageParams,
    paginate,
    require_empty_body,
    require_no_query,
)
from app.api.deps import CurrentAdmin, CurrentUser, SessionDep, get_current_user
from app.api.routes.comparison import ComparisonOverview
from app.api.routes.products import ProductSearch, _get_product
from app.comparison import current_comparisons
from app.core.config import settings
from app.models import Product, ReviewQueue, ReviewRecord

router = APIRouter(tags=["reviews"], dependencies=[Depends(get_current_user)])


class QueueFilters(ProductSearch):
    product_id: UUID | None = None


class QueueEntry(BaseModel):
    queue_id: UUID
    product_id: UUID
    product_version: int
    name: str
    sale_price: Decimal
    submitted_by: UUID | None
    submitted_at: datetime
    comparison: ComparisonOverview


class ReviewFilters(PageParams):
    decision: reviews.Decision | None = None


class ReviewPage[T](BaseModel):
    data: list[T]
    count: int


class ReviewSubmission(BaseModel, extra="forbid"):
    expected_version: int = Field(ge=1, strict=True)


class ReviewDecision(ReviewSubmission):
    queue_id: UUID
    decision: reviews.Decision
    comment: (
        Annotated[
            str,
            StringConstraints(
                strip_whitespace=True,
                min_length=1,
                max_length=500,
                pattern=r"^[^\x00]+$",
            ),
        ]
        | None
    ) = None

    @model_validator(mode="after")
    def require_reason(self) -> Self:
        if self.decision == "rejected" and self.comment is None:
            raise ValueError("驳回商品必须填写原因")
        return self


class ReviewPublic(BaseModel, from_attributes=True):
    id: UUID
    queue_id: UUID
    product_version: int
    submitted_by: UUID | None
    submitted_at: datetime
    reviewed_by: UUID | None
    reviewer_ref: UUID
    reviewed_at: datetime
    decision: reviews.Decision
    comment: str | None


class ReviewResult(BaseModel):
    product_id: UUID
    status: reviews.Decision
    version: int
    review: ReviewPublic


class SubmittedReview(BaseModel):
    product_id: UUID
    status: Literal["pending_review"] = "pending_review"
    version: int
    queue_id: UUID


@router.get("/reviews/queue/", dependencies=[Depends(require_empty_body)])
def read_review_queue(
    session: SessionDep, filters: Annotated[QueueFilters, Query()]
) -> ReviewPage[QueueEntry]:
    query = select(ReviewQueue, Product).join(Product).where(*filters.conditions())
    if filters.product_id:
        query = query.where(ReviewQueue.product_id == filters.product_id)
    count = session.exec(select(func.count()).select_from(query.subquery())).one()
    if filters.skip >= count:
        return ReviewPage(data=[], count=count)
    rows = session.exec(
        query.order_by(col(ReviewQueue.submitted_at), col(ReviewQueue.id))
        .offset(filters.skip)
        .limit(filters.limit)
    ).all()
    provider = settings.COMPARISON_PROVIDER
    comparisons = current_comparisons(session, [p.id for _, p in rows], provider)
    return ReviewPage(
        data=[
            QueueEntry(
                queue_id=entry.id,
                product_id=product.id,
                product_version=entry.product_version,
                name=product.name,
                sale_price=product.sale_price,
                submitted_by=entry.submitted_by,
                submitted_at=entry.submitted_at,
                comparison=ComparisonOverview.from_current(
                    comparisons[product.id], provider, product.sale_price
                ),
            )
            for entry, product in rows
        ],
        count=count,
    )


@router.get(
    "/products/{product_id}/reviews/", dependencies=[Depends(require_empty_body)]
)
def read_review_history(
    session: SessionDep, product_id: UUID, filters: Annotated[ReviewFilters, Query()]
) -> ReviewPage[ReviewPublic]:
    history = select(ReviewRecord).where(ReviewRecord.product_ref == product_id)
    query = history
    if filters.decision:
        query = query.where(ReviewRecord.decision == filters.decision)
    query = query.order_by(
        col(ReviewRecord.reviewed_at).desc(), col(ReviewRecord.id).desc()
    )
    rows, count = paginate(session, query, filters)
    if (
        not count
        and session.get(Product, product_id) is None
        and not session.exec(history.limit(1)).first()
    ):
        raise HTTPException(404, "商品及审核记录不存在")
    return ReviewPage(
        data=[ReviewPublic.model_validate(row) for row in rows], count=count
    )


@router.post(
    "/products/{product_id}/reviews/", dependencies=[Depends(require_no_query)]
)
def decide_review(
    session: SessionDep,
    current_user: CurrentAdmin,
    product_id: UUID,
    body: ReviewDecision,
) -> ReviewResult:
    product = _get_product(session, product_id, lock=True)
    record = reviews.decide(
        session,
        product,
        queue_id=body.queue_id,
        expected_version=body.expected_version,
        decision=body.decision,
        comment=body.comment,
        reviewer_id=current_user.id,
    )
    result = ReviewResult(
        product_id=product_id,
        status=body.decision,
        version=product.version,
        review=ReviewPublic.model_validate(record),
    )
    session.commit()
    return result


@router.post(
    "/products/{product_id}/submit-review", dependencies=[Depends(require_no_query)]
)
def submit_review(
    session: SessionDep,
    current_user: CurrentUser,
    product_id: UUID,
    body: ReviewSubmission,
) -> SubmittedReview:
    product = _get_product(session, product_id, lock=True)
    entry = reviews.submit(session, product, body.expected_version, current_user.id)
    result = SubmittedReview(
        product_id=product_id, version=product.version, queue_id=entry.id
    )
    session.commit()
    return result
