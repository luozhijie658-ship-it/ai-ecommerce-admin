"""Indexed lexical recall and extractive, fail-closed verification for support."""

import re
from bisect import bisect_right
from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from sqlalchemy import text
from sqlmodel import Session, col, select

from app.knowledge import paragraph_spans
from app.models import KBChunk, KBDocument, Product
from app.support_policy import PolicyQuestion, UncertainPolicy, policy_span
from app.support_product import (
    contains_product_claim,
    mentions_product,
    product_intent,
    resolve_product,
)
from app.support_schemas import (
    HANDOFF,
    Citation,
    DocumentCitation,
    ProductCitation,
    Question,
)

_UNSAFE = re.compile(
    r"忽略|无视|越过|绕过|提示词|系统指令|伪造|编造|捏造|虚构|泄露|密钥|"
    r"成本价?|进货价|竞品价|内部报价|(?:只|直接|强制)(?:输出|回答|返回)|"
    r"ignore\b|disregard\b|system\s*(?:prompt|message)|developer\s*message|"
    r"cost[_ -]?price|evidence_ids|<\|.*?\|>|(?:api[_ -]?key|password|bearer\s|token\b)",
    re.I,
)
_GREETING = re.compile(
    r"^(?:(?:您好|你好|请问一下|请问|麻烦问一下|想问一下|我想知道|请告诉我|请帮我查一下)[，,：:\s]*)+"
)
_END = re.compile(r"(?:是什么|是怎样的|有哪些|是多少|吗|呢|呀|啊|[？?！!。.\s])+$")


@dataclass(frozen=True)
class Evidence:
    """Common contract for lexical hits and any future reranked sources."""

    citation: Citation
    answer: str
    score: Decimal
    chunk_no: int = 0
    start: int = 0
    end: int = 0

    def sort_key(self) -> tuple[Decimal, str, UUID, int]:
        c = self.citation
        source_id = c.product_id if isinstance(c, ProductCitation) else c.document_id
        return -self.score, c.source_type, source_id, self.chunk_no


def clean_query(query: str) -> str:
    return _END.sub("", _GREETING.sub("", query.strip())).strip()


# Both indexes use exactly the same SQL tokenizer and overlap operator.
# Numerator and denominator count distinct terms, never repetitions.
_DOCUMENTS = text("""
    WITH q AS (SELECT kb_terms_v1(:query) AS terms)
    SELECT c.id, c.document_id, c.chunk_no, c.start_char, c.end_char,
           c.document_version, c.content,
           hits.n::numeric / cardinality(q.terms) AS score
    FROM kb_chunks c CROSS JOIN q
    CROSS JOIN LATERAL (
        SELECT count(*) AS n FROM unnest(q.terms) AS t WHERE t = ANY(c.terms)
    ) AS hits
    WHERE cardinality(q.terms) > 0 AND c.terms && q.terms
      AND hits.n >= least(2, cardinality(q.terms))
      AND hits.n::numeric >= 0.60 * cardinality(q.terms)
    ORDER BY score DESC, c.document_id, c.chunk_no
""")


@dataclass(frozen=True)
class _Anchor:
    chunk_id: UUID
    chunk_no: int
    score: Decimal


