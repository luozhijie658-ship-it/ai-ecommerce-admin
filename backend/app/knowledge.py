"""Versioned knowledge documents and their transactionally rebuilt search index."""

import re
from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID, uuid4

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import (
    BaseModel,
    BeforeValidator,
    Field,
    StringConstraints,
    model_validator,
)
from pydantic_core import MISSING
from sqlmodel import Session, col, select

from app.api.automation import (
    NO_INPUT,
    PageParams,
    require_empty_body,
    require_no_query,
)
from app.api.deps import CurrentAdmin, CurrentUser, SessionDep
from app.audit import append_audit, context_for
from app.models import KBChunk, KBDocument, get_datetime_utc

router = APIRouter(prefix="/support/documents", tags=["support"])


def _normalize(value: object) -> object:
    if isinstance(value, str):
        return value.replace("\r\n", "\n").replace("\r", "\n").strip()
    return value


Kind = Literal["policy", "faq"]
Title = Annotated[
    str,
    StringConstraints(min_length=1, max_length=200, pattern=r"^[^\x00]+$"),
    BeforeValidator(_normalize),
]
Body = Annotated[
    str,
    StringConstraints(min_length=1, max_length=20000, pattern=r"^[^\x00]+$"),
    BeforeValidator(_normalize),
]


class DocumentCreate(BaseModel, extra="forbid"):
    kind: Kind
    title: Title
    body: Body


class DocumentUpdate(BaseModel, extra="forbid"):
    expected_version: int = Field(strict=True, gt=0)
    kind: Kind | MISSING = MISSING
    title: Title | MISSING = MISSING
    body: Body | MISSING = MISSING

    @model_validator(mode="after")
    def check_changes(self) -> Self:
        if not self.model_fields_set - {"expected_version"}:
            raise ValueError("请至少提供一项文档资料")
        return self


class DocumentDelete(BaseModel, extra="forbid"):
    expected_version: int = Field(gt=0)


class DocumentFilters(PageParams):
    kind: Kind | None = None
    q: (
        Annotated[
            str,
            StringConstraints(
                strip_whitespace=True, max_length=255, pattern=r"^[^\x00]*$"
            ),
        ]
        | None
    ) = None


class DocumentSummary(BaseModel):
    id: UUID
    kind: Kind
    title: str
    version: int
    chunk_count: int
    created_by: UUID | None
    updated_by: UUID | None
    created_at: datetime
    updated_at: datetime


class DocumentDetail(DocumentSummary):
    body: str


class DocumentPage(BaseModel):
    data: list[DocumentSummary]
    count: int


def paragraph_spans(body: str) -> list[tuple[int, int]]:
    """Half-open offsets in the normalized body, preserving internal line breaks."""
    spans = []
    start = 0
    for gap in re.finditer(r"\n(?:[^\S\n]*\n)+", body):
        if body[start : gap.start()].strip():
            spans.append((start, gap.start()))
        start = gap.end()
    if body[start:].strip():
        spans.append((start, len(body)))
    return spans


def _index_document(session: Session, document: KBDocument) -> None:
    spans = []
    for start, stop in paragraph_spans(document.body):
        while True:
            end = min(start + 400, stop)
            spans.append((start, end))
            if end == stop:
                break
            start = end - 50

    # PostgreSQL extracts both content and terms from the stored version, in
    # one round trip even for thousands of short paragraphs.
    session.flush()
    result = session.connection().execute(
        sa.text("""
            INSERT INTO kb_chunks (
                id, document_id, document_version, chunk_no,
                start_char, end_char, content, terms
            )
            SELECT s.id, d.id, d.version, s.n - 1, s.start_char, s.end_char,
                   part.content, kb_terms_v1(d.title || ' ' || part.content)
            FROM kb_documents AS d
            CROSS JOIN unnest(
                CAST(:ids AS uuid[]), CAST(:starts AS integer[]), CAST(:ends AS integer[])
            ) WITH ORDINALITY AS s(id, start_char, end_char, n)
            CROSS JOIN LATERAL (
                SELECT substring(d.body FROM s.start_char + 1 FOR s.end_char - s.start_char) AS content
            ) AS part
            WHERE d.id = :document_id AND d.version = :version
        """),
        {
            "ids": [uuid4() for _ in spans],
            "starts": [start for start, _ in spans],
            "ends": [end for _, end in spans],
            "document_id": document.id,
            "version": document.version,
        },
    )
    if not spans or result.rowcount != len(spans):
        raise RuntimeError("文档索引写入不完整")


