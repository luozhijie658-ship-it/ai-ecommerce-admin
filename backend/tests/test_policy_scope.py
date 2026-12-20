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
