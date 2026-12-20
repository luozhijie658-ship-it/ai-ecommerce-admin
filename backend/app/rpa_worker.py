"""Offline executor. Use the same lease and receipt transactions as Yingdao."""

import logging
import time
from collections.abc import Mapping
from typing import TYPE_CHECKING, Literal
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlmodel import Session

from app import rpa, rpa_auth
from app.audit import WORKER
from app.core.config import settings
from app.models import get_datetime_utc

if TYPE_CHECKING:
    from app.worker import Bind, Clock

logger = logging.getLogger(__name__)
type Fault = Literal[
    "fail", "unavailable", "delay", "duplicate", "timeout", "writeback"
]
EXECUTOR = "offline-mock"


def _send(bind: Bind, job: rpa.Dispatch, receipt: rpa.Callback, clock: Clock) -> None:
    with Session(bind, info={"audit_context": WORKER}) as session, session.begin():
        rpa.callback(session, job.task_id, receipt, provider="mock", clock=clock)


def _failed(job: rpa.Dispatch, code: str) -> rpa.Callback:
    return rpa.Callback(
        callback_id=uuid4(),
        attempt_no=job.attempt_no,
        status="failed",
        error_code=code,
        error_detail=rpa.ERRORS[code],
    )


def _execute(bind: Bind, job: rpa.Dispatch, fault: Fault | None, clock: Clock) -> None:
    started = rpa.Callback(
        callback_id=uuid4(),
        attempt_no=job.attempt_no,
        status="running",
        executor_id=EXECUTOR,
    )
    _send(bind, job, started, clock)

    # No row locks are held during execution. A simulated crash leaves the
    # running lease for the same reaper that handles a disconnected client.
    if fault == "timeout":
        return
    if fault == "delay":
        time.sleep(0.05)
    if fault == "fail":
        receipt = _failed(job, "RPA_FORM_VALIDATION_FAILED")
    elif fault == "unavailable":
        receipt = _failed(job, "RPA_PLATFORM_UNAVAILABLE")
    else:
        result = None
        path = None
        if job.scenario == "listing_form":
            result = rpa.Receipt(submitted_count=len(job.payload["products"]))
        else:
            path = f"rpa/{job.task_id}.{job.payload['format']}"
        receipt = rpa.Callback(
            callback_id=uuid4(),
            attempt_no=job.attempt_no,
            status="succeeded",
            result=result,
            export_file_path=path,
        )
    try:
        if fault == "writeback":
            raise OSError
        _send(bind, job, receipt, clock)
        if fault == "duplicate":
            _send(bind, job, receipt, clock)
    except HTTPException:
        raise
    except Exception:
        # A failed commit may already have reached the server. In a new
        # transaction the callback checks the attempt and rejects stale writes.
        logger.error("Could not save RPA result for task %s", job.task_id)
        _send(bind, job, _failed(job, "RPA_WRITEBACK_FAILED"), clock)


def run_once(
    bind: Bind,
    clock: Clock = get_datetime_utc,
    *,
    faults: Mapping[UUID, Fault] | None = None,
) -> int:
    with Session(bind, info={"audit_context": WORKER}) as session, session.begin():
        now = clock()
        rpa_auth.cleanup_nonces(session, now)
        processed = rpa.recover(session, now)

    if settings.RPA_EXECUTOR != "mock":
        return processed
    with Session(bind, info={"audit_context": WORKER}) as session, session.begin():
        jobs = rpa.claim(
            session, provider="mock", executor_id=EXECUTOR, limit=1, clock=clock
        )
    if not jobs:
        return processed
    job = jobs[0]
    try:
        _execute(bind, job, faults.get(job.task_id) if faults else None, clock)
    except HTTPException as exc:
        # A reaper or newer attempt has won the race. Never overwrite it.
        if exc.status_code != 409:
            raise
    return processed + 1