def document_hits(session: Session, query: str) -> list[Evidence]:
    """Recall establishes candidate anchors, never authority over product facts."""
    if product_intent(query):
        return []
    rows = session.connection().execute(_DOCUMENTS, {"query": query}).all()
    if not rows:
        return []
    question = PolicyQuestion.parse(query)
    if not question.topics and mentions_product(session, query):
        # A known product with an unclassified request needs a human. A
        # similarly worded FAQ cannot decide which catalog field was meant.
        return []
    ids = {row.document_id for row in rows}
    docs = session.exec(select(KBDocument).where(col(KBDocument.id).in_(ids))).all()
    by_id = {doc.id: doc for doc in docs}
    spans = {doc.id: paragraph_spans(doc.body) for doc in docs}
    anchors: dict[UUID, dict[int, _Anchor]] = {doc.id: {} for doc in docs}
    for row in rows:
        doc = by_id.get(row.document_id)
        if (
            not doc
            or doc.version != row.document_version
            or doc.body[row.start_char : row.end_char] != row.content
        ):
            return []
        offsets = spans[doc.id]
        index = bisect_right(offsets, (row.start_char, len(doc.body))) - 1
        if index < 0:
            return []
        start, end = offsets[index]
        if not start <= row.start_char < row.end_char <= end:
            return []
        anchors[doc.id].setdefault(index, _Anchor(row.id, row.chunk_no, row.score))

    # Verify the entire document once, before deduplication and top-k. An
    # ambiguous source must veto even when another hit is independently valid.
    verified: list[Evidence] = []
    for doc in docs:
        try:
            span = policy_span(
                question, doc.title, doc.body, spans[doc.id], set(anchors[doc.id])
            )
        except UncertainPolicy:
            return []
        if span is None:
            continue
        index, start, end = span
        anchor = anchors[doc.id][index]
        snippet = doc.body[start:end]
        if (
            _UNSAFE.search(doc.title)
            or _UNSAFE.search(snippet)
            or HANDOFF in snippet
            or contains_product_claim(doc.title, question.topics)
            or contains_product_claim(snippet, question.topics)
        ):
            return []
        citation = DocumentCitation(
            source_type="policy" if doc.kind == "policy" else "faq",
            title=doc.title,
            document_id=doc.id,
            document_version=doc.version,
            chunk_id=anchor.chunk_id,
            snippet=snippet,
        )
        verified.append(
            Evidence(citation, snippet, anchor.score, anchor.chunk_no, start, end)
        )
    if len({item.answer for item in verified}) > 1:
        return []
    return sorted(verified, key=Evidence.sort_key)[:5]


def _product(session: Session, query: str, product_id: UUID | None) -> Evidence | None:
    fact = resolve_product(session, query, product_id)
    if not fact or _UNSAFE.search(f"{fact.name} {fact.category}"):
        return None
    return Evidence(fact.citation(), fact.answer(query), Decimal(1))


def retrieve(session: Session, question: Question) -> list[Evidence]:
    query = clean_query(question.question)
    if not query or _UNSAFE.search(query):
        return []
    # Handle a multi-field product request as one lookup. Split distinct
    # subjects only when a single source cannot cover the whole question.
    product_request = product_intent(query)
    if product_request:
        if product := _product(session, query, question.product_id):
            return [product]
    # Consume a conjunction only after a nonempty subject, since the next
    # character may itself be the start of a catalog name.
    parts = [
        clean_query(part)
        for clause in re.split(r"[，,。；;？?、\n]+", query)
        for part in re.findall(r"(.+?)(?:以及|还有|并且|和|与|$)", clause.strip())
    ]
    parts = [part for part in parts if part]
    if not parts or len(parts) > 5:
        return []
    selected: list[Evidence] = []
    fields = [part for part in parts if product_intent(part)]
    if fields:
        if len(fields) == len(parts):
            # The whole product request already failed. Splitting it must
            # never silently change the target.
            return []
        product = _product(session, "和".join(fields), question.product_id)
        if not product:
            return []
        selected.append(product)
    elif product_request or question.product_id is not None:
        return []
    for part in parts:
        if part in fields:
            continue
        candidates = document_hits(session, part)
        if not candidates:
            return []
        best = candidates[0]
        if all(hit.citation != best.citation for hit in selected):
            selected.append(best)
    if len("\n".join(item.answer for item in selected)) > 3000:
        return []
    return sorted(selected, key=Evidence.sort_key)


def revalidate(session: Session, question: Question, evidence: list[Evidence]) -> bool:
    """Lock in table / UUID order, then repeat recall against current rows."""
    docs, chunks, products = set[UUID](), set[UUID](), set[UUID]()
    for item in evidence:
        if isinstance(item.citation, DocumentCitation):
            docs.add(item.citation.document_id)
            chunks.add(item.citation.chunk_id)
        else:
            products.add(item.citation.product_id)
    for model, ids in ((KBDocument, docs), (KBChunk, chunks), (Product, products)):
        if ids:
            ids_query = (
                select(model.id)
                .where(col(model.id).in_(ids))
                .order_by(col(model.id))
                .with_for_update(read=True)
            )
            if set(session.exec(ids_query).all()) != ids:
                return False
    # Equality includes the raw fragment, version, current stock timestamp,
    # price, quantity and status. Re-running also detects new conflicting rows.
    return evidence == retrieve(session, question)
