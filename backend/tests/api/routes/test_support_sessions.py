"""Support API integration against real PostgreSQL, including in-flight changes."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy import event
from sqlmodel import Session

from app import support_llm
from app.core.config import settings
from app.models import SupportMessage, SupportSession
from app.support_schemas import HANDOFF
from tests.api.routes.test_orders import ORDERS, inbound, submit
from tests.api.routes.test_support import DOCUMENTS, USERS, chunks, create, delete
from tests.utils.products import PRODUCTS, approve_product, create_product
from tests.utils.user import authentication_token_from_email
from tests.utils.utils import random_email

type Headers = dict[str, str]
SESSIONS = f"{settings.API_V1_STR}/support/sessions"
SHIPPING = "普通订单付款后 48 小时内发货。预售商品按商品页标注的日期发货。"
QUESTION = "普通订单发货时间？"
PRICE = "这件商品的售价和可售库存是多少？"


def chat(client: TestClient, headers: Headers) -> str:
    response = client.post(SESSIONS, headers=headers, json={"title": " 订单咨询 "})
    assert response.status_code == 201
    data = response.json()
    assert data["last_turn"] == 0 and data["title"] == "订单咨询"
    assert "owner_id" not in data and data["updated_at"] == data["created_at"]
    return f"{SESSIONS}/{data['id']}/messages"


def ask(
    client: TestClient,
    headers: Headers,
    url: str,
    question: str,
    pid: str | None = None,
    key: str | None = None,
) -> Response:
    return client.post(
        url,
        headers={**headers, "Idempotency-Key": key or str(uuid4())},
        json={"question": question, "product_id": pid},
    )


def handoff(response: Response) -> None:
    assert response.status_code == 200
    answer = response.json()["answer"]
    assert answer["outcome"] == "handoff"
    assert answer["citations"] == [] and answer["content"] == HANDOFF


def test_private_sessions(
    client: TestClient, db: Session, superuser_token_headers: Headers
) -> None:
    admin = superuser_token_headers
    owner = authentication_token_from_email(client=client, db=db, email=random_email())
    url = chat(client, owner)
    other = chat(client, admin)
    for endpoint in (SESSIONS, url):
        assert client.get(endpoint).status_code == 401
        assert client.post(endpoint).status_code == 401
    for headers, target in [(admin, url), (owner, other)]:
        assert client.get(target, headers=headers).status_code == 404
        assert ask(client, headers, target, QUESTION).status_code == 404
    assert client.get(url, headers=owner).json() == {"data": [], "count": 0}
    assert client.get(SESSIONS, headers=owner).json()["count"] == 1
    assert (
        client.get(
            SESSIONS, headers=owner, params={"owner_id": str(uuid4())}
        ).status_code
        == 422
    )
    for body in [
        {"title": " "},
        {"title": "x" * 101},
        {"title": "ok", "owner_id": str(uuid4())},
    ]:
        assert client.post(SESSIONS, headers=owner, json=body).status_code == 422
    for field in (
        "answer",
        "role",
        "provider",
        "citations",
        "model",
        "request_id",
        "outcome",
    ):
        response = client.post(
            url,
            headers={**owner, "Idempotency-Key": str(uuid4())},
            json={"question": QUESTION, field: "forged"},
        )
        assert response.status_code == 422
    assert client.post(url, headers=owner, json={"question": "q"}).status_code == 422
    assert ask(client, owner, url, "q", key="invalid").status_code == 422
    for question in (" ", "x" * 1001, "\x00"):
        assert ask(client, owner, url, question).status_code == 422
    handoff(ask(client, owner, url, "未知测试主题"))
    assert client.delete(f"{USERS}/me", headers=owner).status_code == 200
    saved = db.get(SupportSession, UUID(url.split("/")[-2]))
    assert saved and saved.owner_id is None and saved.last_turn == 1
    assert client.get(url, headers=admin).status_code == 404
    assert ask(client, admin, url, QUESTION).status_code == 404


def test_document_snapshot_history_and_replay(
    client: TestClient,
    db: Session,
    superuser_token_headers: Headers,
    normal_user_token_headers: Headers,
) -> None:
    admin, user = superuser_token_headers, normal_user_token_headers
    doc = create(client, admin, title="发货时间", body=SHIPPING)
    url = chat(client, user)
    key = str(uuid4())
    first = ask(client, user, url, "  " + QUESTION, key=key).json()
    answer = first["answer"]
    assert first["question"]["content"] == QUESTION
    assert answer["content"] == SHIPPING and answer["outcome"] == "answered"
    assert answer["citations"] == [
        {
            "source_type": "policy",
            "title": "发货时间",
            "document_id": doc["id"],
            "document_version": 1,
            "chunk_id": str(chunks(db, doc)[0].id),
            "snippet": SHIPPING,
        }
    ]
    assert answer["turn_no"] == 1 and answer["provider"] == "mock"
    assert ask(client, user, url, "改问其他问题", key=key).status_code == 409
    assert ask(client, user, url, QUESTION, str(uuid4()), key).status_code == 409
    faq = "电子发票可在订单详情页面下载。"
    updated = client.patch(
        f"{DOCUMENTS}/{doc['id']}",
        headers=admin,
        json={"kind": "faq", "title": "电子发票", "expected_version": 1, "body": faq},
    ).json()
    handoff(ask(client, user, url, QUESTION))
    invoice = ask(client, user, url, "请问电子发票？").json()
    citation = invoice["answer"]["citations"][0]
    assert citation["document_version"] == 2 and citation["source_type"] == "faq"
    assert citation["snippet"] == faq and invoice["answer"]["content"] == faq
    delete(client, admin, updated)
    handoff(ask(client, user, url, "电子发票"))
    assert ask(client, user, url, QUESTION, key=key).json() == first
    handoff(ask(client, user, chat(client, user), QUESTION, key=key))
    history = client.get(url, headers=user).json()
    assert history["count"] == 8
    assert [(m["turn_no"], m["role"]) for m in history["data"]] == [
        (turn, role) for turn in range(1, 5) for role in ("user", "assistant")
    ]
    assert history["data"][1] == answer
    assert client.get(url, headers=user, params={"skip": 5, "limit": 1}).json() == {
        "count": 8,
        "data": [invoice["answer"]],
    }


def test_live_projection_and_stock_only_changes(
    client: TestClient,
    superuser_token_headers: Headers,
    normal_user_token_headers: Headers,
) -> None:
    admin, user = superuser_token_headers, normal_user_token_headers
    url = chat(client, user)
    name = "夏日薄荷马克杯"
    pid = create_product(client, admin, name=name, sale_price="26.90")["id"]
    path = PRODUCTS + pid

    def verify(price: str, stock: int, status: str) -> dict[str, Any]:
        answer = ask(client, user, url, PRICE, pid).json()["answer"]
        assert answer["outcome"] == "answered" and answer["product_id"] is None
        assert price in answer["content"] and f"{stock} 件" in answer["content"]
        product = client.get(path, headers=admin).json()
        snippet = f"name={name}，category=杯具，sale_price={price}，available_stock={stock}，status={status}"
        (citation,) = answer["citations"]
        assert citation["snippet"] == snippet and citation["source_type"] == "product"
        assert (
            citation["product_id"] == pid and citation["version"] == product["version"]
        )
        assert "12.50" not in str(answer) and "cost_price" not in str(answer)
        return dict(citation)

    before = verify("26.90", 0, "pending_review")
    key = str(uuid4())
    first = ask(
        client, user, url, f"请问{name}目前的实时售价和可售库存分别是多少？", key=key
    ).json()
    assert first["answer"]["citations"] == [before]
    assert (
        client.put(path, headers=admin, json={"sale_price": "35.80"}).status_code == 200
    )
    verify("35.80", 0, "pending_review")
    approve_product(client, admin, pid)
    verify("35.80", 0, "approved")
    client.patch(
        path + "/status", headers=user, json={"status": "listed"}
    ).raise_for_status()
    listed = verify("35.80", 0, "listed")
    inbound(client, user, pid, 12)
    full = verify("35.80", 12, "listed")
    order = submit(client, user, {pid: 5}).json()
    deducted = verify("35.80", 7, "listed")
    assert listed["version"] == full["version"] == deducted["version"]
    assert (
        listed["stock_updated_at"]
        != full["stock_updated_at"]
        != deducted["stock_updated_at"]
    )
    client.post(f"{ORDERS}/{order['id']}/cancel", headers=user).raise_for_status()
    verify("35.80", 12, "listed")
    client.patch(
        path + "/status", headers=user, json={"status": "delisted"}
    ).raise_for_status()
    verify("35.80", 12, "delisted")
    duplicate = create_product(client, admin, name=name)["id"]
    for question, product_id in [
        (f"{name}的售价", None),
        ("杯具价格", None),
        ("不同商品价格", pid),
        (PRICE, str(uuid4())),
        ("库存和保修范围", pid),
        ("成本价和售价", pid),
    ]:
        handoff(ask(client, user, url, question, product_id))
    verify("35.80", 12, "delisted")
    client.delete(PRODUCTS + duplicate, headers=admin).raise_for_status()
    handoff(ask(client, user, url, PRICE, duplicate))
    assert (
        ask(
            client,
            user,
            url,
            f"请问{name}目前的实时售价和可售库存分别是多少？",
            key=key,
        ).json()
        == first
    )


def test_changes_during_model_call(
    client: TestClient,
    superuser_token_headers: Headers,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    admin = superuser_token_headers
    url = chat(client, admin)
    doc = create(client, admin, title="发货时间", body=SHIPPING)
    name = "可复核测试杯"
    pid = create_product(client, admin, name=name)["id"]
    second = create_product(client, admin, name="手绘茶盏")["id"]
    approve_product(client, admin, second)
    client.patch(
        PRODUCTS + second + "/status", headers=admin, json={"status": "listed"}
    ).raise_for_status()
    inbound(client, admin, second, 2)
    calls = []

    def change(_provider: str, question: str, evidence: dict[str, str]) -> list[str]:
        calls.append(question)
        if question == QUESTION:
            client.patch(
                f"{DOCUMENTS}/{doc['id']}",
                headers=admin,
                json={"expected_version": 1, "body": SHIPPING.replace("48", "72")},
            ).raise_for_status()
        elif question == PRICE:
            inbound(client, admin, pid, 3)
        elif question == "手绘茶盏库存":
            submit(client, admin, {second: 2}).raise_for_status()
        elif question == "标题、类目、售价、库存和状态":
            client.put(
                PRODUCTS + pid,
                headers=admin,
                json={"name": "改名后的茶杯", "sale_price": "65.43"},
            ).raise_for_status()
        else:
            create_product(client, admin, name=name)
        return list(evidence)

    monkeypatch.setattr(support_llm, "select_ids", change)
    handoff(ask(client, admin, url, QUESTION))
    handoff(ask(client, admin, url, PRICE, pid))
    handoff(ask(client, admin, url, name + "的售价"))
    handoff(ask(client, admin, url, "手绘茶盏库存"))
    fields = "标题、类目、售价、库存和状态"
    handoff(ask(client, admin, url, fields, pid))
    assert calls == [QUESTION, PRICE, name + "的售价", "手绘茶盏库存", fields]
    monkeypatch.undo()
    refreshed = ask(client, admin, url, fields, pid).json()["answer"]
    assert (
        refreshed["content"]
        == "改名后的茶杯（类目：杯具）售价 65.43，可售库存 3 件，状态待审核。"
    )
    assert (
        "可售库存 0 件"
        in ask(client, admin, url, "手绘茶盏库存").json()["answer"]["content"]
    )
    delete(client, admin, {**doc, "version": 2})


@pytest.mark.parametrize("same_key", [True, False])
def test_concurrent_turns(
    client: TestClient,
    superuser_token_headers: Headers,
    monkeypatch: pytest.MonkeyPatch,
    same_key: bool,
) -> None:
    admin = superuser_token_headers
    url = chat(client, admin)
    pid = create_product(client, admin)["id"]
    key = str(uuid4())
    barrier = Barrier(2, timeout=10)

    def sync(_provider: str, _question: str, evidence: dict[str, str]) -> list[str]:
        barrier.wait()
        return list(evidence)

    monkeypatch.setattr(support_llm, "select_ids", sync)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(
            pool.map(
                lambda k: ask(client, admin, url, PRICE, pid, k),
                [key, key if same_key else str(uuid4())],
            )
        )
    assert sorted(r.status_code for r in results) == (
        [200, 200] if same_key else [200, 409]
    )
    if same_key:
        assert results[0].json() == results[1].json()
        assert ask(client, admin, url, PRICE, pid, key).json() == results[0].json()
    assert client.get(url, headers=admin).json()["count"] == 2


def test_atomic_turn_failure(
    client: TestClient, superuser_token_headers: Headers
) -> None:
    admin = superuser_token_headers
    url = chat(client, admin)
    key = str(uuid4())

    def break_reply(_mapper: object, _conn: object, target: SupportMessage) -> None:
        if target.role == "assistant":
            target.content = ""

    event.listen(SupportMessage, "before_insert", break_reply)
    try:
        assert ask(client, admin, url, "未收录", key=key).status_code == 500
    finally:
        event.remove(SupportMessage, "before_insert", break_reply)
    assert client.get(url, headers=admin).json()["count"] == 0
    replayed = ask(client, admin, url, "未收录", key=key)
    handoff(replayed)
    assert replayed.json()["answer"]["turn_no"] == 1
