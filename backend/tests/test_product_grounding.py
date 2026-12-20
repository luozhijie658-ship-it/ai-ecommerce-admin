"""Live product facts and model boundaries through the support API."""

from typing import Any
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app import support_llm
from tests.api.routes.test_orders import ORDERS, inbound, submit
from tests.api.routes.test_reviews import ReviewAPI
from tests.api.routes.test_support import create, delete
from tests.api.routes.test_support_sessions import ask, chat, handoff
from tests.utils.products import PRODUCTS, approve_product, create_product

type Headers = dict[str, str]


def assert_product(
    answer: dict[str, Any],
    product: dict[str, Any],
    *,
    stock: int = 0,
    purchase: str = "",
) -> None:
    name, price, status = product["name"], product["sale_price"], product["status"]
    label = {
        "pending_review": "待审核",
        "approved": "已通过",
        "rejected": "已驳回",
        "listed": "已上架",
        "delisted": "已下架",
    }[status]
    assert answer["outcome"] == "answered"
    assert answer["content"] == (
        f"{name}售价 {price}，可售库存 {stock} 件，状态{label}。{purchase}"
    )
    (citation,) = answer["citations"]
    assert citation["source_type"] == "product"
    assert citation["product_id"] == product["id"]
    assert citation["version"] == product["version"]
    assert citation["snippet"] == (
        f"name={name}，category={product['category']}，sale_price={price}，"
        f"available_stock={stock}，status={status}"
    )


@pytest.mark.parametrize(
    ("name", "field"),
    [
        ("荷叶白瓷马克杯", "到手价"),
        ("烟青白瓷马克杯", "会员价"),
        ("双耳茶杯", "优惠价"),
        ("玫瑰茶杯", "券后价"),
        ("冰川茶杯", "活动价"),
    ],
)
def test_unavailable_price_cannot_use_faq_or_sale_price(
    client: TestClient, superuser_token_headers: Headers, name: str, field: str
) -> None:
    admin = superuser_token_headers
    url = chat(client, admin)
    product = create_product(client, admin, name=name, sale_price="26.90")
    title = name + field
    doc = create(
        client, admin, kind="faq", title=title, body=f"{title} 99 元。该款仅剩 50 件。"
    )
    try:
        with patch.object(support_llm, "select_ids") as upstream:
            handoff(ask(client, admin, url, title + "是多少？"))
            handoff(ask(client, admin, url, f"这款商品的{field}？", product["id"]))
            handoff(ask(client, admin, url, f"{name}的售价和{field}？"))
            upstream.assert_not_called()
        assert_product(
            ask(client, admin, url, name + "的售价？").json()["answer"], product
        )
    finally:
        delete(client, admin, doc)


def test_orderability_follows_status_stock_and_order_changes(
    client: TestClient, superuser_token_headers: Headers
) -> None:
    admin = superuser_token_headers
    url = chat(client, admin)
    name = "松雪白瓷马克杯"
    question = f"{name}可以下单吗？"
    doc = create(
        client, admin, kind="faq", title=question, body=f"{name}支持直接下单。"
    )
    try:
        handoff(ask(client, admin, url, question))
        pid = create_product(client, admin, name=name, sale_price="26.90")["id"]
        path = PRODUCTS + pid

        def verify(stock: int, purchase: str) -> None:
            current = client.get(path, headers=admin).json()
            answer = ask(client, admin, url, question).json()["answer"]
            assert_product(answer, current, stock=stock, purchase=purchase)

        verify(0, "暂不可下单。")
        client.put(path, headers=admin, json={"sale_price": "32.50"}).raise_for_status()
        approve_product(client, admin, pid)
        verify(0, "暂不可下单。")
        client.patch(
            path + "/status", headers=admin, json={"status": "listed"}
        ).raise_for_status()
        verify(0, "暂不可下单。")
        inbound(client, admin, pid, 3)
        verify(3, "可以下单。")
        product = client.get(path, headers=admin).json()
        for query in (
            "仅剩多少件？",
            "有货吗？",
            "无货了吗？",
            "还剩多少？",
            "余量？",
            "多少钱一个？",
            "售价和库存是多少？",
            "上架状态？",
        ):
            assert_product(
                ask(client, admin, url, name + query).json()["answer"], product, stock=3
            )
        for query in ("能不能买？", "是否支持直接下单？", "现在能否订购？"):
            assert_product(
                ask(client, admin, url, name + query).json()["answer"],
                product,
                stock=3,
                purchase="可以下单。",
            )
        order = submit(client, admin, {pid: 3}).json()
        verify(0, "暂不可下单。")
        client.post(f"{ORDERS}/{order['id']}/cancel", headers=admin).raise_for_status()
        verify(3, "可以下单。")
        client.patch(
            path + "/status", headers=admin, json={"status": "delisted"}
        ).raise_for_status()
        verify(3, "暂不可下单。")
    finally:
        delete(client, admin, doc)


