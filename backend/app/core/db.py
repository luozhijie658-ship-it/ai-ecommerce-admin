from sqlmodel import Session, create_engine, select

from app import crud
from app.audit import SYSTEM, append_audit
from app.core.config import settings
from app.models import User, UserCreate, UserRole

engine = create_engine(str(settings.DATABASE_URL), pool_pre_ping=True)


# make sure all SQLModel models are imported (app.models) before initializing DB
# otherwise, SQLModel might fail to initialize relationships properly
# for more details: https://github.com/fastapi/full-stack-fastapi-template/issues/28


def init_db(session: Session) -> None:
    # Tables should be created with Alembic migrations
    # But if you don't want to use migrations, create
    # the tables un-commenting the next lines
    # from sqlmodel import SQLModel

    # This works because the models are already imported and registered from app.models
    # SQLModel.metadata.create_all(engine)

    if session.exec(select(User.id).limit(1)).first() is not None:
        active_admin = (
            select(User.id).where(User.role == UserRole.ADMIN, User.is_active).limit(1)
        )
        if session.exec(active_admin).first() is None:
            raise RuntimeError("No active administrator found")
        return

    user_in = UserCreate(
        email=settings.FIRST_SUPERUSER,
        password=settings.FIRST_SUPERUSER_PASSWORD,
        role=UserRole.ADMIN,
        is_active=True,
    )
    user = crud.create_user(session=session, user_create=user_in)
    append_audit(session, SYSTEM, "user.create", user.id, {})
    session.commit()
