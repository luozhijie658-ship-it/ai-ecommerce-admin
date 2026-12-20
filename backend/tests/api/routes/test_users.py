import uuid
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlmodel import Session, func, select

from app import crud
from app.api.deps import CurrentUser, get_current_active_admin
from app.core.config import settings
from app.core.security import verify_password
from app.main import app
from app.models import User, UserCreate, UserRole
from tests.utils.user import (
    authentication_token_from_email,
    create_random_user,
    user_authentication_headers,
)
from tests.utils.utils import random_email, random_lower_string


def test_get_admin_me(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    r = client.get(f"{settings.API_V1_STR}/users/me", headers=superuser_token_headers)
    current_user = r.json()
    assert current_user
    assert current_user["is_active"] is True
    assert current_user["role"] == "admin"
    assert "is_superuser" not in current_user
    assert current_user["email"] == settings.FIRST_SUPERUSER


def test_get_operator_me(
    client: TestClient, normal_user_token_headers: dict[str, str]
) -> None:
    r = client.get(f"{settings.API_V1_STR}/users/me", headers=normal_user_token_headers)
    current_user = r.json()
    assert current_user
    assert current_user["is_active"] is True
    assert current_user["role"] == "operator"
    assert "is_superuser" not in current_user
    assert current_user["email"] == settings.EMAIL_TEST_USER


def test_create_user_new_email(
    client: TestClient, superuser_token_headers: dict[str, str], db: Session
) -> None:
    with (
        patch("app.api.routes.users.send_email") as send,
        patch("app.core.config.settings.SMTP_HOST", "smtp.example.com"),
        patch("app.core.config.settings.EMAILS_FROM_EMAIL", random_email()),
    ):
        username = random_email()
        password = random_lower_string()
        data = {"email": username, "password": password}
        r = client.post(
            f"{settings.API_V1_STR}/users/",
            headers=superuser_token_headers,
            json=data,
        )
        assert 200 <= r.status_code < 300
        created_user = r.json()
        assert created_user["role"] == "operator"
        assert "is_superuser" not in created_user
        send.assert_called_once()
        user = crud.get_user_by_email(session=db, email=username)
        assert user
        assert user.email == created_user["email"]


def test_get_existing_user_as_admin(
    client: TestClient, superuser_token_headers: dict[str, str], db: Session
) -> None:
    username = random_email()
    password = random_lower_string()
    user_in = UserCreate(email=username, password=password)
    user = crud.create_user(session=db, user_create=user_in)
    db.commit()
    user_id = user.id
    r = client.get(
        f"{settings.API_V1_STR}/users/{user_id}",
        headers=superuser_token_headers,
    )
    assert 200 <= r.status_code < 300
    api_user = r.json()
    existing_user = crud.get_user_by_email(session=db, email=username)
    assert existing_user
    assert existing_user.email == api_user["email"]


def test_get_non_existing_user_as_admin(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    r = client.get(
        f"{settings.API_V1_STR}/users/{uuid.uuid4()}",
        headers=superuser_token_headers,
    )
    assert r.status_code == 404
    assert r.json() == {"detail": "User not found"}


def test_get_existing_user_current_user(client: TestClient, db: Session) -> None:
    username = random_email()
    password = random_lower_string()
    user_in = UserCreate(email=username, password=password)
    user = crud.create_user(session=db, user_create=user_in)
    db.commit()
    user_id = user.id

    headers = user_authentication_headers(
        client=client, email=username, password=password
    )

    r = client.get(
        f"{settings.API_V1_STR}/users/{user_id}",
        headers=headers,
    )
    assert 200 <= r.status_code < 300
    api_user = r.json()
    existing_user = crud.get_user_by_email(session=db, email=username)
    assert existing_user
    assert existing_user.email == api_user["email"]


def test_get_existing_user_permissions_error(
    db: Session,
    client: TestClient,
    normal_user_token_headers: dict[str, str],
) -> None:
    user = create_random_user(db)

    r = client.get(
        f"{settings.API_V1_STR}/users/{user.id}",
        headers=normal_user_token_headers,
    )
    assert r.status_code == 403
    assert r.json() == {"detail": "The user doesn't have enough privileges"}


def test_get_non_existing_user_permissions_error(
    client: TestClient,
    normal_user_token_headers: dict[str, str],
) -> None:
    user_id = uuid.uuid4()

    r = client.get(
        f"{settings.API_V1_STR}/users/{user_id}",
        headers=normal_user_token_headers,
    )
    assert r.status_code == 403
    assert r.json() == {"detail": "The user doesn't have enough privileges"}


def test_create_user_existing_username(
    client: TestClient, superuser_token_headers: dict[str, str], db: Session
) -> None:
    username = random_email()
    password = random_lower_string()
    user_in = UserCreate(email=username, password=password)
    crud.create_user(session=db, user_create=user_in)
    db.commit()
    data = {"email": username, "password": password}
    r = client.post(
        f"{settings.API_V1_STR}/users/",
        headers=superuser_token_headers,
        json=data,
    )
    created_user = r.json()
    assert r.status_code == 400
    assert "_id" not in created_user


def test_operator_cannot_create_user(
    client: TestClient, normal_user_token_headers: dict[str, str]
) -> None:
    username = random_email()
    password = random_lower_string()
    data = {"email": username, "password": password}
    r = client.post(
        f"{settings.API_V1_STR}/users/",
        headers=normal_user_token_headers,
        json=data,
    )
    assert r.status_code == 403


def test_retrieve_users(
    client: TestClient, superuser_token_headers: dict[str, str], db: Session
) -> None:
    username = random_email()
    password = random_lower_string()
    user_in = UserCreate(email=username, password=password)
    crud.create_user(session=db, user_create=user_in)
    db.commit()

    username2 = random_email()
    password2 = random_lower_string()
    user_in2 = UserCreate(email=username2, password=password2)
    crud.create_user(session=db, user_create=user_in2)
    db.commit()

    r = client.get(f"{settings.API_V1_STR}/users/", headers=superuser_token_headers)
    all_users = r.json()

    assert len(all_users["data"]) > 1
    assert "count" in all_users
    for item in all_users["data"]:
        assert "email" in item
        assert item["role"] in {"admin", "operator"}
        assert "is_superuser" not in item


def test_update_user_me(client: TestClient, db: Session) -> None:
    headers = authentication_token_from_email(
        client=client, email=random_email(), db=db
    )
    full_name = "Updated Name"
    email = random_email()
    data = {"full_name": full_name, "email": email}
    r = client.patch(
        f"{settings.API_V1_STR}/users/me",
        headers=headers,
        json=data,
    )
    assert r.status_code == 200
    updated_user = r.json()
    assert updated_user["email"] == email
    assert updated_user["full_name"] == full_name

    user_query = select(User).where(User.email == email)
    user_db = db.exec(user_query).first()
    assert user_db
    db.refresh(user_db)
    assert user_db.email == email
    assert user_db.full_name == full_name


def test_update_password_me(
    client: TestClient, superuser_token_headers: dict[str, str], db: Session
) -> None:
    new_password = random_lower_string()
    data = {
        "current_password": settings.FIRST_SUPERUSER_PASSWORD,
        "new_password": new_password,
    }
    r = client.patch(
        f"{settings.API_V1_STR}/users/me/password",
        headers=superuser_token_headers,
        json=data,
    )
    assert r.status_code == 200
    updated_user = r.json()
    assert updated_user["message"] == "Password updated successfully"

    user_query = select(User).where(User.email == settings.FIRST_SUPERUSER)
    user_db = db.exec(user_query).first()
    assert user_db
    db.refresh(user_db)
    assert user_db.email == settings.FIRST_SUPERUSER
    verified, _ = verify_password(new_password, user_db.hashed_password)
    assert verified

    # Revert to the old password to keep consistency in test
    old_data = {
        "current_password": new_password,
        "new_password": settings.FIRST_SUPERUSER_PASSWORD,
    }
    r = client.patch(
        f"{settings.API_V1_STR}/users/me/password",
        headers=superuser_token_headers,
        json=old_data,
    )
    db.refresh(user_db)

    assert r.status_code == 200
    verified, _ = verify_password(
        settings.FIRST_SUPERUSER_PASSWORD, user_db.hashed_password
    )
    assert verified


def test_update_password_me_incorrect_password(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    new_password = random_lower_string()
    data = {"current_password": new_password, "new_password": new_password}
    r = client.patch(
        f"{settings.API_V1_STR}/users/me/password",
        headers=superuser_token_headers,
        json=data,
    )
    assert r.status_code == 400
    updated_user = r.json()
    assert updated_user["detail"] == "Incorrect password"


def test_change_password_rejects_unexpected_fields(
    client: TestClient, normal_user_token_headers: dict[str, str]
) -> None:
    data = {
        "current_password": random_lower_string(),
        "new_password": random_lower_string(),
        "role": "admin",
    }
    response = client.patch(
        f"{settings.API_V1_STR}/users/me/password",
        headers=normal_user_token_headers,
        json=data,
    )
    assert response.status_code == 422


def test_update_user_me_email_exists(
    client: TestClient, normal_user_token_headers: dict[str, str], db: Session
) -> None:
    username = random_email()
    password = random_lower_string()
    user_in = UserCreate(email=username, password=password)
    user = crud.create_user(session=db, user_create=user_in)
    db.commit()

    data = {"email": user.email}
    r = client.patch(
        f"{settings.API_V1_STR}/users/me",
        headers=normal_user_token_headers,
        json=data,
    )
    assert r.status_code == 409
    assert r.json()["detail"] == "User with this email already exists"


def test_update_password_me_same_password_error(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    data = {
        "current_password": settings.FIRST_SUPERUSER_PASSWORD,
        "new_password": settings.FIRST_SUPERUSER_PASSWORD,
    }
    r = client.patch(
        f"{settings.API_V1_STR}/users/me/password",
        headers=superuser_token_headers,
        json=data,
    )
    assert r.status_code == 400
    updated_user = r.json()
    assert (
        updated_user["detail"] == "New password cannot be the same as the current one"
    )


def test_signup_removed_for_all_callers(
    client: TestClient,
    db: Session,
    superuser_token_headers: dict[str, str],
    normal_user_token_headers: dict[str, str],
) -> None:
    url = f"{settings.API_V1_STR}/users/signup"
    spec = client.get(f"{settings.API_V1_STR}/openapi.json").json()
    assert url not in spec["paths"]
    assert "UserRegister" not in spec["components"]["schemas"]
    assert "role" in spec["components"]["schemas"]["UserPublic"]["required"]

    count = select(func.count()).select_from(User)
    before = db.exec(count).one()
    for headers in ({}, superuser_token_headers, normal_user_token_headers):
        data = {"email": random_email(), "password": random_lower_string()}
        response = client.post(url, headers=headers, json=data)
        assert response.status_code in {404, 405}
    assert db.exec(count).one() == before


def test_user_authentication_errors(client: TestClient) -> None:
    url = f"{settings.API_V1_STR}/users/me"
    assert client.get(url).status_code == 401
    headers = {"Authorization": f"Bearer {random_lower_string()}"}
    assert client.get(url, headers=headers).status_code == 403


def test_operator_cannot_list_or_edit_users(
    client: TestClient, normal_user_token_headers: dict[str, str], db: Session
) -> None:
    headers = normal_user_token_headers
    url = f"{settings.API_V1_STR}/users/"
    assert client.get(url, headers=headers).status_code == 403
    target = create_random_user(db)
    me = client.get(f"{url}me", headers=headers).json()
    for user_id in (target.id, me["id"]):
        response = client.patch(
            f"{url}{user_id}", headers=headers, json={"role": "admin"}
        )
        assert response.status_code == 403
    db.refresh(target)
    assert target.role == "operator"
    assert client.get(f"{url}me", headers=headers).json() == me


@pytest.mark.parametrize(
    "extra",
    [{"role": "admin"}, {"is_superuser": True}, {"is_active": False}],
)
def test_self_service_rejects_privilege_fields(
    client: TestClient,
    normal_user_token_headers: dict[str, str],
    extra: dict[str, object],
) -> None:
    url = f"{settings.API_V1_STR}/users/me"
    headers = normal_user_token_headers
    before = client.get(url, headers=headers).json()
    response = client.patch(
        url, headers=headers, json={"email": random_email(), **extra}
    )
    assert response.status_code == 422
    assert client.get(url, headers=headers).json() == before


@pytest.mark.parametrize(
    "extra", [{"role": None}, {"role": "owner"}, {"is_superuser": True}]
)
def test_admin_cannot_write_invalid_or_legacy_role(
    client: TestClient,
    db: Session,
    superuser_token_headers: dict[str, str],
    extra: dict[str, object],
) -> None:
    headers = superuser_token_headers
    url = f"{settings.API_V1_STR}/users/"
    email = random_email()
    data = {"email": email, "password": random_lower_string(), **extra}
    assert client.post(url, headers=headers, json=data).status_code == 422
    assert crud.get_user_by_email(session=db, email=email) is None
    target = create_random_user(db)
    assert (
        client.patch(f"{url}{target.id}", headers=headers, json=extra).status_code
        == 422
    )
    db.refresh(target)
    assert target.role == "operator"


def test_role_and_activation_changes_apply_to_existing_token(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    url = f"{settings.API_V1_STR}/users/"
    email = random_email()
    password = random_lower_string()
    data = {"email": email, "password": password, "role": "admin"}
    with patch("app.api.routes.users.send_email"):
        created = client.post(url, headers=superuser_token_headers, json=data)
    assert created.status_code == 200
    assert created.json()["role"] == "admin"
    target = f"{url}{created.json()['id']}"
    headers = user_authentication_headers(client=client, email=email, password=password)
    assert client.get(url, headers=headers).status_code == 200

    for role, expected in (("operator", 403), ("admin", 200)):
        updated = client.patch(
            target, headers=superuser_token_headers, json={"role": role}
        )
        assert updated.status_code == 200
        assert updated.json()["role"] == role
        assert client.get(f"{url}me", headers=headers).json()["role"] == role
        assert client.get(url, headers=headers).status_code == expected

    disabled = client.patch(
        target, headers=superuser_token_headers, json={"is_active": False}
    )
    assert disabled.status_code == 200
    assert disabled.json()["role"] == "admin"
    assert client.get(f"{url}me", headers=headers).status_code == 400


@pytest.mark.parametrize("change", [{"role": "operator"}, {"is_active": False}, None])
def test_admins_cannot_remove_each_other_concurrently(
    client: TestClient, migration_engine: Engine, change: dict[str, object] | None
) -> None:
    command.upgrade(Config("alembic.ini"), "head")
    admins = []
    with Session(migration_engine) as session:
        for _ in range(2):
            data = UserCreate(
                email=random_email(),
                password=random_lower_string(),
                role=UserRole.ADMIN,
            )
            admin = crud.create_user(session=session, user_create=data)
            session.commit()
            headers = user_authentication_headers(
                client=client, email=data.email, password=data.password
            )
            admins.append((admin.id, headers))

    # Ensure both requests pass initial authorization before either takes locks.
    ready = Barrier(2, timeout=10)

    def authorize(current_user: CurrentUser) -> User:
        admin = get_current_active_admin(current_user)
        ready.wait()
        return admin

    def remove_other_admin(index: int) -> int:
        headers = admins[index][1]
        url = f"{settings.API_V1_STR}/users/{admins[1 - index][0]}"
        if change is None:
            return client.delete(url, headers=headers).status_code
        return client.patch(url, headers=headers, json=change).status_code

    with (
        patch.dict(app.dependency_overrides, {get_current_active_admin: authorize}),
        ThreadPoolExecutor(max_workers=2) as pool,
    ):
        assert sorted(pool.map(remove_other_admin, range(2))) == [200, 409]
    with Session(migration_engine) as session:
        active = select(User).where(User.is_active, User.role == UserRole.ADMIN)
        assert len(session.exec(active).all()) == 1


def test_update_user(
    client: TestClient, superuser_token_headers: dict[str, str], db: Session
) -> None:
    username = random_email()
    password = random_lower_string()
    user_in = UserCreate(email=username, password=password)
    user = crud.create_user(session=db, user_create=user_in)
    db.commit()

    data = {"full_name": "Updated_full_name"}
    r = client.patch(
        f"{settings.API_V1_STR}/users/{user.id}",
        headers=superuser_token_headers,
        json=data,
    )
    assert r.status_code == 200
    updated_user = r.json()

    assert updated_user["full_name"] == "Updated_full_name"

    user_query = select(User).where(User.email == username)
    user_db = db.exec(user_query).first()
    db.refresh(user_db)
    assert user_db
    assert user_db.full_name == "Updated_full_name"


def test_update_user_not_exists(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    data = {"full_name": "Updated_full_name"}
    r = client.patch(
        f"{settings.API_V1_STR}/users/{uuid.uuid4()}",
        headers=superuser_token_headers,
        json=data,
    )
    assert r.status_code == 404
    assert r.json()["detail"] == "The user with this id does not exist in the system"


def test_update_user_email_exists(
    client: TestClient, superuser_token_headers: dict[str, str], db: Session
) -> None:
    username = random_email()
    password = random_lower_string()
    user_in = UserCreate(email=username, password=password)
    user = crud.create_user(session=db, user_create=user_in)
    db.commit()

    username2 = random_email()
    password2 = random_lower_string()
    user_in2 = UserCreate(email=username2, password=password2)
    user2 = crud.create_user(session=db, user_create=user_in2)
    db.commit()

    data = {"email": user2.email}
    r = client.patch(
        f"{settings.API_V1_STR}/users/{user.id}",
        headers=superuser_token_headers,
        json=data,
    )
    assert r.status_code == 409
    assert r.json()["detail"] == "User with this email already exists"


def test_delete_user_me(client: TestClient, db: Session) -> None:
    username = random_email()
    password = random_lower_string()
    user_in = UserCreate(email=username, password=password)
    user = crud.create_user(session=db, user_create=user_in)
    db.commit()
    user_id = user.id

    headers = user_authentication_headers(
        client=client, email=username, password=password
    )

    r = client.delete(
        f"{settings.API_V1_STR}/users/me",
        headers=headers,
    )
    assert r.status_code == 200
    deleted_user = r.json()
    assert deleted_user["message"] == "User deleted successfully"
    result = db.exec(select(User).where(User.id == user_id)).first()
    assert result is None

    assert (
        client.get(f"{settings.API_V1_STR}/users/me", headers=headers).status_code
        == 404
    )


def test_admin_cannot_delete_me(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    r = client.delete(
        f"{settings.API_V1_STR}/users/me",
        headers=superuser_token_headers,
    )
    assert r.status_code == 403
    assert (
        client.get(
            f"{settings.API_V1_STR}/users/me", headers=superuser_token_headers
        ).status_code
        == 200
    )


def test_admin_can_delete_another_user(
    client: TestClient, superuser_token_headers: dict[str, str], db: Session
) -> None:
    username = random_email()
    password = random_lower_string()
    user_in = UserCreate(email=username, password=password)
    user = crud.create_user(session=db, user_create=user_in)
    db.commit()
    user_id = user.id
    r = client.delete(
        f"{settings.API_V1_STR}/users/{user_id}",
        headers=superuser_token_headers,
    )
    assert r.status_code == 200
    deleted_user = r.json()
    assert deleted_user["message"] == "User deleted successfully"
    result = db.exec(select(User).where(User.id == user_id)).first()
    assert result is None


def test_delete_user_not_found(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    r = client.delete(
        f"{settings.API_V1_STR}/users/{uuid.uuid4()}",
        headers=superuser_token_headers,
    )
    assert r.status_code == 404
    assert r.json()["detail"] == "User not found"


def test_admin_cannot_manage_own_account_by_id(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    headers = superuser_token_headers
    url = f"{settings.API_V1_STR}/users/"
    me = client.get(f"{url}me", headers=headers).json()
    target = f"{url}{me['id']}"
    for data in ({"full_name": "Updated"}, {"role": "operator"}, {"is_active": False}):
        assert client.patch(target, headers=headers, json=data).status_code == 403
    assert client.delete(target, headers=headers).status_code == 403
    assert client.get(f"{url}me", headers=headers).json() == me


def test_delete_user_without_privileges(
    client: TestClient, normal_user_token_headers: dict[str, str], db: Session
) -> None:
    username = random_email()
    password = random_lower_string()
    user_in = UserCreate(email=username, password=password)
    user = crud.create_user(session=db, user_create=user_in)
    db.commit()

    r = client.delete(
        f"{settings.API_V1_STR}/users/{user.id}",
        headers=normal_user_token_headers,
    )
    assert r.status_code == 403
    assert r.json()["detail"] == "The user doesn't have enough privileges"
