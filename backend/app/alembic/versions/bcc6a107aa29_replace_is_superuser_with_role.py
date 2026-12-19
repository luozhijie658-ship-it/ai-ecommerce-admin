"""replace is_superuser with role

Revision ID: bcc6a107aa29
Revises: fe56fa70289e
Create Date: 2026-12-20 02:13:26.817970

"""

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "bcc6a107aa29"
down_revision = "fe56fa70289e"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("user", sa.Column("role", sa.String(16), nullable=True))
    op.execute("""
        DO $$
        DECLARE
            total bigint;
            admins bigint;
        BEGIN
            SELECT count(*), count(*) FILTER (WHERE is_superuser)
              INTO total, admins FROM "user";
            UPDATE "user" SET role = CASE WHEN is_superuser THEN 'admin' ELSE 'operator' END;

            IF EXISTS (
                SELECT 1 FROM "user"
                HAVING count(*) <> total
                    OR count(*) FILTER (WHERE role = 'admin') <> admins
                    OR count(*) FILTER (WHERE role = 'operator') <> total - admins
                    OR bool_or(is_superuser IS DISTINCT FROM (role = 'admin'))
            ) THEN
                RAISE EXCEPTION 'User role backfill verification failed';
            END IF;
            IF total > 0 AND NOT EXISTS (
                SELECT 1 FROM "user" WHERE role = 'admin' AND is_active
            ) THEN
                RAISE EXCEPTION 'No active administrator found';
            END IF;
        END $$;
    """)
    op.alter_column("user", "role", nullable=False, server_default="operator")
    op.create_check_constraint("ck_user_role", "user", "role IN ('admin', 'operator')")
    op.drop_column("user", "is_superuser")


def downgrade() -> None:
    op.add_column("user", sa.Column("is_superuser", sa.Boolean(), nullable=True))
    op.execute("UPDATE \"user\" SET is_superuser = (role = 'admin')")
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM "user" WHERE is_superuser IS DISTINCT FROM (role = 'admin')
            ) THEN
                RAISE EXCEPTION 'User role downgrade verification failed';
            END IF;
        END $$;
    """)
    op.alter_column("user", "is_superuser", nullable=False)
    op.drop_constraint("ck_user_role", "user", type_="check")
    op.drop_column("user", "role")
