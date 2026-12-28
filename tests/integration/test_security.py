"""Security hardening tests: credentials, cookies, CSRF/Origin, headers, rate limiting, MCP gate."""

from __future__ import annotations

import httpx
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.auth.passwords import hash_password, validate_password_strength
from wealthtracker.auth.rate_limit import login_rate_limiter
from wealthtracker.config import Settings
from wealthtracker.models import Household, User
from wealthtracker.schemas import LoginRequest, PasswordChange, RegisterRequest
from wealthtracker.security import (
    DocumentUploadBodyLimitMiddleware,
    GlobalBodyLimitMiddleware,
    UploadBodyLimitMiddleware,
    mcp_auth_app,
    security_middleware,
)

STRONG_PASSWORD = "WealthLedger#2026"


async def register(client, email="security@example.com", password=STRONG_PASSWORD):
    return await client.post(
        "/api/v1/auth/register",
        json={
            "household_name": "Our household",
            "name": "Asha",
            "email": email,
            "password": password,
        },
    )


def csrf(client) -> dict[str, str]:
    token = client.cookies.get("wt_csrf")
    assert token
    return {"X-CSRF-Token": token}


def test_password_policy_validator():
    validate_password_strength(STRONG_PASSWORD, email="a@example.com", name="Asha")
    with pytest.raises(ValueError, match="at least 8"):
        validate_password_strength("Short#1")
    with pytest.raises(ValueError, match="at most 20"):
        validate_password_strength("A#1" + "x" * 18)
    with pytest.raises(ValueError, match="stronger"):
        validate_password_strength("password1234")
    with pytest.raises(ValueError, match="more variety"):
        validate_password_strength("aaaaaaaaaaaa")
    with pytest.raises(ValueError, match="email address"):
        validate_password_strength("AliceStrong#2026", email="alice@example.com")
    with pytest.raises(ValueError, match="your name"):
        validate_password_strength("RobertStrong#2026", email="bob@example.com", name="Robert")
    with pytest.raises(ValueError, match="blank"):
        validate_password_strength(" WealthLedger#2026 ")


def test_password_fields_are_masked_in_models():
    register_payload = RegisterRequest(
        household_name="H", name="A", email="a@example.com", password=STRONG_PASSWORD
    )
    login_payload = LoginRequest(email="a@example.com", password=STRONG_PASSWORD)
    change_payload = PasswordChange(
        current_password=STRONG_PASSWORD, new_password="AnotherStrong#2026"
    )
    for model in (register_payload, login_payload, change_payload):
        assert STRONG_PASSWORD not in repr(model)
        assert STRONG_PASSWORD not in str(model)
        assert STRONG_PASSWORD not in str(model.model_dump())
    assert register_payload.password.get_secret_value() == STRONG_PASSWORD


async def test_register_password_policy_and_existing_short_password_login(client, session: AsyncSession):
    short = await register(client, password="Short#1")
    assert short.status_code == 422
    too_long = await register(client, password="A#1" + "x" * 18)
    assert too_long.status_code == 422
    common = await register(client, email="common@example.com", password="password1234")
    assert common.status_code == 400
    assert "stronger" in common.json()["detail"]
    contains_name = await register(client, email="new@example.com", password="Asha#2026!")
    assert contains_name.status_code == 400
    assert "name" in contains_name.json()["detail"]
    contains_email = await register(client, email="alice@example.com", password="AliceStrong#2026")
    assert contains_email.status_code == 400
    assert "email" in contains_email.json()["detail"]

    ok = await register(client, email="ok@example.com")
    assert ok.status_code == 200, ok.text

    # Existing users with an older, shorter password can still sign in.
    household = Household(name="Legacy")
    session.add(household)
    await session.flush()
    session.add(
        User(
            household_id=household.id,
            email="legacy@example.com",
            name="Legacy",
            password_hash=hash_password("shortpass1"),
            role="owner",
        )
    )
    await session.commit()
    login = await client.post(
        "/api/v1/auth/login", json={"email": "legacy@example.com", "password": "shortpass1"}
    )
    assert login.status_code == 200, login.text


