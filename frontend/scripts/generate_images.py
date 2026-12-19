"""Generate static assets locally with Python, httpx and Pillow. No browser API calls."""

import argparse
import base64
import io
import os
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from PIL import Image

OUTPUT = Path(__file__).resolve().parents[1] / "public" / "images"
LOGIN = """Portrait 4:5 editorial product photograph for a design store. A sculptural
composition of an elegant matte forest teal mushroom lamp, warm ivory over-ear
headphones, a small burnt orange ceramic mug and two muted sage retail boxes
arranged in layers on geometric plinths. Moody deep teal seamless studio backdrop,
beautiful raking sunlight from upper left, soft long shadows, subtle paper texture.
Close and tactile, high-end contemporary art direction, precise material details.
Center all products within the middle 70% of the frame. No people, text, logos,
watermarks, graphics or borders."""
PRODUCTS = """Square 2 by 2 contact sheet of four separate studio product
photographs in exactly equal square quadrants, full bleed, no gutters, no lines.
In each quadrant one centered object with ample space on all sides, three-quarter
front view, plain off-white background and soft contact shadow. Top left: a single
closed unmarked light gray cardboard parcel box with paper tape, monochrome.
Top right: matte forest teal mushroom table lamp. Bottom left: warm ivory over-ear
headphones. Bottom right: burnt orange ceramic mug. Consistent soft studio light.
No people, writing, letters, numbers, labels, logos, watermarks or borders."""


def generate(prompt: str, ratio: str) -> Image.Image:
    base = os.environ["GOOGLE_GEMINI_BASE_URL"].rstrip("/")
    model = os.environ["GEMINI_MODEL"]
    key = os.getenv("CALLAI_GEMINI_IMAGE_API_KEY") or os.environ["GEMINI_API_KEY"]
    if urlsplit(base).scheme != "https":
        raise SystemExit("Gemini requires an HTTPS endpoint")
    response = httpx.post(
        f"{base}/v1beta/models/{model}:generateContent",
        headers={"x-goog-api-key": key},
        json={
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "responseModalities": ["TEXT", "IMAGE"],
                "imageConfig": {"aspectRatio": ratio},
            },
        },
        timeout=180,
    )
    if not response.is_success:
        raise SystemExit(f"Image generation failed (HTTP {response.status_code})")
    for candidate in response.json().get("candidates", []):
        for part in candidate.get("content", {}).get("parts", []):
            blob = part.get("inlineData") or part.get("inline_data")
            if blob:
                return Image.open(io.BytesIO(base64.b64decode(blob["data"]))).convert(
                    "RGB"
                )
    raise SystemExit("Gemini returned no image")


def save(image: Image.Image, name: str, size: int) -> None:
    image.thumbnail((size, size), Image.Resampling.LANCZOS)
    image.save(OUTPUT / f"{name}.webp", quality=88, method=6)
    print(f"{name}.webp {image.width}x{image.height}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", choices=["login", "products"])
    args = parser.parse_args()
    OUTPUT.mkdir(exist_ok=True)
    if args.only != "products":
        save(generate(LOGIN, "4:5"), "login", 1600)
    if args.only != "login":
        sheet = generate(PRODUCTS, "1:1")
        w, h = sheet.width // 2, sheet.height // 2
        margin = min(w, h) // 24
        names = [
            "product-placeholder",
            "sample-lamp",
            "sample-headphones",
            "sample-mug",
        ]
        for i, name in enumerate(names):
            x, y = (i % 2) * w, (i // 2) * h
            tile = sheet.crop((x + margin, y + margin, x + w - margin, y + h - margin))
            save(tile, name, 320 if i == 0 else 640)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # noqa: BLE001 - never print provider data or credentials
        raise SystemExit(f"Asset generation failed ({type(exc).__name__})") from None
