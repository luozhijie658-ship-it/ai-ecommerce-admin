from collections.abc import Generator
from time import time
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer
from jwt.exceptions import InvalidTokenError
from pydantic import ValidationError
from sqlmodel import Session

from app.audit import AuditContext, client_ip
from app.core import security
from app.core.config import settings
from app.core.db import engine
from app.models import TokenPayload, User, UserRole

reusable_oauth2 = OAuth2PasswordBearer(
    tokenUrl=f"{settings.API_V1_STR}/login/access-token"
)


def get_db(request: Request) -> Generator[Session]:
    with Session(engine) as session:
        request.state.audit_bind = session.get_bind()
        session.info["audit_context"] = AuditContext(
            "anonymous", ip_address=client_ip(request)
        )
        yield session


SessionDep = Annotated[Session, Depends(get_db)]
TokenDep = Annotated[str, Depends(reusable_oauth2)]


class AuthenticationError(HTTPException):
    """Authentication has not established a trusted identity."""


def authenticate_user(session: Session, token: str, *, lock: bool = False) -> User:
    try:
        payload = jwt.decode(
            token,
            settings.SECRET_KEY,
            algorithms=[security.ALGORITHM],
            options={"require": ["sub", "exp"]},
        )
        token_data = TokenPayload(**payload)
    except InvalidTokenError, ValidationError:
        raise AuthenticationError(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Could not validate credentials",
        )
    user = session.get(
        User, token_data.sub, with_for_update=lock, populate_existing=lock
    )
    if lock and int(payload["exp"]) <= time():
        raise AuthenticationError(
            status_code=403, detail="Could not validate credentials"
        )
    if not user:
        raise AuthenticationError(status_code=404, detail="User not found")
    if not user.is_active:
        raise AuthenticationError(status_code=400, detail="Inactive user")
    return user


def get_current_user(request: Request, session: SessionDep, token: TokenDep) -> User:
    user = authenticate_user(session, token)
    actor = AuditContext.for_user(user, request)
    session.info["audit_context"] = request.state.audit_context = actor
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def get_current_active_admin(current_user: CurrentUser) -> User:
    if current_user.role != UserRole.ADMIN:
        raise HTTPException(
            status_code=403, detail="The user doesn't have enough privileges"
        )
    return current_user


CurrentAdmin = Annotated[User, Depends(get_current_active_admin)]
