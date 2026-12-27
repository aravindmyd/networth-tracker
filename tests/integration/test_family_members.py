"""Family member invites, role enforcement, tenant boundaries and session revocation."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import httpx
from httpx import ASGITransport
from pydantic import SecretStr
from sqlalchemy import select

from wealthtracker.api.routes import account as account_routes
from wealthtracker.api.routes import auth as auth_routes
from wealthtracker.auth.passwords import hash_password
from wealthtracker.auth.rate_limit import invite_accept_limiter
from wealthtracker.auth.tokens import hash_token
from wealthtracker.config import Settings
from wealthtracker.db import session_factory
from wealthtracker.main import app
from wealthtracker.models import (
    ActivityEvent,
    Household,
    HouseholdInvite,
    OAuthClient,
    OAuthToken,
    User,
    UserSession,
)
from wealthtracker.oauth import issue_token_pair, validate_access_token
from wealthtracker.services import invites as invites_service
from wealthtracker.services.email import EmailResult

PASSWORD = "WealthLedger#2026"
MEMBER_PASSWORD = "LedgerVault#2026"
INVALID_DETAIL = "This invite link is invalid or has expired."


def csrf(client: httpx.AsyncClient) -> dict[str, str]:
    token = client.cookies.get("wt_csrf")
    assert token
    return {"X-CSRF-Token": token}


async def register_owner(client: httpx.AsyncClient, email: str = "owner@example.com") -> dict:
    response = await client.post(
        "/api/v1/auth/register",
        json={
            "household_name": "Our household",
            "name": "Owner One",
            "email": email,
            "password": PASSWORD,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


async def new_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def invite(
    client: httpx.AsyncClient,
    email: str = "member@example.com",
    role: str | None = None,
) -> dict:
    payload: dict[str, object] = {"email": email}
    if role is not None:
        payload["role"] = role
    response = await client.post(
        "/api/v1/household/invites", json=payload, headers=csrf(client)
    )
    assert response.status_code == 200, response.text
    return response.json()


def token_from_path(path: str) -> str:
    return parse_qs(urlsplit(path).query)["token"][0]


async def accept_invite(
    client: httpx.AsyncClient,
    token: str,
    *,
    name: str = "Family Member",
    password: str = MEMBER_PASSWORD,
) -> httpx.Response:
    return await client.post(
        "/api/v1/auth/accept-invite",
        json={"token": token, "name": name, "password": password},
    )


async def accept_member(
    owner: httpx.AsyncClient,
    *,
    email: str = "member@example.com",
    role: str | None = None,
    password: str = MEMBER_PASSWORD,
) -> tuple[httpx.AsyncClient, dict, dict]:
    created = await invite(owner, email=email, role=role)
    token = token_from_path(created["accept_path"])
    member = await new_client()
    accepted = await accept_invite(member, token, password=password)
    assert accepted.status_code == 200, accepted.text
    return member, created, accepted.json()


async def create_other_owner(email: str = "other@example.com") -> tuple[int, int]:
    async with session_factory()() as session:
        household = Household(name="Other household")
        session.add(household)
        await session.flush()
        user = User(
            household_id=household.id,
            email=email,
            name="Other Owner",
            password_hash=hash_password(PASSWORD),
            role="owner",
            active=True,
        )
        session.add(user)
        await session.commit()
        return household.id, user.id


async def login(client: httpx.AsyncClient, email: str, password: str) -> httpx.Response:
    return await client.post(
        "/api/v1/auth/login", json={"email": email, "password": password}
    )


async def test_owner_creates_invite_returns_one_time_path_and_stores_only_hash(
    client, caplog
):
    signup = await register_owner(client)
    owner = signup["user"]
    caplog.set_level(logging.INFO)

    response = await client.post(
        "/api/v1/household/invites",
        json={"email": "  Member@Example.COM  "},
        headers=csrf(client),
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["email"] == "member@example.com"
    assert data["role"] == "member"
    assert data["status"] == "pending"
    assert data["invited_by_user_id"] == owner["id"]
    assert data["accepted_at"] is None and data["revoked_at"] is None
    assert data["accept_path"].startswith("/accept-invite?token=")
    assert data["accept_url"] == data["accept_path"]
    assert data["email_status"] == "skipped"
    assert data["email_detail"] == "not_configured"
    raw_token = token_from_path(data["accept_path"])
    assert len(raw_token) >= 32
    assert raw_token not in caplog.text

    async with session_factory()() as fresh:
        row = await fresh.scalar(select(HouseholdInvite))
        assert row is not None
        assert row.household_id == owner["household_id"]
        assert row.email == "member@example.com"
        assert row.role == "member"
        assert row.token_hash == hash_token(raw_token)
        assert row.token_hash != raw_token
        assert row.accepted_at is None and row.revoked_at is None
        ttl = row.expires_at.replace(tzinfo=UTC) - row.created_at.replace(tzinfo=UTC)
        assert timedelta(hours=167) < ttl <= timedelta(hours=169)
        events = (
            await fresh.execute(
                select(ActivityEvent).where(ActivityEvent.action.like("invite.%"))
            )
        ).scalars().all()
    assert len(events) == 1
    event = events[0]
    assert event.action == "invite.created"
    assert event.actor == "owner@example.com"
    assert event.source == "web"
    assert event.after_json == {
        "email_status": "skipped",
        "role": "member",
        "email_detail": "not_configured",
    }
    assert raw_token not in str(event.after_json)
    assert raw_token not in event.summary

    pending = await client.get("/api/v1/household/invites")
    assert pending.status_code == 200
    assert [entry["id"] for entry in pending.json()] == [data["id"]]
    assert pending.json()[0]["email"] == "member@example.com"
    assert raw_token not in pending.text


async def test_invite_email_sent_failed_and_unconfigured_are_graceful(
    client, monkeypatch
):
    await register_owner(client)
    monkeypatch.setattr(account_routes.settings, "email_api_key", SecretStr("re_test"))
    monkeypatch.setattr(
        account_routes.settings, "email_from", "Wealth Tracker <invite@example.com>"
    )
    monkeypatch.setattr(account_routes.settings, "email_api_url", "https://mail.test/emails")
    monkeypatch.setattr(
        account_routes.settings, "public_base_url", "https://wealth.example.test"
    )
    sent: list[dict[str, object]] = []

    async def fake_send(settings, *, to, link, ttl_hours, role, household_name, transport=None):
        sent.append(
            {
                "to": to,
                "link": link,
                "ttl_hours": ttl_hours,
                "role": role,
                "household": household_name,
            }
        )
        return EmailResult("sent")

    monkeypatch.setattr(invites_service, "send_invite_email", fake_send)
    created = await invite(client, email="invitee@example.com", role="owner")
    assert created["email_status"] == "sent"
    assert created["accept_url"].startswith("https://wealth.example.test/accept-invite?token=")
    assert created["accept_path"] == created["accept_url"].replace(
        "https://wealth.example.test", ""
    )
    assert len(sent) == 1
    assert sent[0]["to"] == "invitee@example.com"
    assert sent[0]["link"] == created["accept_url"]
    assert sent[0]["role"] == "owner"
    assert sent[0]["household"] == "Our household"

    async def failing_send(*args, **kwargs):
        raise RuntimeError("smtp down")

    monkeypatch.setattr(invites_service, "send_invite_email", failing_send)
    failed = await invite(client, email="failed@example.com")
    assert failed["email_status"] == "failed"
    assert failed["email_detail"] == "RuntimeError"
    assert "accept_path" in failed and token_from_path(failed["accept_path"])
    async with session_factory()() as fresh:
        event = await fresh.scalar(
            select(ActivityEvent)
            .where(ActivityEvent.action == "invite.created")
            .order_by(ActivityEvent.id.desc())
        )
        assert event is not None
        assert event.after_json == {
            "email_status": "failed",
            "role": "member",
            "email_error": "RuntimeError",
        }
        assert token_from_path(failed["accept_path"]) not in str(event.after_json)

    # Unconfigured email skips without making an HTTP call.
    monkeypatch.setattr(account_routes.settings, "email_api_key", SecretStr(""))
    skipped = await invite(client, email="skipped@example.com")
    assert skipped["email_status"] == "skipped"
    assert skipped["email_detail"] == "not_configured"
    assert token_from_path(skipped["accept_path"])


async def test_accept_invite_creates_separate_member_auto_login_and_single_use(client):
    await register_owner(client)
    created_asset = await client.post(
        "/api/v1/assets",
        json={"category": "cash", "name": "Shared cash", "invested_paise": 5000},
        headers=csrf(client),
    )
    assert created_asset.status_code == 200, created_asset.text
    created = await invite(client, email="member@example.com", role="member")
    token = token_from_path(created["accept_path"])

    member = await new_client()
    try:
        # Weak password does not consume the invite; validation errors avoid echoing secrets.
        weak = await accept_invite(member, token, password="password1234")
        assert weak.status_code == 400
        assert "stronger" in weak.json()["detail"]
        short = await accept_invite(member, token, password="Weak#1")
        assert short.status_code == 422
        assert "Weak#1" not in short.text
        assert token not in short.text

        accepted = await accept_invite(member, token, name="  Family Member  ")
        assert accepted.status_code == 200, accepted.text
        payload = accepted.json()
        assert payload["user"]["email"] == "member@example.com"
        assert payload["user"]["name"] == "Family Member"
        assert payload["user"]["role"] == "member"
        assert payload["user"]["household_id"] == (await client.get("/api/v1/auth/me")).json()[
            "user"
        ]["household_id"]
        assert payload["csrf_token"]
        set_cookies = accepted.headers.get_list("set-cookie")
        assert any(cookie.startswith("wt_session=") and "HttpOnly" in cookie for cookie in set_cookies)
        assert any(cookie.startswith("wt_csrf=") for cookie in set_cookies)
        assert (await member.get("/api/v1/auth/me")).json()["user"]["role"] == "member"

        # Separate user, same household ledger.
        assets = await member.get("/api/v1/assets")
        assert assets.status_code == 200
        assert [row["name"] for row in assets.json()] == ["Shared cash"]
        member_asset = await member.post(
            "/api/v1/assets",
            json={"category": "cash", "name": "Member cash", "invested_paise": 7000},
            headers=csrf(member),
        )
        assert member_asset.status_code == 200, member_asset.text
        owner_assets = await client.get("/api/v1/assets")
        assert {row["name"] for row in owner_assets.json()} == {"Shared cash", "Member cash"}

        # Read-only endpoints remain available to members.
        for path in (
            "/api/v1/household",
            "/api/v1/owners",
            "/api/v1/views",
            "/api/v1/metal-rates/latest",
            "/api/v1/import/assets/template.csv",
            "/api/v1/auth/sessions",
        ):
            response = await member.get(path)
            assert response.status_code in {200, 404}, (path, response.status_code, response.text)
        assert (await member.get("/api/v1/household")).status_code == 200
        assert (await member.get("/api/v1/owners")).status_code == 200
        assert (await member.get("/api/v1/views")).status_code == 200

        # Admin routes are forbidden for members (cookie + CSRF).
        forbidden_requests = [
            ("PATCH", "/api/v1/household", {"name": "Renamed"}),
            ("POST", "/api/v1/owners", {"name": "New Owner"}),
            ("PATCH", "/api/v1/owners/1", {"name": "Renamed"}),
            ("POST", "/api/v1/views", {"name": "Member view", "members": ["Owner One"]}),
            ("PATCH", "/api/v1/views/1", {"name": "Renamed"}),
            ("DELETE", "/api/v1/views/1", None),
            ("PUT", "/api/v1/metal-rates/override", {"gold24k_per_gram": "7000"}),
            ("POST", "/api/v1/metal-rates/refresh", None),
            ("GET", "/api/v1/agent-tokens", None),
            ("POST", "/api/v1/agent-tokens", {"name": "Nope"}),
            ("DELETE", "/api/v1/agent-tokens/1", None),
            ("GET", "/api/v1/export", None),
            ("GET", "/api/v1/export/assets.csv", None),
            ("POST", "/api/v1/import?mode=merge", {"format": "wealthtracker.export", "version": 1}),
            ("GET", "/api/v1/household/users", None),
            ("POST", "/api/v1/household/invites", {"email": "x@example.com"}),
            ("GET", "/api/v1/household/invites", None),
            ("DELETE", "/api/v1/household/invites/1", None),
            ("POST", "/api/v1/household/users/1/revoke-sessions", None),
        ]
        for method, path, body in forbidden_requests:
            response = await member.request(
                method, path, json=body, headers=csrf(member)
            )
            assert response.status_code == 403, (method, path, response.status_code, response.text)

        # Member can self-serve password/session operations.
        sessions = await member.get("/api/v1/auth/sessions")
        assert sessions.status_code == 200 and any(row["current"] for row in sessions.json())

        # Invite is single-use and persisted as accepted.
        reuse = await new_client()
        try:
            reused = await accept_invite(reuse, token, password="AnotherStrong#2026")
            assert reused.status_code == 400
            assert reused.json()["detail"] == INVALID_DETAIL
        finally:
            await reuse.aclose()
        assert (await client.get("/api/v1/household/invites")).json() == []
        async with session_factory()() as fresh:
            row = await fresh.scalar(select(HouseholdInvite))
            assert row is not None
            assert row.accepted_at is not None and row.accepted_user_id is not None
            events = (
                await fresh.execute(
                    select(ActivityEvent).where(ActivityEvent.action == "invite.accepted")
                )
            ).scalars().all()
        assert len(events) == 1
        assert events[0].actor == "member@example.com"
        assert token not in str(events[0].after_json)
        assert "FamilyMember#2026" not in str(events[0].after_json)

        # Member can also log in independently with their own credentials.
        login_client = await new_client()
        try:
            logged_in = await login(login_client, "member@example.com", MEMBER_PASSWORD)
            assert logged_in.status_code == 200, logged_in.text
            assert logged_in.json()["user"]["role"] == "member"
        finally:
            await login_client.aclose()
    finally:
        await member.aclose()


async def test_expired_revoked_invalid_duplicate_and_race_handling(client):
    await register_owner(client)

    # Duplicate pending invite, existing users and validation errors.
    first = await invite(client, email="dup@example.com")
    duplicate = await client.post(
        "/api/v1/household/invites",
        json={"email": "DUP@example.com"},
        headers=csrf(client),
    )
    assert duplicate.status_code == 409
    existing = await client.post(
        "/api/v1/household/invites",
        json={"email": "owner@example.com"},
        headers=csrf(client),
    )
    assert existing.status_code == 409
    invalid_email = await client.post(
        "/api/v1/household/invites",
        json={"email": "not-an-email"},
        headers=csrf(client),
    )
    assert invalid_email.status_code == 400
    invalid_role = await client.post(
        "/api/v1/household/invites",
        json={"email": "role@example.com", "role": "admin"},
        headers=csrf(client),
    )
    assert invalid_role.status_code == 422

    # Revoked invite cannot be accepted; revocation is household-scoped and idempotent.
    member = await new_client()
    try:
        no_csrf = await client.delete(f"/api/v1/household/invites/{first['id']}")
        assert no_csrf.status_code == 403
        revoked = await client.delete(
            f"/api/v1/household/invites/{first['id']}", headers=csrf(client)
        )
        assert revoked.status_code == 200
        again = await client.delete(
            f"/api/v1/household/invites/{first['id']}", headers=csrf(client)
        )
        assert again.status_code == 200
        assert (await client.get("/api/v1/household/invites")).json() == []
        token = token_from_path(first["accept_path"])
        invalid = await accept_invite(member, token)
        assert invalid.status_code == 400
        assert invalid.json()["detail"] == INVALID_DETAIL
    finally:
        await member.aclose()

    # Expired invites cannot be accepted (and disappear from pending list).
    expiring = await invite(client, email="expired@example.com")
    async with session_factory()() as fresh:
        row = await fresh.scalar(
            select(HouseholdInvite).where(
                HouseholdInvite.token_hash
                == hash_token(token_from_path(expiring["accept_path"]))
            )
        )
        assert row is not None
        row.expires_at = datetime.now(UTC) - timedelta(minutes=1)
        await fresh.commit()
    member = await new_client()
    try:
        expired = await accept_invite(member, token_from_path(expiring["accept_path"]))
        assert expired.status_code == 400
        assert expired.json()["detail"] == INVALID_DETAIL
        unknown = await accept_invite(member, "not-a-real-token")
        assert unknown.status_code == 400
        assert unknown.json()["detail"] == INVALID_DETAIL
    finally:
        await member.aclose()
    assert (await client.get("/api/v1/household/invites")).json() == []

    # Existing account created after invite: accept returns 409 and does not consume it.
    race_invite = await invite(client, email="race@example.com")
    async with session_factory()() as fresh:
        household = Household(name="Racing household")
        fresh.add(household)
        await fresh.flush()
        fresh.add(
            User(
                household_id=household.id,
                email="race@example.com",
                name="Race User",
                password_hash=hash_password(PASSWORD),
                role="owner",
                active=True,
            )
        )
        await fresh.commit()
    member = await new_client()
    try:
        conflict = await accept_invite(member, token_from_path(race_invite["accept_path"]))
        assert conflict.status_code == 409
        assert "already exists" in conflict.json()["detail"]
    finally:
        await member.aclose()
    pending = (await client.get("/api/v1/household/invites")).json()
    assert [entry["id"] for entry in pending] == [race_invite["id"]]
    # Revoking an accepted invite is rejected; cross-household access is 404.
    accepted_invite = await invite(client, email="accepted@example.com")
    accepted_client = await new_client()
    try:
        accepted = await accept_invite(
            accepted_client, token_from_path(accepted_invite["accept_path"])
        )
        assert accepted.status_code == 200, accepted.text
    finally:
        await accepted_client.aclose()
    revoked_accepted = await client.delete(
        f"/api/v1/household/invites/{accepted_invite['id']}", headers=csrf(client)
    )
    assert revoked_accepted.status_code == 400

    _other_household_id, _other_user_id = await create_other_owner("other@example.com")
    other_client = await new_client()
    try:
        logged = await login(other_client, "other@example.com", PASSWORD)
        assert logged.status_code == 200, logged.text
        other_pending = await other_client.get("/api/v1/household/invites")
        assert other_pending.status_code == 200
        assert other_pending.json() == []
        cross = await other_client.delete(
            f"/api/v1/household/invites/{race_invite['id']}", headers=csrf(other_client)
        )
        assert cross.status_code == 404
    finally:
        await other_client.aclose()


async def test_invite_accept_origin_checked_csrf_exempt_and_rate_limited(
    client, monkeypatch
):
    await register_owner(client)
    invite_payload = {"email": "limited@example.com"}
    no_csrf = await client.post("/api/v1/household/invites", json=invite_payload)
    assert no_csrf.status_code == 403
    evil_create = await client.post(
        "/api/v1/household/invites",
        json=invite_payload,
        headers={**csrf(client), "Origin": "https://evil.example"},
    )
    assert evil_create.status_code == 403
    created = await invite(client, email="limited@example.com")
    token = token_from_path(created["accept_path"])

    member = await new_client()
    try:
        # Accept endpoint is Origin-checked but CSRF-token exempt even with a cookie present.
        malicious = await member.post(
            "/api/v1/auth/accept-invite",
            json={"token": "whatever", "name": "Person", "password": MEMBER_PASSWORD},
            headers={"Origin": "https://evil.example"},
        )
        assert malicious.status_code == 403
        same_origin = await member.post(
            "/api/v1/auth/accept-invite",
            json={"token": "whatever", "name": "Person", "password": MEMBER_PASSWORD},
            headers={"Origin": "http://test"},
        )
        assert same_origin.status_code == 400
        assert same_origin.json()["detail"] == INVALID_DETAIL

        monkeypatch.setattr(auth_routes.settings, "invite_accept_max_attempts", 2)
        invite_accept_limiter.clear_all()
        for _ in range(2):
            response = await accept_invite(member, "wrong-token")
            assert response.status_code == 400
        blocked = await accept_invite(member, token)
        assert blocked.status_code == 429
        assert "retry-after" in blocked.headers
        assert "Too many invite attempts" in blocked.json()["detail"]
        invite_accept_limiter.clear_all()
        ok = await accept_invite(member, token)
        assert ok.status_code == 200, ok.text
    finally:
        await member.aclose()


async def test_member_admin_last_owner_protection_deactivation_and_session_revocation(
    client,
):
    signup = await register_owner(client)
    owner_id = signup["user"]["id"]
    member, created, accepted = await accept_member(
        client, email="member@example.com", role="member"
    )
    member_id = accepted["user"]["id"]
    try:
        # Owner can list household users; member cannot.
        users = await client.get("/api/v1/household/users")
        assert users.status_code == 200
        listed = users.json()
        assert {row["id"] for row in listed} == {owner_id, member_id}
        member_row = next(row for row in listed if row["id"] == member_id)
        assert member_row["email"] == "member@example.com"
        assert member_row["role"] == "member"
        assert member_row["active"] is True
        assert member_row["last_login_at"] is not None
        assert (await member.get("/api/v1/household/users")).status_code == 403

        # Last active owner cannot be demoted or deactivated.
        demote_self = await client.patch(
            f"/api/v1/household/users/{owner_id}",
            json={"role": "member"},
            headers=csrf(client),
        )
        assert demote_self.status_code == 400
        assert "At least one active owner" in demote_self.json()["detail"]
        deactivate_self = await client.patch(
            f"/api/v1/household/users/{owner_id}",
            json={"active": False},
            headers=csrf(client),
        )
        assert deactivate_self.status_code == 400

        # Promote/demote member; audit role change.
        promoted = await client.patch(
            f"/api/v1/household/users/{member_id}",
            json={"role": "owner"},
            headers=csrf(client),
        )
        assert promoted.status_code == 200
        assert promoted.json()["role"] == "owner"
        # Second owner now exists: existing owner can be demoted (no-op guard passes);
        # promote member back to owner and demote original member to member.
        demoted = await client.patch(
            f"/api/v1/household/users/{member_id}",
            json={"role": "member"},
            headers=csrf(client),
        )
        assert demoted.status_code == 200
        assert demoted.json()["role"] == "member"

        # Give the member an OAuth grant so deactivation revokes sessions + tokens.
        async with session_factory()() as fresh:
            oauth_client = OAuthClient(
                client_id="wtc_family_member_test",
                client_name="Family Agent",
                redirect_uris=["https://agent.example/callback"],
                grant_types=["authorization_code", "refresh_token"],
                scopes=["wealth:read"],
                token_endpoint_auth_method="none",
                created_at=datetime.now(UTC),
            )
            fresh.add(oauth_client)
            await fresh.flush()
            issued = await issue_token_pair(
                fresh,
                client=oauth_client,
                user_id=member_id,
                household_id=accepted["user"]["household_id"],
                scopes=["wealth:read"],
                audience="http://test/mcp/",
                settings=Settings(_env_file=None),
            )
            await fresh.commit()
        async with session_factory()() as fresh:
            assert (
                await validate_access_token(fresh, issued.access_token, "http://test/mcp/")
                is not None
            )
        assert (await member.get("/api/v1/auth/me")).status_code == 200

        deactivated = await client.patch(
            f"/api/v1/household/users/{member_id}",
            json={"active": False},
            headers=csrf(client),
        )
        assert deactivated.status_code == 200, deactivated.text
        assert deactivated.json()["active"] is False
        assert (await member.get("/api/v1/auth/me")).status_code == 401
        assert (await member.get("/api/v1/assets")).status_code == 401
        blocked_login = await new_client()
        try:
            assert (
                await login(blocked_login, "member@example.com", MEMBER_PASSWORD)
            ).status_code == 401
        finally:
            await blocked_login.aclose()
        async with session_factory()() as fresh:
            assert (
                await validate_access_token(fresh, issued.access_token, "http://test/mcp/")
                is None
            )
            tokens = (
                await fresh.execute(
                    select(OAuthToken).where(OAuthToken.user_id == member_id)
                )
            ).scalars().all()
            assert tokens and all(row.revoked_at is not None for row in tokens)
            sessions = (
                await fresh.execute(
                    select(UserSession).where(UserSession.user_id == member_id)
                )
            ).scalars().all()
            assert sessions and all(row.revoked_at is not None for row in sessions)

        # Reactivation allows login again; old sessions stay revoked.
        reactivated = await client.patch(
            f"/api/v1/household/users/{member_id}",
            json={"active": True},
            headers=csrf(client),
        )
        assert reactivated.status_code == 200
        assert reactivated.json()["active"] is True
        fresh_member = await new_client()
        try:
            logged = await login(fresh_member, "member@example.com", MEMBER_PASSWORD)
            assert logged.status_code == 200, logged.text
            assert (await member.get("/api/v1/auth/me")).status_code == 401

            # Owner can revoke all member sessions, invalidating the active cookie.
            revoked = await client.post(
                f"/api/v1/household/users/{member_id}/revoke-sessions",
                headers=csrf(client),
            )
            assert revoked.status_code == 200, revoked.text
            assert revoked.json()["sessions_revoked"] >= 1
            assert (await fresh_member.get("/api/v1/auth/me")).status_code == 401
            assert (
                await fresh_member.post(
                    "/api/v1/auth/login",
                    json={"email": "member@example.com", "password": MEMBER_PASSWORD},
                )
            ).status_code == 200
        finally:
            await fresh_member.aclose()

        # Cross-household user administration returns 404.
        _other_household, other_user_id = await create_other_owner("other@example.com")
        other = await new_client()
        try:
            assert (await login(other, "other@example.com", PASSWORD)).status_code == 200
            cross_patch = await other.patch(
                f"/api/v1/household/users/{member_id}",
                json={"role": "owner"},
                headers=csrf(other),
            )
            assert cross_patch.status_code == 404
            cross_revoke = await other.post(
                f"/api/v1/household/users/{member_id}/revoke-sessions",
                headers=csrf(other),
            )
            assert cross_revoke.status_code == 404
            self_listed = await other.get("/api/v1/household/users")
            assert [row["id"] for row in self_listed.json()] == [other_user_id]
        finally:
            await other.aclose()

        # Audit trail contains all admin actions without secrets/emails in before/after.
        async with session_factory()() as fresh:
            events = (
                await fresh.execute(
                    select(ActivityEvent).where(
                        ActivityEvent.action.in_(
                            [
                                "user.role_changed",
                                "user.deactivated",
                                "user.reactivated",
                                "user.sessions_revoked",
                            ]
                        )
                    )
                )
            ).scalars().all()
            actions = {event.action for event in events}
            assert actions == {
                "user.role_changed",
                "user.deactivated",
                "user.reactivated",
                "user.sessions_revoked",
            }
            assert all(event.actor == "owner@example.com" for event in events)
            deactivated_event = next(
                event for event in events if event.action == "user.deactivated"
            )
            assert deactivated_event.after_json["sessions_revoked"] >= 1
            assert deactivated_event.after_json["oauth_tokens_revoked"] >= 1
    finally:
        await member.aclose()


async def test_bearer_agent_tokens_keep_domain_access_but_not_owner_admin(client):
    await register_owner(client)
    created = await client.post(
        "/api/v1/agent-tokens",
        json={"name": "Agent", "scopes": ["wealth:read", "wealth:write"]},
        headers=csrf(client),
    )
    assert created.status_code == 200, created.text
    token = created.json()["token"]
    bearer = await new_client()
    try:
        headers = {"Authorization": f"Bearer {token}"}
        # Domain reads/writes continue to work with bearer tokens without CSRF.
        assert (await bearer.get("/api/v1/networth", headers=headers)).status_code == 200
        asset = await bearer.post(
            "/api/v1/assets",
            json={"category": "cash", "name": "Agent cash", "invested_paise": 1000},
            headers=headers,
        )
        assert asset.status_code == 200, asset.text
        # Admin/owner routes remain session-cookie + owner only; bearer is rejected.
        admin_requests = [
            ("PATCH", "/api/v1/household", {"name": "Agent rename"}),
            ("POST", "/api/v1/owners", {"name": "Agent owner"}),
            ("POST", "/api/v1/views", {"name": "Agent view", "members": ["Owner One"]}),
            ("PUT", "/api/v1/metal-rates/override", {"gold24k_per_gram": "7100"}),
            ("POST", "/api/v1/metal-rates/refresh", None),
            ("GET", "/api/v1/agent-tokens", None),
            ("GET", "/api/v1/export", None),
            ("GET", "/api/v1/export/assets.csv", None),
            ("POST", "/api/v1/import?mode=merge", {"format": "wealthtracker.export", "version": 1}),
            ("GET", "/api/v1/household/users", None),
            ("GET", "/api/v1/household/invites", None),
            ("POST", "/api/v1/household/invites", {"email": "x@example.com"}),
        ]
        for method, path, body in admin_requests:
            response = await bearer.request(method, path, json=body, headers=headers)
            assert response.status_code == 401, (method, path, response.status_code, response.text)
            assert response.json()["detail"] == "Session authentication required"
        # Members can still read household config and templates.
        assert (await bearer.get("/api/v1/household", headers=headers)).status_code == 200
        assert (await bearer.get("/api/v1/owners", headers=headers)).status_code == 200
        assert (await bearer.get("/api/v1/views", headers=headers)).status_code == 200
    finally:
        await bearer.aclose()


async def test_accept_invite_page_has_no_referrer_and_no_store(client):
    response = await client.get("/accept-invite?token=secret-invite-token")
    assert response.status_code == 200
    assert response.headers["referrer-policy"] == "no-referrer"
    assert response.headers["cache-control"] == "no-store"
    assert "secret-invite-token" not in response.text
