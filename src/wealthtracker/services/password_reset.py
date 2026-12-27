"""Self-service password reset: hashed single-use tokens and async reset email delivery.

Requesting a reset never reveals whether an email belongs to a known, active account:
unknown, inactive and known accounts receive the same generic response. For deliverable
accounts, a hashed single-use token and a pending audit event are committed before the
response is returned, while the provider call and audit status update run as a background
task so the HTTP response does not block on email delivery. A crash after the response but
before the task runs leaves the audit event ``pending`` (the token remains unusable unless
the emailed link was actually delivered). Unknown/inactive requests do not create tokens.
When delivery is impossible (email unconfigured or no trusted link origin), no token is
created and the audit event records the skipped reason.

A successful confirmation sets the new password, marks the token used, revokes every
active session, revokes the user's OAuth/MCP tokens and pending authorization codes,
revokes all active household agent tokens, and invalidates the user's other unused reset
tokens. Plaintext tokens appear only in the emailed link and are never stored, logged or
written to the audit trail.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from urllib.parse import quote, urlsplit

import httpx
from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.auth.passwords import hash_password, validate_password_strength
from wealthtracker.auth.tokens import generate_token, hash_token
from wealthtracker.config import Settings
from wealthtracker.db import session_factory
from wealthtracker.models import (
    ActivityEvent,
    PasswordResetToken,
    User,
    UserSession,
)
from wealthtracker.oauth import revoke_user_oauth_grants
from wealthtracker.services import accounts as accounts_service
from wealthtracker.services import email as email_service
from wealthtracker.services.agent_tokens import revoke_household_agent_tokens
from wealthtracker.services.audit import record_activity
from wealthtracker.services.email import EmailResult
from wealthtracker.services.errors import DomainError

logger = logging.getLogger(__name__)

RESET_PATH = "/reset-password"
INVALID_RESET_TOKEN_DETAIL = "This password reset link is invalid or has expired."
RESET_REQUEST_MESSAGE = "If an account exists for that email, a password reset link has been sent."
RESET_CONFIRM_MESSAGE = "Your password has been reset. Sign in with your new password."
RESET_EMAIL_SUBJECT = "Reset your Wealth Tracker password"
LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

ResetEmailSender = Callable[..., Awaitable[EmailResult]]


def as_utc(value: datetime) -> datetime:
    """SQLite drops timezone info; restore UTC for expiry comparisons."""
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def reset_base_url(settings: Settings, request_base_url: str | None) -> str | None:
    """Return a trusted origin for reset links, or None when none can be established.

    ``WT_PUBLIC_BASE_URL`` always wins (and is mandatory in production), so a spoofed Host
    header cannot poison emailed links. Without it, development may fall back only to a
    loopback request origin (``localhost``, ``127.0.0.1`` or ``::1`` with a valid port);
    arbitrary Host headers are rejected.
    """
    configured = settings.public_base_url.strip().rstrip("/")
    if configured:
        return _origin_from_url(configured)
    if settings.is_production:
        return None
    if not request_base_url:
        return None
    origin = _origin_from_url(request_base_url.strip().rstrip("/"))
    if origin is None:
        return None
    hostname = urlsplit(origin).hostname
    if not hostname or hostname.lower() not in LOOPBACK_HOSTS:
        return None
    return origin


def _origin_from_url(raw: str) -> str | None:
    if not raw:
        return None
    if any(character.isspace() or ord(character) < 32 or character == "\\" for character in raw):
        return None
    if "@" in raw or "*" in raw:
        return None
    parsed = urlsplit(raw)
    if parsed.scheme.lower() not in {"http", "https"}:
        return None
    if not parsed.hostname:
        return None
    if parsed.username is not None or parsed.password is not None:
        return None
    if parsed.path not in {"", "/"} or parsed.query or parsed.fragment:
        return None
    netloc = parsed.netloc
    if not netloc or netloc.endswith(":") or netloc.startswith(":"):
        return None
    try:
        port = parsed.port
    except ValueError:
        return None
    if port is not None and not (1 <= port <= 65535):
        return None
    return f"{parsed.scheme.lower()}://{netloc.lower()}"


def build_password_reset_link(base_url: str, token: str) -> str:
    return f"{base_url.rstrip('/')}{RESET_PATH}?token={quote(token, safe='')}"


def reset_email_content(link: str, ttl_minutes: int) -> tuple[str, str]:
    subject = RESET_EMAIL_SUBJECT
    text = "\n".join(
        [
            "Hello,",
            "",
            "We received a request to reset your Wealth Tracker password.",
            f"Open this link within {ttl_minutes} minutes to choose a new password:",
            "",
            link,
            "",
            "The link can be used once. If you did not request a password reset, you can "
            "ignore this email; your password will not change.",
        ]
    )
    return subject, text


async def send_password_reset_email(
    settings: Settings,
    *,
    to: str,
    link: str,
    ttl_minutes: int,
    transport: httpx.AsyncBaseTransport | None = None,
) -> EmailResult:
    subject, text = reset_email_content(link, ttl_minutes)
    return await email_service.send_email(
        settings,
        to=to,
        subject=subject,
        text=text,
        transport=transport,
    )


async def purge_stale_password_reset_tokens(
    session: AsyncSession, now: datetime | None = None
) -> None:
    """Delete expired, used or revoked reset tokens opportunistically."""
    cutoff = now or datetime.now(UTC)
    await session.execute(
        delete(PasswordResetToken).where(
            or_(
                PasswordResetToken.expires_at <= cutoff,
                PasswordResetToken.used_at.is_not(None),
                PasswordResetToken.revoked_at.is_not(None),
            )
        )
    )


class PasswordResetDelivery:
    """Data needed by the background reset-email task (never logged)."""

    __slots__ = ("event_id", "to", "raw_token", "base_url", "ttl_minutes")

    def __init__(
        self,
        *,
        event_id: int,
        to: str,
        raw_token: str,
        base_url: str,
        ttl_minutes: int,
    ) -> None:
        self.event_id = event_id
        self.to = to
        self.raw_token = raw_token
        self.base_url = base_url
        self.ttl_minutes = ttl_minutes


async def request_password_reset(
    session: AsyncSession,
    settings: Settings,
    email: str,
    *,
    request_base_url: str | None,
) -> PasswordResetDelivery | None:
    """Commit a pending reset token/audit and return delivery data for the background task.

    Unknown or inactive accounts return None without creating tokens or audit rows.
    Known active accounts without usable email delivery record a skipped audit event
    without creating a token. Responses are always identical regardless of the result.
    """
    normalized = (email or "").strip().lower()
    user: User | None = None
    if normalized and len(normalized) <= 254 and _EMAIL_RE.fullmatch(normalized):
        # Lock the user row (same lock used by login/deactivation/revocation/confirm) before
        # checking active state and issuing a reset token; SQLite serializes writes instead.
        user = await accounts_service.lock_user_by_email_for_update(session, normalized)
    if user is None or not user.active:
        return None

    now = datetime.now(UTC)
    await purge_stale_password_reset_tokens(session, now)
    base_url = reset_base_url(settings, request_base_url)
    if not settings.email_configured or base_url is None:
        detail = "not_configured" if not settings.email_configured else "no_public_base_url"
        await record_activity(
            session,
            household_id=user.household_id,
            action="auth.password_reset_requested",
            summary="Password reset requested",
            entity_type="user",
            entity_id=user.id,
            after={"email_status": "skipped", "email_detail": detail},
        )
        await session.commit()
        logger.info("Password reset request skipped: %s", detail)
        return None

    raw_token = generate_token()
    session.add(
        PasswordResetToken(
            token_hash=hash_token(raw_token),
            user_id=user.id,
            household_id=user.household_id,
            expires_at=now + timedelta(minutes=settings.password_reset_ttl_min),
            created_at=now,
        )
    )
    event = await record_activity(
        session,
        household_id=user.household_id,
        action="auth.password_reset_requested",
        summary="Password reset requested",
        entity_type="user",
        entity_id=user.id,
        after={"email_status": "pending"},
    )
    await session.commit()
    return PasswordResetDelivery(
        event_id=event.id,
        to=user.email,
        raw_token=raw_token,
        base_url=base_url,
        ttl_minutes=settings.password_reset_ttl_min,
    )


async def deliver_password_reset_email(
    *,
    event_id: int,
    to: str,
    raw_token: str,
    base_url: str,
    ttl_minutes: int,
    settings: Settings,
    email_sender: ResetEmailSender | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> EmailResult:
    """Background task: send the reset email and update the pending audit event safely."""
    link = build_password_reset_link(base_url, raw_token)
    sender = email_sender or send_password_reset_email
    try:
        result = await sender(
            settings,
            to=to,
            link=link,
            ttl_minutes=ttl_minutes,
            transport=transport,
        )
    except Exception as exc:  # noqa: BLE001 - background delivery must never crash noisily
        logger.warning("Password reset email delivery failed (%s)", type(exc).__name__)
        result = EmailResult("failed", type(exc).__name__)

    try:
        async with session_factory()() as background_session:
            event = await background_session.get(ActivityEvent, event_id)
            if event is not None:
                after: dict[str, object] = {"email_status": result.status}
                if result.status == "failed" and result.detail:
                    after["email_error"] = result.detail
                if result.status == "skipped" and result.detail:
                    after["email_detail"] = result.detail
                event.after_json = after
                await background_session.commit()
    except Exception as exc:  # noqa: BLE001 - status update failure must not break the app
        logger.warning(
            "Could not record password reset email status (%s)", type(exc).__name__
        )
    logger.info("Password reset email delivery finished; email %s", result.status)
    return result


async def confirm_password_reset(
    session: AsyncSession,
    token: str,
    new_password: str,
) -> User:
    """Consume a valid reset token, set the new password and revoke credentials."""
    cleaned = (token or "").strip()
    if not cleaned:
        raise DomainError(INVALID_RESET_TOKEN_DETAIL)
    now = datetime.now(UTC)
    await purge_stale_password_reset_tokens(session, now)
    # Persist cleanup even when the submitted token itself turns out to be invalid.
    await session.commit()
    token_hash = hash_token(cleaned)
    # Identify the owner without locking the token first, then lock user -> token in the same
    # order as lifecycle revocation (household -> user -> credentials) to avoid deadlocks.
    preview = await session.scalar(
        select(PasswordResetToken).where(PasswordResetToken.token_hash == token_hash)
    )
    if preview is None:
        raise DomainError(INVALID_RESET_TOKEN_DETAIL)
    user = await accounts_service.lock_user_for_update(session, preview.user_id)
    if user is None or not user.active:
        raise DomainError(INVALID_RESET_TOKEN_DETAIL)
    row = await session.scalar(
        select(PasswordResetToken)
        .where(PasswordResetToken.token_hash == token_hash)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if (
        row is None
        or row.user_id != user.id
        or row.used_at is not None
        or row.revoked_at is not None
        or as_utc(row.expires_at) <= now
    ):
        raise DomainError(INVALID_RESET_TOKEN_DETAIL)
    try:
        validate_password_strength(new_password, email=user.email, name=user.name)
    except ValueError as exc:
        raise DomainError(str(exc)) from exc

    user.password_hash = hash_password(new_password)
    row.used_at = now

    sessions = (
        (
            await session.execute(
                select(UserSession).where(
                    UserSession.user_id == user.id,
                    UserSession.revoked_at.is_(None),
                )
            )
        )
        .scalars()
        .all()
    )
    for user_session in sessions:
        user_session.revoked_at = now

    other_tokens = (
        (
            await session.execute(
                select(PasswordResetToken).where(
                    PasswordResetToken.user_id == user.id,
                    PasswordResetToken.used_at.is_(None),
                    PasswordResetToken.revoked_at.is_(None),
                    PasswordResetToken.id != row.id,
                )
            )
        )
        .scalars()
        .all()
    )
    for other in other_tokens:
        other.revoked_at = now

    oauth_tokens_revoked, oauth_codes_invalidated = await revoke_user_oauth_grants(
        session, user.id, now
    )
    agent_tokens_revoked = await revoke_household_agent_tokens(
        session, user.household_id
    )

    await record_activity(
        session,
        household_id=user.household_id,
        action="auth.password_reset_completed",
        summary="Password reset completed",
        entity_type="user",
        entity_id=user.id,
        after={
            "sessions_revoked": len(sessions),
            "reset_tokens_revoked": len(other_tokens),
            "oauth_tokens_revoked": oauth_tokens_revoked,
            "oauth_codes_invalidated": oauth_codes_invalidated,
            "agent_tokens_revoked": agent_tokens_revoked,
        },
    )
    await session.commit()
    return user
