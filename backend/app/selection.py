"""Selection scheduling, identity resolution and product import.

The API and worker own the transaction boundaries. These functions never commit.
"""

from datetime import datetime, timedelta
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, ValidationError
from sqlalchemy import Integer, String, column, literal, tuple_, values
from sqlmodel import Session, col, select

from app import reviews
from app.audit import WORKER, append_audit, context_for
from app.models import (
    Product,
    ProductCreate,
    SelectionCandidate,
    SelectionCandidateKey,
    SelectionRun,
    SelectionTask,
    get_datetime_utc,
    norm,
)
from app.providers import HotItem


def _lock_task(session: Session, task_id: UUID) -> SelectionTask:
    task = session.get(
        SelectionTask, task_id, with_for_update=True, populate_existing=True
    )
    if task is None:
        raise HTTPException(status_code=404, detail="选品任务不存在")
    return task


def _reset_schedule(task: SelectionTask, now: datetime) -> None:
    task.next_run_at = (
        now + timedelta(minutes=task.interval_minutes)
        if task.enabled and task.interval_minutes is not None
        else None
    )


def create_task(session: Session, config: BaseModel, user_id: UUID) -> SelectionTask:
    now = get_datetime_utc()
    task = SelectionTask.model_validate(
        config,
        update={"created_by": user_id, "created_at": now, "updated_at": now},
    )
    _reset_schedule(task, now)
    session.add(task)
    append_audit(
        session,
        context_for(session),
        "selection_task.create",
        task.id,
        {"enabled": task.enabled},
    )
    return task


def update_task(session: Session, task_id: UUID, config: BaseModel) -> SelectionTask:
    task = _lock_task(session, task_id)
    changes = {
        key: value
        for key, value in config.model_dump(exclude_unset=True).items()
        if getattr(task, key) != value
    }
    if changes:
        task.sqlmodel_update(changes)
        task.updated_at = get_datetime_utc()
        if "enabled" in changes or "interval_minutes" in changes:
            _reset_schedule(task, task.updated_at)
        append_audit(
            session,
            context_for(session),
            "selection_task.update",
            task.id,
            {"enabled": task.enabled},
        )
    return task


def _active_tasks(session: Session, task_ids: list[UUID]) -> set[UUID]:
    return set(
        session.exec(
            select(SelectionRun.task_id).where(
                col(SelectionRun.task_id).in_(task_ids),
                col(SelectionRun.status).in_(("queued", "running")),
            )
        )
    )


def _new_run(
    session: Session,
    task: SelectionTask,
    now: datetime,
    *,
    requested_by: UUID | None = None,
    scheduled_for: datetime | None = None,
) -> SelectionRun:
    run = SelectionRun(
        task_id=task.id,
        provider=task.provider,
        category=task.category,
        fetch_limit=task.fetch_limit,
        trigger="manual" if scheduled_for is None else "scheduled",
        scheduled_for=scheduled_for,
        requested_by=requested_by,
        created_at=now,
    )
    session.add(run)
    append_audit(
        session,
        WORKER if scheduled_for is not None else context_for(session),
        "selection_run.enqueue",
        run.id,
        {"task_id": task.id, "trigger": run.trigger},
    )
    return run


def submit_manual(session: Session, task_id: UUID, user_id: UUID) -> SelectionRun:
    task = _lock_task(session, task_id)
    if not task.enabled:
        raise HTTPException(status_code=409, detail="该选品任务已停用")
    if _active_tasks(session, [task.id]):
        raise HTTPException(status_code=409, detail="该任务已有未结束的执行")
    return _new_run(session, task, get_datetime_utc(), requested_by=user_id)


