"""OAuth 2.1 authorization server, metadata and consent routes for MCP.

Public flow for MCP clients:
- GET /.well-known/oauth-protected-resource (and path-specific aliases)
- GET /.well-known/oauth-authorization-server
- POST /oauth/register (RFC 7591 public clients; PKCE only)
- GET /oauth/authorize (redirects to the signed-in consent screen)
- POST /oauth/token (authorization_code + refresh_token rotation)
- POST /oauth/revoke

Browser consent and token management use the normal cookie + CSRF protected API:
- GET/POST /api/v1/oauth/consent
- GET /api/v1/oauth/tokens and DELETE /api/v1/oauth/tokens/{id}
"""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Literal
from urllib.parse import parse_qsl, unquote, urlencode, urlsplit, urlunsplit

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.api.deps import get_current_user, get_session, resolve_session_user
from wealthtracker.auth.rate_limit import (
    LoginRateLimiter,
    RateLimitUnavailableError,
    normalize_client_ip,
)
from wealthtracker.auth.tokens import hash_token
from wealthtracker.config import Settings
from wealthtracker.errors import REST_ERROR_RESPONSES, SERVER_ERROR_MESSAGE, error_response
from wealthtracker.models import OAuthAuthCode, OAuthClient, OAuthToken, User
from wealthtracker.oauth import (
    AUTH_CODE_TTL_SECONDS,
    OAuthValidationError,
    as_utc,
    authorization_server_metadata,
    canonical_resource,
    find_token_by_raw,
    get_client,
    is_expired,
    issue_token_pair,
    new_authorization_code,
    new_client_id,
    new_family_id,
    normalize_resource_indicator,
    parse_scopes,
    protected_resource_metadata,
    purge_expired_oauth_records,
    request_base_url,
    revoke_access_tokens_in_family,
    revoke_family,
    scope_string,
    supported_scopes,
    utcnow,
    valid_auth_code,
    valid_pkce_challenge,
    validate_redirect_uri,
    verify_pkce,
)
from wealthtracker.services import accounts as accounts_service
from wealthtracker.services.audit import record_activity

router = APIRouter(tags=["oauth"])
settings = Settings()

oauth_register_limiter = LoginRateLimiter("oauth-register")
oauth_token_limiter = LoginRateLimiter("oauth-token")
oauth_consent_limiter = LoginRateLimiter("oauth-consent")

SCOPE_LABELS = {
    "wealth:read": (
        "Read household data",
        "Net worth, assets, loans and recent transactions.",
    ),
    "wealth:write": (
        "Create and update records",
        "Add and value assets, dispose assets, create loans, record payments and close loans.",
    ),
}
ALLOWED_GRANT_TYPES = {"authorization_code", "refresh_token"}


class OAuthConsentDecision(BaseModel):
    response_type: str = "code"
    client_id: str
    redirect_uri: str
    scope: str | None = None
    state: str | None = None
    code_challenge: str
    code_challenge_method: str = "S256"
    resource: str | None = None
    decision: Literal["approve", "deny"]


@dataclass(slots=True)
class ValidatedAuthorization:
    client: OAuthClient
    redirect_uri: str
    scopes: list[str]
    state: str | None
    code_challenge: str
    code_challenge_method: str
    resource: str


class AuthorizationRequestError(Exception):
    def __init__(
        self,
        error: str,
        description: str,
        *,
        redirect_uri: str | None = None,
        state: str | None = None,
    ) -> None:
        super().__init__(description)
        self.error = error
        self.description = description
        self.redirect_uri = redirect_uri
        self.state = state


def _no_store_headers(extra: dict[str, str] | None = None) -> dict[str, str]:
    headers = {"Cache-Control": "no-store", "Pragma": "no-cache"}
    if extra:
        headers.update(extra)
    return headers


def _json_response(
    payload: dict[str, Any] | list[Any], status_code: int = 200
) -> JSONResponse:
    return JSONResponse(
        payload, status_code=status_code, headers=_no_store_headers()
    )


