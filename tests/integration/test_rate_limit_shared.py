"""Shared-store (fake Redis) rate-limit behavior across auth, OAuth, API/MCP and health."""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from urllib.parse import parse_qs, urlsplit

import fakeredis._helpers as fake_helpers
import fakeredis.aioredis
import fakeredis.commands_mixins.server_mixin as fake_server_mixin
import httpx
import pytest
from fakeredis import FakeServer
from fastapi import FastAPI
from httpx import ASGITransport
from pydantic import SecretStr
from sqlalchemy import select

import wealthtracker.main as main_module
from wealthtracker.api import deps as api_deps
from wealthtracker.api.routes import auth as auth_routes
from wealthtracker.api.routes import oauth as oauth_routes
from wealthtracker.auth.rate_limit import (
    RATE_LIMIT_UNAVAILABLE_DETAIL,
    InMemoryRateLimitStore,
    RateLimiter,
    RateLimitUnavailableError,
    RedisRateLimitStore,
    set_rate_limit_store,
)
from wealthtracker.auth.tokens import hash_token
from wealthtracker.config import Settings
from wealthtracker.db import session_factory
from wealthtracker.mcp.auth import mcp_auth_app
from wealthtracker.mcp.server import server as mcp_server
from wealthtracker.models import OAuthClient, OAuthToken, User
from wealthtracker.oauth import issue_token_pair
from wealthtracker.security import rate_limit_middleware
from wealthtracker.services import password_reset as password_reset_service
from wealthtracker.services.email import EmailResult

PASSWORD = "WealthLedger#2026"
NEW_PASSWORD = "NewWealthLedger#2026"


