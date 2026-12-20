"""Policy scope and conflicts through the support API on real PostgreSQL."""

from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from app import support_llm
from tests.api.routes.test_support import chunks, create, delete
from tests.api.routes.test_support_sessions import ask, chat, handoff

type Headers = dict[str, str]
SHIPPING = "普通订单付款后 48 小时内发货。"
WHEN = "普通订单发货时间"
RETURNS = "赠品退货"


@pytest.mark.parametrize(
    ("question", "clause"),
    [
        (WHEN, SHIPPING + "\n\n春节期间暂停发货。"),
        (WHEN, SHIPPING + "\n\n遇台风暂停发货。"),
        (WHEN, SHIPPING + "\n\n特殊情况顺延。"),
        (WHEN, SHIPPING + "\n\n周末顺延 2 天。"),
        (WHEN, SHIPPING + "\n\n春节期间暂停发货。\n\n遇台风暂停发货。"),
        # The exception straddles the first 400-character chunk boundary.
        (WHEN, "备注。" * 127 + SHIPPING + "春节期间暂停发货。"),
        (RETURNS, "赠品可以退货。\n\n拆封后不予退货。"),
        (RETURNS, "赠品可以退货。\n\n仅限包装完好且凭证齐全。"),
        (RETURNS, "赠品支持退货，但已使用的商品除外。"),
        (RETURNS, "赠品支持退货。\n\n已拆封商品不支持退货。"),
        (RETURNS, "赠品可以退货。"),
        (RETURNS, "赠品不得退货。"),
    ],
)
def test_complete_policy_scope(
    db: Session,
    client: TestClient,
    superuser_token_headers: Headers,
    question: str,
    clause: str,
) -> None:
    admin = superuser_token_headers
    doc = create(
        client, admin, title=question, body=clause + "\n\n电子发票可在线查看。"
    )
    try:
        answer = ask(client, admin, chat(client, admin), question + "？").json()[
            "answer"
        ]
        assert answer["outcome"] == "answered" and answer["content"] == clause
        (citation,) = answer["citations"]
        assert citation["source_type"] == "policy"
        assert citation["document_id"] == doc["id"]
        assert citation["document_version"] == doc["version"]
        assert citation["chunk_id"] == str(chunks(db, doc)[0].id)
        assert citation["snippet"] == clause
    finally:
        delete(client, admin, doc)


@pytest.mark.parametrize(
    ("question", "body", "faq"),
    [
        (WHEN, SHIPPING + "\n\n上述规则已失效。", None),
        (WHEN, SHIPPING + "本政策已废止。", None),
        (WHEN, SHIPPING + "\n\n普通订单付款后 18 小时内发货。", None),
        (WHEN, SHIPPING + "普通订单支付后 18 小时内发货。", None),
        (WHEN, SHIPPING + "普通订单 18 小时内发货。", None),
        ("普通订单运费", "普通订单运费 9.90 元，普通订单运费 19.90 元。", None),
        (RETURNS, "赠品可以退货，赠品不可以退货。", None),
        (RETURNS, "赠品允许退货。赠品不允许退货。", None),
        (RETURNS, "赠品支持退货。赠品不得退货。", None),
        (RETURNS, "赠品能退货，赠品不能退货。", None),
        (RETURNS, "赠品可以退货。赠品不准退货。", None),
        (RETURNS, "赠品可以退货。", "使用后不支持退货。"),
        (RETURNS, "赠品可以退货。\n\n赠品不予退货。", None),
        (RETURNS, "赠品可以退货。", "赠品禁止退货。"),
        (WHEN, SHIPPING, "普通订单付款后 18 小时内发货。"),
        ("普通订单运费", "普通订单运费 8 元。", "普通订单运费 18 元。"),
    ],
)
def test_invalid_or_conflicting_policies_skip_model(
    client: TestClient,
    superuser_token_headers: Headers,
    question: str,
    body: str,
    faq: str | None,
) -> None:
    admin = superuser_token_headers
    docs = [create(client, admin, title=question, body=body)]
    try:
        if faq is not None:
            docs.append(create(client, admin, kind="faq", title=question, body=faq))
        with patch.object(support_llm, "select_ids") as upstream:
            handoff(ask(client, admin, chat(client, admin), question + "？"))
            upstream.assert_not_called()
    finally:
        for doc in docs:
            delete(client, admin, doc)


FEE = "普通订单运费"