def _oauth_error(
    status_code: int,
    error: str,
    description: str,
    *,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    safe_description = SERVER_ERROR_MESSAGE if status_code >= 500 else description
    return JSONResponse(
        {"error": error, "error_description": safe_description},
        status_code=status_code,
        headers=_no_store_headers(headers),
    )


def _append_query(uri: str, params: dict[str, str | None]) -> str:
    parsed = urlsplit(uri)
    pairs = parse_qsl(parsed.query, keep_blank_values=True)
    pairs.extend((key, value) for key, value in params.items() if value is not None)
    query = urlencode(pairs)
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, query, ""))


def _authorization_redirect_error(error: AuthorizationRequestError) -> RedirectResponse:
    assert error.redirect_uri is not None
    location = _append_query(
        error.redirect_uri,
        {
            "error": error.error,
            "error_description": error.description,
            "state": error.state,
        },
    )
    return RedirectResponse(
        location, status_code=303, headers=_no_store_headers()
    )


async def _read_params(request: Request) -> dict[str, str]:
    content_type = (request.headers.get("content-type") or "").lower()
    if "application/json" in content_type:
        data = await _read_json_body(request)
        if not isinstance(data, dict):
            raise OAuthValidationError("JSON object required")
        params: dict[str, str] = {}
        for key, value in data.items():
            if not isinstance(key, str) or not isinstance(value, str):
                raise OAuthValidationError("Parameters must be strings")
            params[key] = value
        return params
    try:
        form = await request.form()
    except Exception as exc:
        raise OAuthValidationError("Invalid form body") from exc
    params = {}
    for key, value in form.multi_items():
        if key in params:
            raise OAuthValidationError(f"Duplicate parameter: {key}")
        if not isinstance(value, str):
            raise OAuthValidationError("Parameters must be strings")
        params[str(key)] = value
    return params


async def validate_authorization_request(
    session: AsyncSession,
    params: dict[str, str],
    base_url: str,
) -> ValidatedAuthorization:
    client_id = (params.get("client_id") or "").strip()
    redirect_uri = params.get("redirect_uri") or ""
    state = params.get("state")
    if not client_id or not redirect_uri:
        raise AuthorizationRequestError(
            "invalid_request", "client_id and redirect_uri are required"
        )
    client = await get_client(session, client_id)
    if client is None:
        raise AuthorizationRequestError("invalid_client", "Unknown OAuth client")
    if redirect_uri not in (client.redirect_uris or []):
        raise AuthorizationRequestError(
            "invalid_request", "redirect_uri is not registered for this client"
        )

    response_type = params.get("response_type") or ""
    if response_type != "code":
        raise AuthorizationRequestError(
            "unsupported_response_type",
            "Only response_type=code is supported",
            redirect_uri=redirect_uri,
            state=state,
        )

    code_challenge = params.get("code_challenge") or ""
    code_challenge_method = params.get("code_challenge_method") or ""
    if code_challenge_method != "S256" or not valid_pkce_challenge(code_challenge):
        raise AuthorizationRequestError(
            "invalid_request",
            "PKCE with code_challenge_method=S256 is required",
            redirect_uri=redirect_uri,
            state=state,
        )

    requested_scopes = parse_scopes(params.get("scope"))
    allowed_scopes = list(client.scopes or [])
    supported = supported_scopes(settings)
    if not requested_scopes:
        requested_scopes = [
            scope
            for scope in [settings.mcp_read_scope]
            if scope in supported and scope in allowed_scopes
        ] or list(allowed_scopes)
    if (
        not requested_scopes
        or any(scope not in supported for scope in requested_scopes)
        or any(scope not in allowed_scopes for scope in requested_scopes)
    ):
        raise AuthorizationRequestError(
            "invalid_scope",
            "Requested scope is not allowed for this client",
            redirect_uri=redirect_uri,
            state=state,
        )

    resource_value = params.get("resource")
    if resource_value:
        resource = normalize_resource_indicator(resource_value, base_url)
        if resource is None:
            raise AuthorizationRequestError(
                "invalid_target",
                "resource must be the canonical MCP resource for this server",
                redirect_uri=redirect_uri,
                state=state,
            )
    else:
        resource = canonical_resource(base_url)

    return ValidatedAuthorization(
        client=client,
        redirect_uri=redirect_uri,
        scopes=requested_scopes,
        state=state,
        code_challenge=code_challenge,
        code_challenge_method="S256",
        resource=resource,
    )


