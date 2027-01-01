"""OAuth 2.1 + MCP scope/household integration tests."""

from __future__ import annotations

import json
import secrets
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi import FastAPI
from httpx import ASGITransport
from sqlalchemy import select

import wealthtracker.main as main_module
from wealthtracker.api.routes import oauth as oauth_routes
from wealthtracker.auth.passwords import hash_password
from wealthtracker.auth.tokens import hash_token
from wealthtracker.config import Settings
from wealthtracker.db import session_factory
from wealthtracker.mcp.auth import (
    can_access_household,
    default_auth_context,
    mcp_auth_app,
    require_read_scope,
    required_scope_for_tool_name,
    resolve_household_id,
)
from wealthtracker.mcp.server import server as mcp_server
from wealthtracker.models import (
    ActivityEvent,
    Asset,
    Household,
    InvestmentTransaction,
    Loan,
    OAuthAuthCode,
    OAuthClient,
    OAuthToken,
    User,
)
from wealthtracker.oauth import issue_token_pair, pkce_s256

PASSWORD = "WealthLedger#2026"
REDIRECT_URI = "https://agent.example/callback"


async def register_user(client: httpx.AsyncClient, email: str = "oauth@example.com") -> dict[str, Any]:
    response = await client.post(
        "/api/v1/auth/register",
        json={
            "household_name": "Our household",
            "name": "Asha",
            "email": email,
            "password": PASSWORD,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def csrf_headers(client: httpx.AsyncClient) -> dict[str, str]:
    token = client.cookies.get("wt_csrf")
    assert token
    return {"X-CSRF-Token": token}


async def register_client(
    client: httpx.AsyncClient,
    *,
    client_name: str = "Test Agent",
    redirect_uris: list[str] | None = None,
    scope: str | None = "wealth:read wealth:write",
    **extra: Any,
) -> httpx.Response:
    payload: dict[str, Any] = {
        "client_name": client_name,
        "redirect_uris": redirect_uris or [REDIRECT_URI],
    }
    if scope is not None:
        payload["scope"] = scope
    payload.update(extra)
    return await client.post("/oauth/register", json=payload)


def pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    return verifier, pkce_s256(verifier)


def authorization_params(
    client_id: str,
    *,
    challenge: str,
    redirect_uri: str = REDIRECT_URI,
    scope: str = "wealth:read wealth:write",
    state: str = "state-123",
    resource: str | None = None,
    response_type: str = "code",
    method: str = "S256",
) -> dict[str, str]:
    params = {
        "response_type": response_type,
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "scope": scope,
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": method,
    }
    if resource is not None:
        params["resource"] = resource
    return params


async def approve_and_get_redirect(
    client: httpx.AsyncClient, params: dict[str, str], *, decision: str = "approve"
) -> str:
    authorize_response = await client.get(
        "/oauth/authorize", params=params, follow_redirects=False
    )
    assert authorize_response.status_code == 303, authorize_response.text
    assert authorize_response.headers["location"].startswith("/oauth/consent?")
    consent = await client.get("/api/v1/oauth/consent", params=params)
    assert consent.status_code == 200, consent.text
    decision_response = await client.post(
        "/api/v1/oauth/consent",
        json={**params, "decision": decision},
        headers=csrf_headers(client),
    )
    assert decision_response.status_code == 200, decision_response.text
    return decision_response.json()["redirect_to"]


async def authorize_code(
    client: httpx.AsyncClient,
    client_id: str,
    *,
    scope: str = "wealth:read wealth:write",
    state: str = "state-123",
) -> tuple[str, str]:
    verifier, challenge = pkce_pair()
    params = authorization_params(
        client_id,
        challenge=challenge,
        scope=scope,
        state=state,
    )
    location = await approve_and_get_redirect(client, params)
    query = parse_qs(urlsplit(location).query)
    assert query["state"] == [state]
    return query["code"][0], verifier


async def exchange_code(
    client: httpx.AsyncClient,
    client_id: str,
    code: str,
    verifier: str,
    *,
    redirect_uri: str = REDIRECT_URI,
) -> httpx.Response:
    return await client.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
            "client_id": client_id,
            "code_verifier": verifier,
        },
    )


async def obtain_tokens(
    client: httpx.AsyncClient,
    client_id: str,
    *,
    scope: str = "wealth:read wealth:write",
) -> dict[str, Any]:
    code, verifier = await authorize_code(client, client_id, scope=scope)
    response = await exchange_code(client, client_id, code, verifier)
    assert response.status_code == 200, response.text
    return response.json()


async def refresh_tokens(
    client: httpx.AsyncClient,
    client_id: str,
    refresh_token: str,
    *,
    scope: str | None = None,
) -> httpx.Response:
    data = {
        "grant_type": "refresh_token",
        "refresh_token": refresh_token,
        "client_id": client_id,
    }
    if scope is not None:
        data["scope"] = scope
    return await client.post("/oauth/token", data=data)


def mcp_headers(token: str | None = None, session_id: str | None = None) -> dict[str, str]:
    headers = {
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if session_id:
        headers["mcp-session-id"] = session_id
    return headers


def parse_mcp_response(response: httpx.Response) -> Any:
    content_type = response.headers.get("content-type", "")
    if "text/event-stream" in content_type:
        messages: list[Any] = []
        for line in response.text.splitlines():
            if line.startswith("data:"):
                data = line[5:].strip()
                if data and data != "[DONE]":
                    messages.append(json.loads(data))
        return messages
    return response.json()


def mcp_result(response: httpx.Response) -> dict[str, Any]:
    assert response.status_code == 200, response.text
    parsed = parse_mcp_response(response)
    messages = parsed if isinstance(parsed, list) else [parsed]
    for message in messages:
        if isinstance(message, dict) and "result" in message:
            return message["result"]
    raise AssertionError(f"No MCP result in {parsed!r}")


def mcp_tool_text(result: dict[str, Any]) -> str:
    content = result.get("content") or []
    return " ".join(str(item.get("text", "")) for item in content if isinstance(item, dict))


async def mcp_session(
    client: httpx.AsyncClient, token: str
) -> str:
    response = await client.post(
        "/mcp/",
        headers=mcp_headers(token),
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "oauth-test", "version": "0.1"},
            },
        },
    )
    assert response.status_code == 200, response.text
    session_id = response.headers.get("mcp-session-id")
    assert session_id, response.headers
    return session_id


async def mcp_call(
    client: httpx.AsyncClient,
    token: str,
    session_id: str,
    method: str,
    params: dict[str, Any] | None = None,
    *,
    request_id: int = 2,
) -> httpx.Response:
    payload: dict[str, Any] = {"jsonrpc": "2.0", "id": request_id, "method": method}
    if params is not None:
        payload["params"] = params
    return await client.post(
        "/mcp/",
        headers=mcp_headers(token, session_id),
        json=payload,
    )


@asynccontextmanager
async def mcp_client_context():
    """Fresh Streamable HTTP app with a live lifespan inside the current task."""
    inner = mcp_server.streamable_http_app(streamable_http_path="/", host="0.0.0.0")
    app = FastAPI()
    app.mount("/mcp", mcp_auth_app(inner, main_module.settings))
    async with inner.router.lifespan_context(inner):
        transport = ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            yield client


async def test_oauth_discovery_metadata(client):
    prm = await client.get("/.well-known/oauth-protected-resource")
    assert prm.status_code == 200
    assert prm.headers["cache-control"] == "no-store"
    data = prm.json()
    assert data["resource"] == "http://test/mcp/"
    assert data["authorization_servers"] == ["http://test"]
    assert data["scopes_supported"] == ["wealth:read", "wealth:write"]
    assert data["bearer_methods_supported"] == ["header"]
    assert data["authorization_server_documentation"].endswith(
        "/.well-known/oauth-authorization-server"
    )
    alias = await client.get("/.well-known/oauth-protected-resource/mcp")
    assert alias.status_code == 200
    assert alias.json()["resource"] == "http://test/mcp/"

    asm = await client.get("/.well-known/oauth-authorization-server")
    assert asm.status_code == 200
    metadata = asm.json()
    assert metadata["issuer"] == "http://test"
    assert metadata["authorization_endpoint"] == "http://test/oauth/authorize"
    assert metadata["token_endpoint"] == "http://test/oauth/token"
    assert metadata["registration_endpoint"] == "http://test/oauth/register"
    assert metadata["revocation_endpoint"] == "http://test/oauth/revoke"
    assert metadata["code_challenge_methods_supported"] == ["S256"]
    assert metadata["token_endpoint_auth_methods_supported"] == ["none"]
    assert metadata["response_types_supported"] == ["code"]
    assert set(metadata["grant_types_supported"]) == {
        "authorization_code",
        "refresh_token",
    }
    assert metadata["scopes_supported"] == ["wealth:read", "wealth:write"]
    openid = await client.get("/.well-known/openid-configuration")
    assert openid.status_code == 200
    assert openid.json()["issuer"] == "http://test"


