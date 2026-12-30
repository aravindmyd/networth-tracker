"""OAuth 2.1 helpers for the MCP authorization and resource servers.

Opaque tokens, authorization codes and PKCE challenges are generated with
``secrets``; only SHA-256 hashes of codes/tokens are stored. This module contains
the pure validation/derivation helpers plus DB lookups shared by the OAuth routes
and the MCP bearer-authentication wrapper.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.auth.tokens import hash_token
from wealthtracker.config import Settings
from wealthtracker.models import OAuthAuthCode, OAuthClient, OAuthToken, User

AUTH_CODE_TTL_SECONDS = 10 * 60
_LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}
_PKCE_CHALLENGE_RE = re.compile(r"^[A-Za-z0-9_-]{43,128}$")
_PKCE_VERIFIER_RE = re.compile(r"^[A-Za-z0-9._~-]{43,128}$")


class OAuthValidationError(ValueError):
    """A client-supplied OAuth parameter failed validation."""


@dataclass(slots=True)
class IssuedTokens:
    access_token: str
    refresh_token: str | None
    access_expires_at: datetime
    refresh_expires_at: datetime | None
    scopes: list[str]
    audience: str


@dataclass(slots=True)
class TokenPrincipal:
    token: OAuthToken
    user: User
    client: OAuthClient


def utcnow() -> datetime:
    return datetime.now(UTC)


def as_utc(value: datetime) -> datetime:
    """SQLite drops timezone info; restore UTC for expiry comparisons."""
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def supported_scopes(settings: Settings) -> list[str]:
    scopes: list[str] = []
    for raw in (settings.mcp_read_scope, settings.mcp_write_scope):
        scope = raw.strip()
        if scope and scope not in scopes:
            scopes.append(scope)
    return scopes


def parse_scopes(value: str | None) -> list[str]:
    if not value:
        return []
    scopes: list[str] = []
    for part in value.split():
        if part not in scopes:
            scopes.append(part)
    return scopes


def scope_string(scopes: list[str]) -> str:
    return " ".join(scopes)


def _strip_slash(value: str) -> str:
    return value.rstrip("/")


def canonical_base_url(settings: Settings, base_url: str) -> str:
    configured = _strip_slash(settings.public_base_url.strip())
    return configured or _strip_slash(base_url)


def _valid_forwarded_proto(raw: str) -> str | None:
    token = raw.split(",", 1)[0].strip().lower()
    return token if token in {"http", "https"} else None


def _valid_forwarded_host(raw: str) -> str | None:
    token = raw.split(",", 1)[0].strip()
    if not token:
        return None
    if any(
        ch.isspace() or ord(ch) < 32 or ord(ch) == 127 or ch in "/\\@?#"
        for ch in token
    ):
        return None
    parsed = urlsplit(f"http://{token}")
    if not parsed.hostname:
        return None
    try:
        _ = parsed.port
    except ValueError:
        return None
    return token


def _forwarded_base_url(
    headers: Mapping[str, str], fallback_scheme: str, fallback_host: str
) -> str:
    scheme = _valid_forwarded_proto(headers.get("x-forwarded-proto", "")) or fallback_scheme
    host = _valid_forwarded_host(headers.get("x-forwarded-host", "")) or fallback_host
    return _strip_slash(f"{scheme}://{host}")


def request_base_url(request: Any, settings: Settings) -> str:
    configured = _strip_slash(settings.public_base_url.strip())
    if configured:
        return configured
    parsed = urlsplit(str(request.base_url))
    fallback_scheme = parsed.scheme or "http"
    fallback_host = parsed.netloc or "localhost"
    headers = {k.lower(): v for k, v in request.headers.items()}
    return _forwarded_base_url(headers, fallback_scheme, fallback_host)


def scope_base_url(scope: dict[str, Any], settings: Settings) -> str:
    configured = _strip_slash(settings.public_base_url.strip())
    if configured:
        return configured
    headers = {
        key.decode("latin-1").lower(): value.decode("latin-1")
        for key, value in (scope.get("headers") or [])
    }
    fallback_scheme = str(scope.get("scheme") or "http")
    fallback_host = headers.get("host", "").strip()
    if not fallback_host:
        server = scope.get("server")
        if isinstance(server, (tuple, list)) and len(server) == 2 and server[0]:
            fallback_host = f"{server[0]}:{server[1]}"
        else:
            fallback_host = "localhost"
    return _forwarded_base_url(headers, fallback_scheme, fallback_host)


def canonical_resource(base_url: str) -> str:
    return f"{_strip_slash(base_url)}/mcp/"


def protected_resource_metadata_url(base_url: str) -> str:
    return f"{_strip_slash(base_url)}/.well-known/oauth-protected-resource"


def authorization_server_metadata_url(base_url: str) -> str:
    return f"{_strip_slash(base_url)}/.well-known/oauth-authorization-server"


def normalize_resource_indicator(value: str | None, base_url: str) -> str | None:
    """Return the canonical MCP resource for a valid RFC 8707 resource value."""
    canonical = canonical_resource(base_url)
    if not value:
        return None
    if _strip_slash(value.strip()) == _strip_slash(canonical):
        return canonical
    return None


def protected_resource_metadata(settings: Settings, base_url: str) -> dict[str, Any]:
    base = _strip_slash(base_url)
    return {
        "resource": canonical_resource(base),
        "authorization_servers": [canonical_base_url(settings, base)],
        "scopes_supported": supported_scopes(settings),
        "bearer_methods_supported": ["header"],
        "resource_name": f"{settings.app_name} MCP server",
        "resource_documentation": f"{base}/docs",
        "authorization_server_documentation": authorization_server_metadata_url(base),
    }


def authorization_server_metadata(settings: Settings, base_url: str) -> dict[str, Any]:
    base = canonical_base_url(settings, base_url)
    return {
        "issuer": base,
        "authorization_endpoint": f"{base}/oauth/authorize",
        "token_endpoint": f"{base}/oauth/token",
        "registration_endpoint": f"{base}/oauth/register",
        "revocation_endpoint": f"{base}/oauth/revoke",
        "response_types_supported": ["code"],
        "grant_types_supported": ["authorization_code", "refresh_token"],
        "token_endpoint_auth_methods_supported": ["none"],
        "revocation_endpoint_auth_methods_supported": ["none"],
        "code_challenge_methods_supported": ["S256"],
        "scopes_supported": supported_scopes(settings),
        "service_documentation": f"{base}/docs",
    }


def valid_pkce_challenge(value: str | None) -> bool:
    return bool(value and _PKCE_CHALLENGE_RE.fullmatch(value))


def valid_code_verifier(value: str | None) -> bool:
    return bool(value and _PKCE_VERIFIER_RE.fullmatch(value))


def pkce_s256(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def verify_pkce(verifier: str | None, challenge: str) -> bool:
    if not valid_code_verifier(verifier) or not verifier:
        return False
    return hmac.compare_digest(pkce_s256(verifier), challenge)


def validate_redirect_uri(uri: str) -> str:
    """Validate a redirect URI: HTTPS, or HTTP only for loopback development clients.

    Fragments, credentials, wildcards and malformed ports are rejected. Registration
    and authorization compare the full URI string exactly.
    """
    if not isinstance(uri, str) or not uri:
        raise OAuthValidationError("redirect_uri must be a non-empty string")
    if uri != uri.strip() or len(uri) > 512:
        raise OAuthValidationError("redirect_uri is malformed or too long")
    if any(character.isspace() or ord(character) < 32 for character in uri):
        raise OAuthValidationError("redirect_uri must not contain whitespace or control characters")
    if "\\" in uri:
        raise OAuthValidationError("redirect_uri must not contain backslashes")
    parsed = urlsplit(uri)
    if parsed.scheme not in {"http", "https"}:
        raise OAuthValidationError("redirect_uri must use https (or http on localhost)")
    if parsed.username is not None or parsed.password is not None:
        raise OAuthValidationError("redirect_uri must not contain credentials")
    if parsed.fragment:
        raise OAuthValidationError("redirect_uri must not contain a fragment")
    if not parsed.hostname or "*" in parsed.netloc:
        raise OAuthValidationError("redirect_uri must have an exact host")
    try:
        _ = parsed.port
    except ValueError as exc:
        raise OAuthValidationError("redirect_uri has an invalid port") from exc
    if parsed.scheme == "http" and parsed.hostname.lower() not in _LOOPBACK_HOSTS:
        raise OAuthValidationError("redirect_uri must use https unless it targets localhost")
    return uri


def new_client_id() -> str:
    return "wtc_" + secrets.token_urlsafe(18)


def new_authorization_code() -> str:
    return "wt_ac_" + secrets.token_urlsafe(32)


def new_access_token() -> str:
    return "wt_at_" + secrets.token_urlsafe(32)


def new_refresh_token() -> str:
    return "wt_rt_" + secrets.token_urlsafe(32)


def new_family_id() -> str:
    return secrets.token_hex(16)


def is_expired(expires_at: datetime, now: datetime | None = None) -> bool:
    return as_utc(expires_at) <= (now or utcnow())


async def get_client(session: AsyncSession, client_id: str | None) -> OAuthClient | None:
    if not client_id:
        return None
    return await session.get(OAuthClient, client_id)


async def issue_token_pair(
    session: AsyncSession,
    *,
    client: OAuthClient,
    user_id: int,
    household_id: int,
    scopes: list[str],
    audience: str,
    settings: Settings,
    family_id: str | None = None,
    include_refresh: bool = True,
    now: datetime | None = None,
) -> IssuedTokens:
    issued_at = now or utcnow()
    family = family_id or new_family_id()
    access_raw = new_access_token()
    access_expires = issued_at + timedelta(minutes=settings.access_token_ttl_min)
    session.add(
        OAuthToken(
            token_hash=hash_token(access_raw),
            kind="access",
            family_id=family,
            client_id=client.client_id,
            user_id=user_id,
            household_id=household_id,
            scopes=list(scopes),
            audience=audience,
            expires_at=access_expires,
            created_at=issued_at,
        )
    )
    refresh_raw: str | None = None
    refresh_expires: datetime | None = None
    if include_refresh and "refresh_token" in (client.grant_types or []):
        refresh_raw = new_refresh_token()
        refresh_expires = issued_at + timedelta(days=settings.refresh_token_ttl_days)
        session.add(
            OAuthToken(
                token_hash=hash_token(refresh_raw),
                kind="refresh",
                family_id=family,
                client_id=client.client_id,
                user_id=user_id,
                household_id=household_id,
                scopes=list(scopes),
                audience=audience,
                expires_at=refresh_expires,
                created_at=issued_at,
            )
        )
    return IssuedTokens(
        access_token=access_raw,
        refresh_token=refresh_raw,
        access_expires_at=access_expires,
        refresh_expires_at=refresh_expires,
        scopes=list(scopes),
        audience=audience,
    )


async def revoke_family(
    session: AsyncSession, family_id: str, now: datetime | None = None
) -> None:
    current = now or utcnow()
    await session.execute(
        update(OAuthToken)
        .where(OAuthToken.family_id == family_id, OAuthToken.revoked_at.is_(None))
        .values(revoked_at=current)
    )
    # Invalidate any still-pending authorization code in the same family so revoking a grant
    # cannot leave an unused code exchangeable for fresh tokens.
    await session.execute(
        update(OAuthAuthCode)
        .where(OAuthAuthCode.family_id == family_id, OAuthAuthCode.used_at.is_(None))
        .values(used_at=current)
    )


async def revoke_access_tokens_in_family(
    session: AsyncSession, family_id: str, now: datetime | None = None
) -> None:
    await session.execute(
        update(OAuthToken)
        .where(
            OAuthToken.family_id == family_id,
            OAuthToken.kind == "access",
            OAuthToken.revoked_at.is_(None),
        )
        .values(revoked_at=now or utcnow())
    )


async def revoke_user_oauth_grants(
    session: AsyncSession, user_id: int, now: datetime | None = None
) -> tuple[int, int]:
    """Revoke all active OAuth access/refresh tokens and pending auth codes for a user.

    Used when credentials change (password reset/change) so previously issued MCP tokens
    and half-finished authorization flows cannot outlive the old password. Used auth codes
    are kept for replay detection.
    """
    timestamp = now or utcnow()
    tokens = (
        (
            await session.execute(
                select(OAuthToken).where(
                    OAuthToken.user_id == user_id,
                    OAuthToken.revoked_at.is_(None),
                )
            )
        )
        .scalars()
        .all()
    )
    for token in tokens:
        token.revoked_at = timestamp
    codes = (
        (
            await session.execute(
                select(OAuthAuthCode).where(
                    OAuthAuthCode.user_id == user_id,
                    OAuthAuthCode.used_at.is_(None),
                )
            )
        )
        .scalars()
        .all()
    )
    for code in codes:
        await session.delete(code)
    return len(tokens), len(codes)


async def purge_expired_oauth_records(
    session: AsyncSession, now: datetime | None = None
) -> None:
    """Opportunistically delete expired authorization codes and tokens.

    Rows are unusable after expiry, so cleanup is safe at any time. Called on token
    issuance/rotation and consent approval; no extra migration or scheduler is needed.
    """
    current = now or utcnow()
    await session.execute(
        delete(OAuthAuthCode)
        .where(OAuthAuthCode.expires_at <= current)
        .execution_options(synchronize_session=False)
    )
    await session.execute(
        delete(OAuthToken)
        .where(OAuthToken.expires_at <= current)
        .execution_options(synchronize_session=False)
    )


async def find_token_by_raw(session: AsyncSession, raw_token: str, kind: str) -> OAuthToken | None:
    return await session.scalar(
        select(OAuthToken).where(
            OAuthToken.token_hash == hash_token(raw_token),
            OAuthToken.kind == kind,
        )
    )


async def validate_access_token(
    session: AsyncSession,
    raw_token: str,
    audience: str,
    now: datetime | None = None,
) -> TokenPrincipal | None:
    token = await find_token_by_raw(session, raw_token, "access")
    if token is None or token.revoked_at is not None:
        return None
    current = now or utcnow()
    if is_expired(token.expires_at, current):
        return None
    if token.audience != audience:
        return None
    user = await session.get(User, token.user_id)
    if user is None or not user.active or user.household_id != token.household_id:
        return None
    client = await session.get(OAuthClient, token.client_id)
    if client is None:
        return None
    return TokenPrincipal(token=token, user=user, client=client)


async def valid_auth_code(
    session: AsyncSession,
    raw_code: str,
) -> OAuthAuthCode | None:
    return await session.scalar(
        select(OAuthAuthCode).where(OAuthAuthCode.code_hash == hash_token(raw_code))
    )
