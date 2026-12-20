"""Product questions have a closed set of answerable fields and one exact subject."""

import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import text
from sqlmodel import Session

from app.support_policy import FREIGHT_PAYER
from app.support_schemas import ProductCitation

# A request for a different price basis (e.g. a negotiated or discounted price)
# cannot be answered from sale_price. Routing is deliberately broader than the
# grammar of fields the database can actually supply.
_PRICE = (
    r"(?:销售|零售|售|现|卖|单|标|报)?价(?:格|钱)?|多少钱|多少[元块]钱?|"
    r"几[块元]钱?|什么价(?:格|钱)?|卖多少|怎么卖|(?:sale_)?price|how much"
)
_STOCK = (
    r"(?:可售|可用|实时)?库存(?:量|数(?:量)?)?|(?:可售|可用)(?:量|数量)|"
    r"(?:有没|还没|还|没)?(?:有|无|缺|存|现|余|断)货|存量|余量|剩余(?:量|数量)?|"
    r"(?:仅|还)?剩(?:下)?|还有多少(?:件|个|台|套|箱|瓶)?|还有几件|有多少件|"
    r"售罄|卖完|售完|(?:available_)?stock|inventory"
)
_ORDER = (
    r"下(?:订)?单(?!后|时)|购买|订购|买(?:到|得到)?|拍下|入手|在售|order|buy|purchase"
)
_PUBLIC = r"(?:上|下)架(?:状态)?|状态|类目|分类|标题|名称|商品名(?:称)?|商品信息|商品详情|status|category|name|title"

_FIELD = re.compile(
    rf"(?P<price>(?:{_PRICE})(?:一[件只个台套箱瓶])?)|(?P<stock>{_STOCK})|(?P<order>{_ORDER})|(?P<public>{_PUBLIC})",
    re.I,
)
_COMMERCIAL = re.compile(
    r"价|[￥¥]|售卖|在售|卖光|开售|售完|停售|可售|能拍|发售|"
    r"售出|缺[货量]|存货|备货|有无货|购|下订|开卖|可以买|直接拍|折扣|优惠|促销|券后|到手|实付|"
    r"inventory|availability|available|sold out|out of stock|discount|costs?\b",
    re.I,
)
_NUMERAL = r"(?:\d+(?:\.\d+)?|[零〇一二三四五六七八九十百千万两]+)"
_AMOUNT = rf"{_NUMERAL}(?:元|圆|块钱?)"
_MONEY = re.compile(_AMOUNT)
_CURRENCY = re.compile(
    r"人民币|美元|欧元|港币|日元|(?:CNY|RMB|USD|EUR|HKD)\d|\d(?:CNY|RMB|USD|EUR|HKD)",
    re.I,
)
_UNIT = r"(?:[件台只套箱瓶双支份盒册张]|包(?!邮|装|括|含|裹)|个(?!工作日|月|小时))"
# Count units must touch a quantity. Currency belongs to the amount parser,
# not to a putative count whose unit happens to start the next word.
_COUNT = re.compile(rf"{_NUMERAL}{_UNIT}")
_QUOTE = re.compile(
    rf"(?:(?:售|卖|只需|仅需|只要|仅要|低至|特惠|到手|实付)(?:支付|付款|付|为|出|约)?|"
    rf"(?:每{_UNIT}|[本该这此]款)(?:约|仅|为|只|需|要|售|卖|支付|付|低至)*){_NUMERAL}"
    r"(?!\d|毫升|厘米|毫米|千克|公斤|克|升|ml|cm|mm|kg|天|日|小时|分钟|个?工作日)|"
    rf"{_NUMERAL}(?:含|不含|另加)?(?:包邮|免邮|运费|快递费|邮费)",
    re.I,
)
_POLICY_FEES = frozenset(
    {
        "运费",
        "邮费",
        "配送费",
        "快递费",
        "退款",
        "保费",
        "赔付",
        "赔偿",
        "补贴",
        "手续费",
        "满减",
    }
)
_FEE_NAME = "(?:" + "|".join(sorted(_POLICY_FEES)) + ")"
# Only exempt the exact amount governed by a fee or a qualifying threshold.
# A mention of postage elsewhere never licenses a separate price or quantity.
_POLICY_AMOUNT = re.compile(
    rf"(?:运费|邮费|快递费|配送费)由?{FREIGHT_PAYER.pattern}{_AMOUNT}|"
    rf"(?<!含){_FEE_NAME}(?:为|是|共|收取|需支付|每单|按|合计|:)?{_AMOUNT}|"
    rf"(?:收取|支付|另收|承担|加收){_AMOUNT}的?{_FEE_NAME}|"
    rf"(?:满|达到|超过|不足|低于|少于){_AMOUNT}"
)