async def test_dynamic_client_registration_and_validation(client, session):
    response = await register_client(
        client,
        client_name="Claude Desktop",
        redirect_uris=["https://agent.example/callback", "http://localhost:8123/cb"],
        scope="wealth:read wealth:write",
    )
    assert response.status_code == 201, response.text
    assert response.headers["cache-control"] == "no-store"
    data = response.json()
    assert data["client_id"].startswith("wtc_")
    assert data["client_name"] == "Claude Desktop"
    assert data["redirect_uris"] == [
        "https://agent.example/callback",
        "http://localhost:8123/cb",
    ]
    assert data["grant_types"] == ["authorization_code", "refresh_token"]
    assert data["response_types"] == ["code"]
    assert data["token_endpoint_auth_method"] == "none"
    assert data["scope"] == "wealth:read wealth:write"
    assert "client_secret" not in data
    row = await session.get(OAuthClient, data["client_id"])
    assert row is not None
    assert row.scopes == ["wealth:read", "wealth:write"]

    default_scope = await register_client(client, redirect_uris=["https://agent.example/cb"], scope=None)
    assert default_scope.status_code == 201
    assert default_scope.json()["scope"] == "wealth:read wealth:write"

    # A client registered without an explicit scope can request read+write at /oauth/authorize.
    _, default_challenge = pkce_pair()
    auth_resp = await client.get(
        "/oauth/authorize",
        params=authorization_params(
            default_scope.json()["client_id"],
            redirect_uri="https://agent.example/cb",
            challenge=default_challenge,
            scope="wealth:read wealth:write",
        ),
        follow_redirects=False,
    )
    assert auth_resp.status_code == 303
    assert "error=" not in auth_resp.headers["location"]

    # An explicit read-only client stays restricted to wealth:read.
    readonly_client = await register_client(
        client, redirect_uris=["https://ro.example/cb"], scope="wealth:read"
    )
    assert readonly_client.status_code == 201
    assert readonly_client.json()["scope"] == "wealth:read"
    _, ro_challenge = pkce_pair()
    ro_auth_resp = await client.get(
        "/oauth/authorize",
        params=authorization_params(
            readonly_client.json()["client_id"],
            redirect_uri="https://ro.example/cb",
            challenge=ro_challenge,
            scope="wealth:read wealth:write",
        ),
        follow_redirects=False,
    )
    assert ro_auth_resp.status_code == 303
    assert "error=invalid_scope" in ro_auth_resp.headers["location"]

    for bad_redirect in [
        "http://evil.example/callback",
        "https://agent.example/callback#fragment",
        "https://*.example/callback",
        "custom://agent/callback",
        "https://user:pass@agent.example/callback",
    ]:
        bad = await register_client(client, redirect_uris=[bad_redirect])
        assert bad.status_code == 400, bad_redirect
        assert bad.json()["error"] == "invalid_redirect_uri"

    duplicate = await register_client(
        client, redirect_uris=["https://agent.example/cb", "https://agent.example/cb"]
    )
    assert duplicate.status_code == 400
    assert duplicate.json()["error"] == "invalid_redirect_uri"

    wrong_auth = await register_client(client, token_endpoint_auth_method="client_secret_basic")
    assert wrong_auth.status_code == 400
    assert wrong_auth.json()["error"] == "invalid_client_metadata"

    bad_grant = await register_client(client, grant_types=["client_credentials"])
    assert bad_grant.status_code == 400
    assert bad_grant.json()["error"] == "invalid_client_metadata"

    bad_scope = await register_client(client, scope="wealth:read admin:all")
    assert bad_scope.status_code == 400
    assert bad_scope.json()["error"] == "invalid_client_metadata"


async def test_authorize_login_consent_and_request_validation(client, session):
    registration = await register_client(client, scope="wealth:read")
    client_id = registration.json()["client_id"]
    verifier, challenge = pkce_pair()
    params = authorization_params(client_id, challenge=challenge, scope="wealth:read")

    unauthenticated = await client.get(
        "/oauth/authorize", params=params, follow_redirects=False
    )
    assert unauthenticated.status_code == 303
    location = unauthenticated.headers["location"]
    assert location.startswith("/login?next=")
    assert "oauth" in location

    await register_user(client)
    redirect_to = await approve_and_get_redirect(
        client,
        authorization_params(client_id, challenge=challenge, scope="wealth:read"),
    )
    assert redirect_to.startswith(REDIRECT_URI)
    query = parse_qs(urlsplit(redirect_to).query)
    assert query["state"] == ["state-123"]
    assert query["code"][0].startswith("wt_ac_")

    denied = await approve_and_get_redirect(
        client,
        authorization_params(client_id, challenge=challenge, scope="wealth:read", state="deny-1"),
        decision="deny",
    )
    denied_query = parse_qs(urlsplit(denied).query)
    assert denied_query["error"] == ["access_denied"]
    assert denied_query["state"] == ["deny-1"]
    assert "code" not in denied_query

    missing_pkce = await client.get(
        "/oauth/authorize",
        params={
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": REDIRECT_URI,
            "scope": "wealth:read",
            "state": "pkce-missing",
        },
        follow_redirects=False,
    )
    assert missing_pkce.status_code == 303
    missing_query = parse_qs(urlsplit(missing_pkce.headers["location"]).query)
    assert missing_query["error"] == ["invalid_request"]
    assert missing_query["state"] == ["pkce-missing"]

    plain_pkce = await client.get(
        "/oauth/authorize",
        params={
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": REDIRECT_URI,
            "scope": "wealth:read",
            "state": "plain",
            "code_challenge": challenge,
            "code_challenge_method": "plain",
        },
        follow_redirects=False,
    )
    assert plain_pkce.status_code == 303
    assert parse_qs(urlsplit(plain_pkce.headers["location"]).query)["error"] == ["invalid_request"]

    escalation = await client.get(
        "/oauth/authorize",
        params=authorization_params(
            client_id, challenge=challenge, scope="wealth:read wealth:write", state="scope"
        ),
        follow_redirects=False,
    )
    assert escalation.status_code == 303
    assert parse_qs(urlsplit(escalation.headers["location"]).query)["error"] == ["invalid_scope"]

    bad_target = await client.get(
        "/oauth/authorize",
        params=authorization_params(
            client_id,
            challenge=challenge,
            scope="wealth:read",
            state="target",
            resource="https://other.example/mcp/",
        ),
        follow_redirects=False,
    )
    assert bad_target.status_code == 303
    assert parse_qs(urlsplit(bad_target.headers["location"]).query)["error"] == ["invalid_target"]

    unknown_client = await client.get(
        "/oauth/authorize",
        params={**params, "client_id": "wtc_missing"},
        follow_redirects=False,
    )
    assert unknown_client.status_code == 400
    assert unknown_client.json()["error"] == "invalid_client"

    bad_redirect = await client.get(
        "/oauth/authorize",
        params={**params, "redirect_uri": "https://evil.example/cb"},
        follow_redirects=False,
    )
    assert bad_redirect.status_code == 400
    assert bad_redirect.json()["error"] == "invalid_request"

    consent = await client.get("/api/v1/oauth/consent", params=params)
    assert consent.status_code == 200
    consent_data = consent.json()
    assert consent_data["client_name"] == "Test Agent"
    assert consent_data["scopes"] == ["wealth:read"]
    assert consent_data["scope_details"][0]["label"] == "Read household data"
    assert consent_data["user"]["email"] == "oauth@example.com"


async def test_authorization_code_exchange_pkce_single_use_and_hashing(client, session):
    user = (await register_user(client))["user"]
    registration = await register_client(client)
    client_id = registration.json()["client_id"]

    code, verifier = await authorize_code(client, client_id)
    wrong_verifier = secrets.token_urlsafe(48)
    wrong = await exchange_code(client, client_id, code, wrong_verifier)
    assert wrong.status_code == 400
    assert wrong.json()["error"] == "invalid_grant"

    mismatch_redirect = await exchange_code(
        client, client_id, code, verifier, redirect_uri="https://agent.example/other"
    )
    assert mismatch_redirect.status_code == 400
    assert mismatch_redirect.json()["error"] == "invalid_grant"

    response = await exchange_code(client, client_id, code, verifier)
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    tokens = response.json()
    assert tokens["token_type"] == "Bearer"
    assert tokens["expires_in"] == 30 * 60
    assert tokens["scope"] == "wealth:read wealth:write"
    assert tokens["access_token"].startswith("wt_at_")
    assert tokens["refresh_token"].startswith("wt_rt_")

    async with session_factory()() as fresh:
        rows = (
            (await fresh.execute(select(OAuthToken).where(OAuthToken.client_id == client_id)))
            .scalars()
            .all()
        )
        assert len(rows) == 2
        by_kind = {row.kind: row for row in rows}
        access_row = by_kind["access"]
        refresh_row = by_kind["refresh"]
        assert access_row.token_hash == hash_token(tokens["access_token"])
        assert refresh_row.token_hash == hash_token(tokens["refresh_token"])
        assert tokens["access_token"] not in access_row.token_hash
        assert access_row.household_id == user["household_id"]
        assert access_row.user_id == user["id"]
        assert access_row.audience == "http://test/mcp/"
        assert access_row.scopes == ["wealth:read", "wealth:write"]
        assert access_row.revoked_at is None
        assert refresh_row.audience == "http://test/mcp/"
        access_ttl = access_row.expires_at - access_row.created_at
        refresh_ttl = refresh_row.expires_at - refresh_row.created_at
        assert abs(access_ttl.total_seconds() - 1800) < 5
        assert abs(refresh_ttl.total_seconds() - 30 * 24 * 3600) < 5

    reuse = await exchange_code(client, client_id, code, verifier)
    assert reuse.status_code == 400
    assert reuse.json()["error"] == "invalid_grant"
    async with session_factory()() as fresh:
        revoked_rows = (
            (await fresh.execute(select(OAuthToken).where(OAuthToken.client_id == client_id)))
            .scalars()
            .all()
        )
        assert len(revoked_rows) == 2
        assert all(row.revoked_at is not None for row in revoked_rows)

    expired_code, expired_verifier = await authorize_code(client, client_id)
    async with session_factory()() as fresh:
        row = await fresh.scalar(
            select(OAuthAuthCode).where(OAuthAuthCode.code_hash == hash_token(expired_code))
        )
        assert row is not None
        assert row.code_hash == hash_token(expired_code)
        assert expired_code not in row.code_hash
        assert len(row.code_hash) == 64
        row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        await fresh.commit()
    expired = await exchange_code(client, client_id, expired_code, expired_verifier)
    assert expired.status_code == 400
    assert expired.json()["error"] == "invalid_grant"

    other = await register_client(client, client_name="Other Client")
    other_id = other.json()["client_id"]
    wrong_client = await exchange_code(client, other_id, code, verifier)
    assert wrong_client.status_code == 400
    assert wrong_client.json()["error"] == "invalid_grant"