async def test_change_password_enforces_policy(client):
    assert (await register(client)).status_code == 200
    headers = csrf(client)
    wrong_current = await client.post(
        "/api/v1/auth/password",
        json={"current_password": "WrongPassword#1", "new_password": "AnotherStrong#2026"},
        headers=headers,
    )
    assert wrong_current.status_code == 400
    weak = await client.post(
        "/api/v1/auth/password",
        json={"current_password": STRONG_PASSWORD, "new_password": "password1234"},
        headers=headers,
    )
    assert weak.status_code == 400
    same = await client.post(
        "/api/v1/auth/password",
        json={"current_password": STRONG_PASSWORD, "new_password": STRONG_PASSWORD},
        headers=headers,
    )
    assert same.status_code == 400
    short = await client.post(
        "/api/v1/auth/password",
        json={"current_password": STRONG_PASSWORD, "new_password": "short"},
        headers=headers,
    )
    assert short.status_code == 422
    changed = await client.post(
        "/api/v1/auth/password",
        json={"current_password": STRONG_PASSWORD, "new_password": "AnotherStrong#2026"},
        headers=headers,
    )
    assert changed.status_code == 200, changed.text


async def test_cookie_flags(client):
    response = await register(client, email="cookies@example.com")
    assert response.status_code == 200
    cookies = response.headers.get_list("set-cookie")
    session_cookie = next(c for c in cookies if c.startswith("wt_session="))
    csrf_cookie = next(c for c in cookies if c.startswith("wt_csrf="))
    assert "HttpOnly" in session_cookie
    assert "SameSite=lax" in session_cookie
    assert "Path=/" in session_cookie
    assert "HttpOnly" not in csrf_cookie
    assert "SameSite=lax" in csrf_cookie
    assert "Secure" not in session_cookie  # plain-HTTP development


async def test_secure_cookie_setting_marks_both_cookies_secure(client, monkeypatch):
    import wealthtracker.api.routes.auth as auth_routes

    # Securing cookies (as production forces) marks both cookies Secure.
    monkeypatch.setattr(auth_routes.settings, "session_cookie_secure", True)
    response = await register(client, email="secure@example.com")
    assert response.status_code == 200, response.text
    cookies = response.headers.get_list("set-cookie")
    secure_cookies = [c for c in cookies if c.startswith(("wt_session=", "wt_csrf="))]
    assert len(secure_cookies) == 2
    assert all("Secure" in c for c in secure_cookies)


async def test_login_rate_limiting(client):
    login_rate_limiter.clear_all()
    try:
        assert (await register(client, email="ratelimit@example.com")).status_code == 200
        for _ in range(5):
            failed = await client.post(
                "/api/v1/auth/login",
                json={"email": "ratelimit@example.com", "password": "WrongPassword#1"},
            )
            assert failed.status_code == 401
        blocked = await client.post(
            "/api/v1/auth/login",
            json={"email": "ratelimit@example.com", "password": STRONG_PASSWORD},
        )
        assert blocked.status_code == 429
        assert "retry-after" in blocked.headers
        assert "Too many sign-in attempts" in blocked.json()["detail"]

        # A different account is unaffected; clearing the limiter restores access.
        login_rate_limiter.clear_all()
        allowed = await client.post(
            "/api/v1/auth/login",
            json={"email": "ratelimit@example.com", "password": STRONG_PASSWORD},
        )
        assert allowed.status_code == 200
    finally:
        login_rate_limiter.clear_all()


