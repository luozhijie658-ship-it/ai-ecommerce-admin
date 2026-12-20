"""Check coverage and consistency on the original document before choosing a span."""

import re
from dataclasses import dataclass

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


class UncertainPolicy(Exception):
    """A relevant source vetoes the answer, including other higher-ranked hits."""


@dataclass(frozen=True)
class PolicyQuestion:
    facts: tuple[str, ...]
    topics: frozenset[str]
    numbers: frozenset[str]
    timed: bool

    @classmethod
    def parse(cls, query: str) -> PolicyQuestion:
        # Verify numbers separately. A customer's proposed deadline must not
        # remove competing commitments from the scope check.
        subject = _DIGITS.sub(" ", _TIME.sub(" ", query.lower()))
        words = _ASK.split(_TOPIC.sub(r" \g<0> ", subject))
        return cls(
            tuple(filter(None, words)),
            frozenset(_TOPIC.findall(query)),
            frozenset(_DIGITS.findall(query)),
            bool(_TIME.search(query)),
        )

    def covers(self, line: str) -> bool:
        if not self.facts or line.endswith(("?", "？")):
            return False
        if self.timed and not _TIME_VALUE.search(line):
            return False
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

    def record(scope: str, kind: str, value: str) -> None:
        value = "".join(value.split())
        if seen.setdefault((scope, kind), value) != value:
            raise UncertainPolicy

    for sentence in _SENTENCES.split(snippet):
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
                record(scope, "time", duration[0])
                if not polarity and topics and not _LIMIT.search(clause):
                    record(scope, "permission", "allow")
            for amount in _QUANTITY.finditer(_TIME_VALUE.sub(" ", values)):
                record(
                    scope,
                    "threshold" if amount["threshold"] else "amount",
                    amount["value"],
                )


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
        paragraph = body[start:end].lower()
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
        if (
            same_topic
            or restriction
            or (
                not topics
                and (_TIME_VALUE.search(paragraph) or _POLARITY.search(paragraph))
            )
        ):
            related.add(index)
            if same_topic and (
                restriction
                or _POLARITY.search(paragraph)
                or _TIME_VALUE.search(paragraph)
                or _QUANTITY.search(paragraph)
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