def product_intent(query: str) -> bool:
    return bool(_FIELD.search(query) or _COMMERCIAL.search(query))


def contains_product_claim(body: str, topics: frozenset[str] = frozenset()) -> bool:
    """Inspect a normalized copy. Never rewrite either the answer or the citation."""
    normalized = unicodedata.normalize("NFKC", body)
    if any(unicodedata.category(c) == "Sc" for c in normalized):
        return True
    if "运费" in topics:
        # Buyer roles in a shipping policy are not purchase verbs.
        normalized = re.sub(r"购买方|购买者|买家|买方", "收件人", normalized)
    # Only letters and numbers carry meaning here. Even punctuation inside
    # a keyword or between a number and its unit must not defeat detection.
    compact = "".join(c for c in normalized if c.isalnum())
    if (
        _COMMERCIAL.search(normalized)
        or _COMMERCIAL.search(compact)
        or _CURRENCY.search(compact)
    ):
        return True
    if any(m.lastgroup != "public" or "架" in m[0] for m in _FIELD.finditer(compact)):
        return True
    if _COUNT.search(compact) or _QUOTE.search(compact):
        return True
    if not topics.isdisjoint(_POLICY_FEES):
        # Prove the fee relationship before stripping punctuation. Otherwise
        # adjacent but independent facts would collapse into one fee.
        unbound = _POLICY_AMOUNT.sub(" ", "".join(normalized.split()))
        compact = "".join(c for c in unbound if c.isalnum())
    return bool(_MONEY.search(compact))


# These are whole grammatical tokens, never characters to delete from a name.
# In particular, signs, digits, model modifiers and arbitrary punctuation are
# not whitespace. A connector is only valid *between* answered fields.
_INTRO = re.compile(
    r"请帮我|请帮忙|帮我|麻烦|想知道|想咨询|我想(?:知道|了解|查询)|想了解|"
    r"查一下|查下|查询|查看|请告诉我|能不能告诉我|能告诉我|告诉我|"
    r"这(?:一)?[款件个种]|[该此]款|商品|产品|目前|现在|当前|最新|实时|\s+",
    re.I,
)
_WORDS = re.compile(
    r"目前|现在|当前|实时|最新|分别|具体|到底|一共|总共|数量|情况|"
    r"可不可以|能不能|是不是|是否|支持|能否|可以|能|可|允许|直接|马上|立即|正常|在线|"
    r"有没有|有无|还有|(?:有?多少|几)(?:[件只个台套箱瓶])?|"
    r"的|是|为|还|已|了|呢|吗|啊|呀|么|[，,：:\s]+|\b(?:what|is|the|this|product|can|i|it|in)\b",
    re.I,
)
_JOIN = re.compile(r"以及|并且|和|与|及|、|and\b", re.I)


def _fields(request: str) -> set[str]:
    """Consume the entire request outside the catalog name, failing on any gap."""
    fields: set[str] = set()
    pos = 0
    pending = False
    while pos < len(request):
        if match := _FIELD.match(request, pos):
            assert match.lastgroup
            fields.add(match.lastgroup)
            pending = False
        elif match := _JOIN.match(request, pos):
            if not fields or pending:
                return set()
            pending = True
        elif not (match := _WORDS.match(request, pos)):
            return set()
        pos = match.end()
    return set() if pending else fields


