"""Check coverage and consistency on the original document before choosing a span."""

import re
import unicodedata
from dataclasses import dataclass
from decimal import Decimal

_TIME = re.compile(r"时间|多久|几天|何时|什么时候|时效")
_DIGITS = re.compile(r"\d+(?:\.\d+)?")
_NUMBER = rf"(?:{_DIGITS.pattern}|[零〇一二三四五六七八九十百千万半两]+)"
_TIME_VALUE = re.compile(
    rf"{_NUMBER}\s*(?:个?工作日|自然日|天|日|个?小时|分钟|周|个?月|年)|"
    r"当天|次日|实时|立即|每天|周[一二三四五六日末]|\d+[:：]\d+|\d+点(?:\d+分?)?"
)
_QUANTITY = re.compile(
    r"(?:(?P<threshold>满|达到|超过|不足|低于)\s*)?"
    rf"(?P<value>{_NUMBER}\s*(?:元|块|件|次|个|份|折|%|％|公斤|千克|克)|{_DIGITS.pattern})"
)
_TOPIC = re.compile(
    r"发货|退款|到账|退换货|退货|换货|运费|邮费|发票|开票|保修|配送|签收|售后|包装|补贴|维修|取消|"
    r"保养|使用方法|说明书|材质|成分|规格|尺寸|产地|保质期"
)
_ASK = re.compile(
    r"是否|可以|允许|能否|如何|怎么|怎样|政策|规则|规定|流程|常见问题|请问|有关|关于|"
    r"具体|支持|需要|的|[^\w]+"
)
_LABEL = re.compile(
    r"常见问题|政策|规则|须知|流程|相关|详情|说明|规定|条款|指南|介绍|如何|怎么|是否|哪些|什么|[的呢吗]"
)
_INVALID = re.compile(
    r"失效|作废|废止|废除|过期|已撤销|已取消|不再(?:有效|执行|适用|生效)|"
    r"(?:停止|暂停|终止)(?:执行|施行|实施|适用)|有效期(?:至|为)|仅在.{0,40}有效|"
    r"暂无(?:说明|答案)|未说明|未明确|待定|不详|见其[他它]条款|另行通知"
)
# Negation consumes its predicate so 不允许 never yields a second, positive hit.
_PERMISSION = r"允许|准许|许可|支持|接受|受理|可以|同意|(?:准|可|能|提供|办理)(?=申请|办理|无理由|正常|退|换|发货|配送|寄送|赔|维修|售后)"
_POLARITY = re.compile(
    rf"(?P<deny>(?:不再|暂不|不|未|没|无)(?:{_PERMISSION}|予以?|准|可|能|提供|办理|得|适用|负责|行|给|享受)|"
    r"禁止|拒绝|严禁|暂停|停止|无法|谢绝|一律不|不(?=发货|退|换|配送|寄送|赔))|"
    rf"(?P<allow>{_PERMISSION})"
)
_ADJUSTMENT = re.compile(r"顺延|推迟|延后|延长|延迟|延期")
_LIMIT = re.compile(
    r"除外|例外|不在此范围|仅限|只限|仅适用|只适用|限于|须|需|前提|条件|"
    rf"但|另有|特殊|注意|{_ADJUSTMENT.pattern}|限制|除.{{1,30}}外"
)
_CONDITION = re.compile(
    r"^(?:如(?:果|遇)?|若(?:遇)?|遇(?:到)?|当|逢|凡|针对|对于|在|因)(?P<if>.+)|"
    r"^(?P<when>.*?(?:期间|情况下?|情形|之后|以后|之前|以前|后|前|时|"
    r"节假日|假日|周[一二三四五六日末]|节日|假期|地区|用户|会员|商品|订单|品类|产品))$"
)
_PREDICATE = re.compile(
    rf"{_POLARITY.pattern}|{_ADJUSTMENT.pattern}|{_NUMBER}\s*(?:元|天|小时|分钟|日)"
)
_SENTENCES = re.compile(r"[。！!；;\n]+")