def _lock_document(session: Session, document_id: UUID, version: int) -> KBDocument:
    document = session.get(KBDocument, document_id, with_for_update=True)
    if document is None:
        raise HTTPException(404, "知识文档不存在")
    if document.version != version:
        raise HTTPException(409, "文档已更新，请刷新后重试")
    return document


# Return the chunk count from the same statement snapshot as the document.
_DOCUMENTS = sa.select(
    col(KBDocument.id),
    col(KBDocument.kind),
    col(KBDocument.title),
    col(KBDocument.version),
    col(KBDocument.created_by),
    col(KBDocument.updated_by),
    col(KBDocument.created_at),
    col(KBDocument.updated_at),
    sa.select(sa.func.count())
    .select_from(KBChunk)
    .where(col(KBChunk.document_id) == col(KBDocument.id))
    .scalar_subquery()
    .label("chunk_count"),
)


def _detail(session: Session, document_id: UUID) -> DocumentDetail:
    query = _DOCUMENTS.add_columns(col(KBDocument.body)).where(
        col(KBDocument.id) == document_id
    )
    row = session.connection().execute(query).mappings().one_or_none()
    if row is None:
        raise HTTPException(404, "知识文档不存在")
    return DocumentDetail.model_validate(row)


def _audit_document(session: Session, action: str, document: DocumentSummary) -> None:
    append_audit(
        session,
        context_for(session),
        action,
        document.id,
        {
            "version": document.version,
            "kind": document.kind,
            "chunk_count": document.chunk_count,
        },
    )


@router.get("", dependencies=[Depends(require_empty_body)])
def read_documents(
    session: SessionDep,
    _user: CurrentUser,
    filters: Annotated[DocumentFilters, Query()],
) -> DocumentPage:
    conditions = []
    if filters.kind:
        conditions.append(col(KBDocument.kind) == filters.kind)
    if filters.q:
        conditions.append(
            sa.or_(
                col(KBDocument.title).icontains(filters.q, autoescape=True),
                col(KBDocument.body).icontains(filters.q, autoescape=True),
            )
        )
    count = session.exec(
        select(sa.func.count()).select_from(KBDocument).where(*conditions)
    ).one()
    if filters.skip >= count:
        return DocumentPage(data=[], count=count)
    query = (
        _DOCUMENTS.where(*conditions)
        .order_by(col(KBDocument.updated_at).desc(), col(KBDocument.id).desc())
        .offset(filters.skip)
        .limit(filters.limit)
    )
    rows = session.connection().execute(query).mappings()
    return DocumentPage(
        data=[DocumentSummary.model_validate(row) for row in rows], count=count
    )


@router.get("/{document_id}", dependencies=NO_INPUT)
def read_document(
    session: SessionDep, _user: CurrentUser, document_id: UUID
) -> DocumentDetail:
    return _detail(session, document_id)


@router.post("", status_code=201, dependencies=[Depends(require_no_query)])
def create_document(
    session: SessionDep, admin: CurrentAdmin, body: DocumentCreate
) -> DocumentDetail:
    now = get_datetime_utc()
    document = KBDocument(
        **body.model_dump(),
        created_by=admin.id,
        updated_by=admin.id,
        created_at=now,
        updated_at=now,
    )
    session.add(document)
    _index_document(session, document)
    result = _detail(session, document.id)
    _audit_document(session, "kb_document.upload", result)
    session.commit()
    return result


@router.patch("/{document_id}", dependencies=[Depends(require_no_query)])
def update_document(
    session: SessionDep, admin: CurrentAdmin, document_id: UUID, body: DocumentUpdate
) -> DocumentDetail:
    document = _lock_document(session, document_id, body.expected_version)
    changes = body.model_dump(exclude={"expected_version"})
    changed = any(getattr(document, key) != value for key, value in changes.items())
    if changed:
        session.exec(sa.delete(KBChunk).where(col(KBChunk.document_id) == document_id))
        document.sqlmodel_update(changes)
        document.version += 1
        document.updated_at = get_datetime_utc()
        document.updated_by = admin.id
        _index_document(session, document)
    result = _detail(session, document_id)
    if changed:
        _audit_document(session, "kb_document.update", result)
    session.commit()
    return result


@router.delete(
    "/{document_id}", status_code=204, dependencies=[Depends(require_empty_body)]
)
def delete_document(
    session: SessionDep,
    _admin: CurrentAdmin,
    document_id: UUID,
    params: Annotated[DocumentDelete, Query()],
) -> None:
    document = _lock_document(session, document_id, params.expected_version)
    _audit_document(session, "kb_document.delete", _detail(session, document_id))
    session.delete(document)
    session.commit()
