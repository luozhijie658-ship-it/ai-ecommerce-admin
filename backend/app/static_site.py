"""Validate and serve the one Vite build packaged beside the backend."""

import logging
import re
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

from fastapi import Response
from starlette.exceptions import HTTPException
from starlette.routing import Match, Mount
from starlette.staticfiles import StaticFiles
from starlette.types import Scope

logger = logging.getLogger(__name__)
HASHED = re.compile(r"assets/(?:[^/]+/)*[^/]+-[A-Za-z0-9_-]{8,}\.[A-Za-z0-9]+$")


class _Entry(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.references: set[str] = set()
        self.has_script = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        if tag == "link" and not set(
            (attributes.get("rel") or "").lower().split()
        ).intersection(
            {
                "stylesheet",
                "modulepreload",
                "preload",
                "icon",
                "manifest",
                "apple-touch-icon",
            }
        ):
            return
        if tag not in {"script", "link", "img", "source", "video", "audio"}:
            return
        value = attributes.get("href" if tag == "link" else "src")
        if not value:
            return
        ref = urlsplit(value)
        if ref.scheme or ref.netloc:
            return
        self.references.add(unquote(ref.path).lstrip("/"))
        self.has_script |= tag == "script"


def validate_build(directory: Path, *, development: bool) -> None:
    try:
        root = directory.resolve()
        entry = (root / "index.html").resolve()
        if not entry.is_relative_to(root) or not entry.is_file():
            raise ValueError("缺少 index.html")
        parser = _Entry()
        parser.feed(entry.read_text(encoding="utf-8"))
        parser.close()
        if not parser.has_script:
            raise ValueError("index.html 缺少本地脚本入口")
        for name in sorted(parser.references):
            asset = (root / name).resolve()
            if (
                not asset.is_relative_to(root)
                or not asset.is_file()
                or not asset.stat().st_size
            ):
                raise ValueError(f"入口引用的文件缺失或无效 {name}")
    except (OSError, ValueError) as exc:
        message = f"前端产物校验失败（{exc}）。请在 frontend/ 运行 bun run build，输出至 {directory}。"
        if not development:
            raise RuntimeError(message) from exc
        logger.warning(message)


class _Site(StaticFiles):
    async def check_config(self) -> None:
        # Validated in the lifespan hook. A development server can run without a build.
        pass

    async def get_response(self, path: str, scope: Scope) -> Response:
        name = path.replace("\\", "/")
        try:
            response = await super().get_response(path, scope)
        except HTTPException as exc:
            if (
                exc.status_code != 404
                or name.startswith("assets/")
                or Path(name).suffix
            ):
                raise
            response = await super().get_response("index.html", scope)
        response.headers["Cache-Control"] = (
            "public, max-age=31536000, immutable"
            if HASHED.fullmatch(name)
            else "no-cache"
        )
        return response


class SiteMount(Mount):
    def __init__(self, directory: Path) -> None:
        super().__init__("/", app=_Site(directory=directory, check_dir=False))

    def matches(self, scope: Scope) -> tuple[Match, Scope]:
        # Preserve normal API redirects, 404/405 responses and product media.
        if scope["type"] != "http" or scope["path"].lstrip("/").partition("/")[0] in {
            "api",
            "media",
        }:
            return Match.NONE, {}
        return super().matches(scope)
