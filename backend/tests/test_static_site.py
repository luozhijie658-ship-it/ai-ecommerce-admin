from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import main
from app.core.config import settings
from app.static_site import SiteMount, validate_build


def _build(directory: Path) -> None:
    assets = directory / "assets"
    assets.mkdir()
    for name in ("app-B1234xyz.js", "app-C1234xyz.css", "lazy-Q0001Axx.js", "icon.png"):
        (assets / name).write_bytes(b"fixture")
    (directory / "index.html").write_text(
        '<script src="/assets/app-B1234xyz.js?v=2"></script>'
        '<link rel="stylesheet" href="./assets/app-C1234xyz.css">'
        '<link rel="modulepreload" href="/assets/lazy-Q0001Axx.js">'
        '<link rel="icon" href="/assets/icon.png">',
        encoding="utf-8",
    )


@pytest.mark.parametrize(
    "missing",
    [
        "index.html",
        "assets/app-B1234xyz.js",
        "assets/app-C1234xyz.css",
        "assets/lazy-Q0001Axx.js",
        "assets/icon.png",
    ],
)
def test_startup_rejects_broken_build(
    tmp_path: Path, missing: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _build(tmp_path)
    validate_build(tmp_path, development=False)
    (tmp_path / missing).unlink()
    monkeypatch.setattr(main, "FRONTEND_DIR", tmp_path)
    monkeypatch.setattr(settings, "FASTAPI_ENV", None)
    with pytest.raises(RuntimeError, match="bun run build"), TestClient(main.app):
        pass


def test_api_can_start_without_build(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    assert main.FRONTEND_DIR == Path(main.__file__).resolve().parent / "frontend"
    monkeypatch.setattr(main, "FRONTEND_DIR", tmp_path / "absent")
    monkeypatch.setattr(settings, "FASTAPI_ENV", "development")
    monkeypatch.chdir(tmp_path)
    with TestClient(main.app) as client:
        assert client.get("/api/v1/utils/health-check/").json() is True
        assert (
            "/api/v1/audit-logs" in client.get("/api/v1/openapi.json").json()["paths"]
        )
    assert "bun run build" in caplog.text


def test_spa_and_cache(tmp_path: Path) -> None:
    _build(tmp_path)
    app = FastAPI()
    app.router.routes.append(SiteMount(tmp_path))
    with TestClient(app, headers={"accept": "text/html"}) as client:
        for path in (
            "/",
            "/support",
            "/support/documents",
            "/audit-logs",
            "/index.html",
        ):
            response = client.get(path)
            assert response.headers["cache-control"] == "no-cache"
            assert response.content == (tmp_path / "index.html").read_bytes()
            assert (
                client.get(
                    path, headers={"If-None-Match": response.headers["etag"]}
                ).status_code
                == 304
            )
        for path in ("app-B1234xyz.js", "app-C1234xyz.css", "lazy-Q0001Axx.js"):
            response = client.get("/assets/" + path)
            assert response.content == b"fixture"
            assert "immutable" in response.headers["cache-control"]
            assert "html" not in response.headers["content-type"]
        assert client.get("/assets/icon.png").headers["cache-control"] == "no-cache"
        for path in (
            "/assets/gone.js",
            "/assets/missing",
            "/obsolete.css",
            "/api/v1/missing",
            "/media/products/unknown",
        ):
            assert client.get(path).status_code == 404


def test_invalid_build_never_uses_sibling_dist(tmp_path: Path) -> None:
    root = tmp_path / "site"
    root.mkdir()
    (tmp_path / "old.js").write_bytes(b"stale")
    for html in (
        "<html></html>",
        '<script src="../old.js"></script>',
        '<script src="/missing.js"></script>',
    ):
        (root / "index.html").write_text(html, encoding="utf-8")
        with pytest.raises(RuntimeError, match="bun run build"):
            validate_build(root, development=False)
