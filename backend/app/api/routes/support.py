from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query
from sqlmodel import col, select

from app import support
from app.api.automation import (
    PageParams,
    paginate,
    require_empty_body,
    require_no_query,
)
from app.api.deps import CurrentUser, SessionDep, get_current_user
from app.api.routes.inventory import Page
from app.audit import append_audit, context_for
from app.models import SupportMessage, SupportSession
from app.support_schemas import MessagePublic, NewSession, Question, SessionPublic, Turn

router = APIRouter(
    prefix="/support/sessions",
    tags=["support"],
    dependencies=[Depends(get_current_user)],
)


@router.post("", status_code=201, dependencies=[Depends(require_no_query)])
def create_session(
    session: SessionDep, current_user: CurrentUser, body: NewSession
) -> SessionPublic:
    chat = SupportSession(owner_id=current_user.id, title=body.title)
    session.add(chat)
    session.flush()
    append_audit(session, context_for(session), "support_session.create", chat.id, {})
    result = SessionPublic.model_validate(chat)
    session.commit()
    return result


@router.get("", dependencies=[Depends(require_empty_body)])
def read_sessions(
    session: SessionDep, current_user: CurrentUser, page: Annotated[PageParams, Query()]
) -> Page[SessionPublic]:
    query = (
        select(SupportSession)
        .where(SupportSession.owner_id == current_user.id)
        .order_by(col(SupportSession.updated_at).desc(), col(SupportSession.id).desc())
    )
    rows, count = paginate(session, query, page)
    return Page(data=[SessionPublic.model_validate(row) for row in rows], count=count)


@router.get("/{session_id}/messages", dependencies=[Depends(require_empty_body)])
def read_messages(
    session: SessionDep,
    current_user: CurrentUser,
    session_id: UUID,
    page: Annotated[PageParams, Query()],
) -> Page[MessagePublic]:
    support.owned_session(session, current_user.id, session_id)
    query = (
        select(SupportMessage)
        .where(SupportMessage.session_id == session_id)
        .order_by(col(SupportMessage.turn_no), col(SupportMessage.role).desc())
    )
    rows, count = paginate(session, query, page)
    return Page(data=[MessagePublic.model_validate(row) for row in rows], count=count)


@router.post("/{session_id}/messages", dependencies=[Depends(require_no_query)])
def send_question(
    session: SessionDep,
    current_user: CurrentUser,
    session_id: UUID,
    body: Question,
    idempotency_key: Annotated[UUID, Header(alias="Idempotency-Key")],
) -> Turn:
    return support.ask(session, current_user.id, session_id, idempotency_key, body)
