"""A support turn uses two short transactions with no database locks during inference."""

from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.exc import SQLAlchemyError
from sqlmodel import Session, col, select

from app import retrieval, support_llm
from app.audit import append_audit, context_for
from app.core.config import settings
from app.models import SupportMessage, SupportSession, get_datetime_utc
from app.support_schemas import HANDOFF, MessagePublic, Question, Turn


def owned_session(
    session: Session, owner_id: UUID, session_id: UUID, *, lock: bool = False
) -> SupportSession:
    query = select(SupportSession).where(
        SupportSession.id == session_id, SupportSession.owner_id == owner_id
    )
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    chat = session.exec(query).one_or_none()
    if chat is None:
        raise HTTPException(404, "会话不存在")
    return chat


def replay(
    session: Session, session_id: UUID, request_id: UUID, question: Question
) -> Turn | None:
    messages = session.exec(
        select(SupportMessage)
        .where(
            SupportMessage.session_id == session_id,
            SupportMessage.request_id == request_id,
        )
        .order_by(col(SupportMessage.role).desc())
    ).all()
    if not messages:
        return None
    original, answer = messages
    if (
        original.content != question.question
        or original.product_id != question.product_id
    ):
        raise HTTPException(409, "请求键已用于其他问题")
    return Turn(
        question=MessagePublic.model_validate(original),
        answer=MessagePublic.model_validate(answer),
    )


def ask(
    session: Session,
    owner_id: UUID,
    session_id: UUID,
    request_id: UUID,
    question: Question,
) -> Turn:
    provider = settings.SUPPORT_LLM_PROVIDER
    last_turn = owned_session(session, owner_id, session_id).last_turn
    if saved := replay(session, session_id, request_id, question):
        return saved
    asked_at = get_datetime_utc()
    evidence = retrieval.retrieve(session, question)
    session.rollback()

    # Each entry is needed to cover at least one requested fact or condition.
    # An omission is as unsafe as an invented ID. Never interpolate model text.
    if evidence:
        numbered = {
            f"E{i}": item.citation.snippet for i, item in enumerate(evidence, 1)
        }
        selected = support_llm.select_ids(provider, question.question, numbered)
        if len(selected) != len(numbered) or set(selected) != numbered.keys():
            evidence = []

    try:
        with session.begin():
            chat = owned_session(session, owner_id, session_id, lock=True)
            if saved := replay(session, session_id, request_id, question):
                return saved
            if chat.last_turn != last_turn:
                raise HTTPException(409, "会话已更新，请刷新后重试")
            if evidence and not retrieval.revalidate(session, question, evidence):
                evidence = []
            chat.last_turn += 1
            asked_at = max(asked_at, chat.updated_at)
            chat.updated_at = max(asked_at, get_datetime_utc())
            prompt = SupportMessage(
                session_id=session_id,
                turn_no=chat.last_turn,
                request_id=request_id,
                role="user",
                content=question.question,
                product_id=question.product_id,
                created_at=asked_at,
            )
            answer = SupportMessage(
                session_id=session_id,
                turn_no=chat.last_turn,
                request_id=request_id,
                role="assistant",
                content="\n".join(item.answer for item in evidence) or HANDOFF,
                provider=provider,
                outcome="answered" if evidence else "handoff",
                citations=[item.citation.model_dump(mode="json") for item in evidence],
                created_at=chat.updated_at,
            )
            session.add_all([prompt, answer])
            session.flush()
            append_audit(
                session,
                context_for(session),
                "support_session.ask",
                session_id,
                {"turn_no": chat.last_turn, "outcome": answer.outcome},
            )
            return Turn(
                question=MessagePublic.model_validate(prompt),
                answer=MessagePublic.model_validate(answer),
            )
    except SQLAlchemyError:
        raise HTTPException(500, "客服消息保存失败，请稍后重试") from None
