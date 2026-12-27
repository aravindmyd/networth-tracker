"""REST agent-token lifecycle: create/list/revoke plus hashed bearer verification."""

from __future__ import annotations

import hmac
import re
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.auth.tokens import generate_agent_token, hash_token
from wealthtracker.config import Settings
from wealthtracker.models import AgentToken, User
from wealthtracker.schemas import AgentTokenCreate
from wealthtracker.services.audit import record_activity
from wealthtracker.services.errors import DomainError, NotFoundError

MAX_TOKEN_LENGTH = 512
DEFAULT_AGENT_TOKEN_TTL_DAYS = 90
AGENT_TOKEN_PREFIX = "wt_agent_"
AGENT_READ_SCOPE = "wealth:read"
AGENT_WRITE_SCOPE = "wealth:write"
_AGENT_TOKEN_RE = re.compile(r"^wt_agent_[A-Za-z0-9_-]{1,500}$")


def supported_scopes(settings: Settings | None = None) -> list[str]:
    """REST agent tokens use fixed read/write scopes (MCP OAuth scopes stay configurable)."""
    del settings
    return [AGENT_READ_SCOPE, AGENT_WRITE_SCOPE]


def valid_agent_token_format(raw_token: str) -> bool:
    """Cheap pre-DB validation: prefix, ASCII-safe token characters and length cap."""
    return bool(
        raw_token
        and len(raw_token) <= MAX_TOKEN_LENGTH
        and raw_token.isascii()
        and _AGENT_TOKEN_RE.fullmatch(raw_token)
    )


def _scope_parts(raw: list[str] | str | None) -> list[str]:
    items: list[str] = [raw] if isinstance(raw, str) else list(raw or [])
    scopes: list[str] = []
    for item in items:
        if not isinstance(item, str):
            raise DomainError("scopes must be strings")
        for part in item.split():
            cleaned = part.strip()
            if cleaned and cleaned not in scopes:
                scopes.append(cleaned)
    return scopes


def validate_scopes(
    raw: list[str] | str | None,
    *,
    settings: Settings | None = None,
) -> list[str]:
    """Trim/dedupe requested scopes and reject unsupported values; default to read-only."""
    supported = supported_scopes(settings)
    if raw is None:
        return [AGENT_READ_SCOPE]
    scopes = _scope_parts(raw)
    if not scopes:
        raise DomainError("at least one scope is required")
    invalid = [scope for scope in scopes if scope not in supported]
    if invalid:
        raise DomainError(f"unsupported scope: {', '.join(invalid)}")
    return scopes


def parse_stored_scopes(value: str | None) -> list[str]:
    scopes: list[str] = []
    for part in str(value or "").split():
        cleaned = part.strip()
        if cleaned and cleaned not in scopes:
            scopes.append(cleaned)
    return scopes


def validate_name(raw: str) -> str:
    name = raw.strip()
    if not name:
        raise DomainError("agent token name is required")
    if len(name) > 120:
        raise DomainError("agent token name is too long (max 120 characters)")
    if any(ord(char) < 32 or ord(char) == 127 for char in name):
        raise DomainError("agent token name must not contain control characters")
    return name


