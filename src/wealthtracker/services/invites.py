"""Household invite lifecycle: hashed single-use tokens, optional email, accept as user.

Owners create invites for an email address and role (owner/member). Only the SHA-256 token
hash is persisted; the plaintext token appears in the one-time accept path returned to the
inviting owner (so home-lab installs without email can copy it) and, when email is
configured plus a trusted base URL exists, in the emailed link. The plaintext token is never
logged or written to audit rows. Acceptance creates an active user in the inviting household
with the invited email/role, marks the invite accepted and issues a normal cookie session in
one transaction. Expired, revoked, used and unknown tokens all return the same generic error.
"""

from __future__ import annotations

import logging
import re
from datetime import UTC, datetime, timedelta
from urllib.parse import quote

import httpx
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.auth.passwords import hash_password, validate_password_strength
from wealthtracker.auth.tokens import generate_token, hash_token
from wealthtracker.config import Settings
from wealthtracker.models import ActivityEvent, Household, HouseholdInvite, User
from wealthtracker.services import accounts as accounts_service
from wealthtracker.services import email as email_service
from wealthtracker.services.audit import record_activity
from wealthtracker.services.email import EmailResult
from wealthtracker.services.errors import ConflictError, DomainError, NotFoundError
from wealthtracker.services.password_reset import reset_base_url

logger = logging.getLogger(__name__)

INVITE_PATH = "/accept-invite"
INVALID_INVITE_DETAIL = "This invite link is invalid or has expired."
INVITE_EMAIL_SUBJECT = "You're invited to a Wealth Tracker household"
INVITE_CONFLICT_DETAIL = "An account or pending invite already exists for this email"
VALID_ROLES = frozenset({"owner", "member"})
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def as_utc(value: datetime) -> datetime:
    """SQLite drops timezone info; restore UTC for expiry comparisons."""
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def invite_status(row: HouseholdInvite, now: datetime | None = None) -> str:
    current = now or datetime.now(UTC)
    if row.accepted_at is not None:
        return "accepted"
    if row.revoked_at is not None:
        return "revoked"
    if as_utc(row.expires_at) <= current:
        return "expired"
    return "pending"


def build_invite_path(raw_token: str) -> str:
    # Fragment keeps the one-time token out of HTTP request lines, proxy/server access logs
    # and Referer headers; the SPA captures and scrubs it client-side.
    return f"{INVITE_PATH}#token={quote(raw_token, safe='')}"


def build_invite_link(base_url: str, raw_token: str) -> str:
    return f"{base_url.rstrip('/')}{build_invite_path(raw_token)}"


def invite_email_content(
    link: str, *, ttl_hours: int, role: str, household_name: str
) -> tuple[str, str]:
    subject = INVITE_EMAIL_SUBJECT
    role_label = "owner" if role == "owner" else "member"
    text = "\n".join(
        [
            "Hello,",
            "",
            f"You have been invited to join {household_name} on Wealth Tracker as a {role_label}.",
            f"Open this link within {ttl_hours} hours to create your account:",
            "",
            link,
            "",
            "The link can be used once. If you were not expecting this invitation, you can "
            "ignore this email.",
        ]
    )
    return subject, text


async def send_invite_email(
    settings: Settings,
    *,
    to: str,
    link: str,
    ttl_hours: int,
    role: str,
    household_name: str,
    transport: httpx.AsyncBaseTransport | None = None,
) -> EmailResult:
    subject, text = invite_email_content(
        link, ttl_hours=ttl_hours, role=role, household_name=household_name
    )
    return await email_service.send_email(
        settings,
        to=to,
        subject=subject,
        text=text,
        transport=transport,
    )


