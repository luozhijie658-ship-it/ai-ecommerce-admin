import logging
import re
import socket
from threading import Thread
from unittest.mock import patch

import httpx
import pytest
import uvicorn
from fastapi import Response
from fastapi.testclient import TestClient
from pwdlib.hashers.bcrypt import BcryptHasher
from sqlmodel import Session

from app.core.config import settings
from app.core.security import get_password_hash, verify_password
from app.crud import create_user
from app.models import User, UserCreate
from app.utils import generate_password_reset_token, generate_reset_password_email
from tests.utils.utils import random_email, random_lower_string


def test_get_access_token(client: TestClient) -> None:
    login_data = {
        "username": settings.FIRST_SUPERUSER,
        "password": settings.FIRST_SUPERUSER_PASSWORD,
    }
    r = client.post(f"{settings.API_V1_STR}/login/access-token", data=login_data)
    tokens = r.json()
    assert r.status_code == 200
    assert "access_token" in tokens
    assert tokens["access_token"]


def test_get_access_token_incorrect_password(client: TestClient) -> None:
    login_data = {
        "username": settings.FIRST_SUPERUSER,
        "password": random_lower_string(),
    }
    r = client.post(f"{settings.API_V1_STR}/login/access-token", data=login_data)
    assert r.status_code == 400


def test_use_access_token(
    client: TestClient,
    superuser_token_headers: dict[str, str],
    normal_user_token_headers: dict[str, str],
) -> None:
    for headers, role in (
        (superuser_token_headers, "admin"),
        (normal_user_token_headers, "operator"),
    ):
        r = client.post(f"{settings.API_V1_STR}/login/test-token", headers=headers)
        assert r.status_code == 200
        assert r.json()["role"] == role
        assert "email" in r.json()
        assert "is_superuser" not in r.json()


def test_admin_only_email_routes(
    client: TestClient,
    superuser_token_headers: dict[str, str],
    normal_user_token_headers: dict[str, str],
) -> None:
    preview = f"{settings.API_V1_STR}/password-recovery-html-content/{settings.FIRST_SUPERUSER}"
    assert client.post(preview, headers=normal_user_token_headers).status_code == 403
    with patch.object(settings, "PROJECT_NAME", "商品库"):
        response = client.post(preview, headers=superuser_token_headers)
    assert response.status_code == 200
    assert response.headers["subject"].isascii()

    url = f"{settings.API_V1_STR}/utils/test-email/"
    params = {"email_to": random_email()}
    with patch("app.api.routes.utils.send_email") as send:
        rejected = client.post(url, params=params, headers=normal_user_token_headers)
        assert rejected.status_code == 403
        send.assert_not_called()
        accepted = client.post(url, params=params, headers=superuser_token_headers)
        assert accepted.status_code == 201
        send.assert_called_once()


def test_recovery_password(client: TestClient) -> None:
    with patch("app.api.routes.login.send_email") as send:
        r = client.post(
            f"{settings.API_V1_STR}/password-recovery/{settings.FIRST_SUPERUSER}"
        )
        assert r.status_code == 200
        assert r.json() == {
            "message": "If that email is registered, we sent a password recovery link"
        }
        send.assert_called_once()


def test_recovery_password_user_not_exists(client: TestClient) -> None:
    with patch("app.api.routes.login.send_email") as send:
        r = client.post(f"{settings.API_V1_STR}/password-recovery/{random_email()}")
        send.assert_not_called()
    # Should return 200 with generic message to prevent email enumeration attacks
    assert r.status_code == 200
    assert r.json() == {
        "message": "If that email is registered, we sent a password recovery link"
    }