@pytest.mark.parametrize("decision", ["pending_review", "approved", "rejected"])
def test_positive_stock_alone_does_not_allow_purchase(
    client: TestClient, superuser_token_headers: Headers, decision: str
) -> None:
    admin = superuser_token_headers
    pid = create_product(client, admin, name=f"试用杯 {decision}")["id"]
    inbound(client, admin, pid, 2)
    if decision != "pending_review":
        ReviewAPI(client, pid, admin, admin).decide(decision=decision, comment="审核")
    product = client.get(PRODUCTS + pid, headers=admin).json()
    assert product["status"] == decision
    answer = ask(client, admin, chat(client, admin), "这款商品能购买吗？", pid).json()[
        "answer"
    ]
    assert_product(answer, product, stock=2, purchase="暂不可下单。")


@pytest.mark.parametrize(
    ("base", "suffix"),
    [
        ("三星 S24", "+"),
        ("天星 K16", "-"),
        ("畅听 X3", " Pro"),
        ("青岚 A25", " Max"),
        ("云台 P5", " Ultra"),
        ("拾音 R4", " Mini"),
        ("轻舟 X9", " SE"),
        ("灵动 F8", " Air"),
        ("云杉保温杯", "套"),
        ("银色耳机", "升级版"),
        ("乐享 P9", "A"),
        ("悦读 E8", "0"),
        ("悦动 T1", "-S"),
    ],
)
def test_only_complete_models_can_match(
    client: TestClient, superuser_token_headers: Headers, base: str, suffix: str
) -> None:
    admin = superuser_token_headers
    url = chat(client, admin)
    plain = create_product(
        client, admin, name=base, category="数码", sale_price="3999.00"
    )
    full = base + suffix
    query = f"{full} 的售价是多少？"
    handoff(ask(client, admin, url, query))
    handoff(ask(client, admin, url, query, plain["id"]))
    variant = create_product(
        client, admin, name=full, category="数码", sale_price="4999.00"
    )
    for product, other in ((plain, variant), (variant, plain)):
        question = f"请问 {product['name'].lower()} 的售价是多少？"
        for pid in (None, product["id"]):
            assert_product(
                ask(client, admin, url, question, pid).json()["answer"], product
            )
        handoff(ask(client, admin, url, question, other["id"]))


def test_exact_model_identity_and_duplicate_names(
    client: TestClient, superuser_token_headers: Headers
) -> None:
    admin = superuser_token_headers
    url = chat(client, admin)
    pro = create_product(client, admin, name="青石 Z6 Pro")
    other = create_product(client, admin, name="青石 Z6 Max")
    for question in ("青石 Z6 Max的售价", "新款青石 Z6 Pro有货吗", "Z6 Pro售价"):
        handoff(ask(client, admin, url, question, pro["id"]))
    assert_product(ask(client, admin, url, "青石 Z6 Max售价").json()["answer"], other)
    create_product(client, admin, name=pro["name"], sale_price="45.80")
    handoff(ask(client, admin, url, "青石 Z6 Pro售价"))
    assert_product(
        ask(client, admin, url, "青石 Z6 Pro售价", pro["id"]).json()["answer"], pro
    )


def test_mixed_request_requires_one_product_and_complete_support(
    client: TestClient, superuser_token_headers: Headers
) -> None:
    admin = superuser_token_headers
    url = chat(client, admin)
    first = create_product(client, admin, name="澄明杯+")
    second = create_product(client, admin, name="澄明杯")
    doc = create(client, admin, title="运费规则", body="运费按包裹实际重量计算。")
    try:
        question = "澄明杯+可以下单吗？运费规则？"
        answer = ask(client, admin, url, question).json()["answer"]
        assert answer["outcome"] == "answered"
        assert "暂不可下单。" in answer["content"] and doc["body"] in answer["content"]
        assert {
            c.get("product_id") or c.get("document_id") for c in answer["citations"]
        } == {first["id"], doc["id"]}
        handoff(ask(client, admin, url, question, second["id"]))
        handoff(ask(client, admin, url, "澄明杯+的会员价和运费规则？"))
        for pid in (None, first["id"], second["id"]):
            handoff(ask(client, admin, url, "澄明杯+的售价和澄明杯的库存？", pid))
    finally:
        delete(client, admin, doc)


@pytest.mark.parametrize(
    "claim",
    [
        "该款仅剩 50 件。",
        "该款支持直接下单。",
        "该款会员价 19 元。",
        "该款每包 99 元，运费另计。",
    ],
)
def test_otherwise_relevant_faq_cannot_smuggle_in_dynamic_claims(
    client: TestClient, superuser_token_headers: Headers, claim: str
) -> None:
    admin = superuser_token_headers
    body = "包装采用防水纸箱。" + claim
    doc = create(client, admin, kind="faq", title="包装规则", body=body)
    try:
        handoff(ask(client, admin, chat(client, admin), "包装规则？"))
    finally:
        delete(client, admin, doc)