async def create_invite(
    session: AsyncSession,
    settings: Settings,
    household_id: int,
    invited_by_user_id: int,
    email: str,
    role: str,
    *,
    request_base_url: str | None,
    actor: str | None = None,
) -> tuple[HouseholdInvite, str, str, str, str | None]:
    """Create a pending invite.

    Returns ``(row, accept_path, accept_url, email_status, email_detail)``. ``accept_url``
    uses the trusted public base URL when available, otherwise falls back to the relative
    ``accept_path`` so the owner UI can build a copyable link from its own origin.
    """
    normalized = (email or "").strip().lower()
    if len(normalized) > 254 or not _EMAIL_RE.fullmatch(normalized):
        raise DomainError("A valid email is required")
    if role not in VALID_ROLES:
        raise DomainError("role must be owner or member")
    # Serialize same-household invite creation (and owner-set mutations) on the household row
    # before duplicate checks so concurrent creates cannot both pass.
    household = await accounts_service.lock_household_for_update(session, household_id)

    existing = await session.scalar(select(User).where(User.email == normalized))
    if existing is not None:
        # Uniform conflict detail avoids revealing whether the email belongs to another
        # household or merely has a pending invite.
        raise ConflictError(INVITE_CONFLICT_DETAIL)

    now = datetime.now(UTC)
    pending = await session.scalar(
        select(HouseholdInvite).where(
            HouseholdInvite.household_id == household_id,
            HouseholdInvite.email == normalized,
            HouseholdInvite.accepted_at.is_(None),
            HouseholdInvite.revoked_at.is_(None),
            HouseholdInvite.expires_at > now,
        )
    )
    if pending is not None:
        raise ConflictError(INVITE_CONFLICT_DETAIL)

    raw_token = generate_token()
    expires_at = now + timedelta(hours=settings.invite_ttl_hours)
    invite = HouseholdInvite(
        household_id=household_id,
        email=normalized,
        role=role,
        token_hash=hash_token(raw_token),
        invited_by_user_id=invited_by_user_id,
        expires_at=expires_at,
        created_at=now,
    )
    session.add(invite)
    await session.flush()
    event = await record_activity(
        session,
        household_id=household_id,
        action="invite.created",
        summary="Household invite created",
        entity_type="invite",
        entity_id=invite.id,
        actor=actor,
        after={"email_status": "pending", "role": role},
    )
    await session.commit()
    event_id = event.id
    accept_path = build_invite_path(raw_token)

    base_url = reset_base_url(settings, request_base_url)
    accept_url = (
        build_invite_link(base_url, raw_token) if base_url is not None else accept_path
    )
    status: str
    detail: str | None
    if not settings.email_configured:
        status, detail = "skipped", "not_configured"
    elif base_url is None:
        status, detail = "skipped", "no_public_base_url"
    else:
        link = build_invite_link(base_url, raw_token)
        try:
            result = await send_invite_email(
                settings,
                to=normalized,
                link=link,
                ttl_hours=settings.invite_ttl_hours,
                role=role,
                household_name=household.name,
            )
        except Exception as exc:  # noqa: BLE001 - delivery must never break invite creation
            logger.warning("Invite email delivery failed (%s)", type(exc).__name__)
            result = EmailResult("failed", type(exc).__name__)
        status, detail = result.status, result.detail

    after: dict[str, object] = {"email_status": status, "role": role}
    if status == "failed" and detail:
        after["email_error"] = detail
    if status == "skipped" and detail:
        after["email_detail"] = detail
    stored_event = await session.get(ActivityEvent, event_id)
    if stored_event is not None:
        stored_event.after_json = after
        await session.commit()
    logger.info("Household invite created; email %s", status)
    return invite, accept_path, accept_url, status, detail


def _present_fields(row: HouseholdInvite, now: datetime) -> dict[str, object]:
    return {
        "id": row.id,
        "household_id": row.household_id,
        "email": row.email,
        "role": row.role,
        "invited_by_user_id": row.invited_by_user_id,
        "expires_at": row.expires_at,
        "accepted_at": row.accepted_at,
        "revoked_at": row.revoked_at,
        "created_at": row.created_at,
        "accepted_user_id": row.accepted_user_id,
        "status": invite_status(row, now),
    }


def present_invite(row: HouseholdInvite, now: datetime | None = None) -> dict[str, object]:
    return _present_fields(row, now or datetime.now(UTC))


async def list_pending_invites(
    session: AsyncSession, household_id: int
) -> list[HouseholdInvite]:
    now = datetime.now(UTC)
    query = (
        select(HouseholdInvite)
        .where(
            HouseholdInvite.household_id == household_id,
            HouseholdInvite.accepted_at.is_(None),
            HouseholdInvite.revoked_at.is_(None),
            HouseholdInvite.expires_at > now,
        )
        .order_by(HouseholdInvite.created_at.desc(), HouseholdInvite.id.desc())
    )
    return list((await session.execute(query)).scalars().all())