async def test_token_ttls_are_configurable():
    settings = Settings(
        environment="development",
        access_token_ttl_min=15,
        refresh_token_ttl_days=7,
    )
    assert settings.access_token_ttl_min == 15
    assert settings.refresh_token_ttl_days == 7
    assert Settings(environment="development").access_token_ttl_min == 30
    assert Settings(environment="development").refresh_token_ttl_days == 30


async def test_refresh_rotation_reuse_scope_and_expiry(client):
    async with mcp_client_context() as mcp_client:
        await register_user(client)
        registration = await register_client(client)
        client_id = registration.json()["client_id"]
        tokens = await obtain_tokens(client, client_id)

        broaden = await refresh_tokens(
            client, client_id, tokens["refresh_token"], scope="wealth:read wealth:write admin:all"
        )
        assert broaden.status_code == 400
        assert broaden.json()["error"] == "invalid_scope"

        narrowed = await refresh_tokens(
            client, client_id, tokens["refresh_token"], scope="wealth:read"
        )
        assert narrowed.status_code == 200, narrowed.text
        narrowed_tokens = narrowed.json()
        assert narrowed_tokens["scope"] == "wealth:read"
        assert narrowed_tokens["refresh_token"] != tokens["refresh_token"]
        assert narrowed_tokens["access_token"] != tokens["access_token"]

        reuse = await refresh_tokens(client, client_id, tokens["refresh_token"])
        assert reuse.status_code == 400
        assert reuse.json()["error"] == "invalid_grant"

        revoked_mcp = await mcp_client.post(
            "/mcp/",
            headers=mcp_headers(narrowed_tokens["access_token"]),
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        )
        assert revoked_mcp.status_code == 401
        assert "invalid_token" in revoked_mcp.headers["www-authenticate"]

        rotation_source = await obtain_tokens(client, client_id)
        rotated = await refresh_tokens(client, client_id, rotation_source["refresh_token"])
        assert rotated.status_code == 200, rotated.text
        rotated_tokens = rotated.json()
        assert rotated_tokens["access_token"] != rotation_source["access_token"]
        assert rotated_tokens["refresh_token"] != rotation_source["refresh_token"]
        old_access = await mcp_client.post(
            "/mcp/",
            headers=mcp_headers(rotation_source["access_token"]),
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        )
        assert old_access.status_code == 401
        old_reuse = await refresh_tokens(client, client_id, rotation_source["refresh_token"])
        assert old_reuse.status_code == 400
        assert old_reuse.json()["error"] == "invalid_grant"
        revoked_new_access = await mcp_client.post(
            "/mcp/",
            headers=mcp_headers(rotated_tokens["access_token"]),
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        )
        assert revoked_new_access.status_code == 401

        expiry_source = await obtain_tokens(client, client_id)
        async with session_factory()() as fresh:
            row = await fresh.scalar(
                select(OAuthToken).where(
                    OAuthToken.token_hash == hash_token(expiry_source["refresh_token"])
                )
            )
            assert row is not None
            row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
            await fresh.commit()
        expired = await refresh_tokens(client, client_id, expiry_source["refresh_token"])
        assert expired.status_code == 400
        assert expired.json()["error"] == "invalid_grant"


async def test_access_expiry_revocation_and_token_management(client, session):
    async with mcp_client_context() as mcp_client:
        user = (await register_user(client))["user"]
        registration = await register_client(client)
        client_id = registration.json()["client_id"]
        tokens = await obtain_tokens(client, client_id)

        async with session_factory()() as fresh:
            row = await fresh.scalar(
                select(OAuthToken).where(OAuthToken.token_hash == hash_token(tokens["access_token"]))
            )
            assert row is not None
            row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
            await fresh.commit()
        expired = await mcp_client.post(
            "/mcp/",
            headers=mcp_headers(tokens["access_token"]),
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        )
        assert expired.status_code == 401
        challenge = expired.headers["www-authenticate"]
        assert challenge.startswith("Bearer ")
        assert "error=\"invalid_token\"" in challenge
        assert "resource_metadata=\"http://test/.well-known/oauth-protected-resource\"" in challenge
        assert "scope=\"wealth:read wealth:write\"" in challenge

        fresh_tokens = await obtain_tokens(client, client_id)
        wrong_client = await client.post(
            "/oauth/revoke",
            data={"token": fresh_tokens["access_token"], "client_id": "wtc_other"},
        )
        assert wrong_client.status_code == 200
        still_session = await mcp_session(mcp_client, fresh_tokens["access_token"])
        still_valid = await mcp_call(
            mcp_client, fresh_tokens["access_token"], still_session, "tools/list"
        )
        assert still_valid.status_code == 200

        revoked = await client.post(
            "/oauth/revoke",
            data={"token": fresh_tokens["access_token"], "client_id": client_id},
        )
        assert revoked.status_code == 200
        after_revoke = await mcp_client.post(
            "/mcp/",
            headers=mcp_headers(fresh_tokens["access_token"]),
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        )
        assert after_revoke.status_code == 401
        refresh_after = await refresh_tokens(client, client_id, fresh_tokens["refresh_token"])
        assert refresh_after.status_code == 400

        unknown = await client.post("/oauth/revoke", data={"token": "wt_at_unknown"})
        assert unknown.status_code == 200

        managed_tokens = await obtain_tokens(client, client_id)
        listed = await client.get("/api/v1/oauth/tokens")
        assert listed.status_code == 200
        entries = listed.json()
        assert entries
        assert all("token_hash" not in entry for entry in entries)
        assert any(entry["client_name"] == "Test Agent" for entry in entries)
        assert sum(1 for entry in entries if entry["active"]) >= 1
        token_id = next(entry["id"] for entry in entries if entry["active"])
        blocked = await client.delete(f"/api/v1/oauth/tokens/{token_id}")
        assert blocked.status_code == 403
        deleted = await client.delete(
            f"/api/v1/oauth/tokens/{token_id}", headers=csrf_headers(client)
        )
        assert deleted.status_code == 200
        after_delete = await mcp_client.post(
            "/mcp/",
            headers=mcp_headers(managed_tokens["access_token"]),
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        )
        assert after_delete.status_code == 401

        other_household = Household(name="Other")
        session.add(other_household)
        await session.flush()
        other_user = User(
            household_id=other_household.id,
            email="other-managed@example.com",
            name="Other",
            password_hash=hash_password(PASSWORD),
        )
        session.add(other_user)
        await session.commit()
        async with session_factory()() as fresh:
            client_row = await fresh.get(OAuthClient, client_id)
            assert client_row is not None
            other_issued = await issue_token_pair(
                fresh,
                client=client_row,
                user_id=other_user.id,
                household_id=other_household.id,
                scopes=["wealth:read"],
                audience="http://test/mcp/",
                settings=Settings(),
            )
            await fresh.commit()
            other_token = await fresh.scalar(
                select(OAuthToken).where(
                    OAuthToken.token_hash == hash_token(other_issued.access_token)
                )
            )
            assert other_token is not None
            other_id = other_token.id
        cross_delete = await client.delete(
            f"/api/v1/oauth/tokens/{other_id}", headers=csrf_headers(client)
        )
        assert cross_delete.status_code == 404
        assert user["household_id"] != other_household.id