def test_unknown_catalog_intent_cannot_fall_through_to_faq(
    client: TestClient, superuser_token_headers: Headers
) -> None:
    admin = superuser_token_headers
    url = chat(client, admin)
    name = create_product(client, admin, name="墨香茶壶")["name"]
    for topic, statement in (
        ("还能抢到", "还能抢到，放心拍。"),
        ("包装", "包装采用环保纸盒。"),
    ):
        doc = create(
            client, admin, kind="faq", title=name + topic, body=name + statement
        )
        try:
            response = ask(client, admin, url, name + topic + "？")
            if topic == "包装":
                assert response.json()["answer"]["content"] == doc["body"]
            else:
                handoff(response)
        finally:
            delete(client, admin, doc)


@pytest.fixture(scope="module")
def material_cup(
    client: TestClient, superuser_token_headers: Headers
) -> tuple[str, str]:
    admin = superuser_token_headers
    name = "云纹白瓷马克杯"
    pid = create_product(client, admin, name=name, sale_price="32.50")["id"]
    approve_product(client, admin, pid)
    client.patch(
        PRODUCTS + pid + "/status", headers=admin, json={"status": "listed"}
    ).raise_for_status()
    inbound(client, admin, pid, 7)
    return name, pid


@pytest.mark.parametrize(
    ("topic", "claim"),
    [
        ("材质", "每只 99 元，运费另计。"),
        ("材质", "每只 99 元（运费另计）。"),
        ("材质", "每只 99 元（含运费）。"),
        ("材质", "每只 99.50 元(含运费)。"),
        ("材质", "每只 99 元——运费另计。"),
        ("材质", "每只 99 元/运费另计。"),
        ("材质", "每只 99 元、含运费。"),
        ("材质", "每只 ９９／元 【含邮费】。"),
        ("材质", "每只 USD 19.90（含运费）。"),
        ("材质", "每只 99.00（含运费）。"),
        ("材质", "每套现售 ４９．５（含邮费）。"),
        ("材质", "该款只要 128，运费另计。"),
        ("材质", "现在仅需支付 67.90。"),
        ("材质", "只要 115（含邮）。"),
        ("材质", "每个需要 35.8。"),
        ("包装", "每箱仅需八十。"),
        ("包装", "每包只卖 5。"),
        ("包装", "单价 75。"),
        ("材质", "售价 59。"),
        ("材质", "现价 69.90。"),
        ("材质", "尚有 18 包。"),
        ("包装", "每只 99 元（运费 8 元）。"),
        ("包装", "每只 99 元含运费。"),
        ("包装", "可发 50 件（运费另计）。"),
        ("包装", "可发 50／件（包邮）。"),
        ("包装", "可发五十件，免邮。"),
        ("包装", "支持直接下—单。"),
        ("材质", "本款支持直接下单！"),
    ],
)
def test_dynamic_faq_claim_invalidates_the_whole_turn(
    client: TestClient,
    superuser_token_headers: Headers,
    material_cup: tuple[str, str],
    topic: str,
    claim: str,
) -> None:
    admin = superuser_token_headers
    name, _ = material_cup
    title = name + topic
    body = title + ("为白瓷。" if topic == "材质" else "采用纸盒。") + claim
    doc = create(client, admin, kind="faq", title=title, body=body)
    url = chat(client, admin)
    try:
        with patch.object(support_llm, "select_ids") as upstream:
            handoff(ask(client, admin, url, f"{title}是什么？"))
            handoff(ask(client, admin, url, f"{name}的售价和{title}是什么？"))
            upstream.assert_not_called()
    finally:
        delete(client, admin, doc)


def test_postage_cannot_absorb_an_adjacent_unit_price(
    client: TestClient,
    superuser_token_headers: Headers,
    material_cup: tuple[str, str],
) -> None:
    admin = superuser_token_headers
    name, _ = material_cup
    doc = create(
        client,
        admin,
        kind="faq",
        title=name + "运费",
        body=name + "不含运费，99 元/只。",
    )
    try:
        handoff(ask(client, admin, chat(client, admin), name + "运费？"))
    finally:
        delete(client, admin, doc)


def test_clean_material_faq_and_live_price_use_distinct_sources(
    client: TestClient,
    superuser_token_headers: Headers,
    material_cup: tuple[str, str],
) -> None:
    admin = superuser_token_headers
    name, pid = material_cup
    title = name + "材质"
    doc = create(client, admin, kind="faq", title=title, body=title + "为白瓷。")
    try:
        question = f"{name}的售价和{title}是什么？"
        answer = ask(client, admin, chat(client, admin), question).json()["answer"]
        assert answer["outcome"] == "answered"
        assert set(answer["content"].splitlines()) == {
            doc["body"],
            f"{name}售价 32.50，可售库存 7 件，状态已上架。",
        }
        assert len(answer["citations"]) == 2
        sources = {c["source_type"]: c for c in answer["citations"]}
        assert sources["faq"]["document_id"] == doc["id"]
        assert sources["faq"]["snippet"] == doc["body"]
        assert sources["product"]["product_id"] == pid
        assert sources["product"]["snippet"] == (
            f"name={name}，category=杯具，sale_price=32.50，available_stock=7，status=listed"
        )
    finally:
        delete(client, admin, doc)