def schedule_due(session: Session, now: datetime) -> int:
    tasks = session.exec(
        select(SelectionTask)
        .where(col(SelectionTask.next_run_at) <= now)
        .order_by(col(SelectionTask.next_run_at), col(SelectionTask.id))
        .with_for_update(skip_locked=True)
        .execution_options(populate_existing=True)
    ).all()
    if not tasks:
        return 0
    active = _active_tasks(session, [task.id for task in tasks])
    submitted = 0
    for task in tasks:
        due = task.next_run_at
        assert due is not None and task.interval_minutes is not None
        # Anchor to the original cadence, even if several ticks were missed or
        # a manual run is still in progress. Never enqueue a backlog.
        period = timedelta(minutes=task.interval_minutes)
        task.next_run_at = due + ((now - due) // period + 1) * period
        if task.id not in active:
            _new_run(session, task, now, scheduled_for=due)
            submitted += 1
    session.flush()
    return submitted


type Key = tuple[str, str, str]


def _batch_keys(session: Session, items: list[HotItem]) -> list[list[Key]]:
    # Normalize the entire batch in one round trip using the database's locale
    # and the same expressions as the non-unique products index.
    batch = values(
        column("position", Integer),
        column("name", String),
        column("category", String),
        name="batch",
    ).data([(i, item.name, item.category) for i, item in enumerate(items)])
    titles = session.exec(
        select(norm(batch.c.name), norm(batch.c.category))
        .select_from(batch)
        .order_by(batch.c.position)
    )
    result: list[list[Key]] = []
    for item, (name, category) in zip(items, titles, strict=True):
        keys: list[Key] = [("title", name, category)]
        if item.external_id is not None:
            keys.append(("external", item.source_platform, item.external_id))
        result.append(keys)
    return result


def store_candidates(
    session: Session, run: SelectionRun, items: list[HotItem], now: datetime
) -> None:
    if not items:
        return
    batch_keys = _batch_keys(session, items)
    session.connection().exec_driver_sql(
        "LOCK TABLE selection_candidate_keys IN SHARE ROW EXCLUSIVE MODE"
    )
    key = SelectionCandidateKey
    existing = session.exec(
        select(key).where(
            tuple_(col(key.kind), col(key.key_a), col(key.key_b)).in_(
                {k for keys in batch_keys for k in keys}
            )
        )
    )
    owners = {(row.kind, row.key_a, row.key_b): row.candidate_id for row in existing}
    new_keys: list[SelectionCandidateKey] = []
    for item, keys in zip(items, batch_keys, strict=True):
        hits = {owners[k] for k in keys if k in owners}
        if len(hits) > 1:
            run.invalid_count += 1
            continue
        if hits:
            owner = hits.pop()
            run.duplicate_count += 1
        else:
            candidate = SelectionCandidate.model_validate(
                item, update={"first_run_id": run.id, "created_at": now}
            )
            session.add(candidate)
            owner = candidate.id
            run.inserted_count += 1
        # Track aliases immediately so lower-ranked rows in this batch see them.
        for k in keys:
            if k not in owners:
                owners[k] = owner
                kind, a, b = k
                new_keys.append(
                    SelectionCandidateKey(
                        candidate_id=owner, kind=kind, key_a=a, key_b=b
                    )
                )
    session.flush()
    session.add_all(new_keys)
    session.flush()


def import_candidate(session: Session, candidate_id: UUID, user_id: UUID) -> Product:
    session.connection().exec_driver_sql(
        "LOCK TABLE products IN SHARE ROW EXCLUSIVE MODE"
    )
    candidate = session.get(
        SelectionCandidate, candidate_id, with_for_update=True, populate_existing=True
    )
    if candidate is None:
        raise HTTPException(status_code=404, detail="候选商品不存在")
    if candidate.imported_at is not None:
        if candidate.product_id is None:
            raise HTTPException(status_code=409, detail="已导入的商品已被删除")
        product = session.get(Product, candidate.product_id)
        if product is None:
            raise HTTPException(status_code=409, detail="已导入的商品不存在")
        return product

    match = session.exec(
        select(Product.id)
        .where(
            norm(col(Product.name)) == norm(literal(candidate.name)),
            norm(col(Product.category)) == norm(literal(candidate.category)),
        )
        .limit(1)
    ).first()
    if match is not None:
        raise HTTPException(status_code=409, detail="商品库已有同名同类目商品")

    try:
        data = ProductCreate.model_validate(candidate)
    except ValidationError:
        # Stored rows may predate a stricter product validation rule.
        raise HTTPException(
            status_code=409, detail="候选资料不符合当前商品校验规则，无法导入"
        ) from None
    product = reviews.create_product(session, data, user_id, candidate_id=candidate_id)
    candidate.product_id = product.id
    candidate.imported_at = get_datetime_utc()
    candidate.imported_by = user_id
    session.flush()
    return product
