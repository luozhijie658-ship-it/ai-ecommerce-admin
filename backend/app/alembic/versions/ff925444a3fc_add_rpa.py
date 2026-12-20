"""add rpa

Revision ID: ff925444a3fc
Revises: 33d5ee994f09
Create Date: 2026-12-20 22:02:42.804689

"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = "ff925444a3fc"
down_revision = "33d5ee994f09"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "rpa_tasks",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("attempt_no", sa.Integer(), server_default="1", nullable=False),
        sa.Column("provider", sa.String(length=16), nullable=False),
        sa.Column(
            "status", sa.String(length=16), server_default="queued", nullable=False
        ),
        sa.Column("dispatched_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("duration_ms", sa.BigInteger(), nullable=True),
        sa.Column(
            "result",
            postgresql.JSONB(none_as_null=True, astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("error_detail", sa.String(length=1000), nullable=True),
        sa.Column("export_file_path", sa.String(length=2048), nullable=True),
        sa.Column("scenario", sa.String(length=32), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("payload_hash", sa.String(length=64), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column("requested_by", sa.Uuid(), nullable=True),
        sa.Column("idempotency_key", sa.Uuid(), nullable=False),
        sa.Column("max_retries", sa.Integer(), server_default="2", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("queued_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_heartbeat_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("lease_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("next_retry_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "(dispatched_at IS NULL) = (status = 'queued') AND (started_at IS NULL) = (status IN ('queued','dispatched')) AND (finished_at IS NOT NULL) = (status IN ('succeeded','failed')) AND (duration_ms IS NOT NULL) = (finished_at IS NOT NULL) AND started_at >= dispatched_at AND finished_at >= started_at AND duration_ms >= 0",
            name="ck_rpa_tasks_times",
        ),
        sa.CheckConstraint(
            "(error_code IS NOT NULL) = (status = 'failed') AND (error_detail IS NOT NULL) = (status = 'failed') AND error_code ~ '[^[:space:]]' AND error_detail ~ '[^[:space:]]'",
            name="ck_rpa_tasks_error",
        ),
        sa.CheckConstraint(
            "(export_file_path IS NOT NULL) = (scenario='report_export' AND status='succeeded')",
            name="ck_rpa_tasks_export",
        ),
        sa.CheckConstraint(
            "(lease_until IS NOT NULL) = (status IN ('dispatched','running')) AND lease_until >= dispatched_at AND last_heartbeat_at >= dispatched_at",
            name="ck_rpa_tasks_lease",
        ),
        sa.CheckConstraint(
            "export_file_path IS NULL OR (status = 'succeeded' AND export_file_path ~ '^([A-Za-z0-9_-]+/)*[A-Za-z0-9_-]+[.](csv|xlsx)$')",
            name="ck_rpa_tasks_path",
        ),
        sa.CheckConstraint(
            "jsonb_typeof(payload)='object' AND payload_hash ~ '^[0-9a-f]{64}$'",
            name="ck_rpa_tasks_payload",
        ),
        sa.CheckConstraint(
            "status <> 'succeeded' OR scenario <> 'listing_form' OR "
            "(result IS NOT NULL AND jsonb_typeof(result)='object' AND "
            "(result ? 'submitted_count' OR result ? 'products'))",
            name="ck_rpa_tasks_submission",
        ),
        sa.CheckConstraint(
            "provider IN ('mock','yingdao')", name="ck_rpa_tasks_provider"
        ),
        sa.CheckConstraint(
            "scenario IN ('listing_form','report_export')", name="ck_rpa_tasks_scenario"
        ),
        sa.CheckConstraint(
            "status IN ('queued','dispatched','running','succeeded','failed')",
            name="ck_rpa_tasks_status",
        ),
        sa.CheckConstraint("attempt_no >= 1", name="ck_rpa_tasks_attempt"),
        sa.CheckConstraint(
            "max_retries BETWEEN 0 AND 10 AND attempt_no <= max_retries + 1",
            name="ck_rpa_tasks_retries",
        ),
        sa.CheckConstraint(
            "queued_at >= created_at AND dispatched_at >= queued_at",
            name="ck_rpa_tasks_queue",
        ),
        sa.ForeignKeyConstraint(["requested_by"], ["user.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_rpa_tasks_created",
        "rpa_tasks",
        [sa.literal_column("created_at DESC"), sa.literal_column("id DESC")],
        unique=False,
    )
    op.create_index(
        "ix_rpa_tasks_lease", "rpa_tasks", ["status", "lease_until", "id"], unique=False
    )
    op.create_index(
        "ix_rpa_tasks_queue", "rpa_tasks", ["status", "queued_at", "id"], unique=False
    )
    op.create_index(
        "ix_rpa_tasks_requester",
        "rpa_tasks",
        [
            "requested_by",
            sa.literal_column("created_at DESC"),
            sa.literal_column("id DESC"),
        ],
        unique=False,
    )
    op.create_index(
        "uq_rpa_tasks_request",
        "rpa_tasks",
        ["requested_by", "idempotency_key"],
        unique=True,
    )
    op.create_table(
        "rpa_tokens",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("token_id", sa.String(length=64), nullable=False),
        sa.Column("token_hash", sa.String(length=128), nullable=False),
        sa.Column("scopes", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            'scopes IN (\'["pull"]\'::jsonb, \'["callback"]\'::jsonb,\n               \'["pull","callback"]\'::jsonb, \'["callback","pull"]\'::jsonb)',
            name="ck_rpa_tokens_scopes",
        ),
        sa.ForeignKeyConstraint(["created_by"], ["user.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash", name="uq_rpa_tokens_hash"),
        sa.UniqueConstraint("token_id", name="uq_rpa_tokens_token_id"),
    )
    op.create_table(
        "rpa_execution_logs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("attempt_no", sa.Integer(), server_default="1", nullable=False),
        sa.Column("provider", sa.String(length=16), nullable=False),
        sa.Column(
            "status", sa.String(length=16), server_default="queued", nullable=False
        ),
        sa.Column("dispatched_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("duration_ms", sa.BigInteger(), nullable=True),
        sa.Column(
            "result",
            postgresql.JSONB(none_as_null=True, astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("error_detail", sa.String(length=1000), nullable=True),
        sa.Column("export_file_path", sa.String(length=2048), nullable=True),
        sa.Column("task_id", sa.Uuid(), nullable=False),
        sa.Column("executor_id", sa.String(length=128), nullable=True),
        sa.Column("device_id", sa.String(length=128), nullable=True),
        sa.Column("callback_id", sa.Uuid(), nullable=True),
        sa.CheckConstraint(
            "(dispatched_at IS NULL) = (status = 'queued') AND (started_at IS NULL) = (status IN ('queued','dispatched')) AND (finished_at IS NOT NULL) = (status IN ('succeeded','failed')) AND (duration_ms IS NOT NULL) = (finished_at IS NOT NULL) AND started_at >= dispatched_at AND finished_at >= started_at AND duration_ms >= 0",
            name="ck_rpa_execution_logs_times",
        ),
        sa.CheckConstraint(
            "(error_code IS NOT NULL) = (status = 'failed') AND (error_detail IS NOT NULL) = (status = 'failed') AND error_code ~ '[^[:space:]]' AND error_detail ~ '[^[:space:]]'",
            name="ck_rpa_execution_logs_error",
        ),
        sa.CheckConstraint(
            "export_file_path IS NULL OR (status = 'succeeded' AND export_file_path ~ '^([A-Za-z0-9_-]+/)*[A-Za-z0-9_-]+[.](csv|xlsx)$')",
            name="ck_rpa_execution_logs_path",
        ),
        sa.CheckConstraint(
            "provider IN ('mock','yingdao')", name="ck_rpa_execution_logs_provider"
        ),
        sa.CheckConstraint(
            "status IN ('queued','dispatched','running','succeeded','failed')",
            name="ck_rpa_execution_logs_status",
        ),
        sa.CheckConstraint("attempt_no >= 1", name="ck_rpa_execution_logs_attempt"),
        sa.ForeignKeyConstraint(["task_id"], ["rpa_tasks.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "task_id", "attempt_no", name="uq_rpa_execution_logs_attempt"
        ),
    )
    op.create_index(
        "ix_rpa_execution_logs_status",
        "rpa_execution_logs",
        ["status", "started_at"],
        unique=False,
    )
    op.create_index(
        "ix_rpa_execution_logs_task",
        "rpa_execution_logs",
        ["task_id", sa.literal_column("attempt_no DESC")],
        unique=False,
    )
    op.create_index(
        "uq_rpa_execution_logs_callback",
        "rpa_execution_logs",
        ["callback_id"],
        unique=True,
        postgresql_where=sa.text("callback_id IS NOT NULL"),
    )
    op.create_table(
        "rpa_request_nonces",
        sa.Column("rpa_token_id", sa.Uuid(), nullable=False),
        sa.Column("nonce", sa.String(length=128), nullable=False),
        sa.Column("seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["rpa_token_id"], ["rpa_tokens.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("rpa_token_id", "nonce"),
    )
    op.create_index(
        "ix_rpa_request_nonces_expiry",
        "rpa_request_nonces",
        ["expires_at"],
        unique=False,
    )
    op.create_table(
        "rpa_callbacks",
        sa.Column("callback_id", sa.Uuid(), nullable=False),
        sa.Column("task_id", sa.Uuid(), nullable=False),
        sa.Column("attempt_no", sa.Integer(), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column("response", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.ForeignKeyConstraint(
            ["task_id", "attempt_no"],
            ["rpa_execution_logs.task_id", "rpa_execution_logs.attempt_no"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("callback_id"),
    )

    op.execute("""
        CREATE FUNCTION guard_rpa_terminal_log() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF OLD.status IN ('succeeded','failed') THEN
                RAISE EXCEPTION 'Terminal RPA attempts are immutable';
            END IF;
            RETURN NEW;
        END $$;
    """)
    op.execute("""
        CREATE TRIGGER immutable_rpa_terminal_log BEFORE UPDATE OR DELETE
        ON rpa_execution_logs FOR EACH ROW EXECUTE FUNCTION guard_rpa_terminal_log()
    """)


def downgrade() -> None:
    op.execute(
        "LOCK TABLE rpa_tokens, rpa_tasks, rpa_execution_logs IN ACCESS EXCLUSIVE MODE"
    )
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM rpa_tasks
                WHERE status IN ('dispatched','running') OR lease_until > now()
                   OR (provider='yingdao' AND EXISTS (
                       SELECT 1 FROM rpa_execution_logs timed_out
                       WHERE timed_out.task_id=rpa_tasks.id
                         AND timed_out.error_code IN ('RPA_LEASE_TIMEOUT','RPA_WRITEBACK_FAILED')
                         AND NOT EXISTS (
                           SELECT 1 FROM rpa_execution_logs confirmed
                           WHERE confirmed.task_id=timed_out.task_id
                             AND confirmed.attempt_no>timed_out.attempt_no
                             AND confirmed.callback_id IS NOT NULL
                             AND confirmed.error_code IS DISTINCT FROM 'RPA_WRITEBACK_FAILED'
                             AND confirmed.error_code IS DISTINCT FROM 'RPA_LEASE_TIMEOUT'
                         )
                   ))
            ) THEN
                RAISE EXCEPTION 'Resolve active or unconfirmed RPA tasks before downgrading';
            END IF;
            IF EXISTS (SELECT 1 FROM rpa_tokens WHERE active) THEN
                RAISE EXCEPTION 'Revoke RPA tokens before downgrading';
            END IF;
        END $$;
    """)
    op.drop_table("rpa_callbacks")
    op.drop_table("rpa_execution_logs")
    op.execute("DROP FUNCTION guard_rpa_terminal_log()")
    op.drop_table("rpa_tasks")
    op.drop_table("rpa_request_nonces")
    op.drop_table("rpa_tokens")