async def test_csrf_token_and_origin_checks(client):
    assert (await register(client)).status_code == 200
    headers = csrf(client)
    payload = {"category": "other", "name": "Cash", "invested_paise": 1000, "current_value_paise": 1000}

    # Missing/wrong CSRF token is rejected.
    assert (await client.post("/api/v1/assets", json=payload)).status_code == 403
    assert (
        await client.post("/api/v1/assets", json=payload, headers={"X-CSRF-Token": "wrong"})
    ).status_code == 403

    # Cross-site Origin is rejected even with a valid CSRF token; same-origin and dev Vite work.
    evil = await client.post(
        "/api/v1/assets",
        json=payload,
        headers={**headers, "Origin": "https://evil.example"},
    )
    assert evil.status_code == 403
    assert "Origin not allowed" in evil.json()["detail"]
    same_origin = await client.post(
        "/api/v1/assets", json=payload, headers={**headers, "Origin": "http://test"}
    )
    assert same_origin.status_code == 200, same_origin.text
    vite_origin = await client.post(
        "/api/v1/assets", json=payload, headers={**headers, "Origin": "http://localhost:5173"}
    )
    assert vite_origin.status_code == 200, vite_origin.text

    # Login/register are CSRF-token exempt but still reject cross-site Origin.
    evil_login = await client.post(
        "/api/v1/auth/login",
        json={"email": "security@example.com", "password": STRONG_PASSWORD},
        headers={"Origin": "https://evil.example"},
    )
    assert evil_login.status_code == 403
    good_login = await client.post(
        "/api/v1/auth/login",
        json={"email": "security@example.com", "password": STRONG_PASSWORD},
        headers={"Origin": "http://localhost:5173"},
    )
    assert good_login.status_code == 200


async def test_security_headers_and_no_store_cache(client):
    # 401 from a protected endpoint still carries the headers.
    response = await client.get("/api/v1/networth")
    assert response.status_code == 401
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    assert "camera=()" in response.headers["permissions-policy"]
    assert response.headers["x-robots-tag"] == "noindex, nofollow"
    assert response.headers["cache-control"] == "no-store"
    # No HSTS or CSP in plain-HTTP development requests.
    assert "strict-transport-security" not in response.headers
    assert "content-security-policy" not in response.headers

    assert (await register(client, email="headers@example.com")).status_code == 200
    me = await client.get("/api/v1/auth/me")
    assert me.status_code == 200
    assert me.headers["cache-control"] == "no-store"
    assert "set-cookie" not in me.headers


def test_production_settings_validation_and_flags():
    assert Settings(environment="development").enforce_https is False
    prod = Settings(
        environment="production",
        secret_key="s" * 40,
        auto_create_tables=False,
        mcp_auth_token="t" * 40,
        public_base_url="https://wealth.example.com",
    )
    assert prod.enforce_https is True
    assert prod.cookies_secure is True
    prod.validate_production_security()
    assert Settings(environment="development", session_cookie_secure=False).cookies_secure is False
    assert Settings(environment="development", force_https=True).enforce_https is True
    assert Settings(environment="production", force_https=False).enforce_https is False

    with pytest.raises(RuntimeError, match="WT_SECRET_KEY"):
        Settings(
            environment="production",
            secret_key="change-me",
            auto_create_tables=False,
            mcp_auth_token="t" * 40,
            public_base_url="https://wealth.example.com",
        ).validate_production_security()
    with pytest.raises(RuntimeError, match="WT_AUTO_CREATE_TABLES"):
        Settings(
            environment="production",
            secret_key="s" * 40,
            auto_create_tables=True,
            mcp_auth_token="t" * 40,
            public_base_url="https://wealth.example.com",
        ).validate_production_security()
    with pytest.raises(RuntimeError, match="WT_PUBLIC_BASE_URL"):
        Settings(
            environment="production",
            secret_key="s" * 40,
            auto_create_tables=False,
            mcp_auth_token="",
        ).validate_production_security()
    with pytest.raises(RuntimeError, match="https"):
        Settings(
            environment="production",
            secret_key="s" * 40,
            auto_create_tables=False,
            public_base_url="http://localhost:8000",
        ).validate_production_security()
    # OAuth-only production is allowed with an explicit public https origin.
    Settings(
        environment="production",
        secret_key="s" * 40,
        auto_create_tables=False,
        mcp_auth_token="",
        public_base_url="https://wealth.example.com",
    ).validate_production_security()
    # A configured static fallback must still be strong.
    with pytest.raises(RuntimeError, match="WT_MCP_AUTH_TOKEN"):
        Settings(
            environment="production",
            secret_key="s" * 40,
            auto_create_tables=False,
            mcp_auth_token="short",
            public_base_url="https://wealth.example.com",
        ).validate_production_security()
    # MCP can be deliberately disabled in production without OAuth/static access.
    Settings(
        environment="production",
        secret_key="s" * 40,
        auto_create_tables=False,
        mcp_enabled=False,
        mcp_auth_token="",
        public_base_url="https://wealth.example.com",
    ).validate_production_security()


