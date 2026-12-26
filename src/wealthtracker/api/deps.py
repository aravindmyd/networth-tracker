"""FastAPI dependencies: DB session + session-cookie auth."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.auth.cookies import SESSION_COOKIE
from wealthtracker.auth.tokens import hash_token
from wealthtracker.db import get_session
from wealthtracker.models import User, UserSession


def _as_utc(value: datetime) -> datetime:
    """SQLite drops tzinfo; restore UTC for expiry comparison."""
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


async def get_current_session(
    request: Request, session: AsyncSession = Depends(get_session)
) -> tuple[User, UserSession]:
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


async def get_current_household(user: User = Depends(get_current_user)) -> int:
    return user.household_id


__all__ = [
    "get_session",
    "get_current_session",
    "resolve_session_user",
    "get_current_user",
    "get_current_household",
]
