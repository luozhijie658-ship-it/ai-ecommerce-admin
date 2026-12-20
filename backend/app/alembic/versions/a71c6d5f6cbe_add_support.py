"""Add knowledge documents, retrieval indexes and support conversations.

Revision ID: a71c6d5f6cbe
Revises: 4a76912d1202
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "a71c6d5f6cbe"
down_revision = "4a76912d1202"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Pin case folding and ordering to C for deterministic index keys across locales.
    # Split Latin alphanumerics from Han runs, preserving isolated Han characters.
    op.execute("""
        CREATE FUNCTION kb_terms_v1(text) RETURNS text[]
        LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE AS $$
            WITH tokens AS (
                SELECT m[1] AS token
                FROM regexp_matches(
                    $1 COLLATE "C",
                    '[A-Za-z0-9]+|[㐀-䶿一-鿿豈-﫿𠀀-𮯿𮰀-𮹟𰀀-𲎯]+', 'g'
                ) AS m
            )
            SELECT ARRAY(
                SELECT DISTINCT CASE WHEN token ~ '^[A-Za-z0-9]'
                    THEN lower(token)
                    ELSE substr(token, pos, 2)
                END COLLATE "C"
                FROM tokens
                CROSS JOIN LATERAL generate_series(
                    1,
                    CASE WHEN token ~ '^[A-Za-z0-9]' THEN 1
                         ELSE greatest(1, char_length(token) - 1) END
                ) AS pos
                ORDER BY 1
            )
        $$
    """)
    op.create_table(
        "kb_documents",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("version", sa.BigInteger(), server_default="1", nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.CheckConstraint(
            "char_length(body) BETWEEN 1 AND 20000 AND body ~ '[^[:space:]]' AND strpos(body, chr(13)) = 0",
            name="ck_kb_documents_body",
        ),
        sa.CheckConstraint("kind IN ('policy', 'faq')", name="ck_kb_documents_kind"),
        sa.CheckConstraint(
            "title ~ '[^[:space:]]' AND strpos(title, chr(13)) = 0",
            name="ck_kb_documents_title",
        ),
        sa.CheckConstraint("updated_at >= created_at", name="ck_kb_documents_times"),
        sa.CheckConstraint("version > 0", name="ck_kb_documents_version"),
        sa.ForeignKeyConstraint(["created_by"], ["user.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["updated_by"], ["user.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("id", "version", name="uq_kb_documents_version"),
    )
    op.create_index(
        "ix_kb_documents_updated",
        "kb_documents",
        [sa.literal_column("updated_at DESC"), sa.literal_column("id DESC")],
        unique=False,
    )
    op.create_table(
        "kb_chunks",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("document_id", sa.Uuid(), nullable=False),
        sa.Column("document_version", sa.BigInteger(), nullable=False),
        sa.Column("chunk_no", sa.Integer(), nullable=False),
        sa.Column("start_char", sa.Integer(), nullable=False),
        sa.Column("end_char", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("terms", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.CheckConstraint(
            "array_position(terms, NULL) IS NULL AND array_position(terms, '') IS NULL",
            name="ck_kb_chunks_terms",
        ),
        sa.CheckConstraint("chunk_no >= 0", name="ck_kb_chunks_number"),
        sa.CheckConstraint(
            "start_char >= 0 AND end_char <= 20000 AND end_char - start_char BETWEEN 1 AND 400 AND char_length(content) = end_char - start_char",
            name="ck_kb_chunks_span",
        ),
        sa.ForeignKeyConstraint(
            ["document_id", "document_version"],
            ["kb_documents.id", "kb_documents.version"],
            name="fk_kb_chunks_document",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("document_id", "chunk_no", name="uq_kb_chunks_number"),
    )
    op.create_index(
        "ix_kb_chunks_terms",
        "kb_chunks",
        ["terms"],
        unique=False,
        postgresql_using="gin",
    )
    op.create_table(
        "support_sessions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=True),
        sa.Column("title", sa.String(length=100), nullable=False),
        sa.Column("last_turn", sa.BigInteger(), server_default="0", nullable=False),
        sa.CheckConstraint("title ~ '[^[:space:]]'", name="ck_support_sessions_title"),
        sa.CheckConstraint("last_turn >= 0", name="ck_support_sessions_turn"),
        sa.CheckConstraint(
            "updated_at >= created_at", name="ck_support_sessions_times"
        ),
        sa.ForeignKeyConstraint(["owner_id"], ["user.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_support_sessions_owner",
        "support_sessions",
        [
            "owner_id",
            sa.literal_column("updated_at DESC"),
            sa.literal_column("id DESC"),
        ],
        unique=False,
    )
    op.create_table(
        "support_messages",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("turn_no", sa.BigInteger(), nullable=False),
        sa.Column("request_id", sa.Uuid(), nullable=False),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("product_id", sa.Uuid(), nullable=True),
        sa.Column("provider", sa.String(length=16), nullable=True),
        sa.Column("outcome", sa.String(length=16), nullable=True),
        sa.Column(
            "citations",
            postgresql.JSONB(),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "content ~ '[^[:space:]]' AND char_length(content) <= CASE WHEN role = 'user' THEN 1000 ELSE 3000 END",
            name="ck_support_messages_content",
        ),
        sa.CheckConstraint(
            "jsonb_typeof(citations) = 'array' AND ((role = 'user' AND provider IS NULL AND outcome IS NULL AND citations = '[]'::jsonb) OR (role = 'assistant' AND product_id IS NULL AND provider IS NOT NULL AND provider IN ('mock', 'openai') AND outcome IS NOT NULL AND ((outcome = 'answered' AND jsonb_array_length(citations) BETWEEN 1 AND 5) OR (outcome = 'handoff' AND content = '知识库未覆盖，建议转人工客服' AND citations = '[]'::jsonb))))",
            name="ck_support_messages_payload",
        ),
        sa.CheckConstraint("turn_no > 0", name="ck_support_messages_turn"),
        sa.ForeignKeyConstraint(
            ["session_id"], ["support_sessions.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "session_id", "request_id", "role", name="uq_support_messages_request"
        ),
        sa.UniqueConstraint(
            "session_id", "turn_no", "role", name="uq_support_messages_turn"
        ),
    )
    op.create_index(
        "ix_products_kb_terms",
        "products",
        [sa.literal_column("kb_terms_v1(name || ' ' || category)")],
        unique=False,
        postgresql_using="gin",
    )


def downgrade() -> None:
    op.drop_index("ix_products_kb_terms", table_name="products")
    op.drop_table("support_messages")
    op.drop_table("support_sessions")
    op.drop_table("kb_chunks")
    op.drop_table("kb_documents")
    op.execute("DROP FUNCTION kb_terms_v1(text)")
