"""append only audit logs

Revision ID: 5350dc1bb692
Revises: a71c6d5f6cbe
Create Date: 2026-12-21 05:53:34.849321

"""

from alembic import context, op

# revision identifiers, used by Alembic.
revision = "5350dc1bb692"
down_revision = "a71c6d5f6cbe"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(r"""
        CREATE TABLE audit_logs (
            id UUID PRIMARY KEY,
            actor_id UUID,
            actor_email VARCHAR(255),
            actor_role VARCHAR(16),
            action VARCHAR(64) NOT NULL,
            resource_type VARCHAR(32) NOT NULL,
            resource_id UUID,
            summary VARCHAR(255) NOT NULL,
            detail_json JSONB NOT NULL,
            ip_address INET,
            created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
            CONSTRAINT ck_audit_logs_summary CHECK (
                summary ~ '[^[:space:]]' AND summary !~ E'[\r\n]'),
            CONSTRAINT ck_audit_logs_action CHECK (
                action ~ '^[a-z_]+[.][a-z_]+$' AND resource_type = split_part(action, '.', 1)),
            CONSTRAINT ck_audit_logs_resource CHECK (
                CASE WHEN action = 'auth.login_success'
                     THEN actor_id IS NOT NULL AND resource_id IS NOT NULL AND resource_id = actor_id
                     WHEN resource_type = 'auth' OR action = 'audit_log.export'
                     THEN resource_id IS NULL ELSE resource_id IS NOT NULL END),
            CONSTRAINT ck_audit_logs_detail CHECK (
                jsonb_typeof(detail_json) = 'object' AND octet_length(detail_json::text) <= 4096
                AND detail_json->>'source' IS NOT NULL
                AND detail_json->>'source' IN ('user','anonymous','worker','rpa_client','system')),
            CONSTRAINT ck_audit_logs_actor CHECK (
                CASE WHEN detail_json->>'source' = 'user' THEN
                actor_id IS NOT NULL AND actor_email IS NOT NULL AND actor_email ~ '[^[:space:]]'
                AND actor_role IS NOT NULL AND actor_role IN ('admin','operator')
                ELSE actor_id IS NULL AND actor_email IS NULL AND actor_role IS NULL END),
            CONSTRAINT ck_audit_logs_ip CHECK (
                ip_address IS NULL OR (detail_json->>'source' NOT IN ('worker','system')
                AND masklen(ip_address) = CASE family(ip_address) WHEN 4 THEN 32 ELSE 128 END))
        )
    """)
    for suffix, prefix in (
        ("created", ""),
        ("action", "action, "),
        ("resource", "resource_type, "),
    ):
        op.execute(
            f"CREATE INDEX ix_audit_logs_{suffix} ON audit_logs ({prefix}created_at DESC, id DESC)"
        )
    op.execute("""CREATE INDEX ix_audit_logs_actor_email ON audit_logs
                  (lower(actor_email), created_at DESC, id DESC) WHERE actor_email IS NOT NULL""")
    op.execute("""
        CREATE FUNCTION protect_audit_logs() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'audit_logs is append only';
        END $$""")
    op.execute("""CREATE TRIGGER audit_logs_append_only
        BEFORE UPDATE OR DELETE OR TRUNCATE ON audit_logs
        FOR EACH STATEMENT EXECUTE FUNCTION protect_audit_logs()""")


def downgrade() -> None:
    # Never wait behind a running export or writer. An operator must first
    # quiesce the service and verify the raw archive, including the last row.
    if context.get_x_argument(as_dictionary=True).get("audit_archived") != "true":
        raise RuntimeError(
            "Verify archive and stop writes before using -x audit_archived=true"
        )
    op.execute("LOCK TABLE audit_logs IN ACCESS EXCLUSIVE MODE NOWAIT")
    op.execute("DROP TRIGGER audit_logs_append_only ON audit_logs")
    op.execute("DROP FUNCTION protect_audit_logs()")
    for suffix in ("created", "action", "resource", "actor_email"):
        op.drop_index(f"ix_audit_logs_{suffix}", table_name="audit_logs")
    op.drop_table("audit_logs")
