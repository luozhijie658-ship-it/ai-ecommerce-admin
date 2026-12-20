from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, EmailStr, Field

from app.api.deps import SessionDep
from app.audit import append_audit, context_for
from app.core.security import get_password_hash
from app.models import User, UserPublic, UserRole

router = APIRouter(tags=["private"], prefix="/private")


class PrivateUserCreate(BaseModel, extra="forbid"):
    email: EmailStr = Field(max_length=255)
    password: str = Field(min_length=8, max_length=128)
    full_name: str = Field(max_length=255)
    is_verified: bool = False


@router.post("/users/", response_model=UserPublic)
def create_user(user_in: PrivateUserCreate, session: SessionDep) -> Any:
    """
    Create an operator in the development environment.
    """

    user = User(
        email=user_in.email,
        full_name=user_in.full_name,
        role=UserRole.OPERATOR,
        hashed_password=get_password_hash(user_in.password),
    )

    session.add(user)
    session.flush()
    append_audit(session, context_for(session), "user.create", user.id, {})
    session.commit()

    return user
