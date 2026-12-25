"""Auth routes: first-run register, login, logout, me."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.api.deps import get_current_session, get_session
from wealthtracker.auth.cookies import clear_auth_cookies, set_auth_cookies
from wealthtracker.auth.passwords import hash_password, verify_password
from wealthtracker.auth.tokens import generate_token, hash_token
from wealthtracker.config import Settings
from wealthtracker.models import Household, Owner, User, UserSession
from wealthtracker.schemas import (
    AuthOut,
    LoginRequest,
    PasswordChange,
    RegisterRequest,
    SessionOut,
    UserOut,
)
from wealthtracker.services import accounts as accounts_service

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])
settings = Settings()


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
        secure=settings.session_cookie_secure,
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
    if "@" not in email:
        raise HTTPException(status_code=422, detail="A valid email is required")
    household = Household(name=payload.household_name or "Household")
    session.add(household)
    await session.flush()
    session.add(Owner(household_id=household.id, name=payload.name))
    user = User(
        household_id=household.id,
        email=email,
        name=payload.name,
        password_hash=hash_password(payload.password),
        role="owner",
    )
    session.add(user)
    await session.flush()
    token, csrf, ttl = _issue_session(session, user, request)
    await session.commit()
    return _auth_response(response, user, csrf, token, ttl)


@router.post("/login", response_model=AuthOut)
async def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_session),
) -> AuthOut:
    email = payload.email.strip().lower()
    user = await session.scalar(select(User).where(User.email == email))
    if user is None or not user.active or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid email or password")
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
    clear_auth_cookies(response)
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
        session, user, payload.current_password, payload.new_password, keep_session_id=user_session.id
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
