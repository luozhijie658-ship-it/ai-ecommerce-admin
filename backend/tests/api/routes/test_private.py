from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlmodel import Session, func, select

from app.api.main import create_api_router
from app.core.config import settings
from app.models import User, UserRole
from tests.utils.utils import random_email, random_lower_string


def test_development_can_create_only_operators(client: TestClient, db: Session) -> None:
    url = f"{settings.API_V1_STR}/private/users/"
    data = {
        "email": random_email(),
        "password": random_lower_string(),
        "full_name": "Test Operator",
    }
    for extra in ({"role": "admin"}, {"is_superuser": True}):
        assert client.post(url, json={**data, **extra}).status_code == 422

    r = client.post(url, json=data)
    assert r.status_code == 200
    assert r.json()["role"] == "operator"

    user = db.exec(select(User).where(User.email == data["email"])).one()
    assert str(user.id) == r.json()["id"]
    assert user.full_name == data["full_name"]
    assert user.role == UserRole.OPERATOR


def test_production_excludes_account_registration(db: Session) -> None:
    with patch.object(settings, "FASTAPI_ENV", None):
        production = FastAPI()
        production.include_router(create_api_router(), prefix=settings.API_V1_STR)
        paths = production.openapi()["paths"]
        assert f"{settings.API_V1_STR}/users/" in paths
        count = select(func.count()).select_from(User)
        before = db.exec(count).one()
        with TestClient(production) as client:
            for path in ("/users/signup", "/private/users/"):
                url = f"{settings.API_V1_STR}{path}"
                assert url not in paths
                data = {
                    "email": random_email(),
                    "password": random_lower_string(),
                    "full_name": "Test User",
                }
                assert client.post(url, json=data).status_code in {404, 405}
        assert db.exec(count).one() == before
