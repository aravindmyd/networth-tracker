"""REST agent-token lifecycle, hashed bearer auth, scopes, tenant isolation and audit."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import httpx
from httpx import ASGITransport
from sqlalchemy import select

from wealthtracker.auth.tokens import hash_token
from wealthtracker.db import session_factory
from wealthtracker.main import app
from wealthtracker.models import ActivityEvent, AgentToken, Asset, Household
from wealthtracker.oauth import as_utc

PASSWORD = "WealthLedger#2026"


async def register(client: httpx.AsyncClient, email: str = "agents@example.com") -> dict:
    response = await client.post(
        "/api/v1/auth/register",
        json={
            "household_name": "Our household",
            "name": "Aravindh",
            "email": email,
            "password": PASSWORD,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def csrf(client: httpx.AsyncClient) -> dict[str, str]:
    token = client.cookies.get("wt_csrf")
    assert token
    return {"X-CSRF-Token": token}


def bearer_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def create_token(
    client: httpx.AsyncClient,
    payload: dict,
    *,
    expect: int = 200,
) -> dict:
    response = await client.post(
        "/api/v1/agent-tokens",
        json=payload,
        headers=csrf(client),
    )
    assert response.status_code == expect, response.text
    return response.json()


async def test_agent_token_lifecycle_hashes_secrets_and_audits(client, session):
    signup = await register(client)
    user = signup["user"]
    assert (await client.get("/api/v1/agent-tokens")).status_code == 200

    # Cookie management requires CSRF; invalid names/scopes are rejected.
    no_csrf = await client.post("/api/v1/agent-tokens", json={"name": "No CSRF"})
    assert no_csrf.status_code == 403
    for payload in (
        {"name": "   "},
        {"name": "x" * 121},
        {"name": "Bad\nname"},
        {"name": "Bad scope", "scopes": ["admin"]},
        {"name": "Mixed scope", "scopes": ["wealth:read", "wealth:admin"]},
        {"name": "Empty scopes", "scopes": []},
    ):
        rejected = await client.post(
            "/api/v1/agent-tokens", json=payload, headers=csrf(client)
        )
        assert rejected.status_code == 400, (payload, rejected.text)

    # Default scope is least-privilege read; name/scopes are trimmed and deduped.
    default_created = await create_token(client, {"name": "  Reader Agent  "})
    assert default_created["name"] == "Reader Agent"
    assert default_created["scopes"] == ["wealth:read"]
    assert default_created["revoked"] is False
    assert default_created["active"] is True
    assert default_created["last_used_at"] is None
    assert default_created["token_type"] == "Bearer"
    assert default_created["token"].startswith("wt_agent_")
    assert "token_hash" not in default_created

    created = await create_token(
        client,
        {
            "name": "  Full Agent  ",
            "scopes": [" wealth:read ", "wealth:read", "wealth:write"],
        },
    )
    assert created["name"] == "Full Agent"
    assert created["scopes"] == ["wealth:read", "wealth:write"]
    plaintext = created["token"]

    # Also accept a space-separated scope string/alias.
    string_scope = await create_token(client, {"name": "String", "scopes": " wealth:write  wealth:read "})
    assert string_scope["scopes"] == ["wealth:write", "wealth:read"]
    alias_scope = await create_token(client, {"name": "Alias", "scope": "wealth:read"})
    assert alias_scope["scopes"] == ["wealth:read"]

    # Only the SHA-256 hash is stored; plaintext never appears in the list or SQL rows.
    async with session_factory()() as fresh:
        row = await fresh.get(AgentToken, created["id"])
        assert row is not None
        assert row.household_id == user["household_id"]
        assert row.name == "Full Agent"
        assert row.scopes == "wealth:read wealth:write"
        assert row.token_hash == hash_token(plaintext)
        assert row.token_hash != plaintext
        assert len(row.token_hash) == 64
        assert row.revoked is False
        assert row.last_used_at is None

    listing = await client.get("/api/v1/agent-tokens")
    assert listing.status_code == 200
    entries = listing.json()
    assert {entry["id"] for entry in entries} >= {
        default_created["id"],
        created["id"],
        string_scope["id"],
        alias_scope["id"],
    }
    for entry in entries:
        assert "token" not in entry
        assert "token_hash" not in entry
        assert set(entry) >= {
            "id",
            "name",
            "scopes",
            "last_used_at",
            "revoked",
            "active",
        }
    assert plaintext not in listing.text

    async with session_factory()() as fresh:
        events = (
            await fresh.execute(
                select(ActivityEvent)
                .where(ActivityEvent.household_id == user["household_id"])
                .order_by(ActivityEvent.id)
            )
        ).scalars().all()
    created_events = [event for event in events if event.action == "agent.token_created"]
    assert len(created_events) >= 4
    assert all(event.source == "web" for event in created_events)
    assert all(event.actor == user["email"] for event in created_events)
    assert any("Full Agent" in event.summary for event in created_events)
    for event in created_events:
        blob = " ".join(
            [
                event.summary or "",
                json.dumps(event.before_json or {}),
                json.dumps(event.after_json or {}),
            ]
        )
        assert plaintext not in blob
        assert "wt_agent_" not in blob

    # Revocation is cookie + CSRF, household-scoped, idempotent and audited.
    blocked = await client.delete(f"/api/v1/agent-tokens/{created['id']}")
    assert blocked.status_code == 403
    revoked = await client.delete(
        f"/api/v1/agent-tokens/{created['id']}", headers=csrf(client)
    )
    assert revoked.status_code == 200
    assert revoked.json() == {"status": "ok"}
    again = await client.delete(
        f"/api/v1/agent-tokens/{created['id']}", headers=csrf(client)
    )
    assert again.status_code == 200
    listed_again = (await client.get("/api/v1/agent-tokens")).json()
    target = next(entry for entry in listed_again if entry["id"] == created["id"])
    assert target["revoked"] is True
    assert target["active"] is False
    async with session_factory()() as fresh:
        row = await fresh.get(AgentToken, created["id"])
        assert row is not None and row.revoked is True
        revoke_events = (
            await fresh.execute(
                select(ActivityEvent).where(
                    ActivityEvent.household_id == user["household_id"],
                    ActivityEvent.action == "agent.token_revoked",
                    ActivityEvent.entity_id == created["id"],
                )
            )
        ).scalars().all()
    assert len(revoke_events) == 1
    assert revoke_events[0].actor == user["email"]
    assert revoke_events[0].source == "web"
    assert plaintext not in revoke_events[0].summary


async def test_agent_token_bearer_auth_scopes_last_used_and_audit(client, session):
    signup = await register(client)
    user = signup["user"]
    read_token = await create_token(client, {"name": "Read Agent"})
    write_token = await create_token(
        client, {"name": "Write Agent", "scopes": ["wealth:write"]}
    )
    both_token = await create_token(
        client,
        {"name": "Both Agent", "scopes": ["wealth:read", "wealth:write"]},
    )

    transport = ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as bearer:
        read_headers = bearer_headers(read_token["token"])
        write_headers = bearer_headers(write_token["token"])
        both_headers = bearer_headers(both_token["token"])
        asset_payload = {
            "category": "gold",
            "name": "Bearer Gold",
            "invested_paise": 100000,
            "current_value_paise": 120000,
        }

        # Read token: safe methods work without cookies/CSRF; writes are forbidden by scope.
        ok_read = await bearer.get("/api/v1/networth", headers=read_headers)
        assert ok_read.status_code == 200, ok_read.text
        denied_write = await bearer.post(
            "/api/v1/assets", json=asset_payload, headers=read_headers
        )
        assert denied_write.status_code == 403
        assert "insufficient_scope" in denied_write.headers["www-authenticate"]
        assert "wealth:write" in denied_write.headers["www-authenticate"]

        # Write-only token cannot read, but can create in its own household without CSRF.
        denied_read = await bearer.get("/api/v1/networth", headers=write_headers)
        assert denied_read.status_code == 403
        assert "wealth:read" in denied_read.headers["www-authenticate"]
        created = await bearer.post(
            "/api/v1/assets", json=asset_payload, headers=write_headers
        )
        assert created.status_code == 200, created.text
        assert created.json()["id"] > 0

        # Read + write token can do both; writes ignore any client-supplied household id.
        ok_both = await bearer.get("/api/v1/networth", headers=both_headers)
        assert ok_both.status_code == 200
        assert ok_both.json()["assets_paise"] == 120000
        forged = await bearer.post(
            "/api/v1/assets",
            json={**asset_payload, "name": "Forged household", "household_id": 999999},
            headers=both_headers,
        )
        assert forged.status_code == 200, forged.text

        # Invalid/malformed/revoked tokens return 401.
        bad = await bearer.get(
            "/api/v1/networth", headers=bearer_headers("wt_agent_unknown")
        )
        assert bad.status_code == 401
        assert "invalid_token" in bad.headers["www-authenticate"]
        basic = await bearer.get(
            "/api/v1/networth", headers={"Authorization": "Basic abc"}
        )
        assert basic.status_code == 401
        blocked = await client.delete(
            f"/api/v1/agent-tokens/{write_token['id']}", headers=csrf(client)
        )
        assert blocked.status_code == 200
        revoked = await bearer.post(
            "/api/v1/assets", json=asset_payload, headers=write_headers
        )
        assert revoked.status_code == 401
        assert "invalid_token" in revoked.headers["www-authenticate"]

    async with session_factory()() as fresh:
        assets = (
            await fresh.execute(
                select(Asset).where(Asset.household_id == user["household_id"])
            )
        ).scalars().all()
        assert {asset.name for asset in assets} >= {"Bearer Gold", "Forged household"}
        assert all(asset.household_id == user["household_id"] for asset in assets)

        # last_used_at is recorded on successful bearer authentication.
        for token_id in (read_token["id"], write_token["id"], both_token["id"]):
            row = await fresh.get(AgentToken, token_id)
            assert row is not None
            assert row.last_used_at is not None

        events = (
            await fresh.execute(
                select(ActivityEvent).where(
                    ActivityEvent.household_id == user["household_id"]
                )
            )
        ).scalars().all()
        bearer_writes = [
            event
            for event in events
            if event.action == "asset.created" and event.actor == "Write Agent"
        ]
        assert bearer_writes
        assert bearer_writes[0].source == "agent"

    listed = (await client.get("/api/v1/agent-tokens")).json()
    used = next(entry for entry in listed if entry["id"] == read_token["id"])
    assert used["last_used_at"] is not None

    # Cookie session + CSRF still works unchanged, and a bearer header selects bearer auth
    # even when a session cookie is also present (so CSRF is not required for bearer calls).
    cookie_created = await client.post(
        "/api/v1/assets",
        json={"category": "cash", "name": "Cookie Cash", "invested_paise": 5000},
        headers=csrf(client),
    )
    assert cookie_created.status_code == 200
    mixed = await client.post(
        "/api/v1/assets",
        json={"category": "cash", "name": "Bearer With Cookie", "invested_paise": 6000},
        headers=bearer_headers(both_token["token"]),
    )
    assert mixed.status_code == 200, mixed.text


async def test_agent_token_household_isolation_and_cookie_only_management(client, session):
    signup = await register(client)
    user = signup["user"]
    main_token = await create_token(client, {"name": "Main Agent"})

    other_household = Household(name="Other household")
    session.add(other_household)
    await session.flush()
    other_asset = Asset(
        household_id=other_household.id,
        category="cash",
        name="Other cash",
        current_value_paise=4200,
        invested_paise=4200,
    )
    session.add(other_asset)
    other_raw = "wt_agent_other_household_secret"
    other_token = AgentToken(
        household_id=other_household.id,
        name="Other Agent",
        token_hash=hash_token(other_raw),
        scopes="wealth:read wealth:write",
        revoked=False,
    )
    session.add(other_token)
    await session.commit()
    await session.refresh(other_asset)
    await session.refresh(other_token)

    # Management stays cookie/session only: a valid bearer token cannot list tokens even if
    # it is the only credential presented.
    transport = ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as bearer:
        bearer_manage = await bearer.get(
            "/api/v1/agent-tokens", headers=bearer_headers(main_token["token"])
        )
        assert bearer_manage.status_code == 401
        other_assets = await bearer.get(
            "/api/v1/assets",
            params={"status": "all"},
            headers=bearer_headers(other_raw),
        )
        assert other_assets.status_code == 200
        assert [row["id"] for row in other_assets.json()] == [other_asset.id]
        cross_read = await bearer.get(
            f"/api/v1/assets/{other_asset.id}",
            headers=bearer_headers(main_token["token"]),
        )
        assert cross_read.status_code == 404

    # Listing via the main cookie only shows the main household's tokens.
    listed = (await client.get("/api/v1/agent-tokens")).json()
    assert {entry["id"] for entry in listed} == {main_token["id"]}
    cross_revoke = await client.delete(
        f"/api/v1/agent-tokens/{other_token.id}", headers=csrf(client)
    )
    assert cross_revoke.status_code == 404
    assert user["household_id"] != other_household.id

    # A bearer header with an invalid token must not fall back to a present session cookie.
    mixed = await client.get(
        "/api/v1/networth", headers=bearer_headers("wt_agent_invalid")
    )
    assert mixed.status_code == 401
    assert "invalid_token" in mixed.headers["www-authenticate"]

    # Inventory check: list has no cross-household token names.
    assert all(entry["name"] != "Other Agent" for entry in listed)


async def test_agent_token_last_used_not_updated_on_auth_or_scope_failures(client, session):
    await register(client)
    read_token = await create_token(client, {"name": "Read Only"})
    write_token = await create_token(client, {"name": "Write Only", "scopes": ["wealth:write"]})
    revoked_token = await create_token(client, {"name": "Soon Revoked"})

    sentinel = datetime(2020, 1, 2, 3, 4, 5, tzinfo=UTC)
    async with session_factory()() as fresh:
        for token_id in (read_token["id"], write_token["id"], revoked_token["id"]):
            row = await fresh.get(AgentToken, token_id)
            assert row is not None
            row.last_used_at = sentinel
        await fresh.commit()

    async def stored_last_used(token_id: int) -> datetime | None:
        async with session_factory()() as fresh:
            row = await fresh.get(AgentToken, token_id)
            assert row is not None
            return as_utc(row.last_used_at) if row.last_used_at is not None else None

    transport = ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as bearer:
        # 403 insufficient scope must not stamp last_used_at.
        denied_write = await bearer.post(
            "/api/v1/assets",
            json={"category": "cash", "name": "Denied", "invested_paise": 1000},
            headers=bearer_headers(read_token["token"]),
        )
        assert denied_write.status_code == 403
        assert await stored_last_used(read_token["id"]) == sentinel

        denied_read = await bearer.get(
            "/api/v1/networth",
            headers=bearer_headers(write_token["token"]),
        )
        assert denied_read.status_code == 403
        assert await stored_last_used(write_token["id"]) == sentinel

        # 401 invalid/malformed/oversized/wrong-prefix/revoked tokens must not stamp any row.
        for headers in (
            bearer_headers("wt_agent_unknown"),
            bearer_headers("not_an_agent_token"),
            bearer_headers("wt_agent_" + "a" * 600),
            {"Authorization": "Bearer"},
            {"Authorization": "Bearer "},
            {"Authorization": "Basic abc"},
        ):
            response = await bearer.get("/api/v1/networth", headers=headers)
            assert response.status_code == 401, (headers, response.text)
        assert await stored_last_used(read_token["id"]) == sentinel
        assert await stored_last_used(write_token["id"]) == sentinel
        assert await stored_last_used(revoked_token["id"]) == sentinel

        # Successful in-scope read and write calls each stamp their own token.
        ok_read = await bearer.get("/api/v1/networth", headers=bearer_headers(read_token["token"]))
        assert ok_read.status_code == 200
        read_used = await stored_last_used(read_token["id"])
        assert read_used is not None and read_used > sentinel
        assert await stored_last_used(write_token["id"]) == sentinel

        ok_write = await bearer.post(
            "/api/v1/assets",
            json={"category": "cash", "name": "Allowed", "invested_paise": 2000},
            headers=bearer_headers(write_token["token"]),
        )
        assert ok_write.status_code == 200
        write_used = await stored_last_used(write_token["id"])
        assert write_used is not None and write_used > sentinel

        # Revoked token remains rejected and keeps its last-used marker unchanged.
        revoked = await client.delete(
            f"/api/v1/agent-tokens/{revoked_token['id']}", headers=csrf(client)
        )
        assert revoked.status_code == 200
        after_revoke = await bearer.get(
            "/api/v1/networth", headers=bearer_headers(revoked_token["token"])
        )
        assert after_revoke.status_code == 401
        assert await stored_last_used(revoked_token["id"]) == sentinel


async def test_bearer_malformed_headers_and_cookie_only_endpoint_families(client, session):
    await register(client)
    token = await create_token(
        client,
        {"name": "Cookie Boundary", "scopes": ["wealth:read", "wealth:write"]},
    )
    headers = bearer_headers(token["token"])
    transport = ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as bearer:
        # Malformed headers are explicit invalid_request; bad token values are invalid_token.
        malformed_cases = [
            {"Authorization": "Bearer"},
            {"Authorization": "Bearer "},
            {"Authorization": "Basic abc"},
            {"Authorization": "Bearer  two  parts"},
            {"Authorization": "Bearer wt_agent_with space"},
        ]
        for case in malformed_cases:
            response = await bearer.get("/api/v1/networth", headers=case)
            assert response.status_code == 401, (case, response.text)
            assert 'error="invalid_request"' in response.headers["www-authenticate"]

        duplicate = await bearer.get(
            "/api/v1/networth",
            headers=[
                ("Authorization", "Bearer wt_agent_first"),
                ("Authorization", "Bearer wt_agent_second"),
            ],
        )
        assert duplicate.status_code == 401
        assert 'error="invalid_request"' in duplicate.headers["www-authenticate"]

        non_ascii = await bearer.get(
            "/api/v1/networth",
            headers={"Authorization": "Bearer tökén".encode("latin-1")},
        )
        assert non_ascii.status_code == 401
        assert 'error="invalid_token"' in non_ascii.headers["www-authenticate"]

        for bad in (
            "not_an_agent_token",
            "wt_at_" + "a" * 43,
            "wt_agent_" + "a" * 600,
        ):
            response = await bearer.get("/api/v1/networth", headers=bearer_headers(bad))
            assert response.status_code == 401, (bad, response.text)
            assert 'error="invalid_token"' in response.headers["www-authenticate"]

        # Cookie-only endpoint families reject a valid bearer token (no cookie fallback).
        consent_params = {
            "response_type": "code",
            "client_id": "wtc_missing",
            "redirect_uri": "https://agent.example/callback",
            "scope": "wealth:read",
            "code_challenge": "a" * 43,
            "code_challenge_method": "S256",
            "decision": "approve",
        }
        requests: list[tuple[str, str, dict | None]] = [
            ("GET", "/api/v1/auth/me", None),
            ("GET", "/api/v1/auth/sessions", None),
            ("POST", "/api/v1/auth/logout", None),
            ("POST", "/api/v1/auth/password", {
                "current_password": PASSWORD,
                "new_password": "AnotherStrong#2026",
            }),
            ("GET", "/api/v1/oauth/consent?client_id=wtc_missing", None),
            ("POST", "/api/v1/oauth/consent", consent_params),
            ("GET", "/api/v1/oauth/tokens", None),
            ("DELETE", "/api/v1/oauth/tokens/1", None),
            ("DELETE", "/api/v1/oauth/clients/wtc_missing/tokens", None),
            ("GET", "/api/v1/agent-tokens", None),
            ("POST", "/api/v1/agent-tokens", {"name": "Nope"}),
            ("DELETE", "/api/v1/agent-tokens/1", None),
            ("GET", "/api/v1/export", None),
            ("GET", "/api/v1/export/assets.csv", None),
            ("GET", "/api/v1/import/assets/template.csv", None),
            ("POST", "/api/v1/import?mode=merge", {
                "format": "wealthtracker.export",
                "version": 1,
                "household": {"name": "Blocked"},
            }),
        ]
        for method, path, body in requests:
            response = await bearer.request(
                method,
                path,
                headers=headers,
                json=body,
            )
            assert response.status_code == 401, (method, path, response.status_code, response.text)

        # A present cookie must not make a bearer request succeed on cookie-only routes.
        for method, path, body in requests[:4] + requests[6:7] + requests[9:14]:
            response = await client.request(
                method,
                path,
                headers=headers,
                json=body,
            )
            assert response.status_code == 401, (method, path, response.status_code, response.text)

    # Normal cookie + CSRF management still works after rejection checks.
    assert (await client.get("/api/v1/agent-tokens")).status_code == 200


async def test_agent_token_default_expiry_and_expired_token_rejection(client):
    await register(client)
    before = datetime.now(UTC)
    created = await create_token(client, {"name": "Expiring Agent"})
    after = datetime.now(UTC)

    assert created["expires_at"] is not None
    expires_at = datetime.fromisoformat(created["expires_at"].replace("Z", "+00:00"))
    assert before + timedelta(days=89) < expires_at < after + timedelta(days=91)
    assert created["active"] is True

    # Valid before expiry.
    transport = ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as bearer:
        ok = await bearer.get("/api/v1/networth", headers=bearer_headers(created["token"]))
        assert ok.status_code == 200, ok.text

    # Force expiry and reset last_used_at to a sentinel to prove rejected attempts don't touch it.
    sentinel = datetime(2020, 1, 2, 3, 4, 5, tzinfo=UTC)
    async with session_factory()() as fresh:
        row = await fresh.get(AgentToken, created["id"])
        assert row is not None
        row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        row.last_used_at = sentinel
        await fresh.commit()

    # Listing marks the expired token as inactive without marking it revoked.
    listed = (await client.get("/api/v1/agent-tokens")).json()
    entry = next(item for item in listed if item["id"] == created["id"])
    assert entry["revoked"] is False
    assert entry["active"] is False

    # Bearer auth rejects the expired token and leaves last_used_at untouched.
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as bearer:
        expired = await bearer.get(
            "/api/v1/networth", headers=bearer_headers(created["token"])
        )
        assert expired.status_code == 401
        assert "invalid_token" in expired.headers["www-authenticate"]

    async with session_factory()() as fresh:
        row = await fresh.get(AgentToken, created["id"])
        assert row is not None
        assert row.last_used_at is not None
        assert as_utc(row.last_used_at) == sentinel


async def test_password_change_revokes_household_agent_tokens_only(client, session):
    await register(client, email="owner-change@example.com")
    token_a = await create_token(client, {"name": "Token A"})
    token_b = await create_token(client, {"name": "Token B", "scopes": ["wealth:write"]})

    # Another household's agent token must remain unaffected.
    other_household = Household(name="Other household")
    session.add(other_household)
    await session.flush()
    other_raw = "wt_agent_other_household_keep"
    other_token = AgentToken(
        household_id=other_household.id,
        name="Other Agent",
        token_hash=hash_token(other_raw),
        scopes="wealth:read",
        revoked=False,
    )
    session.add(other_token)
    await session.commit()

    transport = ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as bearer:
        assert (
            await bearer.get("/api/v1/networth", headers=bearer_headers(token_a["token"]))
        ).status_code == 200

    changed = await client.post(
        "/api/v1/auth/password",
        json={"current_password": PASSWORD, "new_password": "NewWealthLedger#2026"},
        headers=csrf(client),
    )
    assert changed.status_code == 200, changed.text

    async with session_factory()() as fresh:
        row_a = await fresh.get(AgentToken, token_a["id"])
        row_b = await fresh.get(AgentToken, token_b["id"])
        row_other = await fresh.get(AgentToken, other_token.id)
        assert row_a is not None and row_a.revoked is True
        assert row_b is not None and row_b.revoked is True
        assert row_other is not None and row_other.revoked is False

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as bearer:
        assert (
            await bearer.get("/api/v1/networth", headers=bearer_headers(token_a["token"]))
        ).status_code == 401
        assert (
            await bearer.get("/api/v1/networth", headers=bearer_headers(other_raw))
        ).status_code == 200


