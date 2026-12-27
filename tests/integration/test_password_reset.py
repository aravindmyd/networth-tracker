"""Password reset API/security tests: hashing, expiry, single-use, sessions, throttling."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from httpx import ASGITransport
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.dialects import postgresql

from wealthtracker.api.routes import auth as auth_routes
from wealthtracker.auth.passwords import hash_password, verify_password
from wealthtracker.auth.rate_limit import password_reset_confirm_limiter
from wealthtracker.auth.tokens import hash_token
from wealthtracker.config import Settings
from wealthtracker.db import session_factory
from wealthtracker.main import app
from wealthtracker.models import (
    ActivityEvent,
    AgentToken,
    Household,
    OAuthAuthCode,
    OAuthClient,
    OAuthToken,
    PasswordResetToken,
    User,
    UserSession,
)
from wealthtracker.oauth import issue_token_pair, validate_access_token
from wealthtracker.services import accounts as accounts_service
from wealthtracker.services import email as email_service
from wealthtracker.services import password_reset as password_reset_service
from wealthtracker.services.email import EmailResult

STRONG_PASSWORD = "WealthLedger#2026"
NEW_PASSWORD = "NewWealthLedger#2026"
INVALID_DETAIL = "This password reset link is invalid or has expired."


async def register(client, email="reset@example.com", password=STRONG_PASSWORD):
    response = await client.post(
        "/api/v1/auth/register",
        json={
            "household_name": "Our household",
            "name": "Aravindh",
            "email": email,
            "password": password,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


DEFAULT_BASE_URL = "https://wealth.example.test"


def configure_email(
    monkeypatch,
    *,
    result: EmailResult | None = None,
    raises: bool = False,
    base_url: str = DEFAULT_BASE_URL,
):
    monkeypatch.setattr(auth_routes.settings, "email_api_key", SecretStr("re_test_key"))
    monkeypatch.setattr(auth_routes.settings, "email_from", "Wealth Tracker <reset@example.com>")
    monkeypatch.setattr(auth_routes.settings, "email_api_url", "https://mail.example.test/emails")
    monkeypatch.setattr(auth_routes.settings, "public_base_url", base_url)
    sent: list[dict[str, object]] = []

    async def fake_send(settings, *, to, link, ttl_minutes, transport=None):
        sent.append({"to": to, "link": link, "ttl_minutes": ttl_minutes})
        if raises:
            raise RuntimeError("boom")
        return result or EmailResult("sent")

    monkeypatch.setattr(password_reset_service, "send_password_reset_email", fake_send)
    return sent


def token_from_link(link: str) -> str:
    return parse_qs(urlsplit(link).query)["token"][0]


async def request_token(client, monkeypatch, email="reset@example.com"):
    sent = configure_email(monkeypatch)
    response = await client.post("/api/v1/auth/password-reset/request", json={"email": email})
    assert response.status_code == 200, response.text
    assert sent, "expected a reset email to be sent"
    link = str(sent[-1]["link"])
    return token_from_link(link), link


async def load_rows():
    async with session_factory()() as fresh:
        tokens = list(
            (
                await fresh.execute(
                    select(PasswordResetToken).order_by(PasswordResetToken.id)
                )
            )
            .scalars()
            .all()
        )
        events = list(
            (
                await fresh.execute(
                    select(ActivityEvent)
                    .where(ActivityEvent.action.like("auth.password_reset_%"))
                    .order_by(ActivityEvent.id)
                )
            )
            .scalars()
            .all()
        )
        users = list((await fresh.execute(select(User).order_by(User.id))).scalars().all())
        sessions = list(
            (await fresh.execute(select(UserSession).order_by(UserSession.id))).scalars().all()
        )
    return tokens, events, users, sessions


def csrf(client) -> dict[str, str]:
    token = client.cookies.get("wt_csrf")
    assert token
    return {"X-CSRF-Token": token}


async def test_request_is_enumeration_safe_and_never_stores_plaintext(
    client, session, monkeypatch, caplog
):
    await register(client, email="known@example.com")
    household = Household(name="Other")
    session.add(household)
    await session.flush()
    session.add(
        User(
            household_id=household.id,
            email="inactive@example.com",
            name="Inactive",
            password_hash=hash_password(STRONG_PASSWORD),
            role="owner",
            active=False,
        )
    )
    await session.commit()

    sent = configure_email(monkeypatch)
    caplog.set_level(logging.INFO)
    known = await client.post(
        "/api/v1/auth/password-reset/request", json={"email": " Known@Example.com "}
    )
    unknown = await client.post(
        "/api/v1/auth/password-reset/request", json={"email": "unknown@example.com"}
    )
    inactive = await client.post(
        "/api/v1/auth/password-reset/request", json={"email": "inactive@example.com"}
    )
    assert known.status_code == unknown.status_code == inactive.status_code == 200
    assert known.json() == unknown.json() == inactive.json()
    assert known.json()["status"] == "ok"
    assert "If an account exists" in known.json()["message"]

    assert len(sent) == 1
    assert sent[0]["to"] == "known@example.com"
    link = str(sent[0]["link"])
    assert link.startswith(f"{DEFAULT_BASE_URL}/reset-password?token=")
    raw_token = token_from_link(link)

    tokens, events, _users, _sessions = await load_rows()
    assert len(tokens) == 1
    row = tokens[0]
    assert row.token_hash == hash_token(raw_token)
    assert row.token_hash != raw_token
    assert row.used_at is None and row.revoked_at is None
    ttl = row.expires_at.replace(tzinfo=UTC) - row.created_at.replace(tzinfo=UTC)
    assert timedelta(minutes=29) < ttl <= timedelta(minutes=31)

    assert len(events) == 1
    event = events[0]
    assert event.action == "auth.password_reset_requested"
    assert event.summary == "Password reset requested"
    assert event.actor is None
    assert event.after_json == {"email_status": "sent"}
    assert raw_token not in (event.summary or "")
    assert raw_token not in str(event.after_json)
    assert "known@example.com" not in event.summary
    assert "known@example.com" not in str(event.after_json)
    assert raw_token not in caplog.text
    assert "known@example.com" not in caplog.text


async def test_request_uses_configured_public_base_url_and_ignores_host(
    client, monkeypatch
):
    await register(client)
    sent = configure_email(monkeypatch)
    monkeypatch.setattr(
        auth_routes.settings, "public_base_url", "https://public.example.test"
    )
    response = await client.post(
        "/api/v1/auth/password-reset/request",
        json={"email": "reset@example.com"},
        headers={"Host": "evil.example"},
    )
    assert response.status_code == 200, response.text
    link = str(sent[0]["link"])
    assert link.startswith("https://public.example.test/reset-password?token=")
    assert "evil.example" not in link


async def test_request_email_failure_is_swallowed_and_audited(client, monkeypatch):
    await register(client)
    configure_email(monkeypatch, result=EmailResult("failed", "timeout"))
    response = await client.post(
        "/api/v1/auth/password-reset/request", json={"email": "reset@example.com"}
    )
    assert response.status_code == 200
    tokens, events, _users, _sessions = await load_rows()
    assert len(tokens) == 1
    assert events[0].after_json == {"email_status": "failed", "email_error": "timeout"}

    configure_email(monkeypatch, raises=True)
    response = await client.post(
        "/api/v1/auth/password-reset/request", json={"email": "reset@example.com"}
    )
    assert response.status_code == 200
    _tokens, events, _users, _sessions = await load_rows()
    assert events[-1].after_json["email_status"] == "failed"
    assert events[-1].after_json["email_error"] == "RuntimeError"


async def test_request_unconfigured_email_skips_without_network(client, monkeypatch, caplog):
    await register(client)
    monkeypatch.setattr(auth_routes.settings, "email_api_key", SecretStr(""))
    monkeypatch.setattr(
        email_service.httpx,
        "AsyncClient",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("no HTTP for skip")),
    )
    caplog.set_level(logging.INFO)
    response = await client.post(
        "/api/v1/auth/password-reset/request", json={"email": "reset@example.com"}
    )
    assert response.status_code == 200
    tokens, events, _users, _sessions = await load_rows()
    assert tokens == []
    assert len(events) == 1
    assert events[0].after_json == {
        "email_status": "skipped",
        "email_detail": "not_configured",
    }
    assert events[0].actor is None
    assert "reset@example.com" not in caplog.text


async def test_confirm_flow_updates_password_revokes_sessions_and_other_tokens(
    client, monkeypatch
):
    await register(client)
    token1, link1 = await request_token(client, monkeypatch)
    token2, _link2 = await request_token(client, monkeypatch)
    assert token1 != token2

    # A second browser session for the same user must also be revoked.
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as second:
        login = await second.post(
            "/api/v1/auth/login",
            json={"email": "reset@example.com", "password": STRONG_PASSWORD},
        )
        assert login.status_code == 200, login.text
        assert (await second.get("/api/v1/auth/me")).status_code == 200

    confirmed = await client.post(
        "/api/v1/auth/password-reset/confirm",
        json={"token": token1, "new_password": NEW_PASSWORD},
    )
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["status"] == "ok"
    assert "Your password has been reset" in confirmed.json()["message"]
    assert "wt_session=" in confirmed.headers.get("set-cookie", "")

    assert (await client.get("/api/v1/auth/me")).status_code == 401
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as other:
        assert (await other.get("/api/v1/auth/me")).status_code == 401

    old_login = await client.post(
        "/api/v1/auth/login",
        json={"email": "reset@example.com", "password": STRONG_PASSWORD},
    )
    assert old_login.status_code == 401
    new_login = await client.post(
        "/api/v1/auth/login",
        json={"email": "reset@example.com", "password": NEW_PASSWORD},
    )
    assert new_login.status_code == 200, new_login.text
    headers = csrf(client)
    assert (await client.get("/api/v1/auth/me", headers=headers)).status_code == 200

    tokens, _events, _users, _sessions = await load_rows()
    assert len(tokens) == 2
    assert tokens[0].used_at is not None
    assert tokens[1].revoked_at is not None
    assert tokens[1].used_at is None

    # The same token cannot be reused, and other outstanding reset tokens are invalidated.
    reuse = await client.post(
        "/api/v1/auth/password-reset/confirm",
        json={"token": token1, "new_password": "AnotherStrong#2026"},
    )
    assert reuse.status_code == 400
    assert reuse.json()["detail"] == INVALID_DETAIL
    other = await client.post(
        "/api/v1/auth/password-reset/confirm",
        json={"token": token2, "new_password": "AnotherStrong#2026"},
    )
    assert other.status_code == 400
    assert other.json()["detail"] == INVALID_DETAIL

    tokens, events, users, sessions = await load_rows()
    assert tokens == []  # used/revoked rows purged on later confirm attempts
    assert len([e for e in events if e.action == "auth.password_reset_completed"]) == 1
    completed = next(e for e in events if e.action == "auth.password_reset_completed")
    assert completed.summary == "Password reset completed"
    assert token1 not in str(completed.after_json)
    assert token2 not in str(completed.after_json)
    assert completed.after_json["sessions_revoked"] >= 2
    assert completed.after_json["reset_tokens_revoked"] == 1
    assert completed.after_json["oauth_tokens_revoked"] == 0
    assert completed.after_json["oauth_codes_invalidated"] == 0
    # Both pre-reset sessions are revoked; only the later fresh login stays active.
    assert [s.revoked_at is not None for s in sessions] == [True, True, False]
    assert users[0].password_hash != NEW_PASSWORD
    assert NEW_PASSWORD not in users[0].password_hash
    assert link1.startswith(f"{DEFAULT_BASE_URL}/reset-password?token=")


async def test_confirm_rejects_expired_invalid_and_weak_passwords(client, monkeypatch):
    await register(client)
    token, _link = await request_token(client, monkeypatch)

    # Policy failures do not consume the token.
    weak = await client.post(
        "/api/v1/auth/password-reset/confirm",
        json={"token": token, "new_password": "password1234"},
    )
    assert weak.status_code == 400
    assert "stronger" in weak.json()["detail"]
    short = await client.post(
        "/api/v1/auth/password-reset/confirm",
        json={"token": token, "new_password": "Short#2026"},
    )
    assert short.status_code == 422
    too_long = await client.post(
        "/api/v1/auth/password-reset/confirm",
        json={"token": token, "new_password": "A#1" + "x" * 130},
    )
    assert too_long.status_code == 422
    contains_name = await client.post(
        "/api/v1/auth/password-reset/confirm",
        json={"token": token, "new_password": "AravindhStrong#2026"},
    )
    assert contains_name.status_code == 400
    assert "name" in contains_name.json()["detail"]

    invalid = await client.post(
        "/api/v1/auth/password-reset/confirm",
        json={"token": "not-a-real-token", "new_password": NEW_PASSWORD},
    )
    assert invalid.status_code == 400
    assert invalid.json()["detail"] == INVALID_DETAIL

    async with session_factory()() as fresh:
        row = await fresh.scalar(select(PasswordResetToken))
        assert row is not None
        row.expires_at = datetime.now(UTC) - timedelta(minutes=1)
        await fresh.commit()
    expired = await client.post(
        "/api/v1/auth/password-reset/confirm",
        json={"token": token, "new_password": NEW_PASSWORD},
    )
    assert expired.status_code == 400
    assert expired.json()["detail"] == INVALID_DETAIL
    async with session_factory()() as fresh:
        row = await fresh.scalar(select(PasswordResetToken))
        assert row is None  # expired tokens are purged opportunistically


async def test_legacy_short_password_works_until_reset(client, session, monkeypatch):
    household = Household(name="Legacy")
    session.add(household)
    await session.flush()
    user = User(
        household_id=household.id,
        email="legacy@example.com",
        name="Legacy",
        password_hash=hash_password("shortpass1"),
        role="owner",
    )
    session.add(user)
    await session.commit()

    login = await client.post(
        "/api/v1/auth/login",
        json={"email": "legacy@example.com", "password": "shortpass1"},
    )
    assert login.status_code == 200, login.text

    token, _link = await request_token(client, monkeypatch, email="legacy@example.com")
    confirm = await client.post(
        "/api/v1/auth/password-reset/confirm",
        json={"token": token, "new_password": NEW_PASSWORD},
    )
    assert confirm.status_code == 200, confirm.text
    assert (
        await client.post(
            "/api/v1/auth/login",
            json={"email": "legacy@example.com", "password": "shortpass1"},
        )
    ).status_code == 401
    assert (
        await client.post(
            "/api/v1/auth/login",
            json={"email": "legacy@example.com", "password": NEW_PASSWORD},
        )
    ).status_code == 200


async def test_request_and_confirm_rate_limiting(client, monkeypatch):
    await register(client)
    configure_email(monkeypatch)
    for _ in range(5):
        allowed = await client.post(
            "/api/v1/auth/password-reset/request", json={"email": "reset@example.com"}
        )
        assert allowed.status_code == 200
    blocked = await client.post(
        "/api/v1/auth/password-reset/request", json={"email": "reset@example.com"}
    )
    assert blocked.status_code == 429
    assert "retry-after" in blocked.headers
    assert "Too many password reset requests" in blocked.json()["detail"]
    other_email = await client.post(
        "/api/v1/auth/password-reset/request", json={"email": "other@example.com"}
    )
    assert other_email.status_code == 200

    # Confirm attempts are throttled per client IP; clearing restores access.
    monkeypatch.setattr(auth_routes.settings, "password_reset_confirm_max_attempts", 2)
    password_reset_confirm_limiter.clear_all()
    for _ in range(2):
        invalid = await client.post(
            "/api/v1/auth/password-reset/confirm",
            json={"token": "wrong-token", "new_password": NEW_PASSWORD},
        )
        assert invalid.status_code == 400
    confirm_blocked = await client.post(
        "/api/v1/auth/password-reset/confirm",
        json={"token": "wrong-token", "new_password": NEW_PASSWORD},
    )
    assert confirm_blocked.status_code == 429
    assert "retry-after" in confirm_blocked.headers
    assert "Too many password reset attempts" in confirm_blocked.json()["detail"]


async def test_reset_endpoints_origin_checked_and_csrf_exempt(client, monkeypatch):
    await register(client)
    configure_email(monkeypatch)
    evil = await client.post(
        "/api/v1/auth/password-reset/request",
        json={"email": "reset@example.com"},
        headers={"Origin": "https://evil.example", **csrf(client)},
    )
    assert evil.status_code == 403
    assert "Origin not allowed" in evil.json()["detail"]

    # Exempt from the double-submit CSRF token like login/register, even with a session cookie.
    same_origin = await client.post(
        "/api/v1/auth/password-reset/request",
        json={"email": "reset@example.com"},
        headers={"Origin": "http://test"},
    )
    assert same_origin.status_code == 200, same_origin.text
    tokens, _events, _users, _sessions = await load_rows()
    assert len(tokens) == 1

    # Confirm is also Origin-checked and CSRF-exempt.
    confirm_evil = await client.post(
        "/api/v1/auth/password-reset/confirm",
        json={"token": "whatever", "new_password": NEW_PASSWORD},
        headers={"Origin": "https://evil.example", **csrf(client)},
    )
    assert confirm_evil.status_code == 403
    confirm_same_origin = await client.post(
        "/api/v1/auth/password-reset/confirm",
        json={"token": "whatever", "new_password": NEW_PASSWORD},
        headers={"Origin": "http://test"},
    )
    assert confirm_same_origin.status_code == 400
    assert confirm_same_origin.json()["detail"] == INVALID_DETAIL


@pytest.mark.parametrize("password", ["", "Short#2026", "A#1" + "x" * 130])
async def test_confirm_password_schema_validation(client, monkeypatch, password):
    await register(client)
    token, _link = await request_token(client, monkeypatch)
    response = await client.post(
        "/api/v1/auth/password-reset/confirm",
        json={"token": token, "new_password": password},
    )
    assert response.status_code == 422


async def test_request_commits_pending_then_background_updates_status(client, monkeypatch):
    await register(client)
    sent = configure_email(monkeypatch)
    async with session_factory()() as request_session:
        delivery = await password_reset_service.request_password_reset(
            request_session,
            auth_routes.settings,
            "reset@example.com",
            request_base_url="http://localhost:8000",
        )
        assert delivery is not None
    # Before the background task runs, the token and pending audit event are committed.
    assert sent == []
    async with session_factory()() as fresh:
        event = await fresh.scalar(
            select(ActivityEvent).where(
                ActivityEvent.action == "auth.password_reset_requested"
            )
        )
        assert event is not None and event.after_json == {"email_status": "pending"}
        token = await fresh.scalar(select(PasswordResetToken))
        assert token is not None
        assert token.token_hash == hash_token(delivery.raw_token)
        event_id = event.id

    result = await password_reset_service.deliver_password_reset_email(
        event_id=delivery.event_id,
        to=delivery.to,
        raw_token=delivery.raw_token,
        base_url=delivery.base_url,
        ttl_minutes=delivery.ttl_minutes,
        settings=auth_routes.settings,
    )
    assert result.status == "sent"
    assert len(sent) == 1
    assert str(sent[0]["link"]).startswith(f"{DEFAULT_BASE_URL}/reset-password?token=")
    async with session_factory()() as fresh:
        updated = await fresh.get(ActivityEvent, event_id)
        assert updated is not None and updated.after_json == {"email_status": "sent"}


async def test_request_without_trusted_base_url_skips_and_creates_no_token(
    client, monkeypatch
):
    await register(client)
    sent = configure_email(monkeypatch, base_url="")
    response = await client.post(
        "/api/v1/auth/password-reset/request", json={"email": "reset@example.com"}
    )
    assert response.status_code == 200
    assert sent == []
    tokens, events, _users, _sessions = await load_rows()
    assert tokens == []
    assert len(events) == 1
    assert events[0].after_json == {
        "email_status": "skipped",
        "email_detail": "no_public_base_url",
    }


async def test_request_loopback_dev_fallback_builds_link(client, monkeypatch):
    await register(client)
    sent = configure_email(monkeypatch, base_url="")
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url="http://localhost:8000"
    ) as local_client:
        response = await local_client.post(
            "/api/v1/auth/password-reset/request", json={"email": "reset@example.com"}
        )
        assert response.status_code == 200
    assert len(sent) == 1
    assert str(sent[0]["link"]).startswith(
        "http://localhost:8000/reset-password?token="
    )


async def test_stale_reset_tokens_are_purged_opportunistically(client, monkeypatch):
    await register(client)
    token1, _link = await request_token(client, monkeypatch)
    confirm = await client.post(
        "/api/v1/auth/password-reset/confirm",
        json={"token": token1, "new_password": NEW_PASSWORD},
    )
    assert confirm.status_code == 200, confirm.text
    async with session_factory()() as fresh:
        used = list((await fresh.execute(select(PasswordResetToken))).scalars().all())
        assert len(used) == 1 and used[0].used_at is not None

    token2, _link2 = await request_token(client, monkeypatch)
    async with session_factory()() as fresh:
        remaining = list((await fresh.execute(select(PasswordResetToken))).scalars().all())
        assert len(remaining) == 1
        assert remaining[0].token_hash == hash_token(token2)
        assert remaining[0].used_at is None and remaining[0].revoked_at is None


async def test_validation_422_responses_never_echo_password_or_token(client):
    secret_password = "Short#1"
    secret_token = "sensitive-reset-token-value"
    confirm = await client.post(
        "/api/v1/auth/password-reset/confirm",
        json={"token": secret_token, "new_password": secret_password},
    )
    assert confirm.status_code == 422
    assert secret_password not in confirm.text
    assert secret_token not in confirm.text
    detail = confirm.json()["detail"]
    assert detail
    for error in detail:
        assert {"type", "loc", "msg"} <= set(error)
        assert "input" not in error and "ctx" not in error

    long_token = "tok-" + "x" * 600
    too_long_token = await client.post(
        "/api/v1/auth/password-reset/confirm",
        json={"token": long_token, "new_password": NEW_PASSWORD},
    )
    assert too_long_token.status_code == 422
    assert long_token not in too_long_token.text
    assert NEW_PASSWORD not in too_long_token.text
    assert "input" not in too_long_token.text and "ctx" not in too_long_token.text

    request_bad = await client.post(
        "/api/v1/auth/password-reset/request", json={"email": ""}
    )
    assert request_bad.status_code == 422
    for error in request_bad.json()["detail"]:
        assert {"type", "loc", "msg"} <= set(error)
        assert "input" not in error and "ctx" not in error

    register_bad = await client.post(
        "/api/v1/auth/register",
        json={
            "household_name": "Our household",
            "name": "Aravindh",
            "email": "new@example.com",
            "password": secret_password,
        },
    )
    assert register_bad.status_code == 422
    assert secret_password not in register_bad.text
    assert "input" not in register_bad.text and "ctx" not in register_bad.text

    long_password = "Z" * 200
    login_bad = await client.post(
        "/api/v1/auth/login",
        json={"email": "x@example.com", "password": long_password},
    )
    assert login_bad.status_code == 422
    assert long_password not in login_bad.text
    assert "input" not in login_bad.text and "ctx" not in login_bad.text


async def test_reset_page_uses_no_referrer_policy(client):
    reset_page = await client.get("/reset-password?token=secret-token")
    assert reset_page.headers["referrer-policy"] == "no-referrer"
    login_page = await client.get("/login")
    assert login_page.headers["referrer-policy"] == "strict-origin-when-cross-origin"


async def create_oauth_grant(email: str = "reset@example.com"):
    audience = "http://test/mcp/"
    now = datetime.now(UTC)
    async with session_factory()() as fresh:
        user = await fresh.scalar(select(User).where(User.email == email))
        assert user is not None
        oauth_client = OAuthClient(
            client_id="wtc_password_reset_test",
            client_name="Reset Test Agent",
            redirect_uris=["https://agent.example/callback"],
            grant_types=["authorization_code", "refresh_token"],
            scopes=["wealth:read"],
            token_endpoint_auth_method="none",
            created_at=now,
        )
        fresh.add(oauth_client)
        await fresh.flush()
        issued = await issue_token_pair(
            fresh,
            client=oauth_client,
            user_id=user.id,
            household_id=user.household_id,
            scopes=["wealth:read"],
            audience=audience,
            settings=Settings(_env_file=None),
        )
        fresh.add(
            OAuthAuthCode(
                code_hash=hash_token("raw-pending-code"),
                family_id=None,
                client_id=oauth_client.client_id,
                user_id=user.id,
                household_id=user.household_id,
                redirect_uri="https://agent.example/callback",
                scopes=["wealth:read"],
                audience=audience,
                code_challenge="x" * 43,
                code_challenge_method="S256",
                expires_at=now + timedelta(minutes=10),
                created_at=now,
            )
        )
        await fresh.commit()
        return oauth_client.client_id, issued.access_token, issued.refresh_token, user.id


async def test_reset_revokes_oauth_tokens_and_pending_authorization_codes(
    client, monkeypatch
):
    await register(client)
    client_id, access_token, refresh_token, user_id = await create_oauth_grant()
    async with session_factory()() as fresh:
        assert await validate_access_token(fresh, access_token, "http://test/mcp/") is not None

    reset_token, _link = await request_token(client, monkeypatch)
    confirmed = await client.post(
        "/api/v1/auth/password-reset/confirm",
        json={"token": reset_token, "new_password": NEW_PASSWORD},
    )
    assert confirmed.status_code == 200, confirmed.text

    async with session_factory()() as fresh:
        assert await validate_access_token(fresh, access_token, "http://test/mcp/") is None
        tokens = list(
            (
                await fresh.execute(
                    select(OAuthToken).where(OAuthToken.user_id == user_id)
                )
            )
            .scalars()
            .all()
        )
        assert len(tokens) == 2
        assert all(row.revoked_at is not None for row in tokens)
        codes = list(
            (
                await fresh.execute(
                    select(OAuthAuthCode).where(OAuthAuthCode.user_id == user_id)
                )
            )
            .scalars()
            .all()
        )
        assert codes == []

    refresh = await client.post(
        "/oauth/token",
        data={
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            "client_id": client_id,
        },
    )
    assert refresh.status_code == 400
    assert refresh.json()["error"] == "invalid_grant"

    _tokens, events, _users, _sessions = await load_rows()
    completed = next(e for e in events if e.action == "auth.password_reset_completed")
    assert completed.after_json["oauth_tokens_revoked"] == 2
    assert completed.after_json["oauth_codes_invalidated"] == 1


async def test_password_reset_revokes_household_agent_tokens_only(client, monkeypatch, session):
    await register(client)

    created_1 = await client.post(
        "/api/v1/agent-tokens",
        json={"name": "Reset Agent 1"},
        headers=csrf(client),
    )
    created_2 = await client.post(
        "/api/v1/agent-tokens",
        json={"name": "Reset Agent 2", "scopes": ["wealth:write"]},
        headers=csrf(client),
    )
    assert created_1.status_code == 200, created_1.text
    assert created_2.status_code == 200, created_2.text
    token_1 = created_1.json()
    token_2 = created_2.json()

    other_household = Household(name="Separate household")
    session.add(other_household)
    await session.flush()
    other_raw = "wt_agent_other_reset_keep"
    other_token = AgentToken(
        household_id=other_household.id,
        name="Other Household Agent",
        token_hash=hash_token(other_raw),
        scopes="wealth:read",
        revoked=False,
    )
    session.add(other_token)
    await session.commit()

    reset_token, _link = await request_token(client, monkeypatch)
    confirmed = await client.post(
        "/api/v1/auth/password-reset/confirm",
        json={"token": reset_token, "new_password": NEW_PASSWORD},
    )
    assert confirmed.status_code == 200, confirmed.text

    async with session_factory()() as fresh:
        row_1 = await fresh.get(AgentToken, token_1["id"])
        row_2 = await fresh.get(AgentToken, token_2["id"])
        row_other = await fresh.get(AgentToken, other_token.id)
        assert row_1 is not None and row_1.revoked is True
        assert row_2 is not None and row_2.revoked is True
        assert row_other is not None and row_other.revoked is False

    _tokens, events, _users, _sessions = await load_rows()
    completed = next(e for e in events if e.action == "auth.password_reset_completed")
    assert completed.after_json["agent_tokens_revoked"] == 2

    transport = ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as bearer:
        assert (
            await bearer.get(
                "/api/v1/networth",
                headers={"Authorization": f"Bearer {token_1['token']}"},
            )
        ).status_code == 401
        assert (
            await bearer.get(
                "/api/v1/networth",
                headers={"Authorization": f"Bearer {other_raw}"},
            )
        ).status_code == 200


async def test_change_password_also_revokes_oauth_tokens_and_codes(client):
    await register(client)
    client_id, access_token, refresh_token, user_id = await create_oauth_grant()
    async with session_factory()() as fresh:
        assert await validate_access_token(fresh, access_token, "http://test/mcp/") is not None

    changed = await client.post(
        "/api/v1/auth/password",
        json={"current_password": STRONG_PASSWORD, "new_password": NEW_PASSWORD},
        headers=csrf(client),
    )
    assert changed.status_code == 200, changed.text

    async with session_factory()() as fresh:
        assert await validate_access_token(fresh, access_token, "http://test/mcp/") is None
        tokens = list(
            (
                await fresh.execute(
                    select(OAuthToken).where(OAuthToken.user_id == user_id)
                )
            )
            .scalars()
            .all()
        )
        assert len(tokens) == 2
        assert all(row.revoked_at is not None for row in tokens)
        codes = list(
            (
                await fresh.execute(
                    select(OAuthAuthCode).where(OAuthAuthCode.user_id == user_id)
                )
            )
            .scalars()
            .all()
        )
        assert codes == []

    refresh = await client.post(
        "/oauth/token",
        data={
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            "client_id": client_id,
        },
    )
    assert refresh.status_code == 400
    assert refresh.json()["error"] == "invalid_grant"


async def test_reset_request_and_confirm_use_user_row_locks_and_recheck_active(
    client, monkeypatch
):
    email_lock_calls: list[str] = []
    user_lock_calls: list[int] = []
    original_email_lock = accounts_service.lock_user_by_email_for_update
    original_user_lock = accounts_service.lock_user_for_update

    async def spy_email_lock(session, email):
        email_lock_calls.append(email)
        return await original_email_lock(session, email)

    async def spy_user_lock(session, user_id):
        user_lock_calls.append(user_id)
        return await original_user_lock(session, user_id)

    monkeypatch.setattr(
        accounts_service, "lock_user_by_email_for_update", spy_email_lock
    )
    monkeypatch.setattr(accounts_service, "lock_user_for_update", spy_user_lock)
    await register(client)
    sent = configure_email(monkeypatch)
    requested = await client.post(
        "/api/v1/auth/password-reset/request",
        json={"email": "reset@example.com"},
    )
    assert requested.status_code == 200, requested.text
    assert email_lock_calls == ["reset@example.com"]
    assert len(sent) == 1
    token = token_from_link(str(sent[0]["link"]))

    dialect = postgresql.dialect()
    for statement in (
        accounts_service.user_lock_statement(1),
        accounts_service.user_email_lock_statement("reset@example.com"),
    ):
        sql = str(statement.compile(dialect=dialect))
        assert "FROM users" in sql
        assert "FOR UPDATE" in sql

    async with session_factory()() as fresh:
        user = await fresh.scalar(select(User).where(User.email == "reset@example.com"))
        assert user is not None
        user_id = user.id
        user.active = False
        await fresh.commit()

    # Request for a deactivated account returns generic 200 but issues/sends no new token.
    inactive_request = await client.post(
        "/api/v1/auth/password-reset/request",
        json={"email": "reset@example.com"},
    )
    assert inactive_request.status_code == 200
    assert len(sent) == 1
    assert email_lock_calls == ["reset@example.com", "reset@example.com"]
    async with session_factory()() as fresh:
        tokens = list((await fresh.execute(select(PasswordResetToken))).scalars().all())
    assert len(tokens) == 1

    # Confirm rechecks active state under the user lock and rejects without consuming token.
    confirmed = await client.post(
        "/api/v1/auth/password-reset/confirm",
        json={"token": token, "new_password": NEW_PASSWORD},
    )
    assert confirmed.status_code == 400
    assert confirmed.json()["detail"] == INVALID_DETAIL
    assert user_lock_calls == [user_id]
    async with session_factory()() as fresh:
        user = await fresh.get(User, user_id)
        assert user is not None and user.active is False
        assert verify_password(STRONG_PASSWORD, user.password_hash)
        row = await fresh.scalar(select(PasswordResetToken))
        assert row is not None and row.used_at is None
