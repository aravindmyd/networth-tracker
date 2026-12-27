"""Security middleware: HTTPS redirect, browser headers and MCP auth wrapper re-export."""

from __future__ import annotations

import logging
import re
from urllib.parse import unquote

from fastapi.responses import RedirectResponse

from wealthtracker.auth.rate_limit import (
    RATE_LIMIT_UNAVAILABLE_DETAIL,
    RateLimiter,
    RateLimitUnavailableError,
    api_rate_limiter,
    normalize_client_ip,
)
from wealthtracker.config import Settings
from wealthtracker.errors import error_response, internal_error_response
from wealthtracker.mcp.auth import mcp_auth_app
from wealthtracker.observability import (
    AccessLogRedactionFilter,
    install_access_log_redaction_filter,
    redact_sensitive_query_params,
    report_unhandled_error,
)
from wealthtracker.request_context import resolve_request_id

__all__ = [
    "AccessLogRedactionFilter",
    "DocumentUploadBodyLimitMiddleware",
    "FullBackupBodyLimitMiddleware",
    "GlobalBodyLimitMiddleware",
    "ImportBodyLimitMiddleware",
    "OAuthBodyLimitMiddleware",
    "UploadBodyLimitMiddleware",
    "install_access_log_redaction_filter",
    "mcp_auth_app",
    "rate_limit_middleware",
    "redact_sensitive_query_params",
    "security_middleware",
]

logger = logging.getLogger(__name__)

_BODY_TOO_LARGE = b'{"detail":"Request body too large"}'
_FULL_BACKUP_DOWNLOAD_PATH = "/api/v1/backup/full"
_FULL_BACKUP_RESTORE_PATH = "/api/v1/restore/full"
_UPLOAD_PATH_RE = re.compile(r"^/api/v1/assets/[^/]+/images/?$")
_DOCUMENT_UPLOAD_PATH_RE = re.compile(
    r"^/api/v1/(?:assets|loans)/[^/]+/documents/?$|"
    r"^/api/v1/insurance-policies/[^/]+/documents/?$"
)
_UPLOAD_MULTIPART_OVERHEAD_BYTES = 1024 * 1024
_OAUTH_BODY_TOO_LARGE = b'{"error":"invalid_request","error_description":"Request body too large"}'

class _BodyTooLargeError(Exception):
    pass


def _contains_body_too_large(exc: BaseException) -> bool:
    if isinstance(exc, _BodyTooLargeError):
        return True
    if isinstance(exc, BaseExceptionGroup):
        return any(_contains_body_too_large(inner) for inner in exc.exceptions)
    return False


def _request_path(scope) -> str:
    path = scope.get("path")
    if path:
        return str(path)
    raw_path = scope.get("raw_path")
    if isinstance(raw_path, (bytes, bytearray)):
        return raw_path.decode("latin-1")
    return ""


def _matches_path_pattern(pattern: re.Pattern[str], path: str) -> bool:
    return bool(pattern.fullmatch(path) or pattern.fullmatch(unquote(path)))


def _is_full_backup_restore_path(path: str) -> bool:
    return path == _FULL_BACKUP_RESTORE_PATH or unquote(path) == _FULL_BACKUP_RESTORE_PATH


def _is_limited_import_path(path: str) -> bool:
    return path == "/api/v1/import" or (
        path.startswith("/api/v1/import/") and path.endswith(".csv")
    )


