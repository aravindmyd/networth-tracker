"""Household, owner, member and invite routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.api.deps import get_current_household, get_current_owner, get_session
from wealthtracker.auth.rate_limit import invite_create_limiter
from wealthtracker.config import Settings
from wealthtracker.models import Household, Owner, User
from wealthtracker.schemas import (
    HouseholdOut,
    HouseholdUpdate,
    HouseholdUserOut,
    HouseholdUserUpdate,
    InviteCreate,
    InviteCreatedOut,
    InviteOut,
    OwnerCreate,
    OwnerOut,
    OwnerUpdate,
    SessionRevokeOut,
)
from wealthtracker.services import accounts as accounts_service
from wealthtracker.services import invites as invites_service

router = APIRouter(prefix="/api/v1", tags=["account"])
settings = Settings()


@router.get("/household", response_model=HouseholdOut)
async def get_household(
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> Household:
    return await accounts_service.get_household(session, household_id)


@router.patch("/household", response_model=HouseholdOut)
async def update_household(
    payload: HouseholdUpdate,
    owner: User = Depends(get_current_owner),
    session: AsyncSession = Depends(get_session),
) -> Household:
    return await accounts_service.update_household(
        session, owner.household_id, payload, actor=owner.email
    )


@router.get("/owners", response_model=list[OwnerOut])
async def list_owners(
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> list[Owner]:
    return await accounts_service.list_owners(session, household_id)


@router.post("/owners", response_model=OwnerOut)
async def create_owner(
    payload: OwnerCreate,
    owner: User = Depends(get_current_owner),
    session: AsyncSession = Depends(get_session),
) -> Owner:
    return await accounts_service.create_owner(
        session, owner.household_id, payload, actor=owner.email
    )


@router.patch("/owners/{owner_id}", response_model=OwnerOut)
async def update_owner(
    owner_id: int,
    payload: OwnerUpdate,
    owner: User = Depends(get_current_owner),
    session: AsyncSession = Depends(get_session),
) -> Owner:
    return await accounts_service.update_owner(
        session, owner.household_id, owner_id, payload, actor=owner.email
    )


@router.get("/household/users", response_model=list[HouseholdUserOut])
async def list_household_users(
    owner: User = Depends(get_current_owner),
    session: AsyncSession = Depends(get_session),
) -> list[User]:
    return await accounts_service.list_household_users(session, owner.household_id)


@router.patch("/household/users/{user_id}", response_model=HouseholdUserOut)
async def update_household_user(
    user_id: int,
    payload: HouseholdUserUpdate,
    owner: User = Depends(get_current_owner),
    session: AsyncSession = Depends(get_session),
) -> User:
    return await accounts_service.update_household_user(
        session,
        owner.household_id,
        user_id,
        payload,
        actor=owner.email,
        acting_user_id=owner.id,
    )


@router.post(
    "/household/users/{user_id}/revoke-sessions", response_model=SessionRevokeOut
)
async def revoke_household_user_sessions(
    user_id: int,
    owner: User = Depends(get_current_owner),
    session: AsyncSession = Depends(get_session),
) -> SessionRevokeOut:
    sessions_revoked, oauth_tokens, oauth_codes, reset_tokens = (
        await accounts_service.revoke_user_sessions(
            session, owner.household_id, user_id, actor=owner.email
        )
    )
    return SessionRevokeOut(
        sessions_revoked=sessions_revoked,
        oauth_tokens_revoked=oauth_tokens,
        oauth_codes_invalidated=oauth_codes,
        password_reset_tokens_revoked=reset_tokens,
    )


@router.get("/household/invites", response_model=list[InviteOut])
async def list_household_invites(
    owner: User = Depends(get_current_owner),
    session: AsyncSession = Depends(get_session),
) -> list[InviteOut]:
    rows = await invites_service.list_pending_invites(session, owner.household_id)
    return [InviteOut(**invites_service.present_invite(row)) for row in rows]


@router.post("/household/invites", response_model=InviteCreatedOut)
async def create_household_invite(
    payload: InviteCreate,
    request: Request,
    owner: User = Depends(get_current_owner),
    session: AsyncSession = Depends(get_session),
) -> InviteCreatedOut:
    decision = await invite_create_limiter.hit(
        f"user:{owner.id}",
        max_requests=settings.invite_create_max_requests,
        window_seconds=settings.invite_rate_limit_window_seconds,
    )
    if not decision.allowed:
        raise HTTPException(
            status_code=429,
            detail="Too many invites created. Try again later.",
            headers={"Retry-After": str(decision.retry_after or 1)},
        )
    row, accept_path, accept_url, email_status, email_detail = (
        await invites_service.create_invite(
            session,
            settings,
            owner.household_id,
            owner.id,
            payload.email,
            payload.role,
            request_base_url=str(request.base_url),
            actor=owner.email,
        )
    )
    present = invites_service.present_invite(row)
    return InviteCreatedOut(
        **present,
        accept_path=accept_path,
        accept_url=accept_url,
        email_status=email_status,
        email_detail=email_detail,
    )


@router.delete("/household/invites/{invite_id}")
async def revoke_household_invite(
    invite_id: int,
    owner: User = Depends(get_current_owner),
    session: AsyncSession = Depends(get_session),
) -> dict[str, str]:
    await invites_service.revoke_invite(
        session, owner.household_id, invite_id, actor=owner.email
    )
    return {"status": "ok"}
