import base64
from io import BytesIO
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import httpx
from fastapi import HTTPException
from PIL import Image

from app.core.config import settings
from app.models import ProductImageRequest

IMAGE_DIR = Path(__file__).resolve().parents[1] / "data" / "product-images"


def image_path(image_id: UUID) -> Path:
    return IMAGE_DIR / f"{image_id}.webp"


def _request_image(body: ProductImageRequest) -> httpx.Response:
    base = settings.GEMINI_API_BASE_URL.strip().rstrip("/")
    model = settings.GEMINI_IMAGE_MODEL.strip()
    key = settings.GEMINI_API_KEY.get_secret_value().strip()
    if not (base and model and key):
        raise HTTPException(
            status_code=503, detail="AI 生图服务尚未配置，请联系管理员。"
        )

    prompt = (
        "生成一张正方形的电商商品主图。单件商品居中，完整展示，浅色纯净背景，"
        "自然柔光，材质真实，细节清晰。不要人物、文字、商标、边框或水印。\n"
        f"商品名称：{body.name}\n类目：{body.category}"
    )
    if body.description:
        prompt += f"\n补充描述：{body.description}"

    try:
        # Validate the relay origin before adding the Gemini endpoint.
        url = httpx.URL(base)
        if (
            url.scheme != "https"
            or not url.host
            or "%" in url.host
            or "\\" in url.host
            or (url.port is not None and not 1 <= url.port <= 65535)
            or url.userinfo
            or url.path != "/"
            or url.query
            or url.fragment
        ):
            raise httpx.InvalidURL("Invalid Gemini base URL")
        response = httpx.post(
            url.copy_with(path=f"/v1beta/models/{model}:generateContent"),
            headers={"x-goog-api-key": key},
            json={
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {
                    "responseModalities": ["TEXT", "IMAGE"],
                    "imageConfig": {"aspectRatio": "1:1"},
                },
            },
            timeout=httpx.Timeout(180, connect=10),
        )
    except httpx.InvalidURL, UnicodeError:
        raise HTTPException(
            status_code=503, detail="AI 生图服务配置有误，请联系管理员。"
        ) from None
    except httpx.TimeoutException:
        raise HTTPException(
            status_code=504, detail="生成商品图超时，请稍后重试。"
        ) from None
    except httpx.HTTPError:
        raise HTTPException(
            status_code=502, detail="无法连接 AI 生图服务，请稍后重试。"
        ) from None

    # Provider errors may echo credentials. Never forward or log the response body.
    if not response.is_success:
        raise HTTPException(
            status_code=502,
            detail=f"AI 生图服务请求失败（HTTP {response.status_code}），请稍后重试或联系管理员。",
        )
    return response


def _decode_image(payload: dict[str, Any]) -> Image.Image:
    for candidate in payload.get("candidates", []):
        for part in candidate.get("content", {}).get("parts", []):
            blob = part.get("inlineData") or part.get("inline_data")
            if not blob or not blob.get("data"):
                continue
            data = base64.b64decode(blob["data"], validate=True)
            with Image.open(BytesIO(data), formats=("PNG", "JPEG", "WEBP")) as image:
                if image.width * image.height > 4096**2:
                    raise ValueError("Image too large")
                image.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
                return image.convert("RGB")
    raise ValueError("Missing image")


def generate(body: ProductImageRequest) -> UUID:
    response = _request_image(body)
    try:
        image = _decode_image(response.json())
    except (
        ValueError,
        TypeError,
        AttributeError,
        OSError,
        SyntaxError,
        Image.DecompressionBombError,
    ):
        raise HTTPException(
            status_code=502, detail="AI 未返回有效的商品图，请调整描述后重试。"
        ) from None

    image_id = uuid4()
    try:
        IMAGE_DIR.mkdir(parents=True, exist_ok=True)
        image.save(image_path(image_id), format="WEBP", quality=88)
    except OSError:
        raise HTTPException(
            status_code=500, detail="商品图保存失败，请联系管理员。"
        ) from None
    return image_id
