"""Public support data. Only verified, immutable snapshots enter message history."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field, StringConstraints

HANDOFF = "知识库未覆盖，建议转人工客服"
type Provider = Literal["mock", "openai"]


class NewSession(BaseModel, extra="forbid"):
    title: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, min_length=1, max_length=100, pattern=r"^[^\x00]+$"
        ),
    ]


class Question(BaseModel, extra="forbid"):
    question: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, min_length=1, max_length=1000, pattern=r"^[^\x00]+$"
        ),
    ]
    product_id: UUID | None = None


class SessionPublic(BaseModel, from_attributes=True):
    id: UUID
    title: str
    last_turn: int
    created_at: datetime
    updated_at: datetime


class DocumentCitation(BaseModel, frozen=True, extra="forbid"):
    source_type: Literal["policy", "faq"]
    title: str
    document_id: UUID
    document_version: int
    chunk_id: UUID
    snippet: str


class ProductCitation(BaseModel, frozen=True, extra="forbid"):
    source_type: Literal["product"] = "product"
    title: str
    product_id: UUID
    version: int
    stock_updated_at: datetime
    snippet: str


type Citation = Annotated[
    DocumentCitation | ProductCitation, Field(discriminator="source_type")
]


class MessagePublic(BaseModel, from_attributes=True):
    id: UUID
    turn_no: int
    role: Literal["user", "assistant"]
    content: str
    product_id: UUID | None
    provider: Provider | None
    outcome: Literal["answered", "handoff"] | None
    citations: list[Citation]
    created_at: datetime


class Turn(BaseModel):
    question: MessagePublic
    answer: MessagePublic
