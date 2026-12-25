"""CSRF protection: double-submit cookie for cookie-authenticated API writes."""

from __future__ import annotations

from starlette.requests import Request
from starlette.responses import JSONResponse

from wealthtracker.auth.cookies import CSRF_COOKIE, CSRF_HEADER, SESSION_COOKIE

_UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}
_EXEMPT = {"/api/v1/auth/login", "/api/v1/auth/register"}


async def csrf_middleware(request: Request, call_next):
    path = request.url.path
    if (
        request.method in _UNSAFE
        and path.startswith("/api/v1/")
        and path not in _EXEMPT
        and request.cookies.get(SESSION_COOKIE)
    ):
        csrf_cookie = request.cookies.get(CSRF_COOKIE)
        header = request.headers.get(CSRF_HEADER)
        if not csrf_cookie or header != csrf_cookie:
            return JSONResponse({"detail": "CSRF token missing or invalid"}, status_code=403)
    return await call_next(request)