async def test_security_middleware_https_redirect_hsts_and_csp():
    prod = Settings(environment="production", secret_key="s" * 40, force_https=True)
    app = FastAPI()
    app.middleware("http")(security_middleware(prod))

    @app.get("/ping")
    async def ping() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http_client:
        redirected = await http_client.get("/ping?x=1")
        assert redirected.status_code == 307
        assert redirected.headers["location"] == "https://test/ping?x=1"

        health = await http_client.get("/health")
        assert health.status_code == 200
        assert health.json() == {"status": "ok"}
        assert health.headers["x-content-type-options"] == "nosniff"
        assert health.headers["x-frame-options"] == "DENY"
        assert health.headers["cache-control"] == "no-store"
        assert "default-src 'self'" in health.headers["content-security-policy"]
        assert "strict-transport-security" not in health.headers

        health_extra = await http_client.get("/health/extra")
        assert health_extra.status_code == 307
        assert health_extra.headers["location"] == "https://test/health/extra"

    async with httpx.AsyncClient(transport=transport, base_url="https://test") as https_client:
        secure = await https_client.get("/ping")
        assert secure.status_code == 200
        assert secure.headers["strict-transport-security"] == "max-age=31536000; includeSubDomains"
        csp = secure.headers["content-security-policy"]
        assert "default-src 'self'" in csp
        assert "frame-ancestors 'none'" in csp
        assert "script-src 'self'" in csp
        assert secure.headers["x-frame-options"] == "DENY"


async def test_mcp_bearer_token_gate():
    from starlette.responses import JSONResponse

    async def dummy_app(scope, receive, send):
        response = JSONResponse({"mcp": "ok"})
        await response(scope, receive, send)

    async def call(app, headers=None):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            return await c.post("/mcp", headers=headers or {})

    token = "m" * 40
    guarded = mcp_auth_app(dummy_app, Settings(environment="development", mcp_auth_token=token))
    missing = await call(guarded)
    assert missing.status_code == 401
    challenge = missing.headers["www-authenticate"]
    assert challenge.startswith("Bearer ")
    assert "resource_metadata=\"http://test/.well-known/oauth-protected-resource\"" in challenge
    assert "scope=\"wealth:read wealth:write\"" in challenge
    wrong = await call(guarded, {"Authorization": "Bearer wrong"})
    assert wrong.status_code == 401
    ok = await call(guarded, {"Authorization": f"Bearer {token}"})
    assert ok.status_code == 200

    # Development without a token remains usable locally.
    dev_open = mcp_auth_app(dummy_app, Settings(environment="development", mcp_auth_token=""))
    assert (await call(dev_open)).status_code == 200
    # Production OAuth-only (no static fallback) challenges missing auth instead of 503.
    prod_missing = mcp_auth_app(
        dummy_app, Settings(environment="production", mcp_auth_token="")
    )
    prod_response = await call(prod_missing)
    assert prod_response.status_code == 401
    assert "resource_metadata=" in prod_response.headers["www-authenticate"]
    # Non-ASCII Bearer credentials must be rejected cleanly (not raise TypeError).
    non_ascii = await call(
        guarded, {"Authorization": "Bearer t\u00f6k\u00e9n".encode("latin-1")}
    )
    assert non_ascii.status_code == 401
    # Disabled endpoint returns 404 even with a token.
    disabled = mcp_auth_app(
        dummy_app, Settings(environment="development", mcp_enabled=False, mcp_auth_token=token)
    )
    assert (await call(disabled, {"Authorization": f"Bearer {token}"})).status_code == 404


async def test_actual_mcp_endpoint_requires_configured_token(client, monkeypatch):
    import wealthtracker.main as main_module

    monkeypatch.setattr(main_module.settings, "mcp_auth_token", "z" * 40)
    redirect = await client.post("/mcp", json={})
    assert redirect.status_code == 307
    assert redirect.headers["location"] == "http://test/mcp/"
    unauthenticated = await client.post("/mcp/", json={})
    assert unauthenticated.status_code == 401
    wrong = await client.post("/mcp/", json={}, headers={"Authorization": "Bearer wrong"})
    assert wrong.status_code == 401


