"""Exercise OpenAI-compatible support turns without any live network calls."""

import asyncio
import json
import logging
import secrets
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from unittest.mock import Mock, patch
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from httpx2 import Response
from pydantic import SecretStr
from sqlmodel import Session, select

from app import support_llm
from app.core.config import settings
from app.models import Product, SupportSession
from tests.utils.products import PRODUCTS, create_product

BASE = "https://llm.example.invalid/v1"
SESSIONS = f"{settings.API_V1_STR}/support/sessions"
QUESTION = "这件商品的售价和可售库存是多少？"
SELECTION = '{"evidence_ids":["E1"]}'
HANDOFF = "知识库未覆盖，建议转人工客服"


def completion(content: object = SELECTION, **fields: object) -> httpx.Response:
    message = {"role": "assistant", "content": content, **fields}
    return httpx.Response(200, json={"choices": [{"message": message}]})


@pytest.fixture
def upstream(monkeypatch: pytest.MonkeyPatch) -> Mock:
    monkeypatch.setattr(settings, "SUPPORT_LLM_PROVIDER", "openai")
    monkeypatch.setattr(settings, "SUPPORT_LLM_BASE_URL", BASE + "/")
    monkeypatch.setattr(
        settings, "SUPPORT_LLM_API_KEY", SecretStr(secrets.token_urlsafe())
    )
    monkeypatch.setattr(settings, "SUPPORT_LLM_MODEL", "test-model")
    respond = Mock(return_value=completion())
    original = httpx.AsyncClient

    def offline(**kwargs: Any) -> httpx.AsyncClient:
        return original(transport=httpx.MockTransport(respond), **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", offline)
    return respond


@pytest.fixture(scope="module")
def product(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> Iterator[dict[str, Any]]:
    item = create_product(
        client,
        superuser_token_headers,
        name=f"青瓷壶{uuid4().hex[:6]}",
        sale_price="26.90",
        cost_price="18.73",
    )
    yield item
    assert (
        client.delete(
            PRODUCTS + item["id"], headers=superuser_token_headers
        ).status_code
        == 200
    )


@dataclass
class Chat:
    client: TestClient
    db: Session
    session_id: UUID
    headers: dict[str, str]
    product_id: str

    @property
    def url(self) -> str:
        return f"{SESSIONS}/{self.session_id}/messages"

    def ask(self, *, question: str = QUESTION, key: str | None = None) -> Response:
        return self.client.post(
            self.url,
            headers={**self.headers, "Idempotency-Key": key or str(uuid4())},
            json={"question": question, "product_id": self.product_id},
        )

    def assert_turns(self, turns: int) -> None:
        history = self.client.get(self.url, headers=self.headers).json()
        assert history["count"] == len(history["data"]) == 2 * turns
        assert [(m["turn_no"], m["role"]) for m in history["data"]] == [
            (n, role) for n in range(1, turns + 1) for role in ("user", "assistant")
        ]
        assert (
            self.db.exec(
                select(SupportSession.last_turn).where(
                    SupportSession.id == self.session_id
                )
            ).one()
            == turns
        )


@pytest.fixture
def chat(
    client: TestClient,
    db: Session,
    normal_user_token_headers: dict[str, str],
    product: dict[str, Any],
) -> Chat:
    headers = normal_user_token_headers
    response = client.post(
        SESSIONS, headers=headers, json={"title": "仅供内部查阅的标题"}
    )
    assert response.status_code == 201
    return Chat(client, db, UUID(response.json()["id"]), headers, product["id"])


def test_openai_minimal_request_server_citations_and_replay(
    chat: Chat,
    product: dict[str, Any],
    upstream: Mock,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    key = settings.SUPPORT_LLM_API_KEY.get_secret_value()
    # No evidence: even missing configuration is irrelevant. Do not send history.
    with patch.object(settings, "SUPPORT_LLM_API_KEY", SecretStr("")):
        first = chat.ask(question="这件商品在火星如何维修？")
    assert first.status_code == 200
    fallback = first.json()["answer"]
    assert fallback["provider"] == "openai" and fallback["outcome"] == "handoff"
    assert fallback["content"] == HANDOFF and fallback["citations"] == []
    upstream.assert_not_called()

    request_id = str(uuid4())
    response = chat.ask(key=request_id)
    assert response.status_code == 200
    answer = response.json()["answer"]
    assert answer["provider"] == "openai" and answer["outcome"] == "answered"
    assert "26.90" in answer["content"] and "库存 0" in answer["content"]
    snippet = (
        f"name={product['name']}，category={product['category']}，"
        "sale_price=26.90，available_stock=0，status=pending_review"
    )
    stamp = answer["citations"][0]["stock_updated_at"]
    assert (
        datetime.fromisoformat(stamp)
        == chat.db.exec(
            select(Product.stock_updated_at).where(Product.id == UUID(product["id"]))
        ).one()
    )
    assert answer["citations"] == [
        {
            "source_type": "product",
            "product_id": product["id"],
            "version": product["version"],
            "stock_updated_at": stamp,
            "title": product["name"],
            "snippet": snippet,
        }
    ]

    upstream.assert_called_once()
    request: httpx.Request = upstream.call_args.args[0]
    assert request.method == "POST" and request.url == BASE + "/chat/completions"
    assert request.headers["authorization"] == "Bearer " + key
    assert set(request.extensions["timeout"].values()) == {15.0}
    body = json.loads(request.content)
    assert body.keys() == {"model", "stream", "messages"}
    assert body["model"] == "test-model" and body["stream"] is False
    system, user = body["messages"]
    assert system["role"] == "system" and "evidence_ids" in system["content"]
    assert user["role"] == "user"
    assert json.loads(user["content"]) == {
        "question": QUESTION,
        "evidence": {"E1": snippet},
    }
    sent = request.content.decode() + str(request.url)
    for private in (
        key,
        chat.headers["Authorization"],
        request_id,
        "18.73",
        "cost_price",
        "火星",
        "仅供内部查阅",
    ):
        assert private not in sent
    assert key not in response.text + caplog.text
    assert "cost_price" not in response.text and "18.73" not in answer["content"]

    monkeypatch.setattr(settings, "SUPPORT_LLM_BASE_URL", "")
    assert chat.ask(key=request_id).json() == response.json()
    assert chat.ask(key=request_id, question="库存").status_code == 409
    upstream.assert_called_once()
    chat.assert_turns(2)


def test_question_and_evidence_redaction(upstream: Mock) -> None:
    key = settings.SUPPORT_LLM_API_KEY.get_secret_value()
    token = secrets.token_urlsafe()
    question = f"咨询 Bearer {token}，联系电话 13812345678，邮箱 qa@example.invalid"
    assert support_llm.select_ids("openai", question, {"E1": f"{key} 成本:18.73"}) == [
        "E1"
    ]
    sent = upstream.call_args.args[0].content.decode()
    for secret in (key, token, "13812345678", "qa@example.invalid", "18.73"):
        assert secret not in sent
    assert support_llm.select_ids("mock", QUESTION, {"E1": "原文"}) == ["E1"]
    upstream.assert_called_once()


@pytest.mark.parametrize(
    ("setting", "value"),
    [
        ("BASE_URL", ""),
        ("BASE_URL", "http://llm.example.invalid/v1"),
        ("BASE_URL", "https://llm.example.invalid"),
        ("BASE_URL", BASE + "/chat/completions"),
        ("BASE_URL", BASE + "?token=1"),
        ("BASE_URL", "https://user@llm.example.invalid/v1"),
        ("BASE_URL", "https://llm.example.invalid:65536/v1"),
        ("MODEL", "  "),
        ("API_KEY", SecretStr("")),
    ],
)
def test_invalid_configuration(
    chat: Chat,
    upstream: Mock,
    setting: str,
    value: str | SecretStr,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, f"SUPPORT_LLM_{setting}", value)
    response = chat.ask()
    assert response.status_code == 503 and "配置" in response.json()["detail"]
    upstream.assert_not_called()
    chat.assert_turns(0)


def test_technical_failures_do_not_commit_and_same_key_can_retry(
    chat: Chat,
    upstream: Mock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    key = settings.SUPPORT_LLM_API_KEY.get_secret_value()
    private = f"upstream-private: {key}"
    request_id = str(uuid4())
    failures = [
        httpx.ConnectError(private),
        httpx.Response(
            307, headers={"Location": "https://other.invalid"}, text=private
        ),
        httpx.Response(429, text=private),
        httpx.Response(500, text=private),
        httpx.Response(200, text=private),
        httpx.Response(200, json={"choices": []}),
        httpx.Response(200, json={"choices": [{"message": private}]}),
        completion(None),
        completion({"evidence_ids": ["E1"]}),
        httpx.ReadTimeout(private),
    ]
    upstream.side_effect = [*failures, completion()]
    for failure in failures:
        result = chat.ask(key=request_id)
        assert result.status_code == (
            504 if isinstance(failure, httpx.ReadTimeout) else 502
        )
        assert result.json().keys() == {"detail"} and result.json()["detail"]
        assert key not in result.text and "upstream-private" not in result.text
        chat.assert_turns(0)
    assert key not in caplog.text and "upstream-private" not in caplog.text
    assert chat.ask(key=request_id).json()["answer"]["outcome"] == "answered"
    assert upstream.call_count == len(failures) + 1
    chat.assert_turns(1)


def test_total_deadline(
    chat: Chat, upstream: Mock, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert support_llm.TIMEOUT_SECONDS == 15
    with patch.object(support_llm, "monotonic", side_effect=[100.0, 115.0]):
        late = chat.ask()
    assert late.status_code == 504 and "超时" in late.json()["detail"]

    # A peer can keep sending small chunks well inside the per-read timeout.
    cancelled = False

    class Drip(httpx.AsyncByteStream):
        async def __aiter__(self) -> AsyncIterator[bytes]:
            nonlocal cancelled
            try:
                for _ in range(100):
                    await asyncio.sleep(0.005)
                    yield b" "
            except asyncio.CancelledError:
                cancelled = True
                raise

    monkeypatch.setattr(support_llm, "TIMEOUT_SECONDS", 0.05)
    upstream.return_value = httpx.Response(200, stream=Drip())
    assert chat.ask().status_code == 504 and cancelled
    chat.assert_turns(0)


def test_untrusted_completion_only_permits_exact_evidence_ids(
    chat: Chat, upstream: Mock
) -> None:
    invalid = [
        completion("无法回答"),
        completion("[]"),
        completion('{"evidence_ids":[]}'),
        completion('{"evidence_ids":["E99"]}'),
        completion('{"evidence_ids":["E1","E1"]}'),
        completion('{"evidence_ids":[1]}'),
        completion('{"evidence_ids":["E1"],"content":"售价 0.01 元"}'),
        completion('{"evidence_ids":[],"evidence_ids":["E1"]}'),
        completion(SELECTION + " 库存 123456 件"),
        completion(refusal="拒答"),
        completion(tool_calls=[{"type": "function"}]),
        completion(function_call={"name": "sell"}),
    ]
    upstream.side_effect = invalid
    for turn in range(1, len(invalid) + 1):
        response = chat.ask()
        assert response.status_code == 200
        answer = response.json()["answer"]
        assert answer["turn_no"] == turn and answer["provider"] == "openai"
        assert answer["content"] == HANDOFF and answer["citations"] == []
        assert answer["outcome"] == "handoff"
    assert upstream.call_count == len(invalid)
    chat.assert_turns(len(invalid))
