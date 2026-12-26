"""Security middleware: HTTPS redirect, browser security headers and MCP bearer-token gate."""

from __future__ import annotations

import hmac

from fastapi.responses import JSONResponse, RedirectResponse

from wealthtracker.config import Settings

_BODY_TOO_LARGE = b'{"detail":"Request body too large"}'


class _BodyTooLargeError(Exception):
    pass


def _contains_body_too_large(exc: BaseException) -> bool:
    if isinstance(exc, _BodyTooLargeError):
        return True
    if isinstance(exc, BaseExceptionGroup):
        return any(_contains_body_too_large(inner) for inner in exc.exceptions)
    return False


def _is_limited_import_path(path: str) -> bool:
    return path == "/api/v1/import" or (
        path.startswith("/api/v1/import/") and path.endswith(".csv")
    )


class ImportBodyLimitMiddleware:
    """Reject oversized JSON/CSV import request bodies (413) before parsing/validation."""

    def __init__(self, app, max_bytes: int = 10 * 1024 * 1024) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope, receive, send) -> None:
        if (
            scope.get("type") != "http"
            or scope.get("method") != "POST"
            or not _is_limited_import_path(str(scope.get("path") or ""))
        ):
            await self.app(scope, receive, send)
            return
        headers = {
            key.decode("latin-1").lower(): value.decode("latin-1")
            for key, value in (scope.get("headers") or [])
        }
        declared = headers.get("content-length")
        if declared:
            try:
                if int(declared) > self.max_bytes:
                    await self._reject(send)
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
                if received > self.max_bytes:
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
                    await self._reject(send)
                return
            if message.get("type") == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracked_send)
        except _BodyTooLargeError:
            if started or rejected:
                return
            await self._reject(send)
        except BaseExceptionGroup as exc:
            if not _contains_body_too_large(exc):
                raise
            if started or rejected:
                return
            await self._reject(send)

    async def _reject(self, send) -> None:
        await send(
            {
                "type": "http.response.start",
                "status": 413,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(_BODY_TOO_LARGE)).encode("ascii")),
                ],
            }
        )
        await send({"type": "http.response.body", "body": _BODY_TOO_LARGE})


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


def security_middleware(settings: Settings):
    """Build the HTTP middleware applying HTTPS redirect + security headers + no-store."""

    async def middleware(request, call_next):
        if settings.enforce_https and request.url.scheme != "https":
            https_url = request.url.replace(scheme="https")
            return RedirectResponse(str(https_url), status_code=307)
        if request.url.path == "/mcp":
            # The mounted Streamable HTTP app lives at /mcp/; 307 preserves POST + body.
            return RedirectResponse(str(request.url.replace(path="/mcp/")), status_code=307)

        response = await call_next(request)
        headers = response.headers
        headers.setdefault("X-Content-Type-Options", "nosniff")
        headers.setdefault("X-Frame-Options", "DENY")
        headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        headers.setdefault(
            "Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=()"
        )
        headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
        headers.setdefault("X-Robots-Tag", "noindex, nofollow")
        if request.url.scheme == "https":
            headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        if settings.is_production:
            headers.setdefault("Content-Security-Policy", _CSP)

        path = request.url.path
        if (
            path == "/api"
            or path.startswith("/api/")
            or path == "/mcp"
            or path.startswith("/mcp/")
            or (response.headers.get("content-type", "").startswith("text/html"))
        ):
            headers.setdefault("Cache-Control", "no-store")
        return response

    return middleware


def mcp_auth_app(inner, settings: Settings):
    """ASGI wrapper enforcing the interim MCP bearer token (OAuth 2.1 still pending).

    - ``WT_MCP_ENABLED=false`` disables the endpoint (404).
    - If ``WT_MCP_AUTH_TOKEN`` is set, requests must send ``Authorization: Bearer <token>``.
    - If it is empty, development allows local unauthenticated use; production fails closed.
    """

    async def app(scope, receive, send):
        if scope["type"] != "http":
            return await inner(scope, receive, send)
        if not settings.mcp_enabled:
            response = JSONResponse({"detail": "MCP is disabled"}, status_code=404)
            await response(scope, receive, send)
            return
        token = settings.mcp_auth_token.strip()
        if token:
            raw_headers = {
                key.decode("latin-1").lower(): value.decode("latin-1")
                for key, value in scope.get("headers") or []
            }
            provided = raw_headers.get("authorization", "")
            if not hmac.compare_digest(provided, f"Bearer {token}"):
                response = JSONResponse(
                    {"detail": "MCP authentication required"},
                    status_code=401,
                    headers={"WWW-Authenticate": "Bearer"},
                )
                await response(scope, receive, send)
                return
        elif settings.is_production:
            response = JSONResponse({"detail": "MCP is not configured"}, status_code=503)
            await response(scope, receive, send)
            return
        return await inner(scope, receive, send)

    return app