async def test_mcp_oauth_scope_filtering_and_household_binding(client, session):
    async with mcp_client_context() as mcp_client:
        signup = await register_user(client)
        user = signup["user"]
        own_asset = await client.post(
            "/api/v1/assets",
            headers=csrf_headers(client),
            json={
                "category": "gold",
                "name": "Own gold",
                "invested_paise": 100000,
                "current_value_paise": 120000,
            },
        )
        assert own_asset.status_code == 200, own_asset.text
        own_asset_id = own_asset.json()["id"]

        other_household = Household(name="Other household")
        session.add(other_household)
        await session.flush()
        other_user = User(
            household_id=other_household.id,
            email="other-oauth@example.com",
            name="Other",
            password_hash=hash_password(PASSWORD),
        )
        session.add(other_user)
        await session.flush()
        other_asset = Asset(
            household_id=other_household.id,
            category="gold",
            name="Other gold",
            invested_paise=50000,
            current_value_paise=70000,
            status="active",
        )
        session.add(other_asset)
        other_loan = Loan(
            household_id=other_household.id,
            type="personal",
            name="Other loan",
            principal_paise=100000,
            annual_rate_pct="10",
            tenure_months=12,
            emi_paise=0,
        )
        session.add(other_loan)
        await session.commit()
        other_asset_id = other_asset.id
        other_loan_id = other_loan.id
        other_household_id = other_household.id
        other_user_id = other_user.id

        registration = await register_client(client)
        client_id = registration.json()["client_id"]
        read_tokens = await obtain_tokens(client, client_id, scope="wealth:read")

        read_session = await mcp_session(mcp_client, read_tokens["access_token"])
        read_tools_result = mcp_result(
            await mcp_call(mcp_client, read_tokens["access_token"], read_session, "tools/list")
        )
        read_names = {tool["name"] for tool in read_tools_result["tools"]}
        assert read_names == {
            "get_net_worth",
            "get_net_worth_history",
            "get_upcoming_obligations",
            "list_assets",
            "get_asset",
            "list_loans",
            "get_loan",
            "list_insurance_policies",
            "list_transactions",
            "list_credit_cards",
            "list_credit_card_bills",
            "list_goals",
            "get_goals_summary",
            "get_goal",
            "list_expenses",
            "get_expense",
            "get_expense_summary",
            "list_expense_categories",
            "list_recurring_expenses",
            "list_income",
            "get_latest_income",
            "list_asset_valuations",
            "get_loan_schedule",
            "list_loan_payments",
            "get_insurance_policy",
            "list_cash_transactions",
            "list_business_transactions",
            "list_investment_transactions",
            "get_latest_metal_rates",
            "list_notifications",
            "get_household",
            "list_owners",
            "list_custom_views",
            "list_income_entries",
        }
        assert "create_asset" not in read_names

        networth = mcp_result(
            await mcp_call(
                mcp_client,
                read_tokens["access_token"],
                read_session,
                "tools/call",
                {"name": "get_net_worth", "arguments": {}},
            )
        )
        assert not networth.get("isError")
        networth_text = mcp_tool_text(networth)
        assert "120000" in networth_text
        assert "70000" not in networth_text

        denied_write = await mcp_call(
            mcp_client,
            read_tokens["access_token"],
            read_session,
            "tools/call",
            {"name": "create_asset", "arguments": {"name": "Denied", "category": "other"}},
        )
        assert denied_write.status_code == 403
        assert "insufficient_scope" in denied_write.headers["www-authenticate"]
        assert "scope=\"wealth:write\"" in denied_write.headers["www-authenticate"]

        mismatch = mcp_result(
            await mcp_call(
                mcp_client,
                read_tokens["access_token"],
                read_session,
                "tools/call",
                {
                    "name": "get_net_worth",
                    "arguments": {"household_id": other_household_id},
                },
            )
        )
        assert mismatch.get("isError") is True
        assert "household_id" in mcp_tool_text(mismatch)

        cross_read = mcp_result(
            await mcp_call(
                mcp_client,
                read_tokens["access_token"],
                read_session,
                "tools/call",
                {"name": "get_asset", "arguments": {"asset_id": other_asset_id}},
            )
        )
        assert "asset not found" in mcp_tool_text(cross_read)

        unknown_tool = await mcp_call(
            mcp_client,
            read_tokens["access_token"],
            read_session,
            "tools/call",
            {"name": "not_a_real_tool", "arguments": {}},
        )
        assert unknown_tool.status_code == 403
        assert "insufficient_scope" in unknown_tool.headers["www-authenticate"]

        read_own_resource = mcp_result(
            await mcp_call(
                mcp_client,
                read_tokens["access_token"],
                read_session,
                "resources/read",
                {"uri": f"wealth://assets/{own_asset_id}"},
            )
        )
        assert "Own gold" in json.dumps(read_own_resource)
        read_cross_resource = mcp_result(
            await mcp_call(
                mcp_client,
                read_tokens["access_token"],
                read_session,
                "resources/read",
                {"uri": f"wealth://assets/{other_asset_id}"},
            )
        )
        assert "not found" in json.dumps(read_cross_resource)

        full_tokens = await obtain_tokens(client, client_id)
        full_session = await mcp_session(mcp_client, full_tokens["access_token"])
        full_tools = mcp_result(
            await mcp_call(mcp_client, full_tokens["access_token"], full_session, "tools/list")
        )
        full_names = {tool["name"] for tool in full_tools["tools"]}
        assert {"get_net_worth", "create_asset", "close_loan"} <= full_names
        assert len(full_names) == 88

        mismatch_create = mcp_result(
            await mcp_call(
                mcp_client,
                full_tokens["access_token"],
                full_session,
                "tools/call",
                {
                    "name": "create_asset",
                    "arguments": {
                        "household_id": other_household_id,
                        "name": "Wrong household",
                        "category": "other",
                        "invested_paise": 1000,
                    },
                },
            )
        )
        assert mismatch_create.get("isError") is True
        assert "household_id" in mcp_tool_text(mismatch_create)

        created = mcp_result(
            await mcp_call(
                mcp_client,
                full_tokens["access_token"],
                full_session,
                "tools/call",
                {
                    "name": "create_asset",
                    "arguments": {
                        "name": "Token bound asset",
                        "category": "cash",
                        "invested_paise": 2500,
                        "current_value_paise": 2500,
                    },
                },
            )
        )
        assert not created.get("isError")
        created_text = mcp_tool_text(created)
        assert "Token bound asset" in created_text
        async with session_factory()() as fresh:
            created_asset = await fresh.scalar(
                select(Asset).where(Asset.name == "Token bound asset")
            )
            assert created_asset is not None
            assert created_asset.household_id == user["household_id"]
            assert created_asset.household_id != other_household_id
            activity = await fresh.scalar(
                select(ActivityEvent).where(
                    ActivityEvent.household_id == user["household_id"],
                    ActivityEvent.action == "asset.created",
                    ActivityEvent.entity_id == created_asset.id,
                )
            )
            assert activity is not None
            assert activity.source == "agent"
            assert activity.actor == "Test Agent"
            total_other_assets = len(
                (
                    await fresh.execute(
                        select(Asset).where(Asset.household_id == other_household_id)
                    )
                )
                .scalars()
                .all()
            )
            assert total_other_assets == 1

        cross_valuation = mcp_result(
            await mcp_call(
                mcp_client,
                full_tokens["access_token"],
                full_session,
                "tools/call",
                {
                    "name": "record_valuation",
                    "arguments": {"asset_id": other_asset_id, "value_paise": 999999},
                },
            )
        )
        assert cross_valuation.get("isError") is True
        assert "asset not found" in mcp_tool_text(cross_valuation)

        cross_loan = mcp_result(
            await mcp_call(
                mcp_client,
                full_tokens["access_token"],
                full_session,
                "tools/call",
                {"name": "get_loan", "arguments": {"loan_id": other_loan_id}},
            )
        )
        assert "loan not found" in mcp_tool_text(cross_loan)

        cross_loan_payment = mcp_result(
            await mcp_call(
                mcp_client,
                full_tokens["access_token"],
                full_session,
                "tools/call",
                {
                    "name": "record_loan_payment",
                    "arguments": {"loan_id": other_loan_id, "amount_paise": 1000},
                },
            )
        )
        assert cross_loan_payment.get("isError") is True
        assert "loan not found" in mcp_tool_text(cross_loan_payment)

        write_registration = await register_client(
            client, client_name="Write Agent", scope="wealth:write"
        )
        write_client_id = write_registration.json()["client_id"]
        write_tokens = await obtain_tokens(client, write_client_id, scope="wealth:write")
        write_session = await mcp_session(mcp_client, write_tokens["access_token"])
        write_tools = mcp_result(
            await mcp_call(
                mcp_client, write_tokens["access_token"], write_session, "tools/list"
            )
        )
        write_names = {tool["name"] for tool in write_tools["tools"]}
        assert "create_asset" in write_names
        assert "get_net_worth" not in write_names
        denied_read = await mcp_call(
            mcp_client,
            write_tokens["access_token"],
            write_session,
            "tools/call",
            {"name": "get_net_worth", "arguments": {}},
        )
        assert denied_read.status_code == 403
        assert "insufficient_scope" in denied_read.headers["www-authenticate"]
        assert "scope=\"wealth:read\"" in denied_read.headers["www-authenticate"]
        denied_resource = await mcp_call(
            mcp_client,
            write_tokens["access_token"],
            write_session,
            "resources/read",
            {"uri": f"wealth://assets/{own_asset_id}"},
        )
        assert denied_resource.status_code == 403
        assert "insufficient_scope" in denied_resource.headers["www-authenticate"]

        asset_resource = mcp_result(
            await mcp_call(
                mcp_client,
                full_tokens["access_token"],
                full_session,
                "resources/read",
                {"uri": f"wealth://assets/{other_asset_id}"},
            )
        )
        assert "not found" in json.dumps(asset_resource)

        own_resource = mcp_result(
            await mcp_call(
                mcp_client,
                full_tokens["access_token"],
                full_session,
                "resources/read",
                {"uri": f"wealth://assets/{own_asset_id}"},
            )
        )
        assert "Own gold" in json.dumps(own_resource)

        summary_resource = mcp_result(
            await mcp_call(
                mcp_client,
                full_tokens["access_token"],
                full_session,
                "resources/read",
                {"uri": "wealth://household/summary"},
            )
        )
        assert "120000" in json.dumps(summary_resource)
        assert "70000" not in json.dumps(summary_resource)

        async with session_factory()() as fresh:
            client_row = await fresh.get(OAuthClient, client_id)
            assert client_row is not None
            other_issued = await issue_token_pair(
                fresh,
                client=client_row,
                user_id=other_user_id,
                household_id=other_household_id,
                scopes=["wealth:read"],
                audience="http://test/mcp/",
                settings=Settings(),
            )
            await fresh.commit()
        other_tokens = {"access_token": other_issued.access_token}
        other_session = await mcp_session(mcp_client, other_tokens["access_token"])
        other_networth = mcp_result(
            await mcp_call(
                mcp_client,
                other_tokens["access_token"],
                other_session,
                "tools/call",
                {"name": "get_net_worth", "arguments": {}},
            )
        )
        assert "70000" in mcp_tool_text(other_networth)
        assert "120000" not in mcp_tool_text(other_networth)
        other_cross = mcp_result(
            await mcp_call(
                mcp_client,
                other_tokens["access_token"],
                other_session,
                "tools/call",
                {"name": "get_asset", "arguments": {"asset_id": own_asset_id}},
            )
        )
        assert "asset not found" in mcp_tool_text(other_cross)
        other_cross_resource = mcp_result(
            await mcp_call(
                mcp_client,
                other_tokens["access_token"],
                other_session,
                "resources/read",
                {"uri": f"wealth://assets/{own_asset_id}"},
            )
        )
        assert "not found" in json.dumps(other_cross_resource)
        other_summary_resource = mcp_result(
            await mcp_call(
                mcp_client,
                other_tokens["access_token"],
                other_session,
                "resources/read",
                {"uri": "wealth://household/summary"},
            )
        )
        assert "70000" in json.dumps(other_summary_resource)
        assert "120000" not in json.dumps(other_summary_resource)