def revoke_invite_statement(
    invite_id: int, household_id: int, revoked_at: datetime
):
    """Conditional pending-only revoke statement; a returned id means one row was revoked."""
    return (
        update(HouseholdInvite)
        .where(
            HouseholdInvite.id == invite_id,
            HouseholdInvite.household_id == household_id,
            HouseholdInvite.accepted_at.is_(None),
            HouseholdInvite.revoked_at.is_(None),
        )
        .values(revoked_at=revoked_at)
        .returning(HouseholdInvite.id)
        .execution_options(synchronize_session=False)
    )


async def revoke_invite(
    session: AsyncSession,
    household_id: int,
    invite_id: int,
    *,
    actor: str | None = None,
) -> HouseholdInvite:
    now = datetime.now(UTC)
    # Conditional UPDATE prevents an accept and revoke from both committing: only a still-
    # pending, unaccepted invite can be revoked, and a returned rowid distinguishes an
    # idempotent revoke from an already-accepted invite.
    updated_id = (
        await session.execute(revoke_invite_statement(invite_id, household_id, now))
    ).scalar_one_or_none()
    row = await session.scalar(
        select(HouseholdInvite)
        .where(
            HouseholdInvite.id == invite_id,
            HouseholdInvite.household_id == household_id,
        )
        .execution_options(populate_existing=True)
    )
    if row is None:
        await session.rollback()
        raise NotFoundError("invite not found")
    if updated_id is not None:
        await record_activity(
            session,
            household_id=household_id,
            action="invite.revoked",
            summary="Household invite revoked",
            entity_type="invite",
            entity_id=row.id,
            actor=actor,
            after={"role": row.role},
        )
        await session.commit()
        return row
    if row.accepted_at is not None:
        raise DomainError("Invite has already been accepted")
    if row.revoked_at is not None:
        return row
    raise DomainError("Invite could not be revoked")


async def accept_invite(
    session: AsyncSession,
    settings: Settings,
    token: str,
    name: str,
    password: str,
    *,
    ip: str | None = None,
    user_agent: str | None = None,
) -> tuple[User, str, str, int]:
    """Consume an invite and create the user + web session atomically.

    Returns ``(user, session_token, csrf_token, ttl_seconds)``. Invalid/expired/revoked/used
    tokens return the same generic error; a duplicate account race returns 409 (ConflictError).
    """
    cleaned = (token or "").strip()
    if not cleaned:
        raise DomainError(INVALID_INVITE_DETAIL)
    cleaned_name = (name or "").strip()
    if not cleaned_name:
        raise DomainError("Your name is required")
    now = datetime.now(UTC)
    row = await session.scalar(
        select(HouseholdInvite)
        .where(HouseholdInvite.token_hash == hash_token(cleaned))
        .with_for_update()
    )
    if (
        row is None
        or row.accepted_at is not None
        or row.revoked_at is not None
        or as_utc(row.expires_at) <= now
    ):
        raise DomainError(INVALID_INVITE_DETAIL)
    try:
        validate_password_strength(password, email=row.email, name=cleaned_name)
    except ValueError as exc:
        raise DomainError(str(exc)) from exc
    household = await session.get(Household, row.household_id)
    if household is None:
        raise DomainError(INVALID_INVITE_DETAIL)
    existing = await session.scalar(select(User).where(User.email == row.email))
    if existing is not None:
        raise ConflictError(
            "An account with this email already exists. Sign in instead."
        )

    user = User(
        household_id=row.household_id,
        email=row.email,
        name=cleaned_name,
        password_hash=hash_password(password),
        role=row.role,
        active=True,
        last_login_at=now,
    )
    session.add(user)
    try:
        await session.flush()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError(
            "An account with this email already exists. Sign in instead."
        ) from exc
    row.accepted_at = now
    row.accepted_user_id = user.id
    session_token, csrf, ttl = accounts_service.issue_user_session(
        session,
        user,
        settings=settings,
        ip=ip,
        user_agent=user_agent,
    )
    await record_activity(
        session,
        household_id=row.household_id,
        action="invite.accepted",
        summary="Household invite accepted",
        entity_type="invite",
        entity_id=row.id,
        actor=user.email,
        after={"user_id": user.id, "role": row.role},
    )
    await session.commit()
    return user, session_token, csrf, ttl
