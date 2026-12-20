"""Document management API on the isolated PostgreSQL test database."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from typing import Any
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlmodel import Session, col, select

from app import knowledge
from app.core.config import settings
from app.models import KBChunk, KBDocument
from tests.utils.user import authentication_token_from_email
from tests.utils.utils import random_email

DOCUMENTS = f"{settings.API_V1_STR}/support/documents"
USERS = f"{settings.API_V1_STR}/users"
DOC = {"kind": "policy", "title": "退换货 FAQ", "body": "可于 14 日内申请。"}
Headers = dict[str, str]


def create(client: TestClient, headers: Headers, **changes: str) -> dict[str, Any]:
    response = client.post(DOCUMENTS, headers=headers, json={**DOC, **changes})
    assert response.status_code == 201
    return dict(response.json())


def chunks(db: Session, document: dict[str, Any]) -> list[KBChunk]:
    return list(
        db.exec(
            select(KBChunk)
            .where(KBChunk.document_id == UUID(document["id"]))
            .order_by(col(KBChunk.chunk_no))
        ).all()
    )


def delete(client: TestClient, headers: Headers, document: dict[str, Any]) -> None:
    response = client.delete(
        f"{DOCUMENTS}/{document['id']}",
        headers=headers,
        params={"expected_version": document["version"]},
    )
    assert response.status_code == 204 and not response.content


def test_document_permissions_and_audit(
    client: TestClient,
    db: Session,
    superuser_token_headers: Headers,
) -> None:
    admin = superuser_token_headers
    user = authentication_token_from_email(client=client, db=db, email=random_email())
    user_id = client.get(f"{USERS}/me", headers=user).json()["id"]
    account = f"{USERS}/{user_id}"
    url = f"{DOCUMENTS}/{uuid4()}"
    change = {"expected_version": 1, "kind": "faq"}
    for headers, status in [({}, 401), (user, 403)]:
        assert client.post(DOCUMENTS, headers=headers, json=DOC).status_code == status
        assert client.patch(url, headers=headers, json=change).status_code == status
        assert (
            client.delete(f"{url}?expected_version=1", headers=headers).status_code
            == status
        )
    assert client.get(DOCUMENTS).status_code == client.get(url).status_code == 401
    assert client.get(url, headers=user).status_code == 404
    assert client.patch(url, headers=admin, json=change).status_code == 404

    # An existing JWT picks up new privileges, revocation and deactivation.
    assert (
        client.patch(account, headers=admin, json={"role": "admin"}).status_code == 200
    )
    document = create(client, user)
    assert document["created_by"] == document["updated_by"] == user_id
    url = f"{DOCUMENTS}/{document['id']}"
    assert (
        client.patch(account, headers=admin, json={"role": "operator"}).status_code
        == 200
    )
    assert client.patch(url, headers=user, json=change).status_code == 403
    assert client.get(url, headers=user).json() == document
    assert (
        client.patch(account, headers=admin, json={"is_active": False}).status_code
        == 200
    )
    assert client.get(url, headers=user).status_code == 400
    assert client.delete(account, headers=admin).status_code == 200
    assert client.get(url, headers=admin).json() == {
        **document,
        "created_by": None,
        "updated_by": None,
    }
    delete(client, admin, document)


def test_document_validation(
    client: TestClient, superuser_token_headers: Headers
) -> None:
    headers = superuser_token_headers
    url = f"{DOCUMENTS}/{uuid4()}"
    for field, value in (
        ("kind", "other"),
        ("title", "  \t"),
        ("title", "题" * 201),
        ("body", "\n\r"),
        ("body", "段" * 20001),
        ("body", "x\x00y"),
        ("version", 10),
        ("updated_by", str(uuid4())),
        ("terms", ["spoof"]),
    ):
        body = {**DOC, field: value}
        assert client.post(DOCUMENTS, headers=headers, json=body).status_code == 422
    for changes in (
        {},
        {"title": None},
        {"kind": None},
        {"body": None},
        {"body": " "},
        {"title": "a", "expected_version": 0},
        {"title": "a", "expected_version": True},
        {"chunk_count": 1},
    ):
        data = {"expected_version": 1, **changes}
        assert client.patch(url, headers=headers, json=data).status_code == 422
    for params in ("", "?expected_version=-1", "?expected_version=1&force=true"):
        assert client.delete(url + params, headers=headers).status_code == 422
    for query in ("skip=-1", "limit=101", "q=" + "a" * 256, "kind=other", "foo=1"):
        assert client.get(f"{DOCUMENTS}?{query}", headers=headers).status_code == 422


def test_normalized_unicode_chunks_and_versions(
    client: TestClient,
    db: Session,
    superuser_token_headers: Headers,
    normal_user_token_headers: Headers,
) -> None:
    admin, operator = superuser_token_headers, normal_user_token_headers
    long_text = "货" * 399 + "🌟单"
    body = f"{long_text}\r\n \r\n条款\r14\r\n\r\n条款\r\n14"
    doc = create(client, admin, body=f" \r\n{body} \t", title=f" {DOC['title']} ")
    url = f"{DOCUMENTS}/{doc['id']}"
    assert doc["title"] == DOC["title"]
    assert doc["body"] == f"{long_text}\n \n条款\n14\n\n条款\n14"
    assert doc["created_at"] == doc["updated_at"]
    assert doc["chunk_count"] == 4 and doc["version"] == 1
    assert client.get(url, headers=operator).json() == doc
    blocks = chunks(db, doc)
    assert [(block.start_char, block.end_char) for block in blocks] == [
        (0, 400),
        (350, 401),
        (404, 409),
        (411, 416),
    ]
    for n, block in enumerate(blocks):
        assert block.chunk_no == n and block.document_version == 1
        assert block.content == doc["body"][block.start_char : block.end_char]
        assert {"退换", "换货", "faq"} <= set(block.terms)
    assert set(blocks[-1].terms) == {"退换", "换货", "faq", "条款", "14"}

    unchanged = client.patch(
        url, headers=admin, json={"expected_version": 1, "body": body}
    )
    assert unchanged.json() == doc
    assert [c.id for c in chunks(db, doc)] == [c.id for c in blocks]
    change = {
        "expected_version": 1,
        "kind": "faq",
        "title": "发票",
        "body": "电子凭证。",
    }
    updated = client.patch(url, headers=admin, json=change).json()
    assert updated["version"] == 2 and updated["chunk_count"] == 1
    assert updated["created_at"] == doc["created_at"]
    assert updated["updated_at"] > doc["updated_at"]
    assert updated["kind"] == "faq"
    (new,) = chunks(db, doc)
    assert new.id not in {c.id for c in blocks} and new.document_version == 2
    assert set(new.terms) == {"发票", "电子", "子凭", "凭证"}
    assert client.patch(url, headers=admin, json=change).status_code == 409
    assert client.delete(f"{url}?expected_version=1", headers=admin).status_code == 409
    delete(client, admin, updated)
    assert not chunks(db, doc)
    assert client.get(url, headers=operator).status_code == 404


def test_document_literal_search_and_paging(
    client: TestClient,
    superuser_token_headers: Headers,
    normal_user_token_headers: Headers,
) -> None:
    admin = superuser_token_headers
    marker = uuid4().hex + "%_"
    docs = [
        create(client, admin, body=marker),
        create(client, admin, title=marker),
        create(client, admin, title=marker, kind="faq"),
        create(client, admin, body=marker[:-2] + "abc"),
    ]
    for headers in (admin, normal_user_token_headers):
        for skip in range(3):
            params: dict[str, str | int] = {
                "q": f" {marker.upper()} ",
                "kind": "policy",
                "skip": skip,
                "limit": 1,
            }
            page = client.get(DOCUMENTS, headers=headers, params=params).json()
            assert page["count"] == 2
            assert page["data"] == [
                {key: value for key, value in doc.items() if key != "body"}
                for doc in docs[:2][::-1][skip : skip + 1]
            ]
    for doc in docs:
        delete(client, admin, doc)


def test_failed_rebuild_restores_search_and_concurrent_patch_is_serialized(
    client: TestClient,
    db: Session,
    superuser_token_headers: Headers,
) -> None:
    admin = superuser_token_headers
    doc = create(client, admin)
    url = f"{DOCUMENTS}/{doc['id']}"
    (original,) = chunks(db, doc)
    index = knowledge._index_document

    def fail_after_rebuild(session: Session, document: KBDocument) -> None:
        index(session, document)
        raise RuntimeError("simulated failure")

    with (
        patch.object(knowledge, "_index_document", fail_after_rebuild),
        pytest.raises(RuntimeError, match="simulated failure"),
    ):
        client.patch(
            url, headers=admin, json={"expected_version": 1, "title": "新标题"}
        )
    assert client.get(url, headers=admin).json() == doc
    assert (
        db.connection()
        .execute(
            text(
                "SELECT id FROM kb_chunks WHERE document_id = :doc AND terms && kb_terms_v1(:query)"
            ),
            {"doc": original.document_id, "query": "退换货"},
        )
        .scalar_one()
        == original.id
    )

    barrier = Barrier(2)

    def edit(title: str) -> int:
        barrier.wait(timeout=10)
        response = client.patch(
            url, headers=admin, json={"expected_version": 1, "title": title}
        )
        return response.status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(edit, ["发货", "保修"])) == [200, 409]
    current = client.get(url, headers=admin).json()
    assert current["version"] == 2
    (replaced,) = chunks(db, doc)
    assert replaced.id != original.id and current["title"] in replaced.terms
    assert not {"退换", "换货"} & set(replaced.terms)
    delete(client, admin, current)


def test_document_character_limits_and_exact_end(
    client: TestClient,
    db: Session,
    superuser_token_headers: Headers,
) -> None:
    admin = superuser_token_headers
    # Length limits apply after normalization. An exact boundary must not
    # generate an extra block containing only the 50-character overlap.
    body = "文" * 750 + "\r\n\r\n" + "书" * 19248
    doc = create(client, admin, title=" " + "题" * 200, body=body + "\t")
    assert len(doc["body"]) == 20000 and len(doc["title"]) == 200
    blocks = chunks(db, doc)
    assert [(block.start_char, block.end_char) for block in blocks[:3]] == [
        (0, 400),
        (350, 750),
        (752, 1152),
    ]
    assert len(blocks) == doc["chunk_count"] and blocks[-1].end_char == 20000
    delete(client, admin, doc)