class _BodyLimitMiddleware:
    payload: bytes = _BODY_TOO_LARGE

    def __init__(self, app, max_bytes: int = 10 * 1024 * 1024) -> None:
        self.app = app
        self.max_bytes = max_bytes

    def _matches(self, method: str, path: str) -> bool:
        raise NotImplementedError

    def _current_limit(self) -> int:
        return self.max_bytes

    def _limit_for(self, method: str, path: str) -> int:
        return self._current_limit()

    async def __call__(self, scope, receive, send) -> None:
        method = str(scope.get("method") or "")
        path = _request_path(scope)
        if scope.get("type") != "http" or not self._matches(method, path):
            await self.app(scope, receive, send)
            return
        limit = self._limit_for(method, path)
        headers = {
            key.decode("latin-1").lower(): value.decode("latin-1")
            for key, value in (scope.get("headers") or [])
        }
        declared = headers.get("content-length")
        if declared:
            try:
                if int(declared) > limit:
                    await self._reject(send, scope)
                    return
            except ValueError:
                pass
        received = 0
        too_large = False
        started = False
        rejected = False

        async def limited_receive():
            nonlocal received, too_large
            message = await receive()
            if message.get("type") == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    too_large = True
                    raise _BodyTooLargeError
            return message

        async def tracked_send(message):
            nonlocal started, rejected
            if too_large:
                # The framework may translate the body-read exception into its own 400
                # response; replace that response with our 413 instead.
                if not started and not rejected:
                    rejected = True
                    started = True
                    await self._reject(send, scope)
                return
            if message.get("type") == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracked_send)
        except _BodyTooLargeError:
            if started or rejected:
                return
            await self._reject(send, scope)
        except BaseExceptionGroup as exc:
            if not _contains_body_too_large(exc):
                raise
            if started or rejected:
                return
            await self._reject(send, scope)

    async def _reject(self, send, scope: dict[str, object] | None = None) -> None:
        scope = scope or {}
        path = _request_path(scope)
        method = str(scope.get("method") or "")
        request_id = resolve_request_id()
        response = error_response(
            status_code=413,
            message="Request body too large",
            path=path or None,
            method=method or None,
            request_id=request_id,
        )
        body = bytes(response.body)
        headers = [
            (key.lower().encode("latin-1"), value.encode("latin-1"))
            for key, value in response.headers.items()
        ]
        await send(
            {
                "type": "http.response.start",
                "status": 413,
                "headers": headers,
            }
        )
        await send({"type": "http.response.body", "body": body})


class ImportBodyLimitMiddleware(_BodyLimitMiddleware):
    """Reject oversized JSON/CSV import request bodies (413) before parsing/validation."""

    payload = _BODY_TOO_LARGE

    def _matches(self, method: str, path: str) -> bool:
        return method == "POST" and _is_limited_import_path(path)


class OAuthBodyLimitMiddleware(_BodyLimitMiddleware):
    """Reject oversized OAuth registration/token/consent/revoke request bodies (413)."""

    payload = _OAUTH_BODY_TOO_LARGE
    _paths = frozenset(
        {"/oauth/register", "/oauth/token", "/oauth/revoke", "/api/v1/oauth/consent"}
    )

    def _matches(self, method: str, path: str) -> bool:
        return method == "POST" and path in self._paths



class UploadBodyLimitMiddleware(_BodyLimitMiddleware):
    """Cap multipart image upload bodies before Starlette parses them to temp files."""

    payload = _BODY_TOO_LARGE

    def _matches(self, method: str, path: str) -> bool:
        return method == "POST" and _matches_path_pattern(_UPLOAD_PATH_RE, path)

    def _current_limit(self) -> int:
        settings = Settings()
        return (
            settings.upload_max_images_per_asset * settings.upload_max_image_bytes
            + _UPLOAD_MULTIPART_OVERHEAD_BYTES
        )


class FullBackupBodyLimitMiddleware(_BodyLimitMiddleware):
    """Cap multipart full-backup restore bodies before Starlette parses them.

    The request cap is the configured archive byte limit plus 1 MiB multipart overhead;
    the uploaded ZIP file itself is additionally checked against the exact archive limit.
    """

    payload = _BODY_TOO_LARGE

    def _matches(self, method: str, path: str) -> bool:
        return method == "POST" and _is_full_backup_restore_path(path)

    def _current_limit(self) -> int:
        settings = Settings()
        return settings.full_backup_max_bytes + _UPLOAD_MULTIPART_OVERHEAD_BYTES


def _is_general_rate_limited_path(path: str) -> bool:
    """All API/MCP paths (including dedicated auth/OAuth routes) get the pre-auth IP bucket."""
    return path.startswith("/api/") or path.startswith("/mcp/")


def _rate_limit_identity(request) -> str:
    """Pre-auth limiter identity is always the client IP (never untrusted headers)."""
    client = getattr(request, "client", None)
    host = getattr(client, "host", None) if client is not None else None
    return f"ip:{normalize_client_ip(host)}"