async def test_mcp_record_units_nav_scopes_validation_audit_and_replay(client, session):
    async with mcp_client_context() as mcp_client:
        signup = await register_user(client)
        user = signup["user"]
        created_asset = await client.post(
            "/api/v1/assets",
            headers=csrf_headers(client),
            json={
                "category": "stocks",
                "name": "MCP Units Stock",
                "invested_paise": 100000,
                "acquired_on": "2026-01-10",
                "units": "10",
                "nav_paise": "10000",
            },
        )
        assert created_asset.status_code == 200, created_asset.text
        asset_id = created_asset.json()["id"]

        other_household = Household(name="Other MCP units household")
        session.add(other_household)
        await session.flush()
        other_asset = Asset(
            household_id=other_household.id,
            category="stocks",
            name="Other MCP stock",
            owner_allocations={},
            invested_paise=1000,
            current_value_paise=1000,
            monthly_investment_paise=0,
            units=None,
            nav_paise=None,
            status="active",
            details={},
        )
        session.add(other_asset)
        session.add(
            User(
                household_id=other_household.id,
                email="other-mcp-units@example.com",
                name="Other",
                password_hash=hash_password(PASSWORD),
                role="owner",
            )
        )
        await session.commit()
        other_asset_id = other_asset.id

        registration = await register_client(client, client_name="Units MCP Agent")
        assert registration.status_code == 201, registration.text
        client_id = registration.json()["client_id"]
        read_tokens = await obtain_tokens(client, client_id, scope="wealth:read")
        read_session = await mcp_session(mcp_client, read_tokens["access_token"])
        denied = await mcp_call(
            mcp_client,
            read_tokens["access_token"],
            read_session,
            "tools/call",
            {
                "name": "record_units_nav",
                "arguments": {
                    "asset_id": asset_id,
                    "units": "12",
                    "nav_paise": "12550.5",
                },
            },
        )
        assert denied.status_code == 403
        assert "insufficient_scope" in denied.headers["www-authenticate"]
        assert "wealth:write" in denied.headers["www-authenticate"]

        full_tokens = await obtain_tokens(client, client_id)
        full_session = await mcp_session(mcp_client, full_tokens["access_token"])
        listed = mcp_result(
            await mcp_call(
                mcp_client, full_tokens["access_token"], full_session, "tools/list"
            )
        )
        assert "record_units_nav" in {tool["name"] for tool in listed["tools"]}

        valid = mcp_result(
            await mcp_call(
                mcp_client,
                full_tokens["access_token"],
                full_session,
                "tools/call",
                {
                    "name": "record_units_nav",
                    "arguments": {
                        "asset_id": asset_id,
                        "units": "12",
                        "nav_paise": "12550.5",
                        "on": "2026-02-01",
                        "note": "MCP NAV",
                    },
                },
            )
        )
        assert not valid.get("isError"), mcp_tool_text(valid)
        valid_text = mcp_tool_text(valid)
        assert "150606" in valid_text
        assert "12550.5" in valid_text

        async with session_factory()() as fresh:
            asset_row = await fresh.scalar(select(Asset).where(Asset.id == asset_id))
            assert asset_row is not None
            assert str(asset_row.units) == "12.000000"
            assert str(asset_row.nav_paise) == "12550.5000"
            assert asset_row.current_value_paise == 150606
            assert asset_row.invested_paise == 100000
            assert asset_row.valuation_on is not None
            assert asset_row.valuation_on.isoformat() == "2026-02-01"
            snapshot = await fresh.scalar(
                select(InvestmentTransaction)
                .where(
                    InvestmentTransaction.asset_id == asset_id,
                    InvestmentTransaction.kind == "value_update",
                    InvestmentTransaction.note == "MCP NAV",
                )
                .order_by(InvestmentTransaction.id.desc())
            )
            assert snapshot is not None
            assert snapshot.amount_paise == 150606
            assert str(snapshot.units) == "12.000000"
            assert str(snapshot.nav_paise) == "12550.5000"
            audit = await fresh.scalar(
                select(ActivityEvent)
                .where(
                    ActivityEvent.household_id == user["household_id"],
                    ActivityEvent.action == "asset.units_nav_updated",
                    ActivityEvent.entity_id == asset_id,
                )
                .order_by(ActivityEvent.id.desc())
            )
            assert audit is not None
            assert audit.source == "agent"
            assert audit.actor == "Units MCP Agent"
            assert audit.before_json["units"] == "10"
            assert audit.after_json["units"] == "12"
            assert audit.after_json["current_value_paise"] == 150606

        invalid = mcp_result(
            await mcp_call(
                mcp_client,
                full_tokens["access_token"],
                full_session,
                "tools/call",
                {
                    "name": "record_units_nav",
                    "arguments": {"asset_id": asset_id, "units": "12", "nav_paise": "0"},
                },
            )
        )
        assert invalid.get("isError") is True
        assert "nav_paise must be positive" in mcp_tool_text(invalid)
        async with session_factory()() as fresh:
            unchanged_row = await fresh.scalar(select(Asset).where(Asset.id == asset_id))
            assert unchanged_row is not None
            assert unchanged_row.current_value_paise == 150606

        # Add a later redemption, then verify a backdated low MCP valuation fails replay.
        redemption = await client.post(
            f"/api/v1/assets/{asset_id}/investment-transactions",
            headers=csrf_headers(client),
            json={
                "kind": "redemption",
                "amount_paise": 50000,
                "on": "2026-03-01",
                "note": "Withdrawal",
            },
        )
        assert redemption.status_code == 200, redemption.text
        replay_failure = mcp_result(
            await mcp_call(
                mcp_client,
                full_tokens["access_token"],
                full_session,
                "tools/call",
                {
                    "name": "record_units_nav",
                    "arguments": {
                        "asset_id": asset_id,
                        "units": "0.1",
                        "nav_paise": "10000",
                        "on": "2026-02-15",
                    },
                },
            )
        )
        assert replay_failure.get("isError") is True
        assert "exceeds the account value" in mcp_tool_text(replay_failure)

        not_found = mcp_result(
            await mcp_call(
                mcp_client,
                full_tokens["access_token"],
                full_session,
                "tools/call",
                {
                    "name": "record_units_nav",
                    "arguments": {
                        "asset_id": 999999,
                        "units": "1",
                        "nav_paise": "10000",
                    },
                },
            )
        )
        assert not_found.get("isError") is True
        assert "asset not found" in mcp_tool_text(not_found)

        cross_household = mcp_result(
            await mcp_call(
                mcp_client,
                full_tokens["access_token"],
                full_session,
                "tools/call",
                {
                    "name": "record_units_nav",
                    "arguments": {
                        "asset_id": other_asset_id,
                        "units": "1",
                        "nav_paise": "10000",
                    },
                },
            )
        )
        assert cross_household.get("isError") is True
        assert "asset not found" in mcp_tool_text(cross_household)

        # Valid post-redemption MCP update still works and replays cleanly.
        post_redemption = mcp_result(
            await mcp_call(
                mcp_client,
                full_tokens["access_token"],
                full_session,
                "tools/call",
                {
                    "name": "record_units_nav",
                    "arguments": {
                        "asset_id": asset_id,
                        "units": "13",
                        "nav_paise": "11000",
                        "on": "2026-04-01",
                    },
                },
            )
        )
        assert not post_redemption.get("isError"), mcp_tool_text(post_redemption)
        assert "143000" in mcp_tool_text(post_redemption)
        async with session_factory()() as fresh:
            asset_row = await fresh.scalar(select(Asset).where(Asset.id == asset_id))
            assert asset_row is not None
            assert asset_row.current_value_paise == 143000
            other_row = await fresh.scalar(select(Asset).where(Asset.id == other_asset_id))
            assert other_row is not None
            assert other_row.current_value_paise == 1000
            assert other_row.units is None


async def test_mcp_static_token_fallback_disable_and_oauth_401(client, monkeypatch):
    async with mcp_client_context() as mcp_client:
        await register_user(client)
        created = await client.post(
            "/api/v1/assets",
            headers=csrf_headers(client),
            json={
                "category": "cash",
                "name": "Static visible",
                "invested_paise": 5000,
                "current_value_paise": 5000,
            },
        )
        assert created.status_code == 200, created.text

        invalid = await client.post(
            "/mcp/",
            headers={"Authorization": "Bearer wt_at_not-a-real-token"},
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        )
        assert invalid.status_code == 401
        invalid_header = invalid.headers["www-authenticate"]
        assert "error=\"invalid_token\"" in invalid_header
        assert "resource_metadata=\"http://test/.well-known/oauth-protected-resource\"" in invalid_header
        assert "scope=\"wealth:read wealth:write\"" in invalid_header

        registration = await register_client(client)
        client_id = registration.json()["client_id"]
        read_tokens = await obtain_tokens(client, client_id, scope="wealth:read")
        denied = await client.post(
            "/mcp/",
            headers={
                **mcp_headers(read_tokens["access_token"]),
            },
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "create_asset", "arguments": {"name": "X", "category": "other"}},
            },
        )
        assert denied.status_code == 403
        assert "insufficient_scope" in denied.headers["www-authenticate"]
        denied_header = denied.headers["www-authenticate"]
        assert "resource_metadata=\"http://test/.well-known/oauth-protected-resource\"" in denied_header

        static_token = "s" * 40
        monkeypatch.setattr(main_module.settings, "mcp_auth_token", static_token)
        missing = await client.post("/mcp/", json={})
        assert missing.status_code == 401
        missing_header = missing.headers["www-authenticate"]
        assert missing_header.startswith("Bearer ")
        assert "resource_metadata=\"http://test/.well-known/oauth-protected-resource\"" in missing_header
        assert "scope=\"wealth:read wealth:write\"" in missing_header
        wrong = await client.post(
            "/mcp/", json={}, headers={"Authorization": "Bearer wrong"}
        )
        assert wrong.status_code == 401
        assert "error=\"invalid_token\"" in wrong.headers["www-authenticate"]

        static_session = await mcp_session(mcp_client, static_token)
        static_tools = mcp_result(
            await mcp_call(mcp_client, static_token, static_session, "tools/list")
        )
        assert len(static_tools["tools"]) == 88
        static_networth = mcp_result(
            await mcp_call(
                mcp_client,
                static_token,
                static_session,
                "tools/call",
                {"name": "get_net_worth", "arguments": {"household_id": 1}},
            )
        )
        assert "5000" in mcp_tool_text(static_networth)

        oauth_still_works = await mcp_session(mcp_client, read_tokens["access_token"])
        assert oauth_still_works

        monkeypatch.setattr(main_module.settings, "mcp_enabled", False)
        disabled = await mcp_client.post(
            "/mcp/",
            headers=mcp_headers(read_tokens["access_token"]),
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        )
        assert disabled.status_code == 404
        disabled_static = await client.post(
            "/mcp/", headers={"Authorization": f"Bearer {static_token}"}, json={}
        )
        assert disabled_static.status_code == 404


