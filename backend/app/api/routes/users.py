import uuid
from dataclasses import replace
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic_core import MISSING
from sqlmodel import Session, col, func, select

from app import crud
from app.api.deps import (
    AuthenticationError,
    CurrentAdmin,
    CurrentUser,
    SessionDep,
    get_current_active_admin,
)
from app.audit import append_audit, context_for
from app.core.config import settings
from app.core.security import get_password_hash, verify_password
from app.models import (
    Message,
    UpdatePassword,
    User,
    UserCreate,
    UserPublic,
    UserRole,
    UsersPublic,
    UserUpdate,
    UserUpdateMe,
)
from app.utils import generate_new_account_email, send_email

router = APIRouter(prefix="/users", tags=["users"])


@router.get(
    "/",
    dependencies=[Depends(get_current_active_admin)],
    response_model=UsersPublic,
)
def read_users(session: SessionDep, skip: int = 0, limit: int = 100) -> Any:
    """
    Retrieve users.
    """

    count_statement = select(func.count()).select_from(User)
    count = session.exec(count_statement).one()

    statement = (
        select(User).order_by(col(User.created_at).desc()).offset(skip).limit(limit)
    )
    users = session.exec(statement).all()

    users_public = [UserPublic.model_validate(user) for user in users]
    return UsersPublic(data=users_public, count=count)


@router.post(
    "/", dependencies=[Depends(get_current_active_admin)], response_model=UserPublic
)
def create_user(*, session: SessionDep, user_in: UserCreate) -> Any:
    """
    Create new user.
    """
    user = crud.get_user_by_email(session=session, email=user_in.email)
    if user:
        raise HTTPException(
            status_code=400,
            detail="The user with this email already exists in the system.",
        )

    user = crud.create_user(session=session, user_create=user_in)
    append_audit(session, context_for(session), "user.create", user.id, {})
    session.commit()
    if settings.emails_enabled and user_in.email:
        email_data = generate_new_account_email(
            email_to=user_in.email, username=user_in.email, password=user_in.password
        )
        send_email(
            email_to=user_in.email,
            subject=email_data.subject,
            html_content=email_data.html_content,
        )
    return user


def _lock_self(session: Session, user_id: uuid.UUID) -> User:
    user = session.get(User, user_id, with_for_update=True, populate_existing=True)
    if not user:
        raise AuthenticationError(status_code=404, detail="User not found")
    if not user.is_active:
        raise AuthenticationError(status_code=400, detail="Inactive user")
    session.info["audit_context"] = replace(
        context_for(session), actor_email=user.email, actor_role=user.role.value
    )
    return user


@router.patch("/me", response_model=UserPublic)
def update_user_me(
    *, session: SessionDep, user_in: UserUpdateMe, current_user: CurrentUser
) -> Any:
    """
    Update own user.
    """

    current_user = _lock_self(session, current_user.id)
    if user_in.email is not MISSING:
        existing_user = crud.get_user_by_email(session=session, email=user_in.email)
        if existing_user and existing_user.id != current_user.id:
            raise HTTPException(
                status_code=409, detail="User with this email already exists"
            )
    user_data = user_in.model_dump(exclude_unset=True)
    changed = [
        key for key, value in user_data.items() if getattr(current_user, key) != value
    ]
    current_user.sqlmodel_update(user_data)
    session.add(current_user)
    session.flush()
    if changed:
        append_audit(
            session,
            context_for(session),
            "user.update",
            current_user.id,
            {"changed_fields": changed},
        )
    session.commit()
    session.refresh(current_user)
    return current_user


@router.patch("/me/password", response_model=Message)
def update_password_me(
    *, session: SessionDep, body: UpdatePassword, current_user: CurrentUser
) -> Any:
    """
    Update own password.
    """
    current_user = _lock_self(session, current_user.id)
    verified, _ = verify_password(body.current_password, current_user.hashed_password)
    if not verified:
        raise HTTPException(status_code=400, detail="Incorrect password")
    if body.current_password == body.new_password:
        raise HTTPException(
            status_code=400, detail="New password cannot be the same as the current one"
        )
    hashed_password = get_password_hash(body.new_password)
    current_user.hashed_password = hashed_password
    session.add(current_user)
    session.flush()
    append_audit(
        session, context_for(session), "user.password_change", current_user.id, {}
    )
    session.commit()
    return Message(message="Password updated successfully")