def rate_limit_middleware(settings: Settings, *, limiter: RateLimiter | None = None):
    """Apply a conservative pre-auth IP bucket to all API/MCP requests.

    Per-verified-token buckets are applied after authentication (REST dependency / MCP auth)
    so arbitrary Authorization headers cannot select a fresh bucket or create unbounded keys.
    """
    selected_limiter = limiter or api_rate_limiter

    async def middleware(request, call_next):
        if (
            settings.api_rate_limit_max_requests > 0
            and _is_general_rate_limited_path(request.url.path)
        ):
            try:
                decision = await selected_limiter.hit(
                    _rate_limit_identity(request),
                    max_requests=settings.api_rate_limit_max_requests,
                    window_seconds=settings.api_rate_limit_window_seconds,
                )
            except RateLimitUnavailableError as exc:
                return error_response(
                    status_code=503,
                    code="service_unavailable",
                    message=RATE_LIMIT_UNAVAILABLE_DETAIL,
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
        return await call_next(request)

    return middleware


class DocumentUploadBodyLimitMiddleware(_BodyLimitMiddleware):
    """Cap multipart document upload bodies before Starlette parses them."""

    payload = _BODY_TOO_LARGE

    def _matches(self, method: str, path: str) -> bool:
        return method == "POST" and _matches_path_pattern(
            _DOCUMENT_UPLOAD_PATH_RE, path
        )

    def _current_limit(self) -> int:
        settings = Settings()
        aggregate = min(
            settings.upload_max_documents_per_entity
            * settings.upload_max_document_bytes,
            settings.upload_max_document_batch_bytes,
        )
        return aggregate + _UPLOAD_MULTIPART_OVERHEAD_BYTES


class GlobalBodyLimitMiddleware(_BodyLimitMiddleware):
    """Enforce streaming request-body-size limits across all HTTP routes.

    Applies tighter caps to auth and MCP endpoints, a conservative default cap elsewhere,
    and defers to the specialized upload, import, and OAuth body-limit middlewares so their
    configured limits and error payloads remain authoritative.
    """

    payload = _BODY_TOO_LARGE

    def __init__(
        self,
        app,
        max_bytes: int = 2 * 1024 * 1024,
        *,
        auth_max_bytes: int = 64 * 1024,
        mcp_max_bytes: int = 1 * 1024 * 1024,
    ) -> None:
        super().__init__(app, max_bytes=max_bytes)
        self.auth_max_bytes = auth_max_bytes
        self.mcp_max_bytes = mcp_max_bytes

    def _matches(self, method: str, path: str) -> bool:
        return not (
            method == "POST"
            and (
                _is_limited_import_path(path)
                or path in OAuthBodyLimitMiddleware._paths
                or _matches_path_pattern(_UPLOAD_PATH_RE, path)
                or _matches_path_pattern(_DOCUMENT_UPLOAD_PATH_RE, path)
                or _is_full_backup_restore_path(path)
            )
        )

    def _limit_for(self, method: str, path: str) -> int:
        if path == "/api/v1/auth" or path.startswith("/api/v1/auth/"):
            return self.auth_max_bytes
        if path == "/mcp" or path.startswith("/mcp/"):
            return self.mcp_max_bytes
        return self.max_bytes


_SENSITIVE_SPA_PATHS = frozenset(
    {
        "/login",
        "/register",
        "/forgot-password",
        "/reset-password",
        "/accept-invite",
        "/oauth/consent",
    }
)


def _is_no_store_path(path: str) -> bool:
    normalized = path.rstrip("/") or "/"
    if normalized in _SENSITIVE_SPA_PATHS:
        return True
    return (
        normalized in {"/api", "/mcp", "/health", "/ready", "/oauth"}
        or path.startswith("/api/")
        or path.startswith("/mcp/")
        or path.startswith("/oauth/")
        or path.startswith("/.well-known/oauth-")
    )


_CSP = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src 'self' https://fonts.gstatic.com; "
    "img-src 'self' data:; "
    "connect-src 'self'; "
    "frame-ancestors 'none'; "
    "base-uri 'self'; "
    "form-action 'self'; "
    "object-src 'none'"
)