def _as_utc(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def is_agent_token_expired(
    token: AgentToken, now: datetime | None = None
) -> bool:
    """Return True when the token has an expiry timestamp at or before ``now``."""
    if token.expires_at is None:
        return False
    current = now if now is not None else datetime.now(UTC)
    return _as_utc(token.expires_at) <= current


def present_agent_token(token: AgentToken) -> dict[str, Any]:
    """Safe API representation; never includes token_hash or plaintext."""
    revoked = bool(token.revoked)
    expired = is_agent_token_expired(token)
    return {
        "id": token.id,
        "name": token.name,
        "scopes": parse_stored_scopes(token.scopes),
        "last_used_at": (
            _as_utc(token.last_used_at) if token.last_used_at is not None else None
        ),
        "expires_at": (
            _as_utc(token.expires_at) if token.expires_at is not None else None
        ),
        "revoked": revoked,
        "active": not revoked and not expired,
    }


async def list_agent_tokens(session: AsyncSession, household_id: int) -> list[AgentToken]:
    query = (
        select(AgentToken)
        .where(AgentToken.household_id == household_id)
        .order_by(AgentToken.id.desc())
    )
    return list((await session.execute(query)).scalars().all())


async def create_agent_token(
    session: AsyncSession,
    household_id: int,
    payload: AgentTokenCreate,
    *,
    settings: Settings | None = None,
    actor: str | None = None,
    source: str = "web",
    created_by_user_id: int | None = None,
) -> tuple[AgentToken, str]:
    if created_by_user_id is not None:
        creator = await session.scalar(
            select(User)
            .where(User.id == created_by_user_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if (
            creator is None
            or not creator.active
            or creator.role != "owner"
            or creator.household_id != household_id
        ):
            raise DomainError("Only an active household owner can create agent tokens")
    name = validate_name(payload.name)
    raw_scopes: list[str] | str | None = payload.scopes
    if raw_scopes is None and payload.scope is not None:
        raw_scopes = payload.scope
    scopes = validate_scopes(raw_scopes, settings=settings)

    plaintext = ""
    digest = ""
    for _ in range(5):
        plaintext = generate_agent_token()
        digest = hash_token(plaintext)
        duplicate = await session.scalar(
            select(AgentToken.id).where(AgentToken.token_hash == digest)
        )
        if duplicate is None:
            break
    else:  # pragma: no cover - cryptographic collision is practically impossible
        raise DomainError("could not generate a unique agent token")

    ttl_days = (
        settings.agent_token_ttl_days
        if settings is not None
        else DEFAULT_AGENT_TOKEN_TTL_DAYS
    )
    expires_at = datetime.now(UTC) + timedelta(days=ttl_days)

    token = AgentToken(
        household_id=household_id,
        name=name,
        token_hash=digest,
        scopes=" ".join(scopes),
        expires_at=expires_at,
        revoked=False,
        created_by_user_id=created_by_user_id,
    )
    session.add(token)
    await session.flush()
    await record_activity(
        session,
        household_id=household_id,
        action="agent.token_created",
        summary=f"Agent token {name} created ({' '.join(scopes)})",
        entity_type="agent_token",
        entity_id=token.id,
        actor=actor,
        source=source,
    )
    await session.commit()
    return token, plaintext


async def revoke_agent_token(
    session: AsyncSession,
    household_id: int,
    token_id: int,
    *,
    actor: str | None = None,
    source: str = "web",
) -> AgentToken:
    token = await session.get(AgentToken, token_id)
    if token is None or token.household_id != household_id:
        raise NotFoundError("agent token not found")
    if not token.revoked:
        token.revoked = True
        await record_activity(
            session,
            household_id=household_id,
            action="agent.token_revoked",
            summary=f"Agent token {token.name} revoked",
            entity_type="agent_token",
            entity_id=token.id,
            actor=actor,
            source=source,
        )
    await session.commit()
    return token


async def revoke_household_agent_tokens(
    session: AsyncSession,
    household_id: int,
) -> int:
    """Revoke every active agent token belonging to a household without committing."""
    tokens = (
        (
            await session.execute(
                select(AgentToken).where(
                    AgentToken.household_id == household_id,
                    AgentToken.revoked.is_(False),
                )
            )
        )
        .scalars()
        .all()
    )
    for token in tokens:
        token.revoked = True
    return len(tokens)


async def find_active_agent_token(
    session: AsyncSession, raw_token: str
) -> AgentToken | None:
    """Look up a bearer token by its SHA-256 hash and reject revoked/expired/malformed values."""
    if not valid_agent_token_format(raw_token):
        return None
    digest = hash_token(raw_token)
    token = await session.scalar(
        select(AgentToken).where(AgentToken.token_hash == digest)
    )
    if token is None or token.revoked or is_agent_token_expired(token):
        return None
    if not hmac.compare_digest(token.token_hash, digest):
        return None
    if token.created_by_user_id is not None:
        creator = await session.get(User, token.created_by_user_id)
        if creator is None or not creator.active or creator.role != "owner":
            return None
    return token


async def touch_agent_token(
    session: AsyncSession,
    token_id: int,
    used_at: datetime | None = None,
) -> bool:
    """Atomically stamp last_used_at only if the token is still active and unexpired."""
    now = used_at or datetime.now(UTC)
    updated = await session.scalar(
        update(AgentToken)
        .where(
            AgentToken.id == token_id,
            AgentToken.revoked.is_(False),
            or_(AgentToken.expires_at.is_(None), AgentToken.expires_at > now),
        )
        .values(last_used_at=now)
        .returning(AgentToken.id)
        .execution_options(synchronize_session=False)
    )
    return updated is not None


def token_has_scope(token: AgentToken, required_scope: str) -> bool:
    return required_scope in parse_stored_scopes(token.scopes)