async def test_global_body_limit_middleware_tiers_and_exclusions():
    async def inner(scope, receive, send):
        while True:
            message = await receive()
            if not message.get("more_body"):
                break
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    middleware = GlobalBodyLimitMiddleware(
        inner, max_bytes=20, auth_max_bytes=5, mcp_max_bytes=10
    )

    async def call(method: str, path: str, chunks: list[bytes], content_length: int | None = None):
        headers = []
        if content_length is not None:
            headers.append((b"content-length", str(content_length).encode("ascii")))
        scope = {"type": "http", "method": method, "path": path, "headers": headers}
        messages = iter(
            [
                {"type": "http.request", "body": chunk, "more_body": i < len(chunks) - 1}
                for i, chunk in enumerate(chunks)
            ]
        )
        sent = []

        async def receive():
            return next(messages)

        async def send(message):
            sent.append(message)

        await middleware(scope, receive, send)
        return sent[0]["status"]

    # Auth tier (5 bytes).
    assert await call("POST", "/api/v1/auth/login", [b"12345"], 5) == 200
    assert await call("POST", "/api/v1/auth/login", [b"123456"], 6) == 413
    assert await call("POST", "/api/v1/auth/register", [b"123", b"456"]) == 413

    # MCP tier (10 bytes).
    assert await call("POST", "/mcp/", [b"x" * 10], 10) == 200
    assert await call("POST", "/mcp/", [b"x" * 11], 11) == 413
    assert await call("POST", "/mcp/", [b"x" * 6, b"y" * 5]) == 413

    # General tier (20 bytes).
    assert await call("POST", "/api/v1/assets", [b"x" * 20], 20) == 200
    assert await call("POST", "/api/v1/assets", [b"x" * 21], 21) == 413
    assert await call("POST", "/api/v1/assets", [b"x" * 12, b"y" * 9]) == 413

    # Specialized POST endpoints are skipped so their own middlewares remain authoritative.
    for excluded_path in (
        "/api/v1/import",
        "/api/v1/import/assets.csv",
        "/oauth/register",
        "/oauth/token",
        "/oauth/revoke",
        "/api/v1/oauth/consent",
        "/api/v1/assets/1/images",
        "/api/v1/assets/1/documents",
        "/api/v1/loans/2/documents",
        "/api/v1/insurance-policies/3/documents",
    ):
        assert await call("POST", excluded_path, [b"x" * 50], 50) == 200


async def test_app_global_body_size_limits(client):
    async def chunked(size_bytes: int, chunk_size: int = 16 * 1024):
        remaining = size_bytes
        while remaining > 0:
            step = min(chunk_size, remaining)
            yield b"x" * step
            remaining -= step

    # Auth endpoints reject > 64 KiB (declared and chunked) with 413 + security headers.
    auth_oversized = b'{"email":"a@example.com","password":"' + b"x" * (65 * 1024) + b'"}'
    auth_declared = await client.post(
        "/api/v1/auth/login",
        content=auth_oversized,
        headers={"Content-Type": "application/json"},
    )
    assert auth_declared.status_code == 413
    assert auth_declared.json()["detail"] == "Request body too large"
    assert auth_declared.headers["x-content-type-options"] == "nosniff"
    assert auth_declared.headers["cache-control"] == "no-store"

    auth_streamed = await client.post(
        "/api/v1/auth/register",
        content=chunked(65 * 1024),
        headers={"Content-Type": "application/json"},
    )
    assert auth_streamed.status_code == 413

    # MCP endpoint rejects > 1 MiB (declared and chunked) with 413.
    mcp_declared = await client.post(
        "/mcp/",
        content=b"x" * (1024 * 1024 + 1),
        headers={"Content-Type": "application/json"},
    )
    assert mcp_declared.status_code == 413
    assert mcp_declared.json()["detail"] == "Request body too large"

    mcp_streamed = await client.post(
        "/mcp/",
        content=chunked(1024 * 1024 + 1024, chunk_size=256 * 1024),
        headers={"Content-Type": "application/json"},
    )
    assert mcp_streamed.status_code == 413

    # General API route rejects > 2 MiB with 413.
    api_oversized = await client.post(
        "/api/v1/assets",
        content=b"x" * (2 * 1024 * 1024 + 1),
        headers={"Content-Type": "application/json"},
    )
    assert api_oversized.status_code == 413
    assert api_oversized.json()["detail"] == "Request body too large"

    # Normal auth/API request still succeeds.
    assert (await register(client, email="bodylimit@example.com")).status_code == 200
    headers = csrf(client)

    # Import endpoint still allows > 2 MiB (within its 10 MiB cap) rather than hitting the global cap.
    import_resp = await client.post(
        "/api/v1/import",
        content=b" " * (2 * 1024 * 1024 + 1024) + b"{}",
        headers={**headers, "Content-Type": "application/json"},
    )
    assert import_resp.status_code != 413

    # OAuth endpoint still uses its own RFC-style 413 body.
    oauth_resp = await client.post(
        "/oauth/register",
        content=b"x" * (65 * 1024),
        headers={"Content-Type": "application/json"},
    )
    assert oauth_resp.status_code == 413
    assert oauth_resp.json()["error"] == "invalid_request"


