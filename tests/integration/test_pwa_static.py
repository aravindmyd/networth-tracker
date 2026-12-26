"""PWA static serving: manifest, service worker, offline fallback, sensitive routes and headers."""

from __future__ import annotations

import json

import httpx
from fastapi import FastAPI
from fastapi.responses import JSONResponse

from wealthtracker import main as main_module
from wealthtracker.config import Settings
from wealthtracker.main import register_spa_routes
from wealthtracker.security import security_middleware

INDEX_HTML = """<!doctype html><html lang="en"><head>
<link rel="manifest" href="/manifest.webmanifest">
<script type="module" src="/assets/app-abc123.js"></script>
</head><body><div id="root"></div></body></html>"""

MANIFEST = {
    "name": "Wealth Tracker",
    "short_name": "Wealth",
    "start_url": "./",
    "scope": "./",
    "display": "standalone",
    "icons": [{"src": "icons/icon-192.png", "sizes": "192x192", "type": "image/png"}],
}


def _build_dist(tmp_path):
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "icons").mkdir()
    (dist / "index.html").write_text(INDEX_HTML, encoding="utf-8")
    (dist / "manifest.webmanifest").write_text(json.dumps(MANIFEST), encoding="utf-8")
    (dist / "sw.js").write_text("/* service worker */\n", encoding="utf-8")
    (dist / "offline.html").write_text("<!doctype html><h1>Offline fallback</h1>", encoding="utf-8")
    (dist / "assets" / "app-abc123.js").write_text("console.log('app');\n", encoding="utf-8")
    (dist / "icons" / "icon-192.png").write_bytes(b"\x89PNG\r\n\x1a\nfake")
    (tmp_path / "secret.txt").write_text("TOP SECRET", encoding="utf-8")
    return dist


def _app(tmp_path, *, production: bool = False) -> FastAPI:
    dist = _build_dist(tmp_path)
    if production:
        settings = Settings(
            _env_file=None,
            environment="production",
            force_https=False,
            secret_key="s" * 40,
            auto_create_tables=False,
            public_base_url="https://wealth.example",
            mcp_auth_token="t" * 40,
        )
    else:
        settings = Settings(_env_file=None, environment="development")
    application = FastAPI()

    # Explicit admin/auth routes are registered before the SPA fallback, like main.app.
    @application.get("/health")
    async def health():
        return {"status": "ok"}

    @application.get("/.well-known/oauth-protected-resource")
    async def protected_resource_metadata():
        return JSONResponse({"resource": "https://wealth.example/mcp/"})

    application.middleware("http")(security_middleware(settings))
    register_spa_routes(application, dist)
    return application


async def test_spa_manifest_service_worker_and_offline_files(tmp_path):
    app = _app(tmp_path)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        index = await c.get("/")
        assert index.status_code == 200
        assert index.text == INDEX_HTML
        assert index.headers["content-type"].startswith("text/html")
        assert index.headers["cache-control"] == "no-cache"
        assert index.headers["x-content-type-options"] == "nosniff"
        assert index.headers["x-frame-options"] == "DENY"
        assert "content-security-policy" not in index.headers

        # Non-sensitive client-side routes and /index.html serve the revalidating shell.
        for path in ("/assets", "/assets/123", "/index.html"):
            response = await c.get(path)
            assert response.status_code == 200, path
            assert response.text == INDEX_HTML, path
            assert response.headers["cache-control"] == "no-cache", path

        # Sensitive SPA routes must remain no-store even though they return the same shell.
        for path in ("/login", "/register", "/forgot-password", "/reset-password?token=secret-token"):
            sensitive = await c.get(path)
            assert sensitive.status_code == 200, path
            assert sensitive.text == INDEX_HTML, path
            assert sensitive.headers["cache-control"] == "no-store", path
        reset = await c.get("/reset-password?token=secret-token")
        assert reset.headers["referrer-policy"] == "no-referrer"
        consent = await c.get("/oauth/consent")
        assert consent.status_code == 200
        assert consent.headers["cache-control"] == "no-store"

        manifest = await c.get("/manifest.webmanifest")
        assert manifest.status_code == 200
        assert manifest.headers["content-type"].startswith("application/manifest+json")
        assert manifest.headers["cache-control"] == "no-cache"
        assert manifest.json() == MANIFEST

        worker = await c.get("/sw.js")
        assert worker.status_code == 200
        assert worker.headers["cache-control"] == "no-cache"
        assert worker.headers["service-worker-allowed"] == "/"
        assert "javascript" in worker.headers["content-type"]
        assert worker.text == "/* service worker */\n"

        offline = await c.get("/offline.html")
        assert offline.status_code == 200
        assert offline.headers["cache-control"] == "no-cache"
        assert "Offline fallback" in offline.text

        icon = await c.get("/icons/icon-192.png")
        assert icon.status_code == 200
        assert icon.headers["content-type"] == "image/png"
        assert icon.content.startswith(b"\x89PNG")

        asset = await c.get("/assets/app-abc123.js")
        assert asset.status_code == 200
        assert "javascript" in asset.headers["content-type"]
        assert asset.text == "console.log('app');\n"


