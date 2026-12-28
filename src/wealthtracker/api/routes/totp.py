"""REST routes for TOTP 2FA enrollment, recovery codes, and disablement (#27)."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.api.deps import get_current_session, get_session
from wealthtracker.models import User, UserSession
from wealthtracker.services import totp as totp_service

router = APIRouter(prefix="/api/v1/auth/2fa", tags=["auth"])


class TotpCodeRequest(BaseModel):
    code: str = Field(min_length=6, max_length=32)


class TotpStatusOut(BaseModel):
    enabled: bool
    enabled_at: str | None = None
    recovery_codes_remaining: int


class TotpSetupOut(BaseModel):
    secret: str
    otpauth_uri: str


class TotpRecoveryCodesOut(BaseModel):
    recovery_codes: list[str]


@router.get("", response_model=TotpStatusOut)
async def totp_status(
    current: tuple[User, UserSession] = Depends(get_current_session),
    session: AsyncSession = Depends(get_session),
) -> TotpStatusOut:
    user, _ = current
    data = await totp_service.get_status(session, user.id)
    return TotpStatusOut.model_validate(data)


@router.post("/setup", response_model=TotpSetupOut)
async def totp_setup(
    current: tuple[User, UserSession] = Depends(get_current_session),
    session: AsyncSession = Depends(get_session),
) -> TotpSetupOut:
    user, _ = current
    secret, uri = await totp_service.begin_setup(session, user)
    return TotpSetupOut(secret=secret, otpauth_uri=uri)


@router.post("/confirm", response_model=TotpRecoveryCodesOut)
async def totp_confirm(
    payload: TotpCodeRequest,
    current: tuple[User, UserSession] = Depends(get_current_session),
    session: AsyncSession = Depends(get_session),
) -> TotpRecoveryCodesOut:
    user, _ = current
    codes = await totp_service.confirm_setup(session, user, payload.code)
    return TotpRecoveryCodesOut(recovery_codes=codes)


@router.post("/recovery-codes", response_model=TotpRecoveryCodesOut)
async def totp_regenerate_recovery_codes(
    payload: TotpCodeRequest,
    current: tuple[User, UserSession] = Depends(get_current_session),
    session: AsyncSession = Depends(get_session),
) -> TotpRecoveryCodesOut:
    user, _ = current
    codes = await totp_service.regenerate_recovery_codes(session, user, payload.code)
    return TotpRecoveryCodesOut(recovery_codes=codes)


@router.post("/disable")
async def totp_disable(
    payload: TotpCodeRequest,
    current: tuple[User, UserSession] = Depends(get_current_session),
    session: AsyncSession = Depends(get_session),
) -> dict[str, bool]:
    user, _ = current
    await totp_service.disable_totp(session, user, payload.code)
    return {"disabled": True}