async def test_logged_out_authorize_login_consent_and_details_submission(client):
    registration = await register_client(client, client_name="Browser Agent")
    client_id = registration.json()["client_id"]
    verifier, challenge = pkce_pair()
    params = authorization_params(
        client_id, challenge=challenge, state="browser-state", scope="wealth:read"
    )

    logged_out = await client.get(
        "/oauth/authorize", params=params, follow_redirects=False
    )
    assert logged_out.status_code == 303
    login_location = logged_out.headers["location"]
    assert login_location.startswith("/login?next=")
    next_path = parse_qs(urlsplit(login_location).query)["next"][0]
    assert next_path.startswith("/oauth/authorize?")
    assert "client_id=" in next_path

    await register_user(client, email="browser@example.com")
    after_login = await client.get(next_path, follow_redirects=False)
    assert after_login.status_code == 303
    consent_location = after_login.headers["location"]
    assert consent_location.startswith("/oauth/consent?")
    consent_query = parse_qs(urlsplit(consent_location).query)

    details_response = await client.get(
        "/api/v1/oauth/consent", params=consent_query
    )
    assert details_response.status_code == 200, details_response.text
    details = details_response.json()
    assert details["response_type"] == "code"
    assert details["code_challenge"] == challenge
    assert details["code_challenge_method"] == "S256"
    assert details["scopes"] == ["wealth:read"]

    decision = await client.post(
        "/api/v1/oauth/consent",
        headers=csrf_headers(client),
        json={
            "response_type": details["response_type"],
            "client_id": details["client_id"],
            "redirect_uri": details["redirect_uri"],
            "scope": " ".join(details["scopes"]),
            "state": details["state"],
            "code_challenge": details["code_challenge"],
            "code_challenge_method": details["code_challenge_method"],
            "resource": details["resource"],
            "decision": "approve",
        },
    )
    assert decision.status_code == 200, decision.text
    redirect_to = decision.json()["redirect_to"]
    query = parse_qs(urlsplit(redirect_to).query)
    assert query["state"] == ["browser-state"]
    tokens = await exchange_code(client, client_id, query["code"][0], verifier)
    assert tokens.status_code == 200, tokens.text