@router.get("/me", response_model=UserPublic)
def read_user_me(current_user: CurrentUser) -> Any:
    """
    Get current user.
    """
    return current_user


@router.delete("/me", response_model=Message)
def delete_user_me(session: SessionDep, current_user: CurrentUser) -> Any:
    """
    Delete own user.
    """
    # A concurrent promotion must not turn self-deletion into an admin deletion.
    user = _lock_self(session, current_user.id)
    if user.role == UserRole.ADMIN:
        raise HTTPException(
            status_code=403,
            detail="Administrators are not allowed to delete themselves",
        )
    session.delete(user)
    session.flush()
    append_audit(session, context_for(session), "user.delete", user.id, {})
    session.commit()
    return Message(message="User deleted successfully")


@router.get("/{user_id}", response_model=UserPublic)
def read_user_by_id(
    user_id: uuid.UUID, session: SessionDep, current_user: CurrentUser
) -> Any:
    """
    Get a specific user by id.
    """
    if user_id == current_user.id:
        return current_user
    if current_user.role != UserRole.ADMIN:
        raise HTTPException(
            status_code=403,
            detail="The user doesn't have enough privileges",
        )
    user = session.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    return user


def _lock_managed_user(
    session: Session, admin_id: uuid.UUID, user_id: uuid.UUID
) -> User | None:
    if admin_id == user_id:
        raise HTTPException(
            status_code=403, detail="Administrators may only manage other accounts"
        )

    # Lock both accounts in a consistent order, including for reciprocal changes.
    # The caller must remain an active admin distinct from the target until commit.
    statement = (
        select(User)
        .where(col(User.id).in_([admin_id, user_id]))
        .order_by(col(User.id))
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    users = {user.id: user for user in session.exec(statement)}
    admin = users.get(admin_id)
    if not admin or not admin.is_active or admin.role != UserRole.ADMIN:
        raise HTTPException(status_code=409, detail="Administrator access has changed")
    return users.get(user_id)


@router.patch("/{user_id}", response_model=UserPublic)
def update_user(
    *,
    session: SessionDep,
    current_user: CurrentAdmin,
    user_id: uuid.UUID,
    user_in: UserUpdate,
) -> Any:
    """
    Update a user.
    """

    db_user = _lock_managed_user(session, current_user.id, user_id)
    if not db_user:
        raise HTTPException(
            status_code=404,
            detail="The user with this id does not exist in the system",
        )
    if user_in.email is not MISSING:
        existing_user = crud.get_user_by_email(session=session, email=user_in.email)
        if existing_user and existing_user.id != user_id:
            raise HTTPException(
                status_code=409, detail="User with this email already exists"
            )

    actor = context_for(session)
    before_role, before_active = db_user.role, db_user.is_active
    before = {"email": db_user.email, "full_name": db_user.full_name}
    db_user = crud.update_user(session=session, db_user=db_user, user_in=user_in)
    changed = [key for key, value in before.items() if getattr(db_user, key) != value]
    if changed:
        append_audit(
            session, actor, "user.update", user_id, {"changed_fields": changed}
        )
    if before_role != db_user.role:
        append_audit(
            session,
            actor,
            "user.role_change",
            user_id,
            {"from_role": before_role, "to_role": db_user.role},
        )
    if before_active != db_user.is_active:
        append_audit(
            session,
            actor,
            "user.active_change",
            user_id,
            {"from_active": before_active, "to_active": db_user.is_active},
        )
    if user_in.password is not MISSING:
        append_audit(session, actor, "user.password_change", user_id, {})
    session.commit()
    return db_user


@router.delete("/{user_id}")
def delete_user(
    session: SessionDep,
    current_user: CurrentAdmin,
    user_id: uuid.UUID,
) -> Message:
    """
    Delete a user.
    """
    user = _lock_managed_user(session, current_user.id, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    session.delete(user)
    session.flush()
    append_audit(session, context_for(session), "user.delete", user.id, {})
    session.commit()
    return Message(message="User deleted successfully")