def test_reset_link_keeps_token_out_of_access_log(
    caplog: pytest.LogCaptureFixture,
) -> None:
    email = random_email()
    token = generate_password_reset_token(email)
    # Use a real HTTP request and Uvicorn's access logger without requiring a UI build.
    config = uvicorn.Config(Response(), log_config=None, lifespan="off", ws="none")
    server = uvicorn.Server(config)
    with socket.create_server(("127.0.0.1", 0)) as sock:
        host = f"http://127.0.0.1:{sock.getsockname()[1]}"
        with patch.object(settings, "FRONTEND_HOST", host):
            html = generate_reset_password_email(email, email, token).html_content
        link = re.search(r'href="([^"]+/reset-password[^"]*)"', html)
        assert link

        caplog.set_level(logging.INFO, logger="uvicorn.access")
        thread = Thread(target=server.run, kwargs={"sockets": [sock]})
        thread.start()
        try:
            assert httpx.get(link[1], trust_env=False).status_code == 200
        finally:
            server.should_exit = True
            thread.join()

    access_log = "\n".join(
        r.getMessage() for r in caplog.records if r.name == "uvicorn.access"
    )
    assert "GET /reset-password HTTP/" in access_log
    assert token not in access_log
    assert link[1] == f"{host}/reset-password#token={token}"


def test_reset_password(client: TestClient, db: Session) -> None:
    email = random_email()
    password = random_lower_string()
    new_password = random_lower_string()

    user_create = UserCreate(
        email=email,
        full_name="Test User",
        password=password,
        is_active=True,
    )
    user = create_user(session=db, user_create=user_create)
    db.commit()
    token = generate_password_reset_token(email=email)
    data = {"new_password": new_password, "token": token}

    r = client.post(f"{settings.API_V1_STR}/reset-password/", json=data)

    assert r.status_code == 200
    assert r.json() == {"message": "Password updated successfully"}

    db.refresh(user)
    verified, _ = verify_password(new_password, user.hashed_password)
    assert verified


def test_reset_password_invalid_token(client: TestClient) -> None:
    data = {"new_password": random_lower_string(), "token": random_lower_string()}
    r = client.post(f"{settings.API_V1_STR}/reset-password/", json=data)
    response = r.json()

    assert "detail" in response
    assert r.status_code == 400
    assert response["detail"] == "Invalid token"


def test_login_with_bcrypt_password_upgrades_to_argon2(
    client: TestClient, db: Session
) -> None:
    """Test that logging in with a bcrypt password hash upgrades it to argon2."""
    email = random_email()
    password = random_lower_string()

    # Create a bcrypt hash directly (simulating legacy password)
    bcrypt_hasher = BcryptHasher()
    bcrypt_hash = bcrypt_hasher.hash(password)
    assert bcrypt_hash.startswith("$2")  # bcrypt hashes start with $2

    user = User(email=email, hashed_password=bcrypt_hash, is_active=True)
    db.add(user)
    db.commit()
    db.refresh(user)

    assert user.hashed_password.startswith("$2")

    login_data = {"username": email, "password": password}
    r = client.post(f"{settings.API_V1_STR}/login/access-token", data=login_data)
    assert r.status_code == 200
    tokens = r.json()
    assert "access_token" in tokens

    db.refresh(user)

    # Verify the hash was upgraded to argon2
    assert user.hashed_password.startswith("$argon2")

    verified, updated_hash = verify_password(password, user.hashed_password)
    assert verified
    # Should not need another update since it's already argon2
    assert updated_hash is None


def test_login_with_argon2_password_keeps_hash(client: TestClient, db: Session) -> None:
    """Test that logging in with an argon2 password hash does not update it."""
    email = random_email()
    password = random_lower_string()

    # Create an argon2 hash (current default)
    argon2_hash = get_password_hash(password)
    assert argon2_hash.startswith("$argon2")

    # Create user with argon2 hash
    user = User(email=email, hashed_password=argon2_hash, is_active=True)
    db.add(user)
    db.commit()
    db.refresh(user)

    original_hash = user.hashed_password

    login_data = {"username": email, "password": password}
    r = client.post(f"{settings.API_V1_STR}/login/access-token", data=login_data)
    assert r.status_code == 200
    tokens = r.json()
    assert "access_token" in tokens

    db.refresh(user)

    assert user.hashed_password == original_hash
    assert user.hashed_password.startswith("$argon2")
