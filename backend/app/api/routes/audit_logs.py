"""Administrator-only history and fully generated, reauthorized CSV downloads."""

import csv
import json
import unicodedata
from collections.abc import Generator
from contextlib import contextmanager
from datetime import UTC, datetime
from functools import partial
from tempfile import TemporaryFile
from typing import IO, Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlmodel import Session

from app.api import deps
from app.api.automation import paginate, require_empty_body
from app.audit import AuditContext, AuditError, append_audit
from app.audit_query import (
    AuditLogFilters,
    AuditLogPage,
    AuditLogPublic,
    AuditLogsPublic,
    audit_query,
    snapshot,
)


class AuditLogError(BaseModel):
    detail: str


def _unique_filters(request: Request) -> None:
    params = request.query_params
    if len(params.multi_items()) != len(params):
        raise HTTPException(422, "查询参数不可重复")


router = APIRouter(
    prefix="/audit-logs",
    tags=["audit-logs"],
    dependencies=[
        Depends(deps.get_current_active_admin),
        Depends(require_empty_body),
        Depends(_unique_filters),
    ],
    responses={
        status: {"model": AuditLogError} for status in (400, 401, 403, 404, 422, 503)
    },
)


@contextmanager
def _protect_errors() -> Generator[None]:
    # Never include SQL parameters, a file path or a partial attachment in errors.
    try:
        yield
    except HTTPException, AuditError:
        raise
    except Exception:
        raise AuditError from None


@router.get("")
def read_audit_logs(
    session: deps.SessionDep, filters: Annotated[AuditLogPage, Query()]
) -> AuditLogsPublic:
    with _protect_errors(), snapshot(session):
        rows, count = paginate(session, audit_query(filters), filters)
        return AuditLogsPublic(
            data=[AuditLogPublic.model_validate(row) for row in rows], count=count
        )


def _csv_cell(value: object) -> str:
    if value is None:
        return ""
    text = (
        json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        if isinstance(value, dict)
        else str(value)
    )
    if text.startswith(("\t", "\r", "\n")):
        return "'" + text
    for char in text:
        if char.isspace() or unicodedata.category(char) in {"Cc", "Cf"}:
            continue
        if char in "=+-@":
            return "'" + text
        break
    return text


def _temporary_csv() -> Generator[IO[str]]:
    # A request-scoped yield dependency owns the file through the final send,
    # including client disconnects and exceptions before headers are sent.
    with _protect_errors():
        file = TemporaryFile(mode="w+", encoding="utf-8", newline="")
    with file:
        yield file


def _write_csv(session: Session, filters: AuditLogFilters, file: IO[str]) -> int:
    columns = tuple(AuditLogPublic.model_fields)
    file.write("\ufeff")
    csv.writer(file).writerow(columns)
    writer = csv.writer(file, quoting=csv.QUOTE_ALL)
    count = 0
    with snapshot(session):
        query = audit_query(filters).execution_options(yield_per=500)
        with session.exec(query) as rows:
            for row in rows:
                data = AuditLogPublic.model_validate(row).model_dump(mode="json")
                writer.writerow(_csv_cell(data[key]) for key in columns)
                count += 1
    file.flush()
    file.seek(0)
    return count


@router.get(
    "/export",
    response_class=StreamingResponse,
    responses={
        200: {
            "content": {"text/csv": {"schema": {"type": "string", "format": "binary"}}}
        }
    },
)
def export_audit_logs(
    request: Request,
    session: deps.SessionDep,
    token: deps.TokenDep,
    filters: Annotated[AuditLogFilters, Query()],
    file: Annotated[IO[str], Depends(_temporary_csv, scope="request")],
) -> StreamingResponse:
    with _protect_errors():
        row_count = _write_csv(session, filters, file)
        with session.begin():
            # Do not reuse the original identity on expiry, deletion or demotion.
            request.state.audit_context = None
            user = deps.authenticate_user(session, token, lock=True)
            actor = AuditContext.for_user(user, request)
            request.state.audit_context = actor
            deps.get_current_active_admin(user)
            append_audit(
                session, actor, "audit_log.export", None, {"row_count": row_count}
            )

        filename = datetime.now(UTC).strftime("audit-logs-%Y%m%dT%H%M%SZ.csv")
        return StreamingResponse(
            iter(partial(file.read, 64 * 1024), ""),
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
