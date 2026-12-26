"""Auth routes: first-run register, login/logout, me, password change and reset."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.api.deps import get_current_session, get_session
from wealthtracker.auth.cookies import clear_auth_cookies, set_auth_cookies
from wealthtracker.auth.passwords import (
    DUMMY_PASSWORD_HASH,
    hash_password,
    needs_rehash,
    validate_password_strength,
    verify_password,
)
from wealthtracker.auth.rate_limit import (
    login_rate_limiter,
    password_reset_confirm_limiter,
    password_reset_request_limiter,
)
from wealthtracker.auth.tokens import generate_token, hash_token
from wealthtracker.config import Settings
from wealthtracker.models import Household, Owner, User, UserSession
from wealthtracker.schemas import (
    AuthOut,
    LoginRequest,
    PasswordChange,
    PasswordResetConfirm,
    PasswordResetOut,
    PasswordResetRequest,
    RegisterRequest,
    SessionOut,
    UserOut,
)
from wealthtracker.services import accounts as accounts_service
from wealthtracker.services import password_reset as password_reset_service

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])
settings = Settings()
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _login_limiter_key(request: Request, email: str) -> str:
    client_ip = request.client.host if request.client else "unknown"
    return f"{client_ip}|{email}"


def _issue_session(
    session: AsyncSession, user: User, request: Request
) -> tuple[str, str, int]:
    token = generate_token()
    csrf = generate_token()
    ttl_seconds = settings.session_ttl_days * 24 * 3600
    session.add(
        UserSession(
            user_id=user.id,
            token_hash=hash_token(token),
            csrf_token=csrf,
            expires_at=datetime.now(UTC) + timedelta(seconds=ttl_seconds),
            ip=request.client.host if request.client else None,
            user_agent=(request.headers.get("user-agent") or "")[:255] or None,
        )
    )
    return token, csrf, ttl_seconds


def _auth_response(response: Response, user: User, csrf: str, token: str, ttl: int) -> AuthOut:
    set_auth_cookies(
        response,
        session_token=token,
        csrf_token=csrf,
        max_age=ttl,
        secure=settings.cookies_secure,
        samesite=settings.session_cookie_samesite,
    )
    return AuthOut(user=UserOut.model_validate(user), csrf_token=csrf)


@router.post("/register", response_model=AuthOut)
async def register(
    payload: RegisterRequest,
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_session),
) -> AuthOut:
    count = await session.scalar(select(func.count()).select_from(User))
    if count:
        raise HTTPException(status_code=409, detail="Registration is closed")
    email = payload.email.strip().lower()
    if len(email) > 254 or not _EMAIL_RE.match(email):
        raise HTTPException(status_code=422, detail="A valid email is required")
    household_name = payload.household_name.strip() or "Household"
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="Your name is required")
    password = payload.password.get_secret_value()
    try:
        validate_password_strength(password, email=email, name=name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    household = Household(name=household_name)
    session.add(household)
    await session.flush()
    session.add(Owner(household_id=household.id, name=name))
    user = User(
        household_id=household.id,
        email=email,
        name=name,
        password_hash=hash_password(password),
        role="owner",
    )
    session.add(user)
    await session.flush()
    token, csrf, ttl = _issue_session(session, user, request)
    await session.commit()
    return _auth_response(response, user, csrf, token, ttl)


@router.post("/password-reset/request", response_model=PasswordResetOut)
async def request_password_reset(
    payload: PasswordResetRequest,
    request: Request,
    background_tasks: BackgroundTasks,
    session: AsyncSession = Depends(get_session),
) -> PasswordResetOut:
    email = payload.email.strip().lower()
    limiter_key = _login_limiter_key(request, email)
    retry_after = password_reset_request_limiter.retry_after(
        limiter_key,
        max_attempts=settings.password_reset_request_max_requests,
        window_seconds=settings.password_reset_rate_limit_window_seconds,
    )
    if retry_after is not None:
        raise HTTPException(
            status_code=429,
            detail="Too many password reset requests. Try again later.",
            headers={"Retry-After": str(retry_after)},
        )
    password_reset_request_limiter.record_failure(
        limiter_key, window_seconds=settings.password_reset_rate_limit_window_seconds
    )
    delivery = await password_reset_service.request_password_reset(
        session,
        settings,
        email,
        request_base_url=str(request.base_url),
    )
    if delivery is not None:
        background_tasks.add_task(
            password_reset_service.deliver_password_reset_email,
            event_id=delivery.event_id,
            to=delivery.to,
            raw_token=delivery.raw_token,
            base_url=delivery.base_url,
            ttl_minutes=delivery.ttl_minutes,
            settings=settings,
        )
    return PasswordResetOut(message=password_reset_service.RESET_REQUEST_MESSAGE)


@router.post("/password-reset/confirm", response_model=PasswordResetOut)
async def confirm_password_reset(
    payload: PasswordResetConfirm,
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_session),
) -> PasswordResetOut:
    limiter_key = request.client.host if request.client else "unknown"
    retry_after = password_reset_confirm_limiter.retry_after(
        limiter_key,
        max_attempts=settings.password_reset_confirm_max_attempts,
        window_seconds=settings.password_reset_rate_limit_window_seconds,
    )
    if retry_after is not None:
        raise HTTPException(
            status_code=429,
            detail="Too many password reset attempts. Try again later.",
            headers={"Retry-After": str(retry_after)},
        )
    password_reset_confirm_limiter.record_failure(
        limiter_key, window_seconds=settings.password_reset_rate_limit_window_seconds
    )
    await password_reset_service.confirm_password_reset(
        session,
        payload.token,
        payload.new_password.get_secret_value(),
    )
    password_reset_confirm_limiter.reset(limiter_key)
    clear_auth_cookies(
        response, secure=settings.cookies_secure, samesite=settings.session_cookie_samesite
    )
    return PasswordResetOut(message=password_reset_service.RESET_CONFIRM_MESSAGE)


@router.post("/login", response_model=AuthOut)
async def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_session),
) -> AuthOut:
    email = payload.email.strip().lower()
    limiter_key = _login_limiter_key(request, email)
    retry_after = login_rate_limiter.retry_after(
        limiter_key,
        max_attempts=settings.auth_max_login_attempts,
        window_seconds=settings.auth_login_window_seconds,
    )
    if retry_after is not None:
        raise HTTPException(
            status_code=429,
            detail="Too many sign-in attempts. Try again later.",
            headers={"Retry-After": str(retry_after)},
        )
    password = payload.password.get_secret_value()
    user = await session.scalar(select(User).where(User.email == email))
    candidate_hash = user.password_hash if user is not None else DUMMY_PASSWORD_HASH
    password_ok = verify_password(password, candidate_hash)
    if user is None or not user.active or not password_ok:
        login_rate_limiter.record_failure(
            limiter_key, window_seconds=settings.auth_login_window_seconds
        )
        raise HTTPException(status_code=401, detail="Invalid email or password")
    login_rate_limiter.reset(limiter_key)
    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    user.last_login_at = datetime.now(UTC)
    token, csrf, ttl = _issue_session(session, user, request)
    await session.commit()
    return _auth_response(response, user, csrf, token, ttl)


@router.post("/logout")
async def logout(
    response: Response,
    pair: tuple[User, UserSession] = Depends(get_current_session),
    session: AsyncSession = Depends(get_session),
) -> dict[str, str]:
    _, user_session = pair
    user_session.revoked_at = datetime.now(UTC)
    await session.commit()
    clear_auth_cookies(
        response, secure=settings.cookies_secure, samesite=settings.session_cookie_samesite
    )
    return {"status": "ok"}


@router.get("/me", response_model=AuthOut)
async def me(pair: tuple[User, UserSession] = Depends(get_current_session)) -> AuthOut:
    user, user_session = pair
    return AuthOut(user=UserOut.model_validate(user), csrf_token=user_session.csrf_token)


@router.post("/password")
async def change_password(
    payload: PasswordChange,
    pair: tuple[User, UserSession] = Depends(get_current_session),
    session: AsyncSession = Depends(get_session),
) -> dict[str, str]:
    user, user_session = pair
    await accounts_service.change_password(
        session,
        user,
        payload.current_password.get_secret_value(),
        payload.new_password.get_secret_value(),
        keep_session_id=user_session.id,
    )
    return {"status": "ok"}


@router.get("/sessions", response_model=list[SessionOut])
async def list_sessions(
    pair: tuple[User, UserSession] = Depends(get_current_session),
    session: AsyncSession = Depends(get_session),
) -> list[SessionOut]:
    user, current = pair
    rows = await accounts_service.list_sessions(session, user.id)
    return [
        SessionOut(
            id=row.id,
            created_at=row.created_at,
            expires_at=row.expires_at,
            revoked_at=row.revoked_at,
            ip=row.ip,
            user_agent=row.user_agent,
            current=row.id == current.id,
        )
        for row in rows
    ]


@router.delete("/sessions/{session_id}")
async def revoke_session(
    session_id: int,
    pair: tuple[User, UserSession] = Depends(get_current_session),
    session: AsyncSession = Depends(get_session),
) -> dict[str, str]:
    user, _ = pair
    await accounts_service.revoke_session(session, user.id, session_id)
    return {"status": "ok"}
