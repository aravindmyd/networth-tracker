"""Cookie names and helpers for session + CSRF cookies."""

from __future__ import annotations

from typing import Literal

from fastapi import Response

SameSite = Literal["lax", "strict", "none"]

SESSION_COOKIE = "wt_session"
CSRF_COOKIE = "wt_csrf"
CSRF_HEADER = "X-CSRF-Token"


def set_auth_cookies(
    response: Response,
    *,
    session_token: str,
    csrf_token: str,
    max_age: int,
    secure: bool,
    samesite: SameSite = "lax",
) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        session_token,
        max_age=max_age,
        httponly=True,
        secure=secure,
        samesite=samesite,
        path="/",
    )
    response.set_cookie(
        CSRF_COOKIE,
        csrf_token,
        max_age=max_age,
        httponly=False,
        secure=secure,
        samesite=samesite,
        path="/",
    )


def clear_auth_cookies(
    response: Response, *, secure: bool = False, samesite: SameSite = "lax"
) -> None:
    response.delete_cookie(
        SESSION_COOKIE, path="/", secure=secure, httponly=True, samesite=samesite
    )
    response.delete_cookie(
        CSRF_COOKIE, path="/", secure=secure, httponly=False, samesite=samesite
    )
