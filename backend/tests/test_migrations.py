import uuid
from argparse import Namespace

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, inspect, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlmodel import Session, select

from app.core.config import settings
from app.core.db import init_db
from app.core.security import get_password_hash, verify_password
from app.models import User, UserRole
from tests.utils.utils import random_email, random_lower_string

BASELINE = "fe56fa70289e"
ROLES = "bcc6a107aa29"


def test_empty_database_bootstraps_only_once(migration_engine: Engine) -> None:
    command.upgrade(Config("alembic.ini"), "head")
    with Session(migration_engine) as session:
        init_db(session)
        admin = session.exec(select(User)).one()
        assert admin.is_active and admin.role == UserRole.ADMIN
        assert admin.email == settings.FIRST_SUPERUSER
        assert verify_password(
            settings.FIRST_SUPERUSER_PASSWORD, admin.hashed_password
        )[0]

        admin.email = random_email()
        session.commit()
        init_db(session)
        assert session.exec(select(User)).one().email != settings.FIRST_SUPERUSER

        other = User(
            email=settings.FIRST_SUPERUSER,
            hashed_password=get_password_hash(random_lower_string()),
        )
        session.add(other)
        session.commit()
        init_db(session)
        assert other.role == UserRole.OPERATOR

        admin.is_active = False
        session.commit()
        with pytest.raises(RuntimeError, match="No active administrator"):
            init_db(session)
        assert other.role == UserRole.OPERATOR


def test_upgrade_and_downgrade_preserve_users_and_items(
    migration_engine: Engine,
) -> None:
    config = Config("alembic.ini")
    command.upgrade(config, BASELINE)
    password_hash = get_password_hash(random_lower_string())
    admin_id, inactive_id, operator_id, item_id = (uuid.uuid4() for _ in range(4))
    with migration_engine.begin() as conn:
        conn.execute(
            text("""INSERT INTO "user" (id, email, hashed_password, is_active, is_superuser)
                    VALUES (:id, :email, :hashed, :active, :admin)"""),
            [
                {
                    "id": uid,
                    "email": random_email(),
                    "hashed": password_hash,
                    "active": uid != inactive_id,
                    "admin": uid != operator_id,
                }
                for uid in (admin_id, inactive_id, operator_id)
            ],
        )
        conn.execute(
            text("INSERT INTO item (id, title, owner_id) VALUES (:id, 'keep', :owner)"),
            {"id": item_id, "owner": operator_id},
        )

    command.upgrade(config, "head")
    with Session(migration_engine) as session:
        users = session.exec(select(User)).all()
        assert {u.id: (u.role, u.is_active) for u in users} == {
            admin_id: (UserRole.ADMIN, True),
            inactive_id: (UserRole.ADMIN, False),
            operator_id: (UserRole.OPERATOR, True),
        }
        assert all(u.hashed_password == password_hash for u in users)

    new_id = uuid.uuid4()
    with migration_engine.begin() as conn:
        conn.execute(
            text("""UPDATE "user" SET role = 'admin' WHERE id = :id"""),
            {"id": operator_id},
        )
        role = conn.execute(
            text("""INSERT INTO "user" (id, email, hashed_password, is_active)
                    VALUES (:id, :email, :hashed, true) RETURNING role"""),
            {"id": new_id, "email": random_email(), "hashed": password_hash},
        ).scalar_one()
        assert role == "operator"
        status = conn.execute(
            text("""INSERT INTO products
                    (id, name, category, source_platform, cost_price, sale_price, created_at, updated_at)
                    VALUES (:id, 'cup', 'cups', 'shop', 0, 1, now(), now()) RETURNING status"""),
            {"id": uuid.uuid4()},
        ).scalar_one()
        assert status == "pending_review"

    for sql in (
        """UPDATE "user" SET role = 'unknown'""",
        "UPDATE products SET status = 'unknown'",
        "UPDATE products SET cost_price = -1",
        "UPDATE products SET sale_price = -1",
    ):
        with pytest.raises(IntegrityError), migration_engine.begin() as conn:
            conn.execute(text(sql))

    config.cmd_opts = Namespace(x=["audit_archived=true"])
    command.downgrade(config, ROLES)
    assert not inspect(migration_engine).has_table("products")
    with migration_engine.connect() as conn:
        assert (
            conn.scalar(text("""SELECT count(*) FROM "user" WHERE role = 'admin'"""))
            == 3
        )

    command.downgrade(config, BASELINE)
    with migration_engine.connect() as conn:
        rows = conn.execute(text('SELECT id, is_superuser, is_active FROM "user"'))
        assert set(rows) == {
            (admin_id, True, True),
            (inactive_id, True, False),
            (operator_id, True, True),
            (new_id, False, True),
        }
        assert conn.execute(text("SELECT id, owner_id FROM item")).one() == (
            item_id,
            operator_id,
        )


def test_upgrade_aborts_without_active_admin(migration_engine: Engine) -> None:
    config = Config("alembic.ini")
    command.upgrade(config, BASELINE)
    with migration_engine.begin() as conn:
        conn.execute(
            text("""INSERT INTO "user" (id, email, hashed_password, is_active, is_superuser)
                    VALUES (:id, :email, :hashed, false, true)"""),
            {
                "id": uuid.uuid4(),
                "email": random_email(),
                "hashed": get_password_hash(random_lower_string()),
            },
        )
    with pytest.raises(DBAPIError, match="No active administrator"):
        command.upgrade(config, "head")
    columns = {c["name"] for c in inspect(migration_engine).get_columns("user")}
    assert "role" not in columns and "is_superuser" in columns
    with migration_engine.connect() as conn:
        assert conn.scalar(text("SELECT version_num FROM alembic_version")) == BASELINE