async def test_duplicate_oauth_parameters_and_consent_fields(client):
    from urllib.parse import urlencode

    registration = await register_client(client)
    client_id = registration.json()["client_id"]
    _, challenge = pkce_pair()
    params = authorization_params(client_id, challenge=challenge)

    duplicate_query = urlencode(
        [
            ("response_type", "code"),
            ("client_id", client_id),
            ("client_id", client_id),
            ("redirect_uri", REDIRECT_URI),
            ("scope", "wealth:read"),
            ("state", "dup"),
            ("code_challenge", challenge),
            ("code_challenge_method", "S256"),
        ]
    )
    duplicate_authorize = await client.get(
        "/oauth/authorize?" + duplicate_query, follow_redirects=False
    )
    assert duplicate_authorize.status_code == 400
    assert duplicate_authorize.json()["error"] == "invalid_request"
    assert "Duplicate" in duplicate_authorize.json()["error_description"]

    duplicate_scope_query = urlencode(
        [
            ("response_type", "code"),
            ("client_id", client_id),
            ("redirect_uri", REDIRECT_URI),
            ("scope", "wealth:read"),
            ("scope", "wealth:write"),
            ("state", "dup"),
            ("code_challenge", challenge),
            ("code_challenge_method", "S256"),
        ]
    )
    duplicate_scope = await client.get(
        "/oauth/authorize?" + duplicate_scope_query, follow_redirects=False
    )
    assert duplicate_scope.status_code == 400
    assert duplicate_scope.json()["error"] == "invalid_request"

    await register_user(client)
    duplicate_consent = await client.get(
        "/api/v1/oauth/consent?" + duplicate_query
    )
    assert duplicate_consent.status_code == 400
    duplicate_consent_body = duplicate_consent.json()
    assert set(duplicate_consent_body) == {"error", "error_description"}
    assert duplicate_consent_body["error"] == "invalid_request"
    assert "Duplicate" in duplicate_consent_body["error_description"]

    valid_consent = await client.get("/api/v1/oauth/consent", params=params)
    assert valid_consent.status_code == 200
    fields = valid_consent.json()
    assert fields["response_type"] == "code"
    assert fields["code_challenge"] == challenge
    assert fields["code_challenge_method"] == "S256"

    duplicate_form = await client.post(
        "/oauth/token",
        content=(
            "grant_type=authorization_code&client_id=one&client_id=two"
            "&code=abc&redirect_uri=https%3A%2F%2Fagent.example%2Fcallback"
            "&code_verifier=" + "v" * 50
        ),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert duplicate_form.status_code == 400
    assert duplicate_form.json()["error"] == "invalid_request"
    assert "Duplicate" in duplicate_form.json()["error_description"]

    duplicate_json = await client.post(
        "/oauth/token",
        content=(
            "{\"grant_type\":\"authorization_code\",\"client_id\":\"one\","
            "\"client_id\":\"two\"}"
        ),
        headers={"Content-Type": "application/json"},
    )
    assert duplicate_json.status_code == 400
    assert duplicate_json.json()["error"] == "invalid_request"
    assert "Duplicate" in duplicate_json.json()["error_description"]

    duplicate_registration = await client.post(
        "/oauth/register",
        content=(
            "{\"client_name\":\"One\",\"client_name\":\"Two\","
            "\"redirect_uris\":[\"https://agent.example/callback\"]}"
        ),
        headers={"Content-Type": "application/json"},
    )
    assert duplicate_registration.status_code == 400
    assert duplicate_registration.json()["error"] == "invalid_client_metadata"
    assert "Duplicate" in duplicate_registration.json()["error_description"]


async def test_oauth_rate_limits_and_body_limit(client, monkeypatch):
    oauth_routes.oauth_register_limiter.clear_all()
    oauth_routes.oauth_token_limiter.clear_all()
    oauth_routes.oauth_consent_limiter.clear_all()
    monkeypatch.setattr(oauth_routes.settings, "oauth_register_max_requests", 2)
    for _ in range(2):
        ok = await register_client(client)
        assert ok.status_code == 201
    limited = await register_client(client)
    assert limited.status_code == 429
    assert "retry-after" in limited.headers
    assert limited.json()["error"] == "temporarily_unavailable"
    oauth_routes.oauth_register_limiter.clear_all()
    monkeypatch.setattr(oauth_routes.settings, "oauth_register_max_requests", 60)

    monkeypatch.setattr(oauth_routes.settings, "oauth_token_max_requests", 2)
    for _ in range(2):
        bad = await client.post(
            "/oauth/token",
            data={
                "grant_type": "authorization_code",
                "client_id": "wtc_missing",
                "code": "x",
                "redirect_uri": REDIRECT_URI,
                "code_verifier": "v" * 50,
            },
        )
        assert bad.status_code == 401
    token_limited = await client.post(
        "/oauth/token",
        data={"grant_type": "authorization_code", "client_id": "wtc_missing"},
    )
    assert token_limited.status_code == 429
    assert "retry-after" in token_limited.headers
    oauth_routes.oauth_token_limiter.clear_all()
    monkeypatch.setattr(oauth_routes.settings, "oauth_token_max_requests", 300)

    await register_user(client)
    registration = await register_client(client)
    client_id = registration.json()["client_id"]
    _, challenge = pkce_pair()
    params = authorization_params(client_id, challenge=challenge)
    monkeypatch.setattr(oauth_routes.settings, "oauth_consent_max_requests", 2)
    for _ in range(2):
        denied = await client.post(
            "/api/v1/oauth/consent",
            headers=csrf_headers(client),
            json={**params, "decision": "deny"},
        )
        assert denied.status_code == 200
    consent_limited = await client.post(
        "/api/v1/oauth/consent",
        headers=csrf_headers(client),
        json={**params, "decision": "deny"},
    )
    assert consent_limited.status_code == 429

    oversized = b"{\"client_name\":\"" + b"x" * 70000 + b"\"}"
    body_limited = await client.post(
        "/oauth/register",
        content=oversized,
        headers={"Content-Type": "application/json"},
    )
    assert body_limited.status_code == 413
    assert body_limited.json()["error"] == "invalid_request"
    assert "too large" in body_limited.json()["error_description"]


async def test_revoke_public_client_client_id_nuance(client):
    await register_user(client)
    registration = await register_client(client)
    client_id = registration.json()["client_id"]
    tokens = await obtain_tokens(client, client_id)

    missing_client = await client.post(
        "/oauth/revoke", data={"token": tokens["access_token"]}
    )
    assert missing_client.status_code == 200
    async with session_factory()() as fresh:
        row = await fresh.scalar(
            select(OAuthToken).where(
                OAuthToken.token_hash == hash_token(tokens["access_token"])
            )
        )
        assert row is not None
        assert row.revoked_at is not None
    refresh_after = await refresh_tokens(client, client_id, tokens["refresh_token"])
    assert refresh_after.status_code == 400


async def test_expired_oauth_records_are_purged_on_token_issue(client):
    await register_user(client)
    registration = await register_client(client)
    client_id = registration.json()["client_id"]
    expired_tokens = await obtain_tokens(client, client_id)
    expired_code, _ = await authorize_code(client, client_id)
    async with session_factory()() as fresh:
        token_rows = (
            (
                await fresh.execute(
                    select(OAuthToken).where(OAuthToken.client_id == client_id)
                )
            )
            .scalars()
            .all()
        )
        for row in token_rows:
            row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        code_row = await fresh.scalar(
            select(OAuthAuthCode).where(
                OAuthAuthCode.code_hash == hash_token(expired_code)
            )
        )
        assert code_row is not None
        code_row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        await fresh.commit()

    fresh_tokens = await obtain_tokens(client, client_id)
    async with session_factory()() as fresh:
        old_access = await fresh.scalar(
            select(OAuthToken).where(
                OAuthToken.token_hash == hash_token(expired_tokens["access_token"])
            )
        )
        old_refresh = await fresh.scalar(
            select(OAuthToken).where(
                OAuthToken.token_hash == hash_token(expired_tokens["refresh_token"])
            )
        )
        old_code = await fresh.scalar(
            select(OAuthAuthCode).where(
                OAuthAuthCode.code_hash == hash_token(expired_code)
            )
        )
        new_access = await fresh.scalar(
            select(OAuthToken).where(
                OAuthToken.token_hash == hash_token(fresh_tokens["access_token"])
            )
        )
    assert old_access is None
    assert old_refresh is None
    assert old_code is None
    assert new_access is not None


def test_mcp_auth_context_defaults_fail_closed():
    from mcp.server.mcpserver.exceptions import ToolError

    auth = default_auth_context()
    assert auth.mode == "deny"
    assert auth.scopes == frozenset()
    assert can_access_household(auth, 1) is False
    with pytest.raises(ToolError):
        resolve_household_id(auth, None)
    with pytest.raises(ToolError):
        require_read_scope()
    assert (
        required_scope_for_tool_name("unknown_tool", "wealth:read", "wealth:write")
        == "wealth:write"
    )
    assert required_scope_for_tool_name(None, "wealth:read", "wealth:write") == "wealth:write"


async def test_oauth_token_listing_fields_and_revoke_all_for_client(client, session):
    signup = await register_user(client, email="grants@example.com")
    first_client_id = (
        await register_client(client, client_name="Grants Agent One")
    ).json()["client_id"]
    second_client_id = (
        await register_client(client, client_name="Grants Agent Two")
    ).json()["client_id"]
    first_tokens = await obtain_tokens(client, first_client_id)
    second_tokens = await obtain_tokens(client, second_client_id)

    listed = await client.get("/api/v1/oauth/tokens")
    assert listed.status_code == 200
    entries = listed.json()
    assert entries
    for entry in entries:
        assert "token_hash" not in entry
        assert "token" not in entry
        assert entry["client_name"] in {"Grants Agent One", "Grants Agent Two"}
        assert entry["client_id"].startswith("wtc_")
        assert set(entry["scopes"]) == {"wealth:read", "wealth:write"}
        assert entry["kind"] in {"access", "refresh"}
        assert entry["created_at"]
        assert entry["expires_at"]
        assert "last_used_at" in entry
        assert "revoked_at" in entry
        assert isinstance(entry["revoked"], bool)
        assert isinstance(entry["expired"], bool)
        assert isinstance(entry["active"], bool)

    blocked = await client.delete(f"/api/v1/oauth/clients/{first_client_id}/tokens")
    assert blocked.status_code == 403
    revoked = await client.delete(
        f"/api/v1/oauth/clients/{first_client_id}/tokens",
        headers=csrf_headers(client),
    )
    assert revoked.status_code == 200
    assert revoked.json() == {
        "status": "ok",
        "revoked_grants": 1,
        "revoked_codes": 0,
    }

    refreshed = (await client.get("/api/v1/oauth/tokens")).json()
    first_rows = [row for row in refreshed if row["client_id"] == first_client_id]
    second_rows = [row for row in refreshed if row["client_id"] == second_client_id]
    assert first_rows and second_rows
    assert all(row["revoked"] is True and row["active"] is False for row in first_rows)
    assert any(row["active"] is True for row in second_rows)

    async with mcp_client_context() as mcp_client:
        denied = await mcp_client.post(
            "/mcp/",
            headers=mcp_headers(first_tokens["access_token"]),
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        )
        assert denied.status_code == 401
    refresh_denied = await refresh_tokens(
        client, first_client_id, first_tokens["refresh_token"]
    )
    assert refresh_denied.status_code == 400
    refresh_ok = await refresh_tokens(
        client, second_client_id, second_tokens["refresh_token"]
    )
    assert refresh_ok.status_code == 200, refresh_ok.text

    unknown = await client.delete(
        "/api/v1/oauth/clients/wtc_unknown/tokens", headers=csrf_headers(client)
    )
    assert unknown.status_code == 404

    async with session_factory()() as fresh:
        events = (
            await fresh.execute(
                select(ActivityEvent).where(
                    ActivityEvent.household_id == signup["user"]["household_id"],
                    ActivityEvent.action == "oauth.client_tokens_revoked",
                )
            )
        ).scalars().all()
    assert len(events) == 1
    assert events[0].actor == signup["user"]["email"]
    assert events[0].source == "web"
    assert "Grants Agent One" in events[0].summary


async def test_oauth_token_listing_seeded_revoked_and_expired_flags(client):
    await register_user(client, email="flags@example.com")
    client_id = (
        await register_client(client, client_name="Flags Agent")
    ).json()["client_id"]
    tokens = await obtain_tokens(client, client_id)
    now = datetime.now(UTC)
    async with session_factory()() as fresh:
        access = await fresh.scalar(
            select(OAuthToken).where(
                OAuthToken.token_hash == hash_token(tokens["access_token"])
            )
        )
        refresh = await fresh.scalar(
            select(OAuthToken).where(
                OAuthToken.token_hash == hash_token(tokens["refresh_token"])
            )
        )
        assert access is not None and refresh is not None
        access.expires_at = now - timedelta(seconds=1)
        refresh.revoked_at = now
        await fresh.commit()
        access_id = access.id
        refresh_id = refresh.id

    listed = await client.get("/api/v1/oauth/tokens")
    assert listed.status_code == 200
    by_id = {row["id"]: row for row in listed.json()}
    access_row = by_id[access_id]
    refresh_row = by_id[refresh_id]
    assert access_row["revoked"] is False
    assert access_row["expired"] is True
    assert access_row["active"] is False
    assert refresh_row["revoked"] is True
    assert refresh_row["expired"] is False
    assert refresh_row["active"] is False
    assert refresh_row["revoked_at"] is not None
    assert access_row["revoked_at"] is None


async def test_revoke_all_client_invalidates_pending_codes_and_isolates_users(client, session):
    signup = await register_user(client, email="pending-codes@example.com")
    client_id = (
        await register_client(client, client_name="Pending Code Agent")
    ).json()["client_id"]

    # A pending authorization code with no issued tokens yet.
    pending_code, pending_verifier = await authorize_code(
        client, client_id, scope="wealth:read"
    )

    # Another user/household with the same registered client has a token family and a pending
    # authorization code; revoking the first user's grants must not touch these.
    other_household = Household(name="Other household")
    session.add(other_household)
    await session.flush()
    other_user = User(
        household_id=other_household.id,
        email="other-pending@example.com",
        name="Other",
        password_hash=hash_password(PASSWORD),
    )
    session.add(other_user)
    await session.commit()
    async with session_factory()() as fresh:
        client_row = await fresh.get(OAuthClient, client_id)
        assert client_row is not None
        other_issued = await issue_token_pair(
            fresh,
            client=client_row,
            user_id=other_user.id,
            household_id=other_household.id,
            scopes=["wealth:read"],
            audience="http://test/mcp/",
            settings=Settings(),
        )
        await fresh.commit()
        other_token = await fresh.scalar(
            select(OAuthToken).where(
                OAuthToken.token_hash == hash_token(other_issued.access_token)
            )
        )
        assert other_token is not None
        other_token_id = other_token.id
    other_code = "wt_ac_other_pending_code"
    other_verifier = "o" * 43
    async with session_factory()() as fresh:
        fresh.add(
            OAuthAuthCode(
                code_hash=hash_token(other_code),
                family_id="other_pending_family",
                client_id=client_id,
                user_id=other_user.id,
                household_id=other_household.id,
                redirect_uri=REDIRECT_URI,
                scopes=["wealth:read"],
                audience="http://test/mcp/",
                code_challenge=pkce_s256(other_verifier),
                code_challenge_method="S256",
                expires_at=datetime.now(UTC) + timedelta(minutes=10),
            )
        )
        await fresh.commit()

    # No issued tokens for this user yet, only a pending code: endpoint succeeds and revokes it.
    revoked = await client.delete(
        f"/api/v1/oauth/clients/{client_id}/tokens",
        headers=csrf_headers(client),
    )
    assert revoked.status_code == 200, revoked.text
    assert revoked.json() == {
        "status": "ok",
        "revoked_grants": 0,
        "revoked_codes": 1,
    }

    # The pending code can no longer be exchanged.
    denied = await exchange_code(client, client_id, pending_code, pending_verifier)
    assert denied.status_code == 400, denied.text
    async with session_factory()() as fresh:
        used_code = await fresh.scalar(
            select(OAuthAuthCode).where(
                OAuthAuthCode.code_hash == hash_token(pending_code)
            )
        )
        other_code_row = await fresh.scalar(
            select(OAuthAuthCode).where(OAuthAuthCode.code_hash == hash_token(other_code))
        )
        other_token_row = await fresh.get(OAuthToken, other_token_id)
        assert used_code is not None and used_code.used_at is not None
        assert other_code_row is not None and other_code_row.used_at is None
        assert other_token_row is not None and other_token_row.revoked_at is None

    # The other household's pending code still exchanges normally under its own user.
    other_exchange = await exchange_code(client, client_id, other_code, other_verifier)
    assert other_exchange.status_code == 200, other_exchange.text
    async with session_factory()() as fresh:
        new_access = await fresh.scalar(
            select(OAuthToken).where(
                OAuthToken.token_hash == hash_token(other_exchange.json()["access_token"])
            )
        )
        assert new_access is not None
        assert new_access.user_id == other_user.id
        assert new_access.household_id == other_household.id

    # Nothing remains for the first user, so a repeat revoke is a 404 and the other user's
    # token/code state is still untouched.
    repeat = await client.delete(
        f"/api/v1/oauth/clients/{client_id}/tokens",
        headers=csrf_headers(client),
    )
    assert repeat.status_code == 404
    async with session_factory()() as fresh:
        other_token_row = await fresh.get(OAuthToken, other_token_id)
        assert other_token_row is not None and other_token_row.revoked_at is None
    assert signup["user"]["household_id"] != other_household.id


async def test_oauth_routes_return_404_when_mcp_disabled(client, monkeypatch):
    # Ensure OAuth routes respond normally while MCP is enabled.
    assert oauth_routes.settings.mcp_enabled is True
    assert (await client.get("/.well-known/oauth-protected-resource")).status_code == 200
    assert (await client.get("/.well-known/oauth-authorization-server")).status_code == 200
    assert (await client.get("/.well-known/openid-configuration")).status_code == 200

    registration = await register_client(client, client_name="Disable Test Agent")
    assert registration.status_code == 201, registration.text
    client_id = registration.json()["client_id"]
    verifier, challenge = pkce_pair()
    params = authorization_params(
        client_id, challenge=challenge, state="disable-state", scope="wealth:read"
    )

    await register_user(client, email="oauth-disabled@example.com")
    assert (await client.get("/oauth/authorize", params=params, follow_redirects=False)).status_code == 303
    assert (await client.get("/api/v1/oauth/consent", params=params)).status_code == 200

    consent_payload = {**params, "decision": "approve"}
    monkeypatch.setattr(oauth_routes.settings, "mcp_enabled", False)
    disabled_error = {"error": "not_found", "error_description": "MCP is disabled"}

    for path in (
        "/.well-known/oauth-protected-resource",
        "/.well-known/oauth-protected-resource/mcp",
        "/.well-known/oauth-protected-resource/mcp/",
        "/.well-known/oauth-authorization-server",
        "/.well-known/openid-configuration",
    ):
        resp = await client.get(path)
        assert resp.status_code == 404, f"{path}: {resp.status_code} {resp.text}"
        assert resp.json() == disabled_error
        assert "no-store" in resp.headers.get("cache-control", "")

    register_resp = await client.post(
        "/oauth/register",
        json={"client_name": "Should Fail", "redirect_uris": [REDIRECT_URI]},
    )
    assert register_resp.status_code == 404
    assert register_resp.json() == disabled_error

    authorize_resp = await client.get(
        "/oauth/authorize", params=params, follow_redirects=False
    )
    assert authorize_resp.status_code == 404
    assert authorize_resp.json() == disabled_error

    token_resp = await client.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "client_id": client_id,
            "code": "unused-code",
            "redirect_uri": REDIRECT_URI,
            "code_verifier": verifier,
        },
    )
    assert token_resp.status_code == 404
    assert token_resp.json() == disabled_error

    revoke_resp = await client.post("/oauth/revoke", data={"token": "unused-token"})
    assert revoke_resp.status_code == 404
    assert revoke_resp.json() == disabled_error

    consent_get_resp = await client.get("/api/v1/oauth/consent", params=params)
    assert consent_get_resp.status_code == 404
    assert consent_get_resp.json() == disabled_error

    consent_post_resp = await client.post(
        "/api/v1/oauth/consent",
        json=consent_payload,
        headers=csrf_headers(client),
    )
    assert consent_post_resp.status_code == 404
    assert consent_post_resp.json() == disabled_error

    # Token management remains accessible so users can inspect/revoke prior grants.
    tokens_resp = await client.get("/api/v1/oauth/tokens")
    assert tokens_resp.status_code == 200

    # Also verify unauthenticated consent requests return 404 (not 401/422) when disabled.
    client.cookies.clear()
    unauth_get = await client.get("/api/v1/oauth/consent")
    assert unauth_get.status_code == 404
    unauth_post = await client.post("/api/v1/oauth/consent", json={})
    assert unauth_post.status_code == 404


