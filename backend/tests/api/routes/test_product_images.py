import base64
import secrets
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock
from uuid import UUID

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from pydantic import SecretStr
from sqlmodel import Session, select

from app import product_images
from app.api.routes import products
from app.audit import AuditError
from app.core.config import settings
from app.models import AuditLog

GENERATE = f"{settings.API_V1_STR}/products/generate-image"
PRODUCT = {"name": "白瓷马克杯", "category": "杯具"}
ENDPOINT = "https://gemini.example.test/v1beta/models/test-model:generateContent"


@pytest.fixture
def gemini(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Mock:
    post = Mock()
    monkeypatch.setattr(httpx, "post", post)
    monkeypatch.setattr(product_images, "IMAGE_DIR", tmp_path)
    monkeypatch.setattr(settings, "GEMINI_API_BASE_URL", "https://gemini.example.test/")
    monkeypatch.setattr(settings, "GEMINI_IMAGE_MODEL", "test-model")
    monkeypatch.setattr(settings, "GEMINI_API_KEY", SecretStr(secrets.token_urlsafe()))
    return post


def image_response(field: str, data: bytes) -> httpx.Response:
    blob = {"mimeType": "image/png", "data": base64.b64encode(data).decode()}
    parts = [{"text": "Product image"}, {field: blob}]
    return httpx.Response(
        200,
        request=httpx.Request("POST", ENDPOINT),
        json={"candidates": [{"content": {"parts": parts}}]},
    )


def test_generate_requires_login(client: TestClient, gemini: Mock) -> None:
    assert client.post(GENERATE, json=PRODUCT).status_code == 401
    gemini.assert_not_called()


@pytest.mark.parametrize(
    "changes", [{"name": " "}, {"category": ""}, {"description": "a" * 1001}]
)
def test_invalid_prompt(
    client: TestClient,
    normal_user_token_headers: dict[str, str],
    gemini: Mock,
    changes: dict[str, str],
) -> None:
    response = client.post(
        GENERATE, headers=normal_user_token_headers, json={**PRODUCT, **changes}
    )
    assert response.status_code == 422
    gemini.assert_not_called()


@pytest.mark.parametrize("field", ["inlineData", "inline_data"])
def test_generate_and_preview_product_image(
    client: TestClient,
    db: Session,
    superuser_token_headers: dict[str, str],
    normal_user_token_headers: dict[str, str],
    gemini: Mock,
    tmp_path: Path,
    field: str,
) -> None:
    png = BytesIO()
    Image.new("RGB", (16, 16), "blue").save(png, "PNG")
    gemini.return_value = image_response(field, png.getvalue())
    headers, body = superuser_token_headers, PRODUCT
    if field == "inline_data":
        headers = normal_user_token_headers
        body = {**PRODUCT, "description": "哑光釉面"}

    response = client.post(GENERATE, headers=headers, json=body)
    assert response.status_code == 200
    gemini.assert_called_once()
    args, kwargs = gemini.call_args
    assert str(args[0]) == ENDPOINT
    assert (
        kwargs["headers"]["x-goog-api-key"]
        == settings.GEMINI_API_KEY.get_secret_value()
    )
    assert kwargs["timeout"]
    payload = kwargs["json"]
    prompt = payload["contents"][0]["parts"][0]["text"]
    assert all(value in prompt for value in body.values())
    assert "IMAGE" in payload["generationConfig"]["responseModalities"]
    assert payload["generationConfig"]["imageConfig"]["aspectRatio"] == "1:1"

    url = response.json()["image_url"]
    assert url.startswith(f"{client.base_url}/media/products/")
    image_id = UUID(Path(url).stem)
    audit = db.exec(select(AuditLog).where(AuditLog.resource_id == image_id)).one()
    assert audit.action == "product_image.generate"
    assert audit.actor_role == ("operator" if field == "inline_data" else "admin")
    assert audit.detail_json == {"source": "user"}
    preview = client.get(url)
    assert preview.status_code == 200
    assert preview.headers["content-type"] == "image/webp"
    assert preview.content == (tmp_path / url.rsplit("/", 1)[1]).read_bytes()
    with Image.open(BytesIO(preview.content)) as image:
        assert image.format == "WEBP"
        image.load()


def test_image_audit_failure_removes_orphan(
    client: TestClient,
    normal_user_token_headers: dict[str, str],
    gemini: Mock,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    png = BytesIO()
    Image.new("RGB", (16, 16)).save(png, "PNG")
    gemini.return_value = image_response("inlineData", png.getvalue())
    failure = Mock(side_effect=AuditError())
    monkeypatch.setattr(products, "append_audit", failure)
    response = client.post(GENERATE, headers=normal_user_token_headers, json=PRODUCT)
    failure.assert_called_once()
    assert response.status_code == 503 and "image_url" not in response.json()
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    ("setting", "value"),
    [
        ("GEMINI_API_BASE_URL", ""),
        ("GEMINI_API_BASE_URL", "http://gemini.example.test"),
        ("GEMINI_API_BASE_URL", ENDPOINT),
        ("GEMINI_API_BASE_URL", "https://gemini.example.test/v1beta/"),
        ("GEMINI_API_BASE_URL", "https://invalid host"),
        ("GEMINI_API_BASE_URL", "https://gemini.example.test:65536"),
        ("GEMINI_API_BASE_URL", "https://gemini.example.test?version=1"),
        ("GEMINI_API_BASE_URL", "https://gemini.example.test#fragment"),
        ("GEMINI_API_KEY", SecretStr("")),
        ("GEMINI_IMAGE_MODEL", ""),
    ],
)
def test_generate_requires_configuration(
    client: TestClient,
    normal_user_token_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
    gemini: Mock,
    setting: str,
    value: str | SecretStr,
) -> None:
    monkeypatch.setattr(settings, setting, value)
    response = client.post(GENERATE, headers=normal_user_token_headers, json=PRODUCT)
    assert response.status_code == 503
    assert "配置" in response.json()["detail"]
    gemini.assert_not_called()


@pytest.mark.parametrize(
    "failure", ["http", "timeout", "network", "missing_image", "invalid_image"]
)
def test_generate_upstream_failure(
    client: TestClient,
    normal_user_token_headers: dict[str, str],
    gemini: Mock,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    failure: str,
) -> None:
    key = settings.GEMINI_API_KEY.get_secret_value()
    sensitive = f"private provider response: {key}"
    if failure == "timeout":
        gemini.side_effect = httpx.ReadTimeout(sensitive)
    elif failure == "network":
        gemini.side_effect = httpx.ConnectError(sensitive)
    elif failure == "http":
        gemini.return_value = httpx.Response(
            403, request=httpx.Request("POST", ENDPOINT), text=sensitive
        )
    elif failure == "missing_image":
        gemini.return_value = httpx.Response(
            200, request=httpx.Request("POST", ENDPOINT), json={"candidates": []}
        )
    else:
        gemini.return_value = image_response("inlineData", b"invalid image")

    response = client.post(GENERATE, headers=normal_user_token_headers, json=PRODUCT)
    assert response.status_code == (504 if failure == "timeout" else 502)
    assert response.json()["detail"]
    assert key not in response.text + caplog.text
    assert "private provider response" not in response.text + caplog.text
    assert not list(tmp_path.iterdir())