@pytest.mark.parametrize(
    ("middleware_cls", "path"),
    [
        (UploadBodyLimitMiddleware, "/api/v1/assets/+1/images"),
        (UploadBodyLimitMiddleware, "/api/v1/assets/%2B1/images"),
        (UploadBodyLimitMiddleware, "/api/v1/assets/%2b1/images"),
        (UploadBodyLimitMiddleware, "/api/v1/assets/-1/images"),
        (UploadBodyLimitMiddleware, "/api/v1/assets/001/images"),
        (DocumentUploadBodyLimitMiddleware, "/api/v1/assets/+1/documents"),
        (DocumentUploadBodyLimitMiddleware, "/api/v1/loans/+1/documents"),
        (DocumentUploadBodyLimitMiddleware, "/api/v1/insurance-policies/%2B1/documents"),
    ],
)
async def test_upload_body_limit_blocks_non_canonical_paths_before_form_parse(
    middleware_cls, path, monkeypatch
):
    monkeypatch.setenv("WT_UPLOAD_MAX_IMAGES_PER_ASSET", "1")
    monkeypatch.setenv("WT_UPLOAD_MAX_IMAGE_BYTES", "1024")
    monkeypatch.setenv("WT_UPLOAD_MAX_DOCUMENTS_PER_ENTITY", "1")
    monkeypatch.setenv("WT_UPLOAD_MAX_DOCUMENT_BYTES", "1024")
    monkeypatch.setenv("WT_UPLOAD_MAX_DOCUMENT_BATCH_BYTES", "1024")

    reached_app = False

    async def downstream_app(scope, receive, send):
        nonlocal reached_app
        reached_app = True
        await send(
            {
                "type": "http.response.start",
                "status": 200,
                "headers": [(b"content-length", b"0")],
            }
        )
        await send({"type": "http.response.body", "body": b""})

    guarded = middleware_cls(downstream_app)
    oversized = b"x" * (1024 * 1024 + 4096)

    # Declared Content-Length over limit is rejected before the downstream app runs.
    messages_declared = []

    async def receive_declared():
        return {"type": "http.request", "body": oversized, "more_body": False}

    async def send_declared(message):
        messages_declared.append(message)

    await guarded(
        {
            "type": "http",
            "method": "POST",
            "path": path,
            "headers": [
                (b"content-type", b"multipart/form-data; boundary=test"),
                (b"content-length", str(len(oversized)).encode("ascii")),
            ],
        },
        receive_declared,
        send_declared,
    )
    assert not reached_app
    assert messages_declared[0]["status"] == 413

    # Empty path with raw_path fallback also enforces the limit.
    messages_raw = []

    async def send_raw(message):
        messages_raw.append(message)

    await guarded(
        {
            "type": "http",
            "method": "POST",
            "path": "",
            "raw_path": path.encode("ascii"),
            "headers": [
                (b"content-type", b"multipart/form-data; boundary=test"),
                (b"content-length", str(len(oversized)).encode("ascii")),
            ],
        },
        receive_declared,
        send_raw,
    )
    assert not reached_app
    assert messages_raw[0]["status"] == 413

    # Chunked/streaming body (no Content-Length) is rejected once bytes exceed the limit.
    stream_chunks = [b"x" * (64 * 1024) for _ in range(40)]
    stream_index = 0
    messages_stream = []

    async def receive_stream():
        nonlocal stream_index
        if stream_index >= len(stream_chunks):
            return {"type": "http.request", "body": b"", "more_body": False}
        body = stream_chunks[stream_index]
        stream_index += 1
        return {
            "type": "http.request",
            "body": body,
            "more_body": stream_index < len(stream_chunks),
        }

    async def consuming_app(scope, receive, send):
        while True:
            message = await receive()
            if not message.get("more_body", False):
                break
        await send(
            {
                "type": "http.response.start",
                "status": 200,
                "headers": [(b"content-length", b"0")],
            }
        )
        await send({"type": "http.response.body", "body": b""})

    async def send_stream(message):
        messages_stream.append(message)

    stream_guarded = middleware_cls(consuming_app)
    await stream_guarded(
        {
            "type": "http",
            "method": "POST",
            "path": path,
            "headers": [(b"content-type", b"multipart/form-data; boundary=streamed")],
        },
        receive_stream,
        send_stream,
    )
    assert messages_stream[0]["status"] == 413


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/assets/+1/images",
        "/api/v1/assets/%2B1/images",
        "/api/v1/assets/+1/documents",
        "/api/v1/loans/+1/documents",
        "/api/v1/insurance-policies/%2B1/documents",
    ],
)
async def test_upload_body_limit_non_canonical_paths_return_413_end_to_end(
    client, monkeypatch, path
):
    monkeypatch.setenv("WT_UPLOAD_MAX_IMAGES_PER_ASSET", "1")
    monkeypatch.setenv("WT_UPLOAD_MAX_IMAGE_BYTES", "1024")
    monkeypatch.setenv("WT_UPLOAD_MAX_DOCUMENTS_PER_ENTITY", "1")
    monkeypatch.setenv("WT_UPLOAD_MAX_DOCUMENT_BYTES", "1024")
    monkeypatch.setenv("WT_UPLOAD_MAX_DOCUMENT_BATCH_BYTES", "1024")

    oversized = b"x" * (1024 * 1024 + 4096)
    response = await client.post(
        path,
        content=oversized,
        headers={
            "Content-Type": "multipart/form-data; boundary=declared",
            "Content-Length": str(len(oversized)),
        },
    )
    assert response.status_code == 413