def _no_duplicate_object_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise OAuthValidationError(f"Duplicate parameter: {key}")
        result[key] = value
    return result


async def _read_json_body(request: Request) -> Any:
    raw = await request.body()
    try:
        return json.loads(raw, object_pairs_hook=_no_duplicate_object_pairs)
    except OAuthValidationError:
        raise
    except Exception as exc:
        raise OAuthValidationError("JSON body required") from exc


def _client_ip(request: Request) -> str:
    return normalize_client_ip(request.client.host if request.client else None)


async def _check_oauth_rate_limit(
    request: Request,
    limiter: LoginRateLimiter,
    prefix: str,
    max_requests: int,
) -> JSONResponse | None:
    window = settings.oauth_rate_limit_window_seconds
    key = f"{prefix}|{_client_ip(request)}"
    try:
        decision = await limiter.hit(
            key, max_requests=max_requests, window_seconds=window
        )
    except RateLimitUnavailableError as exc:
        return error_response(
            status_code=503,
            code="service_unavailable",
            message=SERVER_ERROR_MESSAGE,
            request=request,
            headers={"Retry-After": "1"},
            exception=exc,
        )
    if not decision.allowed:
        return error_response(
            status_code=429,
            code="rate_limited",
            message="Too many requests. Try again later.",
            request=request,
            headers={"Retry-After": str(decision.retry_after or 1)},
        )
    return None


def _metadata_params(request: Request) -> dict[str, str]:
    params: dict[str, str] = {}
    for key, value in request.query_params.multi_items():
        if key in params:
            raise AuthorizationRequestError(
                "invalid_request", f"Duplicate parameter: {key}"
            )
        params[key] = value
    return params


def _require_mcp_enabled() -> None:
    if not settings.mcp_enabled:
        raise HTTPException(
            status_code=404,
            detail="MCP is disabled",
            headers=_no_store_headers(),
        )


# --- Discovery metadata ---


@router.get(
    "/.well-known/oauth-protected-resource",
    dependencies=[Depends(_require_mcp_enabled)],
)
@router.get(
    "/.well-known/oauth-protected-resource/mcp",
    dependencies=[Depends(_require_mcp_enabled)],
)
@router.get(
    "/.well-known/oauth-protected-resource/mcp/",
    dependencies=[Depends(_require_mcp_enabled)],
)
async def protected_resource_metadata_route(request: Request) -> JSONResponse:
    base = request_base_url(request, settings)
    return _json_response(protected_resource_metadata(settings, base))


@router.get(
    "/.well-known/oauth-authorization-server",
    dependencies=[Depends(_require_mcp_enabled)],
)
@router.get(
    "/.well-known/openid-configuration",
    dependencies=[Depends(_require_mcp_enabled)],
)
async def authorization_server_metadata_route(request: Request) -> JSONResponse:
    base = request_base_url(request, settings)
    return _json_response(authorization_server_metadata(settings, base))


# --- Dynamic client registration ---