async def test_explicit_routes_before_fallback_and_no_store_headers(tmp_path):
    app = _app(tmp_path)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        health = await c.get("/health")
        assert health.status_code == 200
        assert health.json() == {"status": "ok"}
        assert health.headers["cache-control"] == "no-store"
        assert health.headers["x-content-type-options"] == "nosniff"
        assert health.headers["x-frame-options"] == "DENY"

        metadata = await c.get("/.well-known/oauth-protected-resource")
        assert metadata.status_code == 200
        assert metadata.json() == {"resource": "https://wealth.example/mcp/"}
        assert metadata.headers["cache-control"] == "no-store"
        assert metadata.headers["x-robots-tag"] == "noindex, nofollow"

        for path in ("/api", "/api/v1/networth", "/mcp/"):
            response = await c.get(path)
            assert response.status_code == 404, path
            assert response.headers["cache-control"] == "no-store", path
            assert "TOP SECRET" not in response.text, path
            assert 'id="root"' not in response.text, path

        mcp_redirect = await c.get("/mcp", follow_redirects=False)
        assert mcp_redirect.status_code == 307
        assert mcp_redirect.headers["location"].endswith("/mcp/")
        assert mcp_redirect.headers["cache-control"] == "no-store"
        assert mcp_redirect.headers["x-content-type-options"] == "nosniff"
        assert mcp_redirect.headers["x-frame-options"] == "DENY"
        assert mcp_redirect.headers["referrer-policy"] == "strict-origin-when-cross-origin"
        assert mcp_redirect.headers["x-robots-tag"] == "noindex, nofollow"

        # Path traversal cannot escape the built dist directory.
        traversal = await c.get("/..%2Fsecret.txt")
        assert "TOP SECRET" not in traversal.text
        nested = await c.get("/assets/../../secret.txt")
        assert "TOP SECRET" not in nested.text
        assert nested.text == INDEX_HTML


async def test_real_main_app_health_and_oauth_metadata_are_no_store():
    # Imports the real app (route order matters when a built SPA is present).
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=main_module.app), base_url="http://test"
    ) as c:
        health = await c.get("/health")
        assert health.status_code == 200
        assert health.headers["cache-control"] == "no-store"
        assert health.headers["x-content-type-options"] == "nosniff"

        metadata = await c.get("/.well-known/oauth-protected-resource")
        assert metadata.status_code == 200
        assert metadata.headers["cache-control"] == "no-store"
        assert metadata.headers["content-type"].startswith("application/json")
        assert 'id="root"' not in metadata.text


async def test_production_csp_and_security_headers_apply_to_static_pwa_responses(tmp_path):
    app = _app(tmp_path, production=True)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        for path in ("/", "/manifest.webmanifest", "/sw.js"):
            response = await c.get(path)
            assert response.status_code == 200, path
            csp = response.headers["content-security-policy"]
            assert "default-src 'self'" in csp
            assert "script-src 'self'" in csp
            assert response.headers["x-frame-options"] == "DENY"
            assert response.headers["cache-control"] == "no-cache", path

        reset = await c.get("/reset-password?token=secret-token")
        assert reset.status_code == 200
        assert reset.headers["cache-control"] == "no-store"
        mcp_redirect = await c.get("/mcp", follow_redirects=False)
        assert mcp_redirect.status_code == 307
        assert mcp_redirect.headers["cache-control"] == "no-store"
        assert "default-src 'self'" in mcp_redirect.headers["content-security-policy"]