@pytest.mark.parametrize(
    ("question", "body", "answered"),
    [
        (FEE, "普通订单免运费。普通订单收取 10 元运费。", False),
        (FEE, "普通订单免运费。普通订单运费为 8 元。", False),
        (FEE, "普通订单收取 10 元运费。普通订单包邮。", False),
        (FEE, "普通订单免邮。普通订单运费 5 元。", False),
        (FEE, "普通订单运费为 8 元，普通订单邮费 10 元。", False),
        (FEE, "普通订单包邮，普通订单另收运费。", False),
        (FEE, "普通订单运费免费。\n\n普通订单运费按重量收费。", False),
        (FEE, "普通订单运费零收费。普通订单收取运费。", False),
        (FEE, "普通订单运费为 0 元。普通订单运费需要收费。", False),
        (FEE, "普通订单运费为 8 元。普通订单运费不收费。", False),
        (FEE, "普通订单运费无需付费，普通订单运费为 6 元。", False),
        (FEE, "普通订单满 99 元免运费。普通订单运费 8 元。", False),
        (FEE, "普通订单运费为 0 元（另收运费）。", False),
        (FEE, "普通订单免邮。普通订单运费由买家承担。", False),
        (FEE, "普通订单运费由商家承担，收货人支付运费。", False),
        (FEE, "普通订单运费由寄件人承担。普通订单运费客户自理。", False),
        (FEE, "普通订单需支付运费。普通订单由卖家承担运费。", False),
        (FEE, "普通订单运费由买家自行负担。普通订单商家包邮。", False),
        (FEE, "普通订单由店铺承担运费。普通订单运费另计。", False),
        (FEE, "普通订单由卖方承担运费。普通订单运费到付。", False),
        (FEE, "普通订单运费由商家承担，买家无需支付运费。", True),
        (FEE, "普通订单由商家承担运费，免邮。", True),
        (FEE, "普通订单运费由买家承担。", True),
        (FEE, "普通订单免运费。普通订单运费由收件人负责。", False),
        (FEE, "普通订单运费由收件人到货时支付。普通订单包邮。", False),
        (FEE, "普通订单运费由卖方支付 6 元。普通订单买家免运费。", True),
        (FEE, "普通订单满 95 元包邮，未满 95 元运费由收件人支付 5 元。", True),
        (FEE, "普通订单满 120.50 元包邮，未满 120.50 元运费由买家承担。", True),
        (FEE, "普通订单满 60 元包邮，否则运费 9 元。", True),
        (FEE, "普通订单运费为 5 元。每箱仅售 25。", False),
        (FEE, "普通订单运费为 8 元。", True),
        (FEE, "普通订单免运费。", True),
        (FEE, "普通订单包邮。", True),
        (FEE, "普通订单免运费，即运费为 0.00 元。", True),
        (FEE, "普通订单收取 10 元运费。", True),
        (FEE, "普通订单收取 0 元运费。", True),
        (FEE, "普通订单运费为 9 元。普通订单收取 9.00 元运费。", True),
        (FEE, "普通订单满 99 元免运费，未满 99 元收取运费 8 元。", True),
        (WHEN, "普通订单发货后 24 小时可查物流。", False),
        (WHEN, "普通订单发货后 24 小时内可查询物流信息。", False),
        (WHEN, "普通订单发货 24 小时后可查询物流。", False),
        (WHEN, "普通订单只允许取消，预售订单 24 小时内发货。", False),
        (WHEN, "普通订单发货时间为 18 小时或 48 小时。", False),
        (WHEN, "普通订单自发货之日起 3 天内送达。", False),
        (WHEN, "普通订单发货完成后 48 小时内签收。", False),
        (WHEN, "普通订单发货后 12 小时内发货。", False),
        (WHEN, "普通订单发货成功后 20 分钟内发货凭证可下载。", False),
        (WHEN, "普通订单付款后 18 小时内发货通知会送达。", False),
        (WHEN, "普通订单 24 小时内发货的比例为 95%。", False),
        (WHEN, "普通订单自发货之日起 2 天内发货详情可查。", False),
        (WHEN, "普通订单自发货时起 24 小时内发货。", False),
        (WHEN, "普通订单自发货之日开始 12 小时内发货。", False),
        (WHEN, "普通订单下单后 36 小时内发货。发货后 8 小时内发货凭证可查。", True),
        ("普通订单退款时间", "普通订单退款后 12 小时内退款记录可查。", False),
        (WHEN, "普通订单发货时间以通知为准，物流将在 12 小时内更新。", False),
        (WHEN, "普通订单发货后，物流信息会在 24 小时内更新。", False),
        ("普通订单签收时间", "普通订单签收后 7 天内可以申请退款。", False),
        ("普通订单退款时间", "普通订单退款后 3 个工作日内到账。", False),
        (WHEN, "普通订单将在付款后 24 小时内发货。", True),
        (WHEN, "普通订单发货时效为 48 小时。", True),
        (WHEN, "普通订单付款后 48 小时内发货。发货后 12 小时内可查询物流信息。", True),
        ("普通订单签收时间", "普通订单发货后 3 天内签收。", True),
        ("普通订单退款时间", "普通订单签收后 3 个工作日内退款。", True),
    ],
)
def test_shipping_fees_and_event_deadlines(
    client: TestClient,
    superuser_token_headers: Headers,
    question: str,
    body: str,
    answered: bool,
) -> None:
    admin = superuser_token_headers
    doc = create(client, admin, title=question, body=body)
    try:
        url = chat(client, admin)
        prompt = question + ("是多少？" if question == FEE else "？")
        if not answered:
            with patch.object(support_llm, "select_ids") as upstream:
                handoff(ask(client, admin, url, prompt))
                upstream.assert_not_called()
            return
        answer = ask(client, admin, url, prompt).json()["answer"]
        assert answer["outcome"] == "answered" and answer["content"] == body
        (citation,) = answer["citations"]
        assert citation["document_id"] == doc["id"] and citation["snippet"] == body
    finally:
        delete(client, admin, doc)


def test_free_shipping_in_another_document_vetoes_a_charge(
    client: TestClient, superuser_token_headers: Headers
) -> None:
    admin = superuser_token_headers
    docs = [
        create(client, admin, title=FEE, body="普通订单运费为 8 元。"),
        create(client, admin, title=FEE, kind="faq", body="所有订单包邮。"),
    ]
    try:
        handoff(ask(client, admin, chat(client, admin), FEE + "是多少？"))
    finally:
        for doc in docs:
            delete(client, admin, doc)