def test_upload_body_limit_does_not_match_unrelated_paths():
    img_mw = UploadBodyLimitMiddleware(None)
    doc_mw = DocumentUploadBodyLimitMiddleware(None)
    assert not img_mw._matches("GET", "/api/v1/assets/+1/images")
    assert not img_mw._matches("POST", "/api/v1/assets/images")
    assert not img_mw._matches("POST", "/api/v1/assets/+1/images/extra")
    assert not doc_mw._matches("GET", "/api/v1/assets/+1/documents")
    assert not doc_mw._matches("POST", "/api/v1/loans/documents")
    assert not doc_mw._matches("POST", "/api/v1/insurance-policies/%2B1/documents/1")


async def test_full_backup_download_path_frame_exemption_and_csp_in_production():
    prod = Settings(
        _env_file=None,
        environment="production",
        force_https=False,
        secret_key="s" * 40,
        auto_create_tables=False,
        public_base_url="https://wealth.example",
        mcp_auth_token="t" * 40,
    )
    csp_app = FastAPI()
    csp_app.middleware("http")(security_middleware(prod))

    @csp_app.get("/api/v1/backup/full")
    async def full_backup_ok():
        return {"ok": True}

    @csp_app.post("/api/v1/backup/full")
    async def full_backup_custom_csp_400():
        return JSONResponse(
            {"detail": "bad"},
            status_code=400,
            headers={
                "Content-Security-Policy": (
                    "default-src 'none'; frame-ancestors 'none'; img-src 'self'"
                )
            },
        )

    @csp_app.delete("/api/v1/backup/full")
    async def full_backup_413():
        raise HTTPException(status_code=413, detail="too large")

    @csp_app.put("/api/v1/backup/full")
    async def full_backup_500():
        raise RuntimeError("simulated 500")

    @csp_app.get("/other")
    async def other_ok():
        return {"ok": True}

    @csp_app.get("/other-error")
    async def other_error():
        raise HTTPException(status_code=403, detail="denied")

    @csp_app.get("/other-boom")
    async def other_boom():
        raise RuntimeError("simulated other 500")

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=csp_app), base_url="http://test"
    ) as http_client:
        ok = await http_client.get("/api/v1/backup/full")
        assert ok.status_code == 200
        assert ok.headers["x-frame-options"] == "SAMEORIGIN"
        csp = ok.headers["content-security-policy"]
        assert "frame-ancestors 'self'" in csp
        assert "frame-ancestors 'none'" not in csp
        for directive in (
            "default-src 'self'",
            "script-src 'self'",
            "style-src 'self' 'unsafe-inline'",
            "font-src 'self'",
            "img-src 'self' data:",
            "connect-src 'self'",
            "base-uri 'self'",
            "form-action 'self'",
            "object-src 'none'",
        ):
            assert directive in csp
        assert "fonts.googleapis.com" not in csp
        assert "fonts.gstatic.com" not in csp

        custom = await http_client.post("/api/v1/backup/full")
        assert custom.status_code == 400
        assert custom.headers["x-frame-options"] == "SAMEORIGIN"
        custom_csp = custom.headers["content-security-policy"]
        assert "frame-ancestors 'self'" in custom_csp
        assert "frame-ancestors 'none'" not in custom_csp
        assert "default-src 'none'" in custom_csp
        assert "img-src 'self'" in custom_csp

        too_large = await http_client.delete("/api/v1/backup/full")
        assert too_large.status_code == 413
        assert too_large.headers["x-frame-options"] == "SAMEORIGIN"
        assert "frame-ancestors 'self'" in too_large.headers["content-security-policy"]

        boom = await http_client.put("/api/v1/backup/full")
        assert boom.status_code == 500
        body = boom.json()
        assert body["error"]["code"] == "internal_error"
        assert body["error"]["message"] == "Internal server error"
        assert body["detail"] == "Internal server error"
        assert body["error"]["request_id"] == boom.headers["x-request-id"]
        assert "RuntimeError" not in boom.text and "simulated" not in boom.text
        assert boom.headers["x-frame-options"] == "SAMEORIGIN"
        assert "frame-ancestors 'self'" in boom.headers["content-security-policy"]

        for path, status in (("/other", 200), ("/other-error", 403), ("/other-boom", 500)):
            response = await http_client.get(path)
            assert response.status_code == status, path
            assert response.headers["x-frame-options"] == "DENY", path
            other_csp = response.headers["content-security-policy"]
            assert "frame-ancestors 'none'" in other_csp, path
            assert "frame-ancestors 'self'" not in other_csp, path


