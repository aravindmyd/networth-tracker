"""FastAPI dependencies: DB session, session-cookie auth and scoped REST agent tokens."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime

from fastapi import Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.auth.cookies import SESSION_COOKIE
from wealthtracker.auth.rate_limit import api_token_rate_limiter
from wealthtracker.auth.tokens import hash_token
from wealthtracker.config import Settings
from wealthtracker.db import get_session
from wealthtracker.models import User, UserSession
from wealthtracker.services.agent_tokens import (
    AGENT_READ_SCOPE,
    AGENT_WRITE_SCOPE,
    find_active_agent_token,
    parse_stored_scopes,
    touch_agent_token,
    valid_agent_token_format,
)
from wealthtracker.services.audit import reset_activity_context, set_activity_context

settings = Settings()


def _as_utc(value: datetime) -> datetime:
    """SQLite drops tzinfo; restore UTC for expiry comparison."""
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _malformed_auth() -> HTTPException:
    return HTTPException(
        status_code=401,
        detail="Authorization header must use a single Bearer agent token",
        headers={"WWW-Authenticate": 'Bearer error="invalid_request"'},
    )


def _invalid_token() -> HTTPException:
    return HTTPException(
        status_code=401,
        detail="Invalid, expired or revoked agent token",
        headers={"WWW-Authenticate": 'Bearer error="invalid_token"'},
    )


def _authorization_header(request: Request) -> str | None:
    """Return the single Authorization header value, rejecting duplicates/invalid syntax."""
    values = request.headers.getlist("authorization")
    if not values:
        return None
    if len(values) != 1:
        raise _malformed_auth()
    return values[0]


def _session_cookie_auth_only(request: Request) -> None:
    """Sensitive session-only routes must not silently accept a bearer credential."""
    if request.headers.getlist("authorization"):
        raise HTTPException(
            status_code=401,
            detail="Session authentication required",
        )


async def get_current_session(
    request: Request, session: AsyncSession = Depends(get_session)
) -> tuple[User, UserSession]:
    _session_cookie_auth_only(request)
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated")
    row = await session.scalar(
        select(UserSession).where(UserSession.token_hash == hash_token(token))
    )
    if row is None or row.revoked_at is not None or _as_utc(row.expires_at) <= datetime.now(
        UTC
    ):
        raise HTTPException(status_code=401, detail="Session expired or invalid")
    user = await session.get(User, row.user_id)
    if user is None or not user.active:
        raise HTTPException(status_code=401, detail="User inactive")
    return user, row


async def resolve_session_user(request: Request, session: AsyncSession) -> User | None:
    """Return the signed-in active user for a cookie session, or None (browser redirects)."""
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        return None
    row = await session.scalar(
        select(UserSession).where(UserSession.token_hash == hash_token(token))
    )
    if row is None or row.revoked_at is not None or _as_utc(row.expires_at) <= datetime.now(
        UTC
    ):
        return None
    user = await session.get(User, row.user_id)
    if user is None or not user.active:
        return None
    return user


async def get_current_user(pair: tuple[User, UserSession] = Depends(get_current_session)) -> User:
    return pair[0]


def require_owner(user: User) -> User:
    """Return ``user`` when it is an active household owner, else raise 403."""
    if user.role != "owner":
        raise HTTPException(status_code=403, detail="Owner access required")
    return user


async def get_current_owner(user: User = Depends(get_current_user)) -> User:
    """Session-cookie owner dependency for household administration routes.

    Cookie-only (bearer agent tokens cannot manage household administration) and active
    (``get_current_session`` rejects inactive users before this dependency runs).
    """
    return require_owner(user)


async def get_current_household(
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> AsyncIterator[int]:
    """Resolve the tenant for domain REST endpoints.

    Session-cookie requests keep the existing behavior. A request with an ``Authorization``
    header must use a valid, non-revoked hashed REST agent token; the token's household is
    authoritative (never a client-supplied household id). Safe methods need the configured
    read scope and unsafe methods need the write scope. Scope is checked before touching
    ``last_used_at``; a valid in-scope call stamps it atomically only while not revoked.
    Bearer calls are CSRF-exempt because they do not rely on ambient cookie auth, and their
    audit rows are attributed to the token name with ``source="agent"``.
    """
    auth_header = _authorization_header(request)
    if auth_header is not None:
        scheme, separator, credential = auth_header.partition(" ")
        if not separator or scheme.lower() != "bearer" or not credential.strip():
            raise _malformed_auth()
        raw_token = credential.strip()
        if not raw_token or any(character.isspace() for character in raw_token):
            raise _malformed_auth()
        if not valid_agent_token_format(raw_token):
            raise _invalid_token()
        token = await find_active_agent_token(session, raw_token)
        if token is None:
            raise _invalid_token()
        household_id = token.household_id
        token_id = token.id
        token_name = token.name
        token_scopes = parse_stored_scopes(token.scopes)

        required_scope = (
            AGENT_READ_SCOPE
            if request.method in {"GET", "HEAD", "OPTIONS"}
            else AGENT_WRITE_SCOPE
        )
        if required_scope not in token_scopes:
            raise HTTPException(
                status_code=403,
                detail=f"Insufficient scope: {required_scope}",
                headers={
                    "WWW-Authenticate": (
                        f'Bearer error="insufficient_scope", scope="{required_scope}"'
                    )
                },
            )

        # Only a verified active token gets a per-token bucket (never an arbitrary header).
        # max_requests=0 disables the general limiter completely (no store call).
        if settings.api_rate_limit_max_requests > 0:
            decision = await api_token_rate_limiter.hit(
                f"agent:{token_id}",
                max_requests=settings.api_rate_limit_max_requests,
                window_seconds=settings.api_rate_limit_window_seconds,
            )
            if not decision.allowed:
                raise HTTPException(
                    status_code=429,
                    detail="Too many requests. Try again later.",
                    headers={"Retry-After": str(decision.retry_after or 1)},
                )

        # Authentication and scope passed. Update last_used_at atomically only if the token
        # is still active (guards against a concurrent revoke) before running the endpoint.
        if not await touch_agent_token(session, token_id, datetime.now(UTC)):
            await session.rollback()
            raise _invalid_token()
        await session.commit()

        context_token = set_activity_context(source="agent", actor=token_name)
        try:
            yield household_id
        finally:
            reset_activity_context(context_token)
        return

    pair = await get_current_session(request, session)
    yield pair[0].household_id


__all__ = [
    "get_session",
    "get_current_session",
    "resolve_session_user",
    "get_current_user",
    "require_owner",
    "get_current_owner",
    "get_current_household",
]
