"""Persist one refusal after request dependencies have released their transaction."""

import logging
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.exception_handlers import (
    http_exception_handler,
    request_validation_exception_handler,
)
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from sqlmodel import Session
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app import audit
from app.api import deps
from app.core.config import settings

if TYPE_CHECKING:
    from sentry_sdk._types import Event

logger = logging.getLogger(__name__)
PREFIX = settings.API_V1_STR + "/audit-logs"
OPERATIONS = {PREFIX: "audit_list", PREFIX + "/export": "audit_export"}


def filter_monitoring(event: Event, _hint: dict[str, Any]) -> Event | None:
    request = event.get("request") or {}
    if urlsplit(str(request.get("url") or "")).path.rstrip("/") in OPERATIONS:
        return None
    for key in ("headers", "query_string", "cookies", "data"):
        request.pop(key, None)
    return event


class AuditHeaders:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        async def private_send(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)["Cache-Control"] = "private, no-store"
            await send(message)

        restricted = scope["type"] == "http" and scope["path"].rstrip("/") in OPERATIONS
        await self.app(scope, receive, private_send if restricted else send)


class HideAuditQuery(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        # Uvicorn access records contain the path with its raw query in arg 3.
        args = record.args
        if isinstance(args, tuple) and len(args) == 5 and isinstance(args[2], str):
            path = args[2].partition("?")[0]
            if path.rstrip("/") in OPERATIONS:
                record.args = (*args[:2], path, *args[3:])
        return True


def _refusal(request: Request, exc: HTTPException) -> None:
    if not hasattr(request.state, "audit_bind"):
        return
    actor = getattr(request.state, "audit_context", None)
    action = "auth.access_denied"
    endpoint = getattr(request.scope.get("endpoint"), "__name__", "")
    if getattr(request.state, "rpa_auth", False):
        action, reason = "auth.rpa_denied", "RPA_AUTH_REJECTED"
    elif endpoint == "login_access_token" and exc.status_code == 400:
        action, reason = "auth.login_failure", "LOGIN_REJECTED"
    elif endpoint == "reset_password" and exc.status_code == 400:
        action, reason = "auth.reset_failure", "RESET_REJECTED"
    elif isinstance(exc, deps.AuthenticationError):
        actor = None
        reason = "INACTIVE" if exc.status_code == 400 else "INVALID_AUTH"
    elif exc.status_code == 401:
        reason = (
            "INVALID_AUTH" if "authorization" in request.headers else "MISSING_AUTH"
        )
    elif exc.status_code == 403 or (
        exc.status_code == 409 and exc.detail == "Administrator access has changed"
    ):
        reason = "FORBIDDEN"
    else:
        return

    facts = {"reason_code": reason}
    operation = OPERATIONS.get(request.scope["path"])
    if operation:
        facts["operation"] = operation
    actor = actor or audit.AuditContext(
        "anonymous", ip_address=audit.client_ip(request)
    )
    try:
        bind = request.state.audit_bind
        with Session(bind) as session, session.begin():
            audit.append_audit(session, actor, action, None, facts)
    except Exception:
        logger.error("Security audit write failed. Request remains denied.")


async def _http_error(request: Request, exc: Exception) -> Response:
    assert isinstance(exc, HTTPException)
    await run_in_threadpool(_refusal, request, exc)
    return await http_exception_handler(request, exc)


async def _invalid(request: Request, exc: Exception) -> Response:
    assert isinstance(exc, RequestValidationError)
    if request.scope["path"] not in OPERATIONS:
        return await request_validation_exception_handler(request, exc)
    error = exc.errors()[0]
    allowed = {
        "action",
        "resource_type",
        "actor_email",
        "keyword",
        "start_date",
        "end_date",
        "skip",
        "limit",
    }
    field = error["loc"][-1]
    reason = f"{field} 参数不合法" if field in allowed else "查询参数不合法"
    if error["msg"] == "Value error, start_date 不能晚于 end_date":
        reason = "start_date 不能晚于 end_date"
    return JSONResponse({"detail": reason}, status_code=422)


def _unavailable(_request: Request, _exc: Exception) -> Response:
    return JSONResponse({"detail": audit.UNAVAILABLE}, status_code=503)


def install(app: FastAPI) -> None:
    logging.getLogger("uvicorn.access").addFilter(HideAuditQuery())
    app.add_middleware(AuditHeaders)
    app.add_exception_handler(HTTPException, _http_error)
    app.add_exception_handler(RequestValidationError, _invalid)
    app.add_exception_handler(audit.AuditError, _unavailable)