async def test_oauth_authorize_rate_limited(client, monkeypatch):
    oauth_routes.oauth_consent_limiter.clear_all()
    registration = await register_client(client)
    assert registration.status_code == 201
    client_id = registration.json()["client_id"]
    _, challenge = pkce_pair()
    params = authorization_params(client_id, challenge=challenge)

    monkeypatch.setattr(oauth_routes.settings, "oauth_consent_max_requests", 2)
    for _ in range(2):
        resp = await client.get("/oauth/authorize", params=params, follow_redirects=False)
        assert resp.status_code == 303
    limited = await client.get("/oauth/authorize", params=params, follow_redirects=False)
    assert limited.status_code == 429
    assert "retry-after" in limited.headers
    assert limited.json()["error"] == "temporarily_unavailable"


async def test_mcp_rejects_duplicate_authorization_headers():
    app = mcp_auth_app(
        lambda scope, receive, send: None,
        Settings(mcp_enabled=True, mcp_auth_token="secret-static-token"),
    )
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as http_client:
        response = await http_client.post(
            "/mcp/",
            headers=[
                ("Authorization", "Bearer secret-static-token"),
                ("Authorization", "Bearer other-token"),
            ],
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        )
    assert response.status_code == 401
    assert response.json() == {"detail": "Multiple Authorization headers are not allowed"}
    assert 'error="invalid_request"' in response.headers["www-authenticate"]
    assert response.headers["cache-control"] == "no-store"


async def test_mcp_list_transactions_caps_limit(session):
    from types import SimpleNamespace

    from wealthtracker.mcp.server import MAX_TRANSACTIONS_LIMIT, list_transactions

    household = Household(name="MCP Limit Household")
    session.add(household)
    await session.flush()
    now = datetime.now(UTC)
    session.add_all(
        [
            ActivityEvent(
                household_id=household.id,
                occurred_at=now - timedelta(seconds=idx),
                actor="tester",
                source="web",
                action="test.event",
                summary=f"event {idx}",
            )
            for idx in range(MAX_TRANSACTIONS_LIMIT + 15)
        ]
    )
    await session.commit()

    auth = default_auth_context()
    from wealthtracker.mcp.auth import MCPAuthContext

    read_auth = MCPAuthContext(
        mode="oauth",
        scopes=frozenset({auth.read_scope}),
        read_scope=auth.read_scope,
        write_scope=auth.write_scope,
        user_id=1,
        household_id=household.id,
        client_id="client-1",
    )
    ctx = SimpleNamespace(
        request_context=SimpleNamespace(
            request=SimpleNamespace(state=SimpleNamespace(mcp_auth=read_auth))
        )
    )
    capped = await list_transactions(ctx, limit=1000)
    assert len(capped) == MAX_TRANSACTIONS_LIMIT
    minimum = await list_transactions(ctx, limit=0)
    assert len(minimum) == 1


async def test_oauth_discovery_respects_forwarded_headers_unless_public_base_url_set(
    client, monkeypatch
):
    forwarded = {
        "X-Forwarded-Proto": "https",
        "X-Forwarded-Host": "ledger.home.arpa:8443",
    }

    monkeypatch.setattr(oauth_routes.settings, "public_base_url", "")
    asm = await client.get("/.well-known/oauth-authorization-server", headers=forwarded)
    assert asm.status_code == 200
    assert asm.json()["issuer"] == "https://ledger.home.arpa:8443"
    assert (
        asm.json()["authorization_endpoint"]
        == "https://ledger.home.arpa:8443/oauth/authorize"
    )
    prm = await client.get("/.well-known/oauth-protected-resource", headers=forwarded)
    assert prm.status_code == 200
    assert prm.json()["resource"] == "https://ledger.home.arpa:8443/mcp/"
    assert prm.json()["authorization_servers"] == ["https://ledger.home.arpa:8443"]

    monkeypatch.setattr(oauth_routes.settings, "public_base_url", "https://wealth.example.com")
    asm_pinned = await client.get("/.well-known/oauth-authorization-server", headers=forwarded)
    assert asm_pinned.status_code == 200
    assert asm_pinned.json()["issuer"] == "https://wealth.example.com"
    prm_pinned = await client.get("/.well-known/oauth-protected-resource", headers=forwarded)
    assert prm_pinned.status_code == 200
    assert prm_pinned.json()["authorization_servers"] == ["https://wealth.example.com"]