def _after_intro(phrase: str) -> str:
    pos = 0
    while match := _INTRO.match(phrase, pos):
        pos = match.end()
    return phrase[pos:]


_STATUS = {
    "pending_review": "待审核",
    "approved": "已通过",
    "rejected": "已驳回",
    "listed": "已上架",
    "delisted": "已下架",
}
_COLUMNS = (
    "id, name, category, sale_price, available_stock, status, version, stock_updated_at"
)
_BY_ID = text(f"SELECT {_COLUMNS} FROM products WHERE id=:pid")
# GIN finds potential full names. Single characters can lack a standalone
# query term in Chinese. In both cases verify the literal name and both sides.
_NAME_FILTER = """
    (kb_terms_v1(name || ' ' || category) && kb_terms_v1(:phrase)
           OR char_length(name) = 1)
      AND strpos(:phrase, lower(btrim(regexp_replace(name, '[[:space:]]+', ' ', 'g')))) > 0
"""
_BY_NAME = text(f"SELECT {_COLUMNS} FROM products WHERE {_NAME_FILTER}")
_MENTION = text(f"SELECT EXISTS(SELECT 1 FROM products WHERE {_NAME_FILTER})")


def mentions_product(session: Session, query: str) -> bool:
    """Do not grant document authority merely because the verb was unfamiliar."""
    phrase = " ".join(query.lower().split())
    return bool(session.connection().scalar(_MENTION, {"phrase": phrase}))


@dataclass(frozen=True)
class ProductFact:
    id: UUID
    name: str
    category: str
    sale_price: Decimal
    available_stock: int
    status: str
    version: int
    stock_updated_at: datetime
    check_order: bool

    def citation(self) -> ProductCitation:
        return ProductCitation(
            product_id=self.id,
            title=self.name,
            version=self.version,
            stock_updated_at=self.stock_updated_at,
            snippet=(
                f"name={self.name}，category={self.category}，sale_price={self.sale_price:.2f}，"
                f"available_stock={self.available_stock}，status={self.status}"
            ),
        )

    def answer(self, query: str) -> str:
        category = (
            f"（类目：{self.category}）"
            if re.search(r"类目|分类|category", query, re.I)
            else ""
        )
        answer = (
            f"{self.name}{category}售价 {self.sale_price:.2f}，"
            f"可售库存 {self.available_stock} 件，状态{_STATUS[self.status]}。"
        )
        if self.check_order:
            orderable = self.status == "listed" and self.available_stock > 0
            answer += "可以下单。" if orderable else "暂不可下单。"
        return answer


def resolve_product(
    session: Session, query: str, product_id: UUID | None
) -> ProductFact | None:
    phrase = " ".join(query.lower().split())
    conn = session.connection()
    matches: dict[str, list[ProductFact]] = {}
    for row in conn.execute(_BY_NAME, {"phrase": phrase}).mappings():
        name = " ".join(row["name"].lower().split())
        before, _, after = phrase.partition(name)
        if _after_intro(before) or not (fields := _fields(after)):
            continue
        matches.setdefault(name, []).append(
            ProductFact(**dict(row), check_order="order" in fields)
        )
    if (
        not matches
        and product_id is not None
        and (fields := _fields(_after_intro(phrase)))
    ):
        selected = conn.execute(_BY_ID, {"pid": product_id}).mappings().one_or_none()
        return (
            ProductFact(**dict(selected), check_order="order" in fields)
            if selected
            else None
        )
    # IDs disambiguate rows of the same complete name, never different models.
    if len(matches) != 1:
        return None
    candidates = next(iter(matches.values()))
    if product_id is not None:
        candidates = [c for c in candidates if c.id == product_id]
    return candidates[0] if len(candidates) == 1 else None
