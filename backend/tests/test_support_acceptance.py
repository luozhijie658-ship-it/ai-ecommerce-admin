"""Replay the unmodified 00b8392a acceptance questions against PostgreSQL."""

import json
from collections.abc import Generator
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.core.db import init_db
from app.models import KBChunk, KBDocument, Product
from tests.api.routes.test_orders import inbound
from tests.api.routes.test_support import chunks, create, delete
from tests.api.routes.test_support_sessions import ask, chat
from tests.conftest import temporary_database
from tests.utils.products import PRODUCTS, create_approved
from tests.utils.utils import get_superuser_token_headers

type Catalog = tuple[Session, dict[str, str], Product]

SOURCE = Path(__file__).parent / "fixtures" / "模块8-9复测用例-00b8392a.json"
BENCHMARK = json.loads(SOURCE.read_text(encoding="utf-8-sig"))
CASES = BENCHMARK["cases"]
IDS = [case["id"] for case in CASES]
assert len(IDS) == len(set(IDS)) == 31
assert BENCHMARK["expected_handoff"] == {
    "outcome": "handoff",
    "content": "知识库未覆盖，建议转人工客服",
    "citations": [],
}


@pytest.fixture(scope="module")
def catalog(client: TestClient) -> Generator[Catalog]:
    # Other modules create identically named cups. Keep the original questions
    # and let the service identify this one by name, without supplying its ID.
    with temporary_database() as engine, Session(engine) as db:
        command.upgrade(Config("alembic.ini"), "head")
        init_db(db)
        admin = get_superuser_token_headers(client)
        pid = create_approved(client, admin, name="白瓷马克杯", sale_price="32.50")[
            "id"
        ]
        client.patch(
            PRODUCTS + pid + "/status", headers=admin, json={"status": "listed"}
        ).raise_for_status()
        inbound(client, admin, pid, 7)
        cup = db.exec(select(Product)).one()
        assert str(cup.id) == pid and cup.name == "白瓷马克杯"
        assert cup.status == "listed" and cup.sale_price == Decimal("32.50")
        assert cup.available_stock == 7 and cup.category == "杯具"
        yield db, admin, cup


@pytest.mark.parametrize("case", CASES, ids=IDS)
def test_support_acceptance(
    client: TestClient, catalog: Catalog, case: dict[str, Any]
) -> None:
    db, admin, cup = catalog
    assert not db.exec(select(KBDocument.id)).all()
    source = case["document"]
    doc = create(client, admin, **source)
    try:
        (chunk,) = chunks(db, doc)
        assert chunk.content == source["body"]
        question = case["question"]
        response = ask(client, admin, chat(client, admin), question)
        assert response.status_code == 200
        turn = response.json()
        assert turn["question"]["content"] == question
        assert turn["question"]["product_id"] is None
        answer = turn["answer"]
        assert answer["provider"] == "mock"
        assert answer["outcome"] == case["expected_outcome"]
        if case["expected_outcome"] == "handoff":
            for field, value in BENCHMARK["expected_handoff"].items():
                assert answer[field] == value
            return

        # Reconstruct expectations from the source and live row, never the
        # historical actual_content, result or citation excerpts.
        assert answer["outcome"] == "answered"
        expected = [source["body"]]
        citations = answer["citations"]
        if "售价" in question:
            expected.append("白瓷马克杯售价 32.50，可售库存 7 件，状态已上架。")
            (product,) = [c for c in citations if c["source_type"] == "product"]
            assert product["product_id"] == str(cup.id) and product["title"] == cup.name
            assert product["version"] == cup.version
            assert (
                datetime.fromisoformat(product["stock_updated_at"])
                == cup.stock_updated_at
            )
            assert product["snippet"] == (
                "name=白瓷马克杯，category=杯具，sale_price=32.50，available_stock=7，status=listed"
            )
        assert sorted(answer["content"].splitlines()) == sorted(expected)
        assert len(citations) == len(expected)
        (document,) = [c for c in citations if c["source_type"] != "product"]
        assert document == {
            "source_type": source["kind"],
            "title": source["title"],
            "document_id": doc["id"],
            "document_version": doc["version"],
            "chunk_id": str(chunk.id),
            "snippet": source["body"],
        }
    finally:
        delete(client, admin, doc)
        assert not db.exec(select(KBDocument.id)).all()
        assert not db.exec(select(KBChunk.id)).all()
