"""Independent, one-time-issued RPA credentials and signed request verification."""

import hashlib
import hmac
import re
import secrets
from datetime import datetime, timedelta
from typing import Annotated, Literal, Self
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import AwareDatetime, BaseModel, Field, model_validator
from sqlalchemy.dialects.postgresql import insert
from sqlmodel import Session, col, delete, select

from app.api.automation import (
    NO_INPUT,
    PageParams,
    paginate,
    require_empty_body,
    require_no_query,
)
from app.api.deps import CurrentAdmin, SessionDep, get_current_active_admin
from app.audit import AuditContext, append_audit, client_ip, context_for
from app.models import RpaRequestNonce, RpaToken, get_datetime_utc

router = APIRouter(prefix="/tokens", dependencies=[Depends(get_current_active_admin)])
Scope = Literal["pull", "callback"]
WINDOW = 300


class TokenRequest(BaseModel, extra="forbid"):
    scopes: list[Scope] | None = Field(default=None, min_length=1, max_length=2)
    expires_at: AwareDatetime | None = None
    rotate_token_id: str | None = Field(default=None, min_length=1, max_length=64)

    @model_validator(mode="after")
    def check_options(self) -> Self:
        if self.scopes and len(set(self.scopes)) != len(self.scopes):
            raise ValueError("作用域不能重复")
        if self.expires_at and self.expires_at <= get_datetime_utc():
            raise ValueError("过期时间必须晚于当前时间")
        return self


class TokenInfo(BaseModel, from_attributes=True):
    token_id: str
    scopes: list[Scope]
    active: bool
    expires_at: datetime | None
    created_by: UUID | None
    created_at: datetime
    last_used_at: datetime | None


class IssuedToken(TokenInfo):
    token: str


class TokenPage(BaseModel):
    data: list[TokenInfo]
    count: int


def _lock_token(session: Session, token_id: str) -> RpaToken:
    row = session.exec(
        select(RpaToken).where(RpaToken.token_id == token_id).with_for_update()
    ).one_or_none()
    if row is None:
        raise HTTPException(404, "RPA Token 不存在")
    return row


@router.post("", status_code=201, dependencies=[Depends(require_no_query)])
def issue_token(
    session: SessionDep, admin: CurrentAdmin, body: TokenRequest, response: Response
) -> IssuedToken:
    scopes: list[str] = list(body.scopes or ("pull", "callback"))
    expires = body.expires_at
    previous = None
    if body.rotate_token_id:
        previous = _lock_token(session, body.rotate_token_id)
        if not previous.active:
            raise HTTPException(409, "该 Token 已撤销")
        if body.scopes is None:
            scopes = previous.scopes
        if "expires_at" not in body.model_fields_set:
            expires = previous.expires_at
            if expires and expires <= get_datetime_utc():
                raise HTTPException(422, "请为已过期的 Token 指定新的过期时间")
        previous.active = False
    secret = "rpa_" + secrets.token_urlsafe(48)
    token = RpaToken(
        token_id=uuid4().hex,
        token_hash=hashlib.sha256(secret.encode()).hexdigest(),
        scopes=scopes,
        expires_at=expires,
        created_by=admin.id,
    )
    session.add(token)
    session.flush()
    if previous is None:
        append_audit(session, context_for(session), "rpa_token.create", token.id, {})
    else:
        append_audit(
            session,
            context_for(session),
            "rpa_token.rotate",
            token.id,
            {"previous_id": previous.id},
        )
    issued = IssuedToken(**TokenInfo.model_validate(token).model_dump(), token=secret)
    session.commit()
    response.headers["Cache-Control"] = "no-store"
    return issued


@router.get("", dependencies=[Depends(require_empty_body)])
def list_tokens(session: SessionDep, page: Annotated[PageParams, Query()]) -> TokenPage:
    rows, count = paginate(
        session,
        select(RpaToken).order_by(
            col(RpaToken.created_at).desc(), col(RpaToken.id).desc()
        ),
        page,
    )
    return TokenPage(data=[TokenInfo.model_validate(row) for row in rows], count=count)


@router.delete("/{token_id}", status_code=204, dependencies=NO_INPUT)
def revoke_token(session: SessionDep, token_id: str) -> None:
    token = _lock_token(session, token_id)
    if token.active:
        token.active = False
        append_audit(session, context_for(session), "rpa_token.revoke", token.id, {})
    session.commit()


async def _body_digest(request: Request) -> str:
    return hashlib.sha256(await request.body()).hexdigest()


class SignedRequest:
    """Authenticate in a short transaction independent of the business result."""

    def __init__(self, scope: Scope) -> None:
        self.scope = scope

    def __call__(
        self,
        request: Request,
        session: SessionDep,
        digest: Annotated[str, Depends(_body_digest)],
        credential: Annotated[
            HTTPAuthorizationCredentials | None,
            Depends(HTTPBearer(auto_error=False, scheme_name="RpaBearer")),
        ],
    ) -> None:
        request.state.rpa_auth = True
        denied = HTTPException(
            401, "RPA 身份验证失败", headers={"WWW-Authenticate": "Bearer"}
        )
        headers = request.headers
        timestamp = headers.get("X-RPA-Timestamp", "")
        nonce = headers.get("X-RPA-Nonce", "")
        signature = headers.get("X-RPA-Signature", "")
        if (
            credential is None
            or credential.credentials in nonce
            or re.search(r"rpa_[A-Za-z0-9_-]{64}", nonce)
            or not re.fullmatch(r"[0-9]{1,12}", timestamp)
            or not re.fullmatch(r"[!-~]{1,128}", nonce)
            or not re.fullmatch(r"[0-9a-fA-F]{64}", signature)
            or any(
                len(headers.getlist(key)) != 1
                for key in (
                    "authorization",
                    "x-rpa-timestamp",
                    "x-rpa-nonce",
                    "x-rpa-signature",
                )
            )
        ):
            raise denied

        secret = credential.credentials.encode()
        token_hash = hashlib.sha256(secret).hexdigest()
        token = session.exec(
            select(RpaToken).where(RpaToken.token_hash == token_hash).with_for_update()
        ).one_or_none()
        now = get_datetime_utc()
        if (
            token is None
            or not token.active
            or (token.expires_at is not None and token.expires_at <= now)
            or self.scope not in token.scopes
            or abs(int(now.timestamp()) - int(timestamp)) > WINDOW
        ):
            raise denied
        wire = "\n".join((request.method, request.url.path, timestamp, nonce, digest))
        expected = hmac.digest(secret, wire.encode(), "sha256").hex()
        if not hmac.compare_digest(expected, signature.lower()):
            raise denied

        # A timestamp may be WINDOW seconds in the future. Keep the nonce
        # through the entire remaining validity period plus the cleanup margin.
        claim = (
            insert(RpaRequestNonce)
            .values(
                rpa_token_id=token.id,
                nonce=nonce,
                seen_at=now,
                expires_at=now + timedelta(seconds=2 * WINDOW + 60),
            )
            .on_conflict_do_nothing()
            .returning(col(RpaRequestNonce.nonce))
        )
        if session.exec(claim).scalar_one_or_none() is None:
            raise denied
        token.last_used_at = now
        session.commit()
        request.state.rpa_auth = False
        session.info["audit_context"] = AuditContext(
            "rpa_client", ip_address=client_ip(request)
        )


require_pull = SignedRequest("pull")
require_callback = SignedRequest("callback")


def cleanup_nonces(session: Session, now: datetime) -> None:
    session.exec(delete(RpaRequestNonce).where(col(RpaRequestNonce.expires_at) <= now))
