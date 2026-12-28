"""API Idempotency-Key storage, conflict detection, and replay middleware."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

from fastapi import Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.auth.cookies import SESSION_COOKIE
from wealthtracker.auth.tokens import hash_token
from wealthtracker.db import session_factory
from wealthtracker.models import IdempotencyKey, User, UserSession
from wealthtracker.services.agent_tokens import (
    find_active_agent_token,
    valid_agent_token_format,
)

IDEMPOTENCY_HEADER = "Idempotency-Key"
REPLAY_HEADER = "Idempotency-Replayed"
MAX_KEY_LENGTH = 200
_KEY_RE = re.compile(r"^[\x21-\x7e]{1,200}$")
_UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_SKIP_PREFIXES = ("/api/v1/auth/", "/api/v1/oauth/")


def valid_idempotency_key(value: str | None) -> str | None:
    """Validate and return a normalized key, or None when invalid."""
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned or len(cleaned) > MAX_KEY_LENGTH or not _KEY_RE.match(cleaned):
        return None
    return cleaned


def hash_request(method: str, path: str, body: bytes) -> str:
    """Return a SHA-256 hex digest binding method, path, and raw request body."""
    digest = hashlib.sha256()
    digest.update(method.upper().encode("utf-8"))
    digest.update(b"\n")
    digest.update(path.encode("utf-8"))
    digest.update(b"\n")
    digest.update(body)
    return digest.hexdigest()


async def lookup_key(
    session: AsyncSession, household_id: int, key: str
) -> IdempotencyKey | None:
    return await session.scalar(
        select(IdempotencyKey).where(
            IdempotencyKey.household_id == household_id,
            IdempotencyKey.key == key,
        )
    )


async def store_response(
    session: AsyncSession,
    *,
    household_id: int,
    key: str,
    method: str,
    path: str,
    request_hash: str,
    status_code: int,
    response_body: str,
    media_type: str = "application/json",
) -> IdempotencyKey:
    record = IdempotencyKey(
        household_id=household_id,
        key=key,
        method=method.upper(),
        path=path,
        request_hash=request_hash,
        status_code=status_code,
        response_body=response_body,
        media_type=media_type,
    )
    session.add(record)
    await session.commit()
    return record


def _as_utc(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


async def _resolve_household_id(request: Request, session: AsyncSession) -> int | None:
    auth_values = request.headers.getlist("authorization")
    if len(auth_values) == 1:
        parts = auth_values[0].split(None, 1)
        if len(parts) == 2 and parts[0].lower() == "bearer":
            token = parts[1].strip()
            if valid_agent_token_format(token):
                agent_row = await find_active_agent_token(session, token)
                if agent_row is not None:
                    return agent_row.household_id
        return None
    if len(auth_values) > 1:
        return None
    cookie = request.cookies.get(SESSION_COOKIE)
    if not cookie:
        return None
    row = await session.scalar(
        select(UserSession).where(UserSession.token_hash == hash_token(cookie))
    )
    if row is None or row.revoked_at is not None or _as_utc(row.expires_at) <= datetime.now(UTC):
        return None
    user = await session.get(User, row.user_id)
    if user is None or not user.active:
        return None
    return user.household_id


async def idempotency_middleware(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    if request.method not in _UNSAFE_METHODS:
        return await call_next(request)
    path = request.url.path
    if not path.startswith("/api/v1/") or path.startswith(_SKIP_PREFIXES):
        return await call_next(request)

    raw_keys = request.headers.getlist(IDEMPOTENCY_HEADER)
    if not raw_keys:
        return await call_next(request)
    if len(raw_keys) > 1:
        return JSONResponse(
            status_code=400,
            content={"detail": "Duplicate Idempotency-Key headers are not allowed"},
        )
    key = valid_idempotency_key(raw_keys[0])
    if key is None:
        return JSONResponse(
            status_code=400,
            content={"detail": "Idempotency-Key must be 1 to 200 printable ASCII characters"},
        )

    body = await request.body()
    req_hash = hash_request(request.method, path, body)

    async with session_factory()() as session:
        household_id = await _resolve_household_id(request, session)
        if household_id is None:
            return await call_next(request)
        existing = await lookup_key(session, household_id, key)
        if existing is not None:
            if existing.request_hash != req_hash:
                return JSONResponse(
                    status_code=409,
                    content={
                        "detail": "Idempotency-Key was already used with a different request"
                    },
                )
            return Response(
                content=existing.response_body,
                status_code=existing.status_code,
                media_type=existing.media_type,
                headers={REPLAY_HEADER: "true"},
            )

    response = await call_next(request)
    if 200 <= response.status_code < 300:
        chunks = [chunk async for chunk in response.body_iterator]  # type: ignore[attr-defined]
        raw_body = b"".join(chunks)
        media_type = response.media_type or "application/json"
        if len(raw_body) <= 1_048_576:
            async with session_factory()() as session:
                try:
                    await store_response(
                        session,
                        household_id=household_id,
                        key=key,
                        method=request.method,
                        path=path,
                        request_hash=req_hash,
                        status_code=response.status_code,
                        response_body=raw_body.decode("utf-8", errors="replace"),
                        media_type=media_type,
                    )
                except IntegrityError:
                    await session.rollback()
        return Response(
            content=raw_body,
            status_code=response.status_code,
            headers=dict(response.headers),
            media_type=media_type,
        )
    return response