class ManualClock:
    def __init__(self, start: float = 1_700_000_000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now


@pytest.fixture()
async def shared_redis(monkeypatch):
    server = FakeServer()
    clock = ManualClock()
    # Fake the Redis server clock used by Lua TIME/expiry (no client-side clock).
    fake_time = SimpleNamespace(time=clock)
    monkeypatch.setattr(fake_helpers, "time", fake_time)
    monkeypatch.setattr(fake_server_mixin, "time", fake_time)
    stores: list[RedisRateLimitStore] = []

    def make_store(prefix: str = "wt-integration") -> RedisRateLimitStore:
        client = fakeredis.aioredis.FakeRedis(server=server, decode_responses=True)
        store = RedisRateLimitStore(client, prefix=prefix, timeout_seconds=1.0)
        stores.append(store)
        return store

    try:
        yield server, clock, make_store
    finally:
        set_rate_limit_store(None)
        for store in stores:
            await store.aclose()


async def register_user(client, email: str = "shared-rate-limit@example.com"):
    response = await client.post(
        "/api/v1/auth/register",
        json={
            "household_name": "Shared household",
            "name": "Asha",
            "email": email,
            "password": PASSWORD,
        },
    )
    assert response.status_code == 200, response.text
    return response


def configure_email(monkeypatch) -> list[str]:
    monkeypatch.setattr(auth_routes.settings, "email_api_key", SecretStr("re_test_key"))
    monkeypatch.setattr(auth_routes.settings, "email_from", "Wealth Tracker <reset@example.com>")
    monkeypatch.setattr(auth_routes.settings, "email_api_url", "https://mail.example.test/emails")
    monkeypatch.setattr(auth_routes.settings, "public_base_url", "https://wealth.example.test")
    sent: list[str] = []

    async def fake_send(settings, *, to, link, ttl_minutes, transport=None):
        del settings, to, ttl_minutes, transport
        sent.append(str(link))
        return EmailResult("sent")

    monkeypatch.setattr(password_reset_service, "send_password_reset_email", fake_send)
    return sent


def token_from_link(link: str) -> str:
    return parse_qs(urlsplit(link).query)["token"][0]


@asynccontextmanager
async def live_mcp_client():
    """Minimal app with live MCP lifespan and the general rate-limit middleware."""
    inner = mcp_server.streamable_http_app(streamable_http_path="/", host="0.0.0.0")
    mini_app = FastAPI()
    mini_app.middleware("http")(rate_limit_middleware(main_module.settings))
    mini_app.mount("/mcp", mcp_auth_app(inner, main_module.settings))
    async with inner.router.lifespan_context(inner):
        transport = ASGITransport(app=mini_app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
            yield http


async def create_oauth_access_token(
    client, email: str = "mcp-rate-limit@example.com", *, audience: str = "http://test/mcp/"
) -> tuple[str, int]:
    async with session_factory()() as existing:
        user = await existing.scalar(select(User).where(User.email == email))
    if user is None:
        await register_user(client, email=email)
    async with session_factory()() as session:
        user = await session.scalar(select(User).where(User.email == email))
        assert user is not None
        now = datetime.now(UTC)
        oauth_client = OAuthClient(
            client_id=f"wtc_{email.split('@')[0]}",
            client_name="Rate Limit MCP Agent",
            redirect_uris=["https://agent.example/callback"],
            grant_types=["authorization_code"],
            scopes=["wealth:read"],
            token_endpoint_auth_method="none",
            created_at=now,
        )
        session.add(oauth_client)
        await session.flush()
        issued = await issue_token_pair(
            session,
            client=oauth_client,
            user_id=user.id,
            household_id=user.household_id,
            scopes=["wealth:read"],
            audience=audience,
            settings=Settings(_env_file=None),
            include_refresh=False,
            now=now,
        )
        await session.commit()
        row = await session.scalar(
            select(OAuthToken).where(OAuthToken.token_hash == hash_token(issued.access_token))
        )
        assert row is not None
        return issued.access_token, row.id


class ResetFailingStore:
    """Wraps a working store whose consume works but post-success reset fails."""

    def __init__(self, inner: Any) -> None:
        self.inner = inner
        self.reset_attempts = 0

    async def consume(self, *args: Any, **kwargs: Any) -> Any:
        return await self.inner.consume(*args, **kwargs)

    async def peek(self, *args: Any, **kwargs: Any) -> Any:
        return await self.inner.peek(*args, **kwargs)

    async def reset(self, *args: Any, **kwargs: Any) -> None:
        self.reset_attempts += 1
        raise RateLimitUnavailableError(RATE_LIMIT_UNAVAILABLE_DETAIL)

    async def clear(self, *args: Any, **kwargs: Any) -> None:
        await self.inner.clear(*args, **kwargs)

    async def ping(self) -> None:
        await self.inner.ping()

    async def aclose(self) -> None:
        await self.inner.aclose()


async def test_shared_store_login_limit_persists_across_worker_stores(client, shared_redis):
    _server, _clock, make_store = shared_redis
    await register_user(client)
    store_a = make_store()
    store_b = make_store()
    set_rate_limit_store(store_a)
    try:
        for _ in range(4):
            failed = await client.post(
                "/api/v1/auth/login",
                json={"email": "shared-rate-limit@example.com", "password": "WrongPassword#1"},
            )
            assert failed.status_code == 401, failed.text

        # Simulate a second worker/instance with its own Redis client/store.
        set_rate_limit_store(store_b)
        fifth = await client.post(
            "/api/v1/auth/login",
            json={"email": "shared-rate-limit@example.com", "password": "WrongPassword#1"},
        )
        assert fifth.status_code == 401
        blocked = await client.post(
            "/api/v1/auth/login",
            json={"email": "shared-rate-limit@example.com", "password": PASSWORD},
        )
        assert blocked.status_code == 429
        assert "Too many sign-in attempts" in blocked.json()["detail"]
        assert int(blocked.headers["retry-after"]) == 300
    finally:
        set_rate_limit_store(None)


async def test_successful_login_resets_shared_store_across_worker_stores(
    client, shared_redis, monkeypatch
):
    _server, _clock, make_store = shared_redis
    await register_user(client)
    store_a = make_store()
    store_b = make_store()
    monkeypatch.setattr(auth_routes.settings, "auth_max_login_attempts", 2)
    set_rate_limit_store(store_a)
    try:
        first = await client.post(
            "/api/v1/auth/login",
            json={"email": "shared-rate-limit@example.com", "password": "WrongPassword#1"},
        )
        assert first.status_code == 401

        set_rate_limit_store(store_b)
        success = await client.post(
            "/api/v1/auth/login",
            json={"email": "shared-rate-limit@example.com", "password": PASSWORD},
        )
        assert success.status_code == 200, success.text

        # The successful login cleared the shared key, so a fresh 2-attempt budget applies.
        set_rate_limit_store(store_a)
        for _ in range(2):
            failed = await client.post(
                "/api/v1/auth/login",
                json={"email": "shared-rate-limit@example.com", "password": "WrongPassword#1"},
            )
            assert failed.status_code == 401
        blocked = await client.post(
            "/api/v1/auth/login",
            json={"email": "shared-rate-limit@example.com", "password": PASSWORD},
        )
        assert blocked.status_code == 429
    finally:
        set_rate_limit_store(None)


async def test_shared_store_password_reset_and_oauth_limits_across_workers(
    client, shared_redis, monkeypatch
):
    _server, _clock, make_store = shared_redis
    store_a = make_store()
    store_b = make_store()

    # Password-reset request: 5 allowed, 6th across another worker blocked.
    set_rate_limit_store(store_a)
    try:
        for _ in range(5):
            allowed = await client.post(
                "/api/v1/auth/password-reset/request",
                json={"email": "nobody@example.com"},
            )
            assert allowed.status_code == 200, allowed.text
        set_rate_limit_store(store_b)
        blocked = await client.post(
            "/api/v1/auth/password-reset/request",
            json={"email": "nobody@example.com"},
        )
        assert blocked.status_code == 429
        assert "Too many password reset requests" in blocked.json()["detail"]
        assert int(blocked.headers["retry-after"]) == 900

        # Password-reset confirm uses its own limiter namespace and per-IP key.
        monkeypatch.setattr(auth_routes.settings, "password_reset_confirm_max_attempts", 2)
        for _ in range(2):
            invalid = await client.post(
                "/api/v1/auth/password-reset/confirm",
                json={"token": "wrong-token", "new_password": PASSWORD},
            )
            assert invalid.status_code == 400
        set_rate_limit_store(store_a)
        confirm_blocked = await client.post(
            "/api/v1/auth/password-reset/confirm",
            json={"token": "wrong-token", "new_password": PASSWORD},
        )
        assert confirm_blocked.status_code == 429
        assert "Too many password reset attempts" in confirm_blocked.json()["detail"]
        assert int(confirm_blocked.headers["retry-after"]) == 900

        # OAuth registration and token endpoints share the same Redis store.
        monkeypatch.setattr(oauth_routes.settings, "oauth_register_max_requests", 2)
        registration_payload = {
            "client_name": "Shared Agent",
            "redirect_uris": ["https://agent.example/callback"],
        }
        for _ in range(2):
            created = await client.post("/oauth/register", json=registration_payload)
            assert created.status_code == 201, created.text
        set_rate_limit_store(store_b)
        register_limited = await client.post(
            "/oauth/register", json=registration_payload
        )
        assert register_limited.status_code == 429
        assert register_limited.json()["error"] == "temporarily_unavailable"
        assert int(register_limited.headers["retry-after"]) == 60

        monkeypatch.setattr(oauth_routes.settings, "oauth_token_max_requests", 2)
        token_payload = {
            "grant_type": "authorization_code",
            "client_id": "wtc_missing",
            "code": "x",
            "redirect_uri": "https://agent.example/callback",
            "code_verifier": "v" * 50,
        }
        for _ in range(2):
            bad = await client.post("/oauth/token", data=token_payload)
            assert bad.status_code == 401
        set_rate_limit_store(store_a)
        token_limited = await client.post("/oauth/token", data=token_payload)
        assert token_limited.status_code == 429
        assert token_limited.json()["error"] == "temporarily_unavailable"
        assert int(token_limited.headers["retry-after"]) == 60
    finally:
        set_rate_limit_store(None)


async def test_successful_reset_confirm_resets_shared_store_across_workers(
    client, shared_redis, monkeypatch
):
    _server, _clock, make_store = shared_redis
    await register_user(client, email="reset-shared@example.com")
    sent = configure_email(monkeypatch)
    store_a = make_store()
    store_b = make_store()
    monkeypatch.setattr(auth_routes.settings, "password_reset_confirm_max_attempts", 2)
    set_rate_limit_store(store_a)
    try:
        request = await client.post(
            "/api/v1/auth/password-reset/request",
            json={"email": "reset-shared@example.com"},
        )
        assert request.status_code == 200, request.text
        assert sent
        token = token_from_link(sent[-1])

        invalid = await client.post(
            "/api/v1/auth/password-reset/confirm",
            json={"token": "wrong-token", "new_password": NEW_PASSWORD},
        )
        assert invalid.status_code == 400

        set_rate_limit_store(store_b)
        confirmed = await client.post(
            "/api/v1/auth/password-reset/confirm",
            json={"token": token, "new_password": NEW_PASSWORD},
        )
        assert confirmed.status_code == 200, confirmed.text

        # Successful confirmation resets the shared confirm counter across workers.
        set_rate_limit_store(store_a)
        after = await client.post(
            "/api/v1/auth/password-reset/confirm",
            json={"token": "wrong-token", "new_password": NEW_PASSWORD},
        )
        assert after.status_code == 400  # not 429: limiter reset cleared the key
    finally:
        set_rate_limit_store(None)


async def test_shared_store_oauth_consent_and_revoke_limits_across_workers(
    client, shared_redis, monkeypatch
):
    _server, _clock, make_store = shared_redis
    await register_user(client)
    csrf = client.cookies.get("wt_csrf")
    assert csrf
    store_a = make_store()
    store_b = make_store()
    set_rate_limit_store(store_a)
    try:
        monkeypatch.setattr(oauth_routes.settings, "oauth_consent_max_requests", 2)
        consent_payload = {
            "response_type": "code",
            "client_id": "wtc_missing",
            "redirect_uri": "https://agent.example/callback",
            "code_challenge": "a" * 43,
            "code_challenge_method": "S256",
            "decision": "deny",
        }
        for _ in range(2):
            invalid = await client.post(
                "/api/v1/oauth/consent",
                headers={"X-CSRF-Token": csrf},
                json=consent_payload,
            )
            assert invalid.status_code == 400, invalid.text
        set_rate_limit_store(store_b)
        consent_limited = await client.post(
            "/api/v1/oauth/consent",
            headers={"X-CSRF-Token": csrf},
            json=consent_payload,
        )
        assert consent_limited.status_code == 429
        assert consent_limited.json()["error"] == "temporarily_unavailable"
        assert int(consent_limited.headers["retry-after"]) == 60

        monkeypatch.setattr(oauth_routes.settings, "oauth_token_max_requests", 2)
        revoke_payload = {"token": "unknown-token"}
        for _ in range(2):
            revoked = await client.post("/oauth/revoke", data=revoke_payload)
            assert revoked.status_code == 200, revoked.text
        set_rate_limit_store(store_a)
        revoke_limited = await client.post("/oauth/revoke", data=revoke_payload)
        assert revoke_limited.status_code == 429
        assert revoke_limited.json()["error"] == "temporarily_unavailable"
        assert int(revoke_limited.headers["retry-after"]) == 60
    finally:
        set_rate_limit_store(None)


async def test_general_preauth_ip_bucket_ignores_rotating_authorization_headers(
    client, shared_redis, monkeypatch
):
    _server, _clock, make_store = shared_redis
    store_a = make_store()
    store_b = make_store()
    monkeypatch.setattr(main_module.settings, "api_rate_limit_max_requests", 2)
    monkeypatch.setattr(main_module.settings, "api_rate_limit_window_seconds", 60)
    set_rate_limit_store(store_a)
    try:
        for index, header in enumerate(
            ("Bearer random-token-0", "Basic dXNlcjpwYXNz")
        ):
            response = await client.get(
                "/api/v1/networth", headers={"Authorization": header}
            )
            assert response.status_code == 401, (index, response.text)
        set_rate_limit_store(store_b)
        blocked = await client.get(
            "/api/v1/networth",
            headers={"Authorization": "Bearer random-token-2"},
        )
        assert blocked.status_code == 429
        assert "Too many requests" in blocked.json()["detail"]
        assert int(blocked.headers["retry-after"]) == 60

        api_keys = [
            key
            async for key in store_a._client.scan_iter(match="wt-integration:api:*")
        ]
        assert len(api_keys) == 1
        assert "random-token" not in api_keys[0]
        assert not [
            key
            async for key in store_a._client.scan_iter(
                match="wt-integration:api-token:*"
            )
        ]
    finally:
        set_rate_limit_store(None)


async def test_general_token_bucket_is_used_only_for_verified_agent_tokens(
    client, shared_redis, monkeypatch
):
    _server, _clock, make_store = shared_redis
    await register_user(client)
    csrf = client.cookies.get("wt_csrf")
    assert csrf
    headers = {"X-CSRF-Token": csrf}
    token_one = (
        await client.post("/api/v1/agent-tokens", json={"name": "Agent One"}, headers=headers)
    ).json()["token"]
    token_two = (
        await client.post("/api/v1/agent-tokens", json={"name": "Agent Two"}, headers=headers)
    ).json()["token"]

    store_a = make_store()
    monkeypatch.setattr(main_module.settings, "api_rate_limit_max_requests", 2)
    monkeypatch.setattr(main_module.settings, "api_rate_limit_window_seconds", 60)
    monkeypatch.setattr(api_deps.settings, "api_rate_limit_max_requests", 2)
    monkeypatch.setattr(api_deps.settings, "api_rate_limit_window_seconds", 60)
    set_rate_limit_store(store_a)
    try:
        bearer_one = {"Authorization": f"Bearer {token_one}"}
        for _ in range(2):
            allowed = await client.get("/api/v1/networth", headers=bearer_one)
            assert allowed.status_code == 200, allowed.text

        # Clear only the IP bucket to prove the verified-token bucket blocks next.
        await store_a.clear("api")
        token_limited = await client.get("/api/v1/networth", headers=bearer_one)
        assert token_limited.status_code == 429
        assert "Too many requests" in token_limited.json()["detail"]
        assert int(token_limited.headers["retry-after"]) == 60

        token_keys = [
            key
            async for key in store_a._client.scan_iter(
                match="wt-integration:api-token:*"
            )
        ]
        assert len(token_keys) == 1

        await store_a.clear("api")
        bearer_two = {"Authorization": f"Bearer {token_two}"}
        other = await client.get("/api/v1/networth", headers=bearer_two)
        assert other.status_code == 200, other.text
        token_keys = [
            key
            async for key in store_a._client.scan_iter(
                match="wt-integration:api-token:*"
            )
        ]
        assert len(token_keys) == 2
    finally:
        set_rate_limit_store(None)


async def test_general_limits_cover_mcp_dedicated_paths_and_disable(
    client, shared_redis, monkeypatch
):
    _server, _clock, make_store = shared_redis
    store_a = make_store()
    monkeypatch.setattr(main_module.settings, "mcp_auth_token", "z" * 40)
    monkeypatch.setattr(main_module.settings, "api_rate_limit_max_requests", 1)
    monkeypatch.setattr(main_module.settings, "api_rate_limit_window_seconds", 60)
    set_rate_limit_store(store_a)
    try:
        mcp_first = await client.post("/mcp/", json={})
        assert mcp_first.status_code == 401, mcp_first.text
        mcp_limited = await client.post("/mcp/", json={})
        assert mcp_limited.status_code == 429
        assert "Too many requests" in mcp_limited.json()["detail"]
        assert int(mcp_limited.headers["retry-after"]) == 60

        # Dedicated auth/OAuth paths and trailing-slash variants share the pre-auth IP bucket.
        await store_a.clear()
        login_first = await client.post(
            "/api/v1/auth/login",
            json={"email": "nobody@example.com", "password": "WrongPassword#1"},
        )
        assert login_first.status_code == 401, login_first.text
        dedicated_limited = await client.post("/api/v1/oauth/consent/")
        assert dedicated_limited.status_code == 429
        limited_body = dedicated_limited.json()
        assert limited_body["error"] == "temporarily_unavailable"
        assert "Too many requests" in limited_body["error_description"]
        assert "detail" not in limited_body

        # max_requests=0 disables the general limiter entirely.
        monkeypatch.setattr(main_module.settings, "api_rate_limit_max_requests", 0)
        await store_a.clear("api")
        for _ in range(3):
            disabled = await client.post("/mcp/", json={})
            assert disabled.status_code == 401
            disabled_api = await client.get("/api/v1/networth")
            assert disabled_api.status_code == 401
        assert not [
            key
            async for key in store_a._client.scan_iter(match="wt-integration:api:*")
        ]
    finally:
        set_rate_limit_store(None)


async def test_general_ip_bucket_ipv6_isolation_and_paths():
    store = InMemoryRateLimitStore(clock=ManualClock(0.0))
    settings = Settings(
        _env_file=None,
        api_rate_limit_max_requests=1,
        api_rate_limit_window_seconds=60,
    )
    test_app = FastAPI()
    test_app.middleware("http")(
        rate_limit_middleware(settings, limiter=RateLimiter("api", store=store))
    )

    @test_app.get("/api/v1/ping")
    async def ping() -> dict[str, bool]:
        return {"ok": True}

    @test_app.post("/mcp/")
    async def mcp() -> dict[str, bool]:
        return {"ok": True}

    async def call(client_addr: tuple[str, int], method: str = "GET", path: str = "/api/v1/ping"):
        transport = ASGITransport(app=test_app, client=client_addr)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
            return await http.request(method, path, json={} if method == "POST" else None)

    v6 = await call(("2001:db8::1", 1000))
    assert v6.status_code == 200
    v6_same = await call(("2001:0db8:0:0:0:0:0:1", 1001))
    assert v6_same.status_code == 429
    v4 = await call(("198.51.100.7", 1002))
    assert v4.status_code == 200
    v4_same = await call(("198.51.100.7", 1003))
    assert v4_same.status_code == 429
    v4_mcp = await call(("198.51.100.8", 1004), "POST", "/mcp/")
    assert v4_mcp.status_code == 200
    v4_mcp_same = await call(("198.51.100.8", 1005), "POST", "/mcp/")
    assert v4_mcp_same.status_code == 429

    settings.api_rate_limit_max_requests = 0
    disabled_v6 = await call(("2001:db8::1", 1006))
    disabled_v6_again = await call(("2001:db8::1", 1007))
    assert disabled_v6.status_code == disabled_v6_again.status_code == 200


async def test_post_success_reset_failure_does_not_fail_login_or_reset_confirm(
    client, shared_redis, monkeypatch, caplog
):
    _server, _clock, make_store = shared_redis
    await register_user(client, email="best-effort@example.com")
    sent = configure_email(monkeypatch)
    inner = InMemoryRateLimitStore(clock=ManualClock(0.0))
    failing_reset = ResetFailingStore(inner)
    set_rate_limit_store(failing_reset)
    try:
        with caplog.at_level(logging.WARNING):
            logged_in = await client.post(
                "/api/v1/auth/login",
                json={"email": "best-effort@example.com", "password": PASSWORD},
            )
            assert logged_in.status_code == 200, logged_in.text
            assert failing_reset.reset_attempts == 1

            requested = await client.post(
                "/api/v1/auth/password-reset/request",
                json={"email": "best-effort@example.com"},
            )
            assert requested.status_code == 200, requested.text
            assert sent
            token = token_from_link(sent[-1])
            confirmed = await client.post(
                "/api/v1/auth/password-reset/confirm",
                json={"token": token, "new_password": NEW_PASSWORD},
            )
            assert confirmed.status_code == 200, confirmed.text
            assert failing_reset.reset_attempts == 2

        assert "Rate-limit reset skipped after successful action" in caplog.text
        assert "best-effort@example.com" not in caplog.text
    finally:
        set_rate_limit_store(None)

    logged_in_new = await client.post(
        "/api/v1/auth/login",
        json={"email": "best-effort@example.com", "password": NEW_PASSWORD},
    )
    assert logged_in_new.status_code == 200, logged_in_new.text


async def test_failure_fails_closed_including_health_reset_confirm_and_no_secret_leak(
    client, monkeypatch, caplog
):
    secret = "supersecret-redis-password"

    class FailingRedis:
        async def eval(self, *_args, **_kwargs):
            await asyncio.sleep(0)
            raise ConnectionError(f"cannot connect to redis://:{secret}@redis.internal:6379/0")

    store = RedisRateLimitStore(FailingRedis(), prefix="wt-failing", timeout_seconds=0.5)
    set_rate_limit_store(store)
    try:
        with caplog.at_level(logging.ERROR):
            # General API middleware fails closed pre-auth.
            api = await client.get("/api/v1/networth")
            assert api.status_code == 503
            assert api.json()["error"]["message"] == "Internal server error"
            assert api.json()["detail"] == "Internal server error"
            assert api.headers["retry-after"] == "1"
            assert api.headers["cache-control"] == "no-store"
            assert api.headers["x-content-type-options"] == "nosniff"

            # Health reflects the shared-store outage and stays no-store.
            health = await client.get("/health")
            assert health.status_code == 503
            assert health.json()["status"] == "unavailable"
            assert health.headers["retry-after"] == "1"
            assert health.headers["cache-control"] == "no-store"

            # Disable the general middleware to exercise the dedicated auth route limiters.
            monkeypatch.setattr(main_module.settings, "api_rate_limit_max_requests", 0)

            login = await client.post(
                "/api/v1/auth/login",
                json={"email": "a@example.com", "password": PASSWORD},
            )
            assert login.status_code == 503
            assert login.json()["error"]["message"] == "Internal server error"
            assert login.json()["detail"] == "Internal server error"
            assert login.headers["retry-after"] == "1"

            reset_request = await client.post(
                "/api/v1/auth/password-reset/request",
                json={"email": "a@example.com"},
            )
            assert reset_request.status_code == 503
            assert reset_request.json()["error"]["message"] == "Internal server error"
            assert reset_request.json()["detail"] == "Internal server error"

            reset_confirm = await client.post(
                "/api/v1/auth/password-reset/confirm",
                json={"token": "wrong-token", "new_password": PASSWORD},
            )
            assert reset_confirm.status_code == 503
            assert reset_confirm.json()["error"]["message"] == "Internal server error"
            assert reset_confirm.json()["detail"] == "Internal server error"

            oauth = await client.post(
                "/oauth/register",
                json={
                    "client_name": "Unavailable",
                    "redirect_uris": ["https://agent.example/callback"],
                },
            )
            assert oauth.status_code == 503
            assert oauth.json()["error"] == "temporarily_unavailable"
            assert oauth.headers["retry-after"] == "1"

        for response in (api, health, login, reset_request, reset_confirm, oauth):
            assert secret not in response.text
            assert "redis://" not in response.text
        assert secret not in caplog.text
        assert "redis://" not in caplog.text
        assert "a@example.com" not in caplog.text
    finally:
        set_rate_limit_store(None)


async def test_lifespan_eagerly_initializes_and_closes_rate_limit_store(monkeypatch):
    events: list[str] = []

    async def fake_init(_settings):
        events.append("init")
        return object()

    async def fake_close():
        events.append("close")

    class DummyContext:
        async def __aenter__(self):
            return None

        async def __aexit__(self, *_args):
            return False

    class DummyRouter:
        def lifespan_context(self, _app):
            return DummyContext()

    class DummyMCP:
        router = DummyRouter()

    monkeypatch.setattr(main_module, "initialize_rate_limit_store", fake_init)
    monkeypatch.setattr(main_module, "close_rate_limit_store", fake_close)
    monkeypatch.setattr(main_module, "init_db", lambda: None)
    monkeypatch.setattr(main_module, "_mcp_app", DummyMCP())
    monkeypatch.setattr(main_module.settings, "auto_create_tables", False)
    monkeypatch.setattr(main_module.settings, "metal_scheduler_enabled", False)

    async with main_module.lifespan(main_module.app):
        assert events == ["init"]
    assert events == ["init", "close"]


async def test_max_zero_disables_verified_token_buckets_with_failing_and_healthy_stores(
    client, shared_redis, monkeypatch
):
    _server, _clock, make_store = shared_redis
    await register_user(client)
    csrf = client.cookies.get("wt_csrf")
    assert csrf
    agent_token = (
        await client.post(
            "/api/v1/agent-tokens",
            json={"name": "Disabled Limiter Agent"},
            headers={"X-CSRF-Token": csrf},
        )
    ).json()["token"]
    oauth_access, oauth_token_id = await create_oauth_access_token(
        client, email="shared-rate-limit@example.com"
    )
    monkeypatch.setattr(main_module.settings, "mcp_auth_token", "z" * 40)
    monkeypatch.setattr(main_module.settings, "api_rate_limit_max_requests", 0)
    monkeypatch.setattr(api_deps.settings, "api_rate_limit_max_requests", 0)

    store = make_store()
    set_rate_limit_store(store)
    try:
        # Healthy configured store: disabled general limiter creates no agent token keys.
        for _ in range(3):
            allowed = await client.get(
                "/api/v1/networth",
                headers={"Authorization": f"Bearer {agent_token}"},
            )
            assert allowed.status_code == 200, allowed.text
        assert not [
            key
            async for key in store._client.scan_iter(match="wt-integration:api*")
        ]
        async with live_mcp_client() as mcp_http:
            mcp_allowed = await mcp_http.post(
                "/mcp/",
                headers={"Authorization": "Bearer " + "z" * 40},
                json={},
            )
        assert mcp_allowed.status_code != 429, mcp_allowed.text
        assert mcp_allowed.status_code != 503, mcp_allowed.text
        assert not [
            key
            async for key in store._client.scan_iter(match="wt-integration:api*")
        ]

        secret = "max-zero-secret"

        class FailingRedis:
            async def eval(self, *_args, **_kwargs):
                raise ConnectionError(f"redis://:{secret}@redis.internal:6379/0 down")

        failing_store = RedisRateLimitStore(
            FailingRedis(), prefix="wt-zero-failing", timeout_seconds=0.5
        )
        set_rate_limit_store(failing_store)

        # Even with a configured-but-down store, verified token requests must not 503
        # when the general limiter is disabled.
        for _ in range(2):
            agent_ok = await client.get(
                "/api/v1/networth",
                headers={"Authorization": f"Bearer {agent_token}"},
            )
            assert agent_ok.status_code == 200, agent_ok.text
        async with live_mcp_client() as mcp_http:
            static_mcp = await mcp_http.post(
                "/mcp/",
                headers={"Authorization": "Bearer " + "z" * 40},
                json={},
            )
            oauth_mcp = await mcp_http.post(
                "/mcp/",
                headers={"Authorization": f"Bearer {oauth_access}"},
                json={},
            )
        assert static_mcp.status_code != 503, static_mcp.text
        assert RATE_LIMIT_UNAVAILABLE_DETAIL not in static_mcp.text
        assert oauth_mcp.status_code != 503, oauth_mcp.text
        assert RATE_LIMIT_UNAVAILABLE_DETAIL not in oauth_mcp.text

        # Disabled limiter still allows normal auth bookkeeping (last_used_at stamped).
        async with session_factory()() as fresh:
            token_row = await fresh.get(OAuthToken, oauth_token_id)
            assert token_row is not None
            assert token_row.last_used_at is not None
    finally:
        set_rate_limit_store(None)


async def test_mcp_oauth_last_used_not_stamped_when_token_bucket_rejects(
    client, session, shared_redis, monkeypatch
):
    _server, _clock, make_store = shared_redis
    access_token, token_id = await create_oauth_access_token(
        client, email="mcp-last-used@example.com"
    )
    async with session_factory()() as fresh:
        row = await fresh.get(OAuthToken, token_id)
        assert row is not None
        row.last_used_at = None
        await fresh.commit()

    # 429 path: pre-fill only the verified-token bucket so the next request is rejected
    # after authentication but before last_used_at is committed.
    store = make_store()
    set_rate_limit_store(store)
    monkeypatch.setattr(main_module.settings, "api_rate_limit_max_requests", 1)
    monkeypatch.setattr(main_module.settings, "api_rate_limit_window_seconds", 60)
    try:
        prefill = RateLimiter("api-token", store=store)
        assert (
            await prefill.hit(f"oauth:{token_id}", max_requests=1, window_seconds=60)
        ).allowed
        async with live_mcp_client() as mcp_http:
            blocked = await mcp_http.post(
                "/mcp/",
                headers={"Authorization": f"Bearer {access_token}"},
                json={},
            )
        assert blocked.status_code == 429, blocked.text
        async with session_factory()() as fresh:
            row = await fresh.get(OAuthToken, token_id)
            assert row is not None
            assert row.last_used_at is None
    finally:
        set_rate_limit_store(None)

    # 503 path: IP bucket works; verified-token store call fails closed before stamping.
    class TokenBucketFailingStore:
        def __init__(self, inner: Any) -> None:
            self.inner = inner

        async def consume(self, namespace: str, *args: Any, **kwargs: Any) -> Any:
            if namespace == "api-token":
                raise RateLimitUnavailableError(RATE_LIMIT_UNAVAILABLE_DETAIL)
            return await self.inner.consume(namespace, *args, **kwargs)

        async def peek(self, namespace: str, *args: Any, **kwargs: Any) -> Any:
            if namespace == "api-token":
                raise RateLimitUnavailableError(RATE_LIMIT_UNAVAILABLE_DETAIL)
            return await self.inner.peek(namespace, *args, **kwargs)

        async def reset(self, *args: Any, **kwargs: Any) -> None:
            return None

        async def clear(self, *args: Any, **kwargs: Any) -> None:
            return None

        async def ping(self) -> None:
            return None

        async def aclose(self) -> None:
            return None

    set_rate_limit_store(
        TokenBucketFailingStore(InMemoryRateLimitStore())
    )
    try:
        async with live_mcp_client() as mcp_http:
            unavailable = await mcp_http.post(
                "/mcp/",
                headers={"Authorization": f"Bearer {access_token}"},
                json={},
            )
        assert unavailable.status_code == 503, unavailable.text
        assert unavailable.json() == {"detail": "Internal server error"}
        async with session_factory()() as fresh:
            row = await fresh.get(OAuthToken, token_id)
            assert row is not None
            assert row.last_used_at is None
    finally:
        set_rate_limit_store(None)