# The event before a time span can be its starting point. Only a completion
# predicate after the span, or a deadline explicitly assigned to an event,
# establishes when that event takes place.
_EVENTS = frozenset(
    {"发货", "签收", "退款", "到账", "配送", "退货", "换货", "维修", "开票"}
)
_EVENT = "(?:" + "|".join(sorted(_EVENTS)) + ")"
_START = re.compile(
    rf"(?P<event>{_EVENT})(?:完成|成功|完毕)?"
    r"(?:[以之]?后|之?(?:日期|时间|日|时)?(?:算起|起|开始))"
)
_COMPLETION = re.compile(
    r"^(?:以?内|之内|后|左右|前)?(?:将|即可|会|可以|可|应|须|安排|完成|进行|办理|予以|预计|正常)*"
    rf"(?P<event>{_EVENT}|查询|查看|查物流|更新|送达|寄达|揽收)"
)
_ASSIGNMENT = re.compile(
    rf"(?P<event>{_EVENT})(?:的)?(?:时间|时效|期限|周期|用时|需要|需|将在|不超过|为)"
    r"(?:是|为|需|需要|一般|约|最长|最迟|不超过|预计|通常|在|为期|:)*"
    r"(?:(?:下单|付款|支付|确认)(?:成功|完成)?后)?$"
)