async def test_csrf_rejects_non_ascii_header_with_403(client):
    assert (await register(client)).status_code == 200
    response = await client.post(
        "/api/v1/assets",
        headers=[(b"X-CSRF-Token", "\u00e9\u00e0\u00fc".encode("latin-1"))],
        json={"name": "Test", "category": "bank"},
    )
    assert response.status_code == 403
    body = response.json()
    assert body["detail"] == "CSRF token missing or invalid"
    assert body["error"]["code"] == "forbidden"
    assert body["error"]["message"] == "CSRF token missing or invalid"
    assert body["error"]["request_id"] == response.headers["x-request-id"]


async def test_csrf_does_not_treat_duplicate_authorization_headers_as_bearer(client):
    assert (await register(client)).status_code == 200
    response = await client.post(
        "/api/v1/assets",
        headers=[
            ("Authorization", "Bearer fake-token"),
            ("Authorization", "Basic invalid"),
        ],
        json={"name": "Test", "category": "bank"},
    )
    assert response.status_code == 403
    body = response.json()
    assert body["detail"] == "CSRF token missing or invalid"
    assert body["error"]["code"] == "forbidden"
    assert body["error"]["message"] == "CSRF token missing or invalid"
    assert body["error"]["request_id"] == response.headers["x-request-id"]
