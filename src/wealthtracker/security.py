"""Security middleware: HTTPS redirect, browser security headers and MCP bearer-token gate."""

from __future__ import annotations

import hmac

from fastapi.responses import JSONResponse, RedirectResponse

from wealthtracker.config import Settings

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
