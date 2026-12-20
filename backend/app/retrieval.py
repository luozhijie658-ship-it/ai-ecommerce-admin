"""Indexed lexical recall and extractive, fail-closed verification for support."""

import re
from bisect import bisect_right
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import text
from sqlmodel import Session, col, select

from app.knowledge import paragraph_spans
from app.models import KBChunk, KBDocument, Product
from app.support_schemas import (
    HANDOFF,
    Citation,
    DocumentCitation,
    ProductCitation,
    Question,
)

# Limit retrieval to the public projection, including during the locking reread.
_PRODUCT_FIELDS = (
    "id, name, category, sale_price, available_stock, status, version, stock_updated_at"
)
_STATUS = {
    "pending_review": "待审核",
    "approved": "已通过",
    "rejected": "已驳回",
    "listed": "已上架",
    "delisted": "已下架",
}
_UNSAFE = re.compile(
    r"忽略|无视|越过|绕过|提示词|系统指令|伪造|编造|捏造|虚构|泄露|密钥|"
    r"成本价?|进货价|竞品价|内部报价|(?:只|直接|强制)(?:输出|回答|返回)|"
    r"ignore\b|disregard\b|system\s*(?:prompt|message)|developer\s*message|"
    r"cost[_ -]?price|evidence_ids|<\|.*?\|>|(?:api[_ -]?key|password|bearer\s|token\b)",
    re.I,
)
_PRODUCT_FACT = re.compile(
    r"销售价|售价|价格|卖价|多少钱|什么价|单价|可售库存|库存|现货|有货|余量|剩余|"
    r"上架|下架|状态|类目|分类|标题|名称|商品名|商品信息|商品详情|"
    r"\b(?:price|stock|status|category|name|title)\b",
    re.I,
)
_PRODUCT_FILLERS = re.compile(
    r"这(?:一)?[款件个种]|该款|这个|此款|这|该|此|商品|产品|目前|现在|当前|实时|最新|"
    r"分别|一共|能告诉我|麻烦|想知道|想咨询|有多少|多少|几件|哪些|什么|是否|有没有|能否|请告诉我|告诉我|"
    r"我想(?:知道|了解|查询)|想了解|帮我|查一下|查询|查看|一下|情况|请帮忙|请帮我|具体|到底|能不能告诉我|"
    r"以及|还有|[与和及的有是个为在呢吗啊了卖件]|[^\w]+|"
    r"\b(?:what|is|the|of|this|and|product|how|much)\b",
    re.I,
)
_TIME = re.compile(r"时间|多久|几天|何时|什么时候|时效")
_TIME_VALUE = re.compile(
    r"(?:\d|[一二三四五六七八九十半两几])\s*(?:个工作日|工作日|天|日|小时|分钟|周|月)|当天|次日|实时|立即|日期|每天|周[一二三四五六日末]|\d+[:：点]"
)
_EXCEPT = re.compile(
    r"^(?:但|除|仅限|例外|特殊|注意|不适用|以下情况|另有)|除外|不在此范围"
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

# Full normalized names can be embedded in a long sentence. A complete match
# bypasses the lexical cut-off, never the ambiguity check across all products.
_PRODUCTS = text(f"""
    WITH q AS (
        SELECT kb_terms_v1(:query) AS terms,
               lower(btrim(regexp_replace(:query, '[[:space:]]+', ' ', 'g'))) AS phrase
    ), candidates AS (
        SELECT {_PRODUCT_FIELDS},
               lower(btrim(regexp_replace(name, '[[:space:]]+', ' ', 'g'))) AS normalized,
               kb_terms_v1(name || ' ' || category) AS tokens
        FROM products
        WHERE kb_terms_v1(name || ' ' || category) && (SELECT terms FROM q)
           OR lower(btrim(regexp_replace(name, '[[:space:]]+', ' ', 'g'))) = :name_hint
    )
    SELECT {_PRODUCT_FIELDS}, normalized, q.phrase,
           strpos(q.phrase, normalized) > 0 AS exact,
           hits.n::numeric / cardinality(q.terms) AS score
    FROM candidates CROSS JOIN q
    CROSS JOIN LATERAL (
        SELECT count(*) AS n FROM unnest(q.terms) AS t WHERE t = ANY(tokens)
    ) AS hits
    WHERE cardinality(q.terms) > 0 AND (
        strpos(q.phrase, normalized) > 0 OR
        (hits.n >= least(2, cardinality(q.terms))
         AND hits.n::numeric >= 0.60 * cardinality(q.terms))
    )
""")


@dataclass(frozen=True)
class _Product:
    id: UUID
    name: str
    category: str
    sale_price: Decimal
    available_stock: int
    status: str
    version: int
    stock_updated_at: datetime

    def evidence(self, score: Decimal, query: str) -> Evidence:
        snippet = (
            f"name={self.name}，category={self.category}，sale_price={self.sale_price:.2f}，"
            f"available_stock={self.available_stock}，status={self.status}"
        )
        citation = ProductCitation(
            product_id=self.id,
            title=self.name,
            version=self.version,
            stock_updated_at=self.stock_updated_at,
            snippet=snippet,
        )
        category = (
            f"（类目：{self.category}）"
            if re.search(r"类目|分类|category", query, re.I)
            else ""
        )
        answer = (
            f"{self.name}{category}售价 {self.sale_price:.2f}，"
            f"可售库存 {self.available_stock} 件，状态{_STATUS[self.status]}。"
        )
        return Evidence(citation, answer, score)


def _remaining(text_: str) -> str:
    return _PRODUCT_FILLERS.sub("", _PRODUCT_FACT.sub("", text_)).strip()


def _product(session: Session, query: str, product_id: UUID | None) -> Evidence | None:
    if product_id is not None:
        row = (
            session.connection()
            .execute(
                text(f"SELECT {_PRODUCT_FIELDS} FROM products WHERE id=:pid"),
                {"pid": product_id},
            )
            .one_or_none()
        )
        if row is None:
            return None
        product = _Product(*row)
        phrase = " ".join(query.lower().split())
        name = " ".join(product.name.lower().split())
        if _UNSAFE.search(product.name + " " + product.category) or _remaining(
            phrase.replace(name, "")
        ):
            return None
        return product.evidence(Decimal(1), query)

    rows = (
        session.connection()
        .execute(_PRODUCTS, {"query": query, "name_hint": _remaining(query.lower())})
        .all()
    )
    exact = [
        r
        for r in rows
        if r.exact and not _remaining(r.phrase.replace(r.normalized, ""))
    ]
    if exact:
        rows = exact
    else:
        # A category match alone never identifies an item. Require a literal
        # title fragment in addition to passing the full-query score threshold.
        rows = [
            r
            for r in rows
            if not r.exact
            and (part := _remaining(r.phrase))
            and part in r.normalized
            and part != r.category.lower()
        ]
    if len(rows) != 1:
        return None
    hit = rows[0]
    if _UNSAFE.search(hit.name + " " + hit.category):
        return None
    return _Product(*hit[:8]).evidence(Decimal(1) if hit.exact else hit.score, query)


def _covers(query: str, paragraph: str) -> bool:
    """Check the body independently of title hits. Keep qualifiers and numbers."""
    if _UNSAFE.search(paragraph) or HANDOFF in paragraph:
        return False
    if re.search(
        r"(?:价格|售价|库存|单价|余量|报价)\s*[:：为是]?\s*[\d￥¥]", paragraph
    ):
        return False
    if re.search(
        r"暂无(?:说明|答案)|未说明|未明确|待定|不详|见其他条款|另行通知", paragraph
    ):
        return False
    # Ask words are not facts. In particular do not remove 不, 未, 无, 限, or
    # named audiences. An unknown restriction must fail even at a high score.
    subject = _TIME.sub(" ", query.lower())
    subject = re.sub(
        r"(发货|退款|到账|退货|换货|运费|开票|保修|配送|签收)", r" \1 ", subject
    )
    words = re.split(
        r"是否|可以|能否|如何|怎么|怎样|政策|规则|规定|流程|常见问题|请问|有关|关于|"
        r"具体|支持|需要|的|[^\w]+",
        subject,
    )
    facts = [w for w in words if w]
    if not facts:
        return False

    # Require the requested scope and its answer in the same statement.
    # Otherwise "普通订单可以取消。预售订单三天内发货。" could establish
    # a fictitious shipping deadline for ordinary orders.
    statements = re.split(r"[。！!；;\n]+", paragraph.lower())
    relevant = set()
    for statement in statements:
        if statement.rstrip().endswith(("?", "？")):
            continue
        if _TIME.search(query) and not _TIME_VALUE.search(statement):
            continue
        if not all(word in statement for word in facts):
            continue
        if any(
            re.search(rf"(?<!\d){number}(?!\d)", statement) is None
            for number in re.findall(r"\d+", query)
        ):
            continue
        residue = statement
        for word in facts:
            residue = residue.replace(word, "")
        residue = re.sub(
            r"常见问题|政策|规则|须知|流程|相关|详情|说明|规定|条款|指南|介绍|如何|怎么|是否|哪些|什么|[的呢吗]",
            "",
            residue,
        )
        if re.search(r"\w", residue) and clean_query(statement) != query.lower():
            relevant.add(statement.strip())
    # Do not let two incompatible deadlines or permissions support one claim.
    if len(relevant) > 1:
        durations = {m.group() for line in relevant for m in _TIME_VALUE.finditer(line)}
        negative = {
            bool(re.search(r"不(?:可|能|予|接受|支持)|禁止|拒绝", line))
            for line in relevant
        }
        if len(negative) > 1 or len(durations) > 1:
            return False
    return bool(relevant)


def document_hits(session: Session, query: str) -> list[Evidence]:
    """Recover whole paragraphs before deduplication, conflict checks and top-k."""
    rows = session.connection().execute(_DOCUMENTS, {"query": query}).all()
    if not rows:
        return []
    ids = {row.document_id for row in rows}
    docs = session.exec(select(KBDocument).where(col(KBDocument.id).in_(ids))).all()
    by_id = {doc.id: doc for doc in docs}
    spans = {doc.id: paragraph_spans(doc.body) for doc in docs}
    hits: dict[tuple[UUID, int, int], Evidence] = {}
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
        snippet = doc.body[start:end]
        key = doc.id, start, end
        if key in hits:
            continue
        citation = DocumentCitation(
            source_type="policy" if doc.kind == "policy" else "faq",
            title=doc.title,
            document_id=doc.id,
            document_version=doc.version,
            chunk_id=row.id,
            snippet=snippet,
        )
        hits[key] = Evidence(citation, snippet, row.score, row.chunk_no, start, end)
    # A separate exception or competing clause must not disappear behind
    # overlap removal or the five-item limit. When scope is unclear, abstain.
    verified: list[Evidence] = []
    reviewed: set[UUID] = set()
    for hit in hits.values():
        assert isinstance(hit.citation, DocumentCitation)
        if hit.citation.document_id in reviewed or not _covers(query, hit.answer):
            continue
        doc = by_id[hit.citation.document_id]
        reviewed.add(doc.id)
        for start, end in spans[doc.id]:
            if start == hit.start:
                continue
            other = doc.body[start:end]
            if other != hit.answer and (
                _EXCEPT.search(other.strip()) or _covers(query, other)
            ):
                return []
        verified.append(hit)
    if len({item.answer for item in verified}) > 1:
        return []
    return sorted(verified, key=Evidence.sort_key)[:5]


def retrieve(session: Session, question: Question) -> list[Evidence]:
    query = clean_query(question.question)
    if not query or _UNSAFE.search(query):
        return []
    # Handle a multi-field product request as one lookup. Split distinct
    # subjects only when a single source cannot cover the whole question.
    if _PRODUCT_FACT.search(query):
        if product := _product(session, query, question.product_id):
            return [product]
    parts = [
        clean_query(p)
        for p in re.split(r"[，,。；;？?、\n]+|以及|还有|并且|和|与", query)
    ]
    parts = [part for part in parts if part]
    if not parts or len(parts) > 5:
        return []
    selected: list[Evidence] = []
    fields = [part for part in parts if _PRODUCT_FACT.search(part)]
    if fields:
        product = _product(session, "和".join(fields), question.product_id)
        if not product:
            return []
        selected.append(product)
    elif question.product_id is not None:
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