def _canonical(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", text.lower())
    normalized = re.sub(r"邮费|配送费|快递费", "运费", normalized)
    return re.sub(r"包邮|免邮", "免运费", normalized)


def _deadline_for(clause: str, duration: re.Match[str]) -> str | None:
    before = "".join(clause[: duration.start()].split())
    after = "".join(clause[duration.end() :].split())
    match = _COMPLETION.match(after)
    if match and match["event"] in _EVENTS:
        # A deadline needs a predicate, not the prefix of an event noun
        # (records, notifications, statistics, etc.).
        tail = after[match.end() :]
        if not re.match(r"^(?:完毕|完成|成功)?(?:并|且|[。！；;]|$)", tail):
            match = None
    if not match and re.fullmatch(r"(?:以内|之内|内|左右|之内完成)?", after):
        match = _ASSIGNMENT.search(before)
    starts = {m["event"] for m in _START.finditer(before)}
    if starts and (not match or match["event"] in starts):
        # An event used as the origin cannot simultaneously be the target.
        # Another event (e.g. delivery after dispatch) can still have a deadline.
        return "other"
    return match["event"] if match else None


class UncertainPolicy(Exception):
    """A relevant source vetoes the answer, including other higher-ranked hits."""


_FREE = re.compile(
    r"免(?:收)?运费|运费(?:全免|免收)|免费|零收费|"
    r"(?:不|无需|不用|不再|免)(?:另行?|额外)?(?:收费|付费|收取|支付|付|收)(?:运费)?"
)
_PAID = re.compile(
    r"另计|另收|另付|收费|付费|自理|自付|收取|(?:收|承担|支付)运费|需付|到付"
)
FREIGHT_PAYER = re.compile(
    r"(?:(?P<buyer>买家|买方|购买方|购买者|收件人|收货人|收方|顾客|客户|用户|消费者)|"
    r"(?P<seller>卖家|卖方|商家|商户|店铺|本店|发件人|寄件人|发货方|平台))"
    r"(?:(?:在)?(?:到货|签收|收货)(?:时|后))?(?:来|应当|应|须|需要|需)?"
    r"(?P<negative>不必|不用|无需|不)?(?:自行|自己|另行|额外|全额|负责)?"
    r"(?:承担|负担|支付|付费|付款|自理|自付|自负|出资|付|负责|结算)"
)
_FEE_AMOUNT = re.compile(rf"({_NUMBER})\s*(?:元|块钱?)")
_ASSIGNED_CHARGE = re.compile(
    rf"{FREIGHT_PAYER.pattern}(?P<amount>{_FEE_AMOUNT.pattern})?"
)
_QUALIFIER = re.compile(
    rf"(?P<op>未满|不满|不足|低于|少于|满|达到)\s*(?P<limit>{_DIGITS.pattern})\s*元"
)
type _Bound = tuple[Decimal, bool] | None


def _recipient_charge(payer: re.Match[str]) -> str:
    """Convert an explicit payer and any attached amount to the buyer's rate."""
    buyer_pays = bool(payer["buyer"]) != bool(payer["negative"])
    if not buyer_pays:
        return "免运费"
    return payer["amount"] or "收费"


def _freight_consistency(clauses: list[str]) -> None:
    """Only an explicit complementary condition separates two freight rates."""
    # A paid rate without an amount can agree with any positive rate.
    rates: dict[_Bound, Decimal | str] = {}
    bound: _Bound = None
    for clause in clauses:
        clause = "".join(clause.split())
        condition = _QUALIFIER.search(clause)
        if condition:
            bound = Decimal(condition["limit"]), condition["op"] in {"满", "达到"}
            clause = clause[: condition.start()] + clause[condition.end() :]
        elif re.match(r"否则|其余|其他情况", clause) and bound is not None:
            bound = bound[0], not bound[1]
        elif bound in rates:
            bound = None

        values: list[Decimal | str] = []
        # Rates are always from the recipient's perspective. Consume the
        # subject with its verb before scanning impersonal charge phrases.
        clause = _ASSIGNED_CHARGE.sub(_recipient_charge, clause)
        # Remove negated free expressions first, then consume free predicates
        # before checking for a charge (免收运费 contains 收运费).
        clause = re.sub(r"不免运费|不免费", "收费", clause)
        if _FREE.search(clause):
            values.append(Decimal(0))
            clause = _FREE.sub("", clause)
        amounts = _FEE_AMOUNT.findall(clause)
        for raw in amounts:
            if _DIGITS.fullmatch(raw):
                values.append(Decimal(raw))
            else:
                values.append(Decimal(0) if raw in {"零", "〇"} else raw)
        # An explicit zero in “收取 0 元” is free. A separate charge in
        # the same clause must still be checked against that zero.
        residual = re.sub(
            rf"(?:收取|支付|另收|另付|收费)(?:运费)?(?:为)?\s*{_FEE_AMOUNT.pattern}",
            "",
            clause,
        )
        if _PAID.search(residual):
            values.append("paid")
        for value in values:
            for other, previous in rates.items():
                if bound and other and bound[0] == other[0] and bound[1] != other[1]:
                    continue
                if previous == value:
                    continue
                if 0 in (previous, value) or "paid" not in (previous, value):
                    raise UncertainPolicy
            if value != "paid" or bound not in rates:
                rates[bound] = value


@dataclass(frozen=True)
class PolicyQuestion:
    facts: tuple[str, ...]
    topics: frozenset[str]
    numbers: frozenset[str]
    timed: bool
    target: str | None

    @classmethod
    def parse(cls, query: str) -> PolicyQuestion:
        # Verify numbers separately. A customer's proposed deadline must not
        # remove competing commitments from the scope check.
        query = _canonical(query)
        subject = _DIGITS.sub(" ", _TIME.sub(" ", query))
        words = _ASK.split(_TOPIC.sub(r" \g<0> ", subject))
        topics = _TOPIC.findall(query)
        events = [topic for topic in topics if topic in _EVENTS]
        return cls(
            tuple(filter(None, words)),
            frozenset(topics),
            frozenset(_DIGITS.findall(query)),
            bool(_TIME.search(query) or _TIME_VALUE.search(query)),
            events[-1] if events else None,
        )

    def covers(self, line: str) -> bool:
        if not self.facts or line.endswith(("?", "？")):
            return False
        if self.timed:
            # Do not borrow the audience from a different clause either.
            return any(
                self._covers_clause(clause)
                and any(
                    not self.target or _deadline_for(clause, duration) == self.target
                    for duration in _TIME_VALUE.finditer(clause)
                )
                for clause in re.split(r"[，,]", line)
            )
        return self._covers_clause(line)

    def _covers_clause(self, line: str) -> bool:
        if not self.numbers.issubset(_DIGITS.findall(line)):
            return False
        if not all(word in line for word in self.facts):
            return False
        residue = line
        for word in self.facts:
            residue = residue.replace(word, "")
        return bool(re.search(r"\w", _LABEL.sub("", residue)))

    def scope(self, clause: str) -> str:
        # Identify the condition *before* the predicate. A bare negative
        # restatement with no independent condition is still the same rule.
        action = _PREDICATE.search(clause)
        prefix = clause[: action.start()] if action else clause
        for word in self.facts:
            prefix = prefix.replace(word, "")
        prefix = re.sub(
            r"^(?:但是?|例外|注意|其中|同时|另外|[：:\s])+", "", prefix.strip()
        )
        # A clock start (payment, confirmation, etc.) does not establish a
        # disjoint audience. Two ordinary deadlines still need to agree.
        if (
            prefix.endswith(("前", "后"))
            and _TIME_VALUE.search(clause)
            and not _ADJUSTMENT.search(clause)
        ):
            return ""
        match = _CONDITION.fullmatch(prefix)
        return (match["if"] or match["when"]) if match else ""


def _consistent(question: PolicyQuestion, snippet: str) -> None:
    # Compare only like commitments under the same condition. An eligibility
    # threshold is not a fee, and a conditional extension is not the deadline.
    seen: dict[tuple[str, str], str] = {}
    freight: list[str] = []

    def record(scope: str, kind: str, value: str) -> None:
        value = "".join(value.split())
        if seen.setdefault((scope, kind), value) != value:
            raise UncertainPolicy

    for sentence in _SENTENCES.split(_canonical(snippet)):
        if sentence.strip().endswith(("?", "？")):
            continue
        scope = ""
        for part in re.split(r"[，,]", sentence):
            clause = part.strip()
            if not clause:
                continue
            topics = set(_TOPIC.findall(clause))
            if question.topics and topics and question.topics.isdisjoint(topics):
                continue
            if "运费" in question.topics:
                freight.append(clause)
            condition = question.scope(clause)
            if condition or all(word in clause for word in question.facts):
                scope = condition
            polarity = list(_POLARITY.finditer(clause))
            for sign in polarity:
                record(scope, "permission", "deny" if sign["deny"] else "allow")
            # In a change to a deadline, time words before the predicate
            # identify its scope, not a second promise.
            adjustment = _ADJUSTMENT.search(clause)
            values = clause[adjustment.end() :] if adjustment else clause
            for duration in _TIME_VALUE.finditer(values):
                if not adjustment and question.target:
                    event = _deadline_for(values, duration)
                    # Ignore proven deadlines of other events only. A second
                    # unattributed duration can still contradict this one.
                    if event is not None and event != question.target:
                        continue
                record(scope, "time", duration[0])
                if not polarity and topics and not _LIMIT.search(clause):
                    record(scope, "permission", "allow")
            for amount in _QUANTITY.finditer(_TIME_VALUE.sub(" ", values)):
                if "运费" in question.topics and _FEE_AMOUNT.fullmatch(amount["value"]):
                    continue
                record(
                    scope,
                    "threshold" if amount["threshold"] else "amount",
                    amount["value"],
                )
    _freight_consistency(freight)


def policy_span(
    question: PolicyQuestion,
    title: str,
    body: str,
    spans: list[tuple[int, int]],
    anchors: set[int],
) -> tuple[int, int, int] | None:
    """Return anchor paragraph and contiguous bounds, or veto unresolved scope."""
    covered: set[int] = set()
    related: set[int] = set()
    competing = False
    unclassified = False
    for index, (start, end) in enumerate(spans):
        paragraph = _canonical(body[start:end])
        if any(question.covers(s.strip()) for s in _SENTENCES.split(paragraph)):
            covered.add(index)
            related.add(index)
            continue
        # Review even clauses without query terms. Discard only text about
        # another topic. Never concatenate across an unrelated paragraph.
        topics = set(_TOPIC.findall(paragraph))
        same_topic = not question.topics.isdisjoint(topics)
        restriction = _LIMIT.search(paragraph) or any(
            m["deny"] for m in _POLARITY.finditer(paragraph)
        )
        freight = "运费" in question.topics and bool(
            _FREE.search(paragraph)
            or _PAID.search(paragraph)
            or FREIGHT_PAYER.search("".join(paragraph.split()))
            or _FEE_AMOUNT.search(paragraph)
        )
        if (
            same_topic
            or freight
            or restriction
            or (
                not topics
                and (_TIME_VALUE.search(paragraph) or _POLARITY.search(paragraph))
            )
        ):
            related.add(index)
            if (
                freight
                or same_topic
                and (
                    restriction
                    or _POLARITY.search(paragraph)
                    or _TIME_VALUE.search(paragraph)
                    or _QUANTITY.search(paragraph)
                )
            ):
                competing = True
        elif not topics and question.topics:
            # Silence is not proof of irrelevance. It may be a condition
            # expressed without repeating a topic, subject or known predicate.
            unclassified = True

    if not related:
        return None
    if _INVALID.search(title) or _INVALID.search(body):
        raise UncertainPolicy
    if not covered.intersection(anchors):
        # A different document may contain only an exception, or reject
        # the premise of a timed question without specifying a duration.
        if competing:
            raise UncertainPolicy
        return None
    first, last = min(related), max(related)
    if unclassified or len(related) != last - first + 1:
        raise UncertainPolicy
    start, end = spans[first][0], spans[last][1]
    _consistent(question, body[start:end])
    return min(covered.intersection(anchors)), start, end