@router.post("/oauth/register", dependencies=[Depends(_require_mcp_enabled)])
async def register_client(
    request: Request, session: AsyncSession = Depends(get_session)
) -> JSONResponse:
    limited = await _check_oauth_rate_limit(
        request,
        oauth_register_limiter,
        "oauth-register",
        settings.oauth_register_max_requests,
    )
    if limited is not None:
        return limited
    try:
        body = await _read_json_body(request)
    except OAuthValidationError as exc:
        return _oauth_error(400, "invalid_client_metadata", str(exc))
    if not isinstance(body, dict):
        return _oauth_error(400, "invalid_client_metadata", "JSON object required")

    raw_name = body.get("client_name", "MCP client")
    if not isinstance(raw_name, str) or not raw_name.strip() or len(raw_name.strip()) > 120:
        return _oauth_error(
            400, "invalid_client_metadata", "client_name must be 1-120 characters"
        )
    client_name = raw_name.strip()

    raw_redirects = body.get("redirect_uris")
    if not isinstance(raw_redirects, list) or not raw_redirects or len(raw_redirects) > 10:
        return _oauth_error(
            400, "invalid_redirect_uri", "redirect_uris must contain 1-10 URIs"
        )
    redirect_uris: list[str] = []
    try:
        for candidate in raw_redirects:
            if not isinstance(candidate, str):
                raise OAuthValidationError("redirect_uris entries must be strings")
            validated = validate_redirect_uri(candidate)
            if validated in redirect_uris:
                raise OAuthValidationError("redirect_uris must be unique")
            redirect_uris.append(validated)
    except OAuthValidationError as exc:
        return _oauth_error(400, "invalid_redirect_uri", str(exc))

    raw_grants = body.get("grant_types", ["authorization_code", "refresh_token"])
    if (
        not isinstance(raw_grants, list)
        or not raw_grants
        or any(not isinstance(item, str) for item in raw_grants)
        or any(item not in ALLOWED_GRANT_TYPES for item in raw_grants)
        or "authorization_code" not in raw_grants
    ):
        return _oauth_error(
            400,
            "invalid_client_metadata",
            "grant_types must include authorization_code and only supported grants",
        )
    grant_types: list[str] = []
    for item in raw_grants:
        if item not in grant_types:
            grant_types.append(item)

    raw_response_types = body.get("response_types", ["code"])
    if raw_response_types != ["code"]:
        return _oauth_error(
            400, "invalid_client_metadata", "response_types must be [code]"
        )

    auth_method = body.get("token_endpoint_auth_method", "none")
    if auth_method != "none":
        return _oauth_error(
            400,
            "invalid_client_metadata",
            "Only public clients with token_endpoint_auth_method=none are supported",
        )

    supported = supported_scopes(settings)
    raw_scope = body.get("scope", scope_string(supported))
    if not isinstance(raw_scope, str):
        return _oauth_error(400, "invalid_client_metadata", "scope must be a string")
    scopes = parse_scopes(raw_scope)
    if not scopes or any(scope not in supported for scope in scopes):
        return _oauth_error(
            400,
            "invalid_client_metadata",
            "scope must contain only supported MCP scopes",
        )

    client_id = new_client_id()
    while await get_client(session, client_id) is not None:
        client_id = new_client_id()
    client = OAuthClient(
        client_id=client_id,
        client_name=client_name,
        redirect_uris=redirect_uris,
        grant_types=grant_types,
        scopes=scopes,
        token_endpoint_auth_method="none",
    )
    session.add(client)
    await session.commit()
    await session.refresh(client)
    issued_at = int(as_utc(client.created_at).timestamp())
    return _json_response(
        {
            "client_id": client.client_id,
            "client_id_issued_at": issued_at,
            "client_name": client.client_name,
            "redirect_uris": client.redirect_uris,
            "grant_types": client.grant_types,
            "response_types": ["code"],
            "token_endpoint_auth_method": "none",
            "scope": scope_string(list(client.scopes or [])),
        },
        status_code=201,
    )


# --- Authorization endpoint (browser) ---


@router.get("/oauth/authorize", dependencies=[Depends(_require_mcp_enabled)])
async def authorize(
    request: Request, session: AsyncSession = Depends(get_session)
) -> Any:
    limited = await _check_oauth_rate_limit(
        request,
        oauth_consent_limiter,
        "oauth-authorize",
        settings.oauth_consent_max_requests,
    )
    if limited is not None:
        return limited
    try:
        params = _metadata_params(request)
        base = request_base_url(request, settings)
        await validate_authorization_request(session, params, base)
    except AuthorizationRequestError as exc:
        if exc.redirect_uri:
            return _authorization_redirect_error(exc)
        return _oauth_error(400, exc.error, exc.description)

    user = await resolve_session_user(request, session)
    if user is None:
        next_path = request.url.path
        if request.url.query:
            next_path = f"{next_path}?{request.url.query}"
        location = "/login?" + urlencode({"next": next_path})
        return RedirectResponse(
            location, status_code=303, headers=_no_store_headers()
        )

    consent_path = "/oauth/consent"
    if request.url.query:
        consent_path = f"{consent_path}?{request.url.query}"
    return RedirectResponse(
        consent_path, status_code=303, headers=_no_store_headers()
    )


# --- Consent API (cookie + CSRF protected) ---


