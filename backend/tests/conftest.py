import secrets
import uuid
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from pydantic import PostgresDsn, SecretStr
from sqlalchemy import Engine
from sqlmodel import Session, create_engine

from app.api import deps
from app.core.config import settings
from app.core.db import engine, init_db
from app.main import app
from tests.utils.user import authentication_token_from_email
from tests.utils.utils import get_superuser_token_headers


@contextmanager
def temporary_database() -> Generator[Engine]:
    # API requests need separate connections for row-lock tests. Never clean up
    # application tables: migrate and drop only a database created by this run.
    name = f"pytest_{uuid.uuid4().hex}"
    url = engine.url.set(database=name)
    test_engine = create_engine(url)
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        conn.exec_driver_sql(f'CREATE DATABASE "{name}"')
        try:
            with (
                patch.object(
                    settings,
                    "DATABASE_URL",
                    PostgresDsn(url.render_as_string(hide_password=False)),
                ),
                patch.object(deps, "engine", test_engine),
            ):
                yield test_engine
        finally:
            test_engine.dispose()
            conn.exec_driver_sql(f'DROP DATABASE "{name}"')


@pytest.fixture
def migration_engine() -> Generator[Engine]:
    with temporary_database() as test_engine:
        yield test_engine


@pytest.fixture(scope="session", autouse=True)
def db() -> Generator[Session]:
    with (
        temporary_database() as test_engine,
        Session(test_engine) as session,
        patch.object(settings, "LISTING_PROVIDER", "mock"),
        patch.object(settings, "SUPPORT_LLM_PROVIDER", "mock"),
        patch.object(settings, "SUPPORT_LLM_BASE_URL", ""),
        patch.object(settings, "SUPPORT_LLM_API_KEY", SecretStr("")),
        patch.object(settings, "SUPPORT_LLM_MODEL", ""),
        TemporaryDirectory() as export_dir,
        patch.object(settings, "RPA_EXPORT_ROOT", Path(export_dir)),
        patch.object(settings, "RPA_EXECUTOR", "mock"),
        patch.object(settings, "RPA_CLIENT_URL", None),
        patch.object(settings, "SECRET_KEY", secrets.token_urlsafe(32)),
        patch.object(settings, "FIRST_SUPERUSER_PASSWORD", secrets.token_urlsafe(24)),
    ):
        command.upgrade(Config("alembic.ini"), "head")
        init_db(session)
        yield session


@pytest.fixture(scope="module")
def client() -> Generator[TestClient]:
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="module")
def superuser_token_headers(client: TestClient) -> dict[str, str]:
    return get_superuser_token_headers(client)


@pytest.fixture(scope="module")
def normal_user_token_headers(client: TestClient, db: Session) -> dict[str, str]:
    return authentication_token_from_email(
        client=client, email=settings.EMAIL_TEST_USER, db=db
    )
