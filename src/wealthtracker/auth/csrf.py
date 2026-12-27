"""CSRF protection: double-submit cookie for cookie-authenticated API writes + Origin check."""

from __future__ import annotations

import hmac
from urllib.parse import urlparse

from starlette.requests import Request

from wealthtracker.auth.cookies import CSRF_COOKIE, CSRF_HEADER, SESSION_COOKIE
from wealthtracker.config import Settings
from wealthtracker.errors import error_response

_UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}
_EXEMPT = {
    "/api/v1/auth/login",
    "/api/v1/auth/register",
    "/api/v1/auth/password-reset/request",
    "/api/v1/auth/password-reset/confirm",
    "/api/v1/auth/accept-invite",
}
_DEV_ORIGINS = {
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:4173",
    "http://127.0.0.1:4173",
}
_settings = Settings()


def _origin_allowed(request: Request) -> bool:
    """Reject cross-site unsafe requests when the browser sends an Origin header.

    Non-browser clients that omit Origin remain covered by the CSRF token / bearer auth.
    Same-origin browser requests match the Host header; development Vite origins and any
    WT_ALLOWED_ORIGINS entries are also accepted.
    """
    origin = request.headers.get("origin")
    if not origin:
        return True
    parsed = urlparse(origin)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return False
    host = (request.headers.get("host") or "").strip().lower()
    allowed: set[str] = set()
    if host:
        allowed.update({f"http://{host}", f"https://{host}"})
    if not _settings.is_production:
        allowed.update(_DEV_ORIGINS)
    for extra in _settings.allowed_origins.split(","):
        candidate = extra.strip().rstrip("/").lower()
        if candidate:
            allowed.add(candidate)
    return f"{parsed.scheme}://{parsed.netloc}".lower() in allowed


async def csrf_middleware(request: Request, call_next):
    path = request.url.path
    if request.method in _UNSAFE and path.startswith("/api/v1/"):
        if not _origin_allowed(request):
            return error_response(
                status_code=403,
                code="forbidden",
                message="Origin not allowed",
                request=request,
            )
        auth_headers = request.headers.getlist("authorization")
        uses_bearer = (
            len(auth_headers) == 1
            and auth_headers[0].strip().lower().startswith("bearer ")
        )
        if path not in _EXEMPT and request.cookies.get(SESSION_COOKIE) and not uses_bearer:
            csrf_cookie = request.cookies.get(CSRF_COOKIE)
            header = request.headers.get(CSRF_HEADER)
            if (
                not csrf_cookie
                or not header
                or not hmac.compare_digest(
                    str(header).encode("utf-8"), str(csrf_cookie).encode("utf-8")
                )
            ):
                return error_response(
                    status_code=403,
                    code="forbidden",
                    message="CSRF token missing or invalid",
                    request=request,
                )
    return await call_next(request)