@router.get("/api/v1/oauth/consent", dependencies=[Depends(_require_mcp_enabled)])
async def consent_details(
    request: Request,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        params = _metadata_params(request)
        base = request_base_url(request, settings)
        validated = await validate_authorization_request(session, params, base)
    except AuthorizationRequestError as exc:
        raise HTTPException(status_code=400, detail=exc.description) from exc
    scope_details = []
    for scope in validated.scopes:
        label, description = SCOPE_LABELS.get(
            scope, (scope, "Access granted by this scope.")
        )
        scope_details.append(
            {"scope": scope, "label": label, "description": description}
        )
    return {
        "client_id": validated.client.client_id,
        "client_name": validated.client.client_name,
        "redirect_uri": validated.redirect_uri,
        "resource": validated.resource,
        "scopes": validated.scopes,
        "scope_details": scope_details,
        "state": validated.state,
        "response_type": "code",
        "code_challenge": validated.code_challenge,
        "code_challenge_method": validated.code_challenge_method,
        "user": {"email": user.email, "name": user.name},
    }


@router.post(
    "/api/v1/oauth/consent",
    response_model=None,
    dependencies=[Depends(_require_mcp_enabled)],
)
async def consent_decision(
    payload: OAuthConsentDecision,
    request: Request,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict[str, str] | JSONResponse:
    limited = await _check_oauth_rate_limit(
        request,
        oauth_consent_limiter,
        "oauth-consent",
        settings.oauth_consent_max_requests,
    )
    if limited is not None:
        return limited
    params = {
        "response_type": payload.response_type,
        "client_id": payload.client_id,
        "redirect_uri": payload.redirect_uri,
        "code_challenge": payload.code_challenge,
        "code_challenge_method": payload.code_challenge_method,
    }
    if payload.scope is not None:
        params["scope"] = payload.scope
    if payload.state is not None:
        params["state"] = payload.state
    if payload.resource is not None:
        params["resource"] = payload.resource
    base = request_base_url(request, settings)
    try:
        validated = await validate_authorization_request(session, params, base)
    except AuthorizationRequestError as exc:
        raise HTTPException(status_code=400, detail=exc.description) from exc

    if payload.decision == "deny":
        location = _append_query(
            validated.redirect_uri,
            {
                "error": "access_denied",
                "error_description": "The user denied the authorization request",
                "state": validated.state,
            },
        )
        return {"redirect_to": location}

    locked_user = await accounts_service.lock_user_for_update(session, user.id)
    if locked_user is None or not locked_user.active:
        raise HTTPException(status_code=401, detail="User inactive")
    user = locked_user
    raw_code = new_authorization_code()
    session.add(
        OAuthAuthCode(
            code_hash=hash_token(raw_code),
            family_id=new_family_id(),
            client_id=validated.client.client_id,
            user_id=user.id,
            household_id=user.household_id,
            redirect_uri=validated.redirect_uri,
            scopes=validated.scopes,
            audience=validated.resource,
            code_challenge=validated.code_challenge,
            code_challenge_method="S256",
            expires_at=utcnow() + timedelta(seconds=AUTH_CODE_TTL_SECONDS),
        )
    )
    await purge_expired_oauth_records(session)
    await record_activity(
        session,
        household_id=user.household_id,
        action="oauth.client_authorized",
        summary=(
            f"Authorized {validated.client.client_name} for "
            f"{scope_string(validated.scopes)}"
        ),
        entity_type="oauth_client",
        actor=user.email,
        source="web",
    )
    await session.commit()
    location = _append_query(
        validated.redirect_uri,
        {"code": raw_code, "state": validated.state},
    )
    return {"redirect_to": location}


# --- Token endpoint ---


def _client_id_from_basic(request: Request) -> str | None:
    headers = request.headers.getlist("authorization")
    if len(headers) != 1:
        return None
    header = headers[0]
    if not header.lower().startswith("basic "):
        return None
    try:
        decoded = base64.b64decode(header[6:].strip()).decode("utf-8")
    except Exception:
        return None
    if ":" not in decoded:
        return None
    return unquote(decoded.split(":", 1)[0])


def _token_response(issued: Any) -> JSONResponse:
    payload: dict[str, Any] = {
        "access_token": issued.access_token,
        "token_type": "Bearer",
        "expires_in": settings.access_token_ttl_min * 60,
        "scope": scope_string(issued.scopes),
    }
    if issued.refresh_token:
        payload["refresh_token"] = issued.refresh_token
    return _json_response(payload)


@router.post("/oauth/token", dependencies=[Depends(_require_mcp_enabled)])
async def token_endpoint(
    request: Request, session: AsyncSession = Depends(get_session)
) -> JSONResponse:
    limited = await _check_oauth_rate_limit(
        request,
        oauth_token_limiter,
        "oauth-token",
        settings.oauth_token_max_requests,
    )
    if limited is not None:
        return limited
    try:
        params = await _read_params(request)
    except OAuthValidationError as exc:
        return _oauth_error(400, "invalid_request", str(exc))
    grant_type = params.get("grant_type") or ""
    client_id = (params.get("client_id") or _client_id_from_basic(request) or "").strip()
    if not client_id:
        return _oauth_error(401, "invalid_client", "client_id is required")
    client = await get_client(session, client_id)
    if client is None:
        return _oauth_error(401, "invalid_client", "Unknown OAuth client")

    base = request_base_url(request, settings)
    canonical = canonical_resource(base)

    if grant_type == "authorization_code":
        raw_code = params.get("code") or ""
        redirect_uri = params.get("redirect_uri") or ""
        verifier = params.get("code_verifier") or ""
        if not raw_code or not redirect_uri or not verifier:
            return _oauth_error(
                400,
                "invalid_request",
                "code, redirect_uri and code_verifier are required",
            )
        resource_value = params.get("resource")
        normalized_resource = canonical
        if resource_value:
            normalized_resource = normalize_resource_indicator(resource_value, base) or ""
            if not normalized_resource:
                return _oauth_error(
                    400,
                    "invalid_target",
                    "resource must be the canonical MCP resource for this server",
                )
        code_row = await valid_auth_code(session, raw_code)
        if code_row is None or code_row.client_id != client.client_id:
            return _oauth_error(400, "invalid_grant", "Authorization code is invalid")
        if code_row.used_at is not None:
            if code_row.family_id:
                await revoke_family(session, code_row.family_id)
                await purge_expired_oauth_records(session)
                await session.commit()
            return _oauth_error(
                400, "invalid_grant", "Authorization code was already used"
            )
        if (
            is_expired(code_row.expires_at)
            or code_row.redirect_uri != redirect_uri
            or code_row.code_challenge_method != "S256"
        ):
            return _oauth_error(400, "invalid_grant", "Authorization code is invalid")
        if not verify_pkce(verifier, code_row.code_challenge):
            return _oauth_error(400, "invalid_grant", "PKCE verification failed")
        if normalized_resource != code_row.audience:
            return _oauth_error(400, "invalid_target", "resource does not match grant")
        user = await accounts_service.lock_user_for_update(session, code_row.user_id)
        if (
            user is None
            or not user.active
            or user.household_id != code_row.household_id
        ):
            return _oauth_error(400, "invalid_grant", "Authorization code is invalid")
        family_id = code_row.family_id or new_family_id()
        consumed = await session.scalar(
            update(OAuthAuthCode)
            .where(OAuthAuthCode.id == code_row.id, OAuthAuthCode.used_at.is_(None))
            .values(used_at=utcnow(), family_id=family_id)
            .returning(OAuthAuthCode.id)
        )
        if consumed is None:
            await session.rollback()
            await revoke_family(session, family_id)
            await session.commit()
            return _oauth_error(
                400, "invalid_grant", "Authorization code was already used"
            )
        issued = await issue_token_pair(
            session,
            client=client,
            user_id=code_row.user_id,
            household_id=code_row.household_id,
            scopes=list(code_row.scopes or []),
            audience=code_row.audience,
            settings=settings,
            family_id=family_id,
        )
        await purge_expired_oauth_records(session)
        await session.commit()
        return _token_response(issued)

    if grant_type == "refresh_token":
        raw_refresh = params.get("refresh_token") or ""
        if not raw_refresh:
            return _oauth_error(400, "invalid_request", "refresh_token is required")
        if "refresh_token" not in (client.grant_types or []):
            return _oauth_error(
                400, "unauthorized_client", "Client is not allowed to refresh tokens"
            )
        token = await find_token_by_raw(session, raw_refresh, "refresh")
        if token is None or token.client_id != client.client_id:
            return _oauth_error(400, "invalid_grant", "Refresh token is invalid")
        if token.revoked_at is not None:
            await revoke_family(session, token.family_id)
            await session.commit()
            return _oauth_error(400, "invalid_grant", "Refresh token is invalid")
        if is_expired(token.expires_at):
            return _oauth_error(400, "invalid_grant", "Refresh token expired")
        if token.audience != canonical:
            return _oauth_error(
                400, "invalid_target", "Refresh token audience does not match resource"
            )
        resource_value = params.get("resource")
        if resource_value:
            normalized = normalize_resource_indicator(resource_value, base)
            if normalized is None or normalized != token.audience:
                return _oauth_error(
                    400, "invalid_target", "resource does not match refresh grant"
                )
        requested_scope = params.get("scope")
        if requested_scope is not None and requested_scope.strip():
            scopes = parse_scopes(requested_scope)
            if not scopes or any(scope not in (token.scopes or []) for scope in scopes):
                return _oauth_error(
                    400, "invalid_scope", "Requested scope exceeds the original grant"
                )
        else:
            scopes = list(token.scopes or [])
        user = await accounts_service.lock_user_for_update(session, token.user_id)
        if (
            user is None
            or not user.active
            or user.household_id != token.household_id
        ):
            return _oauth_error(400, "invalid_grant", "Refresh token is invalid")
        rotated = await session.scalar(
            update(OAuthToken)
            .where(OAuthToken.id == token.id, OAuthToken.revoked_at.is_(None))
            .values(revoked_at=utcnow())
            .returning(OAuthToken.id)
        )
        if rotated is None:
            await revoke_family(session, token.family_id)
            await purge_expired_oauth_records(session)
            await session.commit()
            return _oauth_error(400, "invalid_grant", "Refresh token was already used")
        await revoke_access_tokens_in_family(session, token.family_id)
        issued = await issue_token_pair(
            session,
            client=client,
            user_id=token.user_id,
            household_id=token.household_id,
            scopes=scopes,
            audience=token.audience,
            settings=settings,
            family_id=token.family_id,
        )
        await purge_expired_oauth_records(session)
        await session.commit()
        return _token_response(issued)

    return _oauth_error(400, "unsupported_grant_type", "Unsupported grant_type")


# --- Revocation endpoint ---


@router.post("/oauth/revoke", dependencies=[Depends(_require_mcp_enabled)])
async def revoke_token(
    request: Request, session: AsyncSession = Depends(get_session)
) -> JSONResponse:
    limited = await _check_oauth_rate_limit(
        request,
        oauth_token_limiter,
        "oauth-revoke",
        settings.oauth_token_max_requests,
    )
    if limited is not None:
        return limited
    try:
        params = await _read_params(request)
    except OAuthValidationError as exc:
        return _oauth_error(400, "invalid_request", str(exc))
    raw_token = params.get("token") or ""
    if not raw_token:
        return _oauth_error(400, "invalid_request", "token is required")
    client_id = (params.get("client_id") or _client_id_from_basic(request) or "").strip()
    token = await session.scalar(
        select(OAuthToken).where(OAuthToken.token_hash == hash_token(raw_token))
    )
    if token is not None and (not client_id or token.client_id == client_id):
        family_id = token.family_id
        client = await session.get(OAuthClient, token.client_id)
        actor = client.client_name if client is not None else token.client_id
        await revoke_family(session, family_id)
        await purge_expired_oauth_records(session)
        await record_activity(
            session,
            household_id=token.household_id,
            action="oauth.token_revoked",
            summary=f"Revoked OAuth access for {actor}",
            entity_type="oauth_token",
            entity_id=token.id,
            actor=actor,
            source="agent",
        )
        await session.commit()
    return _json_response({"status": "ok"})


# --- Token management API for the signed-in user ---


@router.get("/api/v1/oauth/tokens", responses=REST_ERROR_RESPONSES)
async def list_oauth_tokens(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> list[dict[str, Any]]:
    rows = (
        (
            await session.execute(
                select(OAuthToken)
                .where(
                    OAuthToken.user_id == user.id,
                    OAuthToken.household_id == user.household_id,
                )
                .order_by(OAuthToken.created_at.desc(), OAuthToken.id.desc())
            )
        )
        .scalars()
        .all()
    )
    client_ids = {row.client_id for row in rows}
    names: dict[str, str] = {}
    if client_ids:
        clients = (
            (await session.execute(select(OAuthClient).where(OAuthClient.client_id.in_(client_ids))))
            .scalars()
            .all()
        )
        names = {client.client_id: client.client_name for client in clients}
    now = utcnow()
    entries: list[dict[str, Any]] = []
    for row in rows:
        expired = is_expired(row.expires_at, now)
        entries.append(
            {
                "id": row.id,
                "kind": row.kind,
                "client_id": row.client_id,
                "client_name": names.get(row.client_id),
                "scopes": list(row.scopes or []),
                "audience": row.audience,
                "created_at": as_utc(row.created_at),
                "expires_at": as_utc(row.expires_at),
                "revoked_at": (
                    as_utc(row.revoked_at) if row.revoked_at is not None else None
                ),
                "last_used_at": (
                    as_utc(row.last_used_at) if row.last_used_at is not None else None
                ),
                "revoked": row.revoked_at is not None,
                "expired": expired,
                "active": row.revoked_at is None and not expired,
            }
        )
    return entries


@router.delete("/api/v1/oauth/tokens/{token_id}", responses=REST_ERROR_RESPONSES)
async def revoke_oauth_token(
    token_id: int,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict[str, str]:
    token = await session.get(OAuthToken, token_id)
    if (
        token is None
        or token.user_id != user.id
        or token.household_id != user.household_id
    ):
        raise HTTPException(status_code=404, detail="OAuth token not found")
    client = await session.get(OAuthClient, token.client_id)
    actor = client.client_name if client is not None else token.client_id
    await revoke_family(session, token.family_id)
    await record_activity(
        session,
        household_id=user.household_id,
        action="oauth.token_revoked",
        summary=f"Revoked OAuth access for {actor}",
        entity_type="oauth_token",
        entity_id=token.id,
        actor=user.email,
        source="web",
    )
    await session.commit()
    return {"status": "ok"}


@router.delete(
    "/api/v1/oauth/clients/{client_id}/tokens", responses=REST_ERROR_RESPONSES
)
async def revoke_oauth_client_tokens(
    client_id: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Revoke all of the signed-in user's grants for one OAuth client (cookie + CSRF).

    Also invalidates pending authorization codes for the same user/household/client so an
    unused code cannot be exchanged for fresh tokens after revocation.
    """
    tokens = (
        (
            await session.execute(
                select(OAuthToken).where(
                    OAuthToken.user_id == user.id,
                    OAuthToken.household_id == user.household_id,
                    OAuthToken.client_id == client_id,
                )
            )
        )
        .scalars()
        .all()
    )
    code_ids = list(
        (
            await session.execute(
                select(OAuthAuthCode.id).where(
                    OAuthAuthCode.user_id == user.id,
                    OAuthAuthCode.household_id == user.household_id,
                    OAuthAuthCode.client_id == client_id,
                    OAuthAuthCode.used_at.is_(None),
                )
            )
        )
        .scalars()
        .all()
    )
    if not tokens and not code_ids:
        raise HTTPException(status_code=404, detail="OAuth client grants not found")
    client = await session.get(OAuthClient, client_id)
    actor = client.client_name if client is not None else client_id
    now = utcnow()
    family_ids = sorted({token.family_id for token in tokens})
    for family_id in family_ids:
        await revoke_family(session, family_id, now)
    revoked_codes = 0
    if code_ids:
        returned = (
            await session.execute(
                update(OAuthAuthCode)
                .where(
                    OAuthAuthCode.id.in_(code_ids),
                    OAuthAuthCode.used_at.is_(None),
                )
                .values(used_at=now)
                .returning(OAuthAuthCode.id)
            )
        ).scalars().all()
        revoked_codes = len(returned)
    await record_activity(
        session,
        household_id=user.household_id,
        action="oauth.client_tokens_revoked",
        summary=f"Revoked all OAuth access for {actor}",
        entity_type="oauth_client",
        actor=user.email,
        source="web",
    )
    await session.commit()
    return {
        "status": "ok",
        "revoked_grants": len(family_ids),
        "revoked_codes": revoked_codes,
    }