def _is_full_backup_download_path(path: str) -> bool:
    """Only the full-backup download endpoint may be framed, and only same-origin."""
    return path.rstrip("/") == _FULL_BACKUP_DOWNLOAD_PATH


def _replace_frame_ancestors(csp: str, value: str) -> str:
    """Replace/add ``frame-ancestors`` while preserving every other CSP directive."""
    directives: list[str] = []
    replaced = False
    for raw in csp.split(";"):
        directive = raw.strip()
        if not directive:
            continue
        name = directive.split(None, 1)[0].lower()
        if name == "frame-ancestors":
            if not replaced:
                directives.append(f"frame-ancestors {value}")
                replaced = True
            continue
        directives.append(directive)
    if not replaced:
        directives.append(f"frame-ancestors {value}")
    return "; ".join(directives)


_FULL_BACKUP_CSP = _replace_frame_ancestors(_CSP, "'self'")


def _apply_security_headers(settings: Settings, request, response):
    """Apply common security headers and cache policy to any response (incl. redirects)."""
    headers = response.headers
    path = request.url.path
    full_backup_download = _is_full_backup_download_path(path)
    frame_ancestors = "'self'" if full_backup_download else "'none'"
    headers.setdefault("X-Content-Type-Options", "nosniff")
    # The Settings UI downloads full backups via a hidden same-origin iframe; every other
    # response remains unframeable. Force the value so success/error responses are consistent.
    headers["X-Frame-Options"] = "SAMEORIGIN" if full_backup_download else "DENY"
    referrer_policy = (
        "no-referrer"
        if request.url.path.rstrip("/") in {"/reset-password", "/accept-invite"}
        else "strict-origin-when-cross-origin"
    )
    headers.setdefault("Referrer-Policy", referrer_policy)
    headers.setdefault(
        "Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=()"
    )
    headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
    headers.setdefault("X-Robots-Tag", "noindex, nofollow")
    if request.url.scheme == "https":
        headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    if settings.is_production:
        existing_csp = headers.get("Content-Security-Policy")
        if existing_csp:
            headers["Content-Security-Policy"] = _replace_frame_ancestors(
                existing_csp, frame_ancestors
            )
        else:
            headers["Content-Security-Policy"] = (
                _FULL_BACKUP_CSP if full_backup_download else _CSP
            )

    if _is_no_store_path(path):
        # Force no-store for API/MCP/auth/health and sensitive SPA routes even when a
        # static handler set a different cache header (e.g. no-cache shell).
        headers["Cache-Control"] = "no-store"
    elif response.headers.get("content-type", "").startswith("text/html"):
        headers.setdefault("Cache-Control", "no-store")
    return response


def security_middleware(settings: Settings):
    """Build the HTTP middleware applying HTTPS redirect + security headers + no-store."""

    async def middleware(request, call_next):
        if (
            settings.enforce_https
            and request.url.scheme != "https"
            and request.url.path != "/health"
        ):
            https_url = request.url.replace(scheme="https")
            return _apply_security_headers(
                settings, request, RedirectResponse(str(https_url), status_code=307)
            )
        if request.url.path == "/mcp":
            # The mounted Streamable HTTP app lives at /mcp/; 307 preserves POST + body.
            # Apply the common security headers/no-store to the redirect response too.
            redirect = RedirectResponse(str(request.url.replace(path="/mcp/")), status_code=307)
            return _apply_security_headers(settings, request, redirect)

        try:
            response = await call_next(request)
        except Exception as exc:
            # Keep the outermost security middleware authoritative for error responses too:
            # unhandled route/middleware errors must still receive framing/CSP/no-store
            # headers instead of bypassing them via ServerErrorMiddleware's bare 500. The
            # client sees only the generic path-aware error envelope + request ID; #28's
            # errors module logs only safe metadata/exception class/stack locations.
            response = internal_error_response(request, exc)
            try:
                await report_unhandled_error(
                    settings,
                    exc,
                    request_id=resolve_request_id(request),
                    method=request.method,
                    path=request.url.path,
                    status=500,
                )
            except Exception as hook_exc:  # noqa: BLE001 - tracking must never break errors
                logger.warning(
                    "Error tracking hook failed (%s)", type(hook_exc).__name__
                )
        return _apply_security_headers(settings, request, response)

    return middleware
