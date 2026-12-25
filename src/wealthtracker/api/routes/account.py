"""Household and owner routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.api.deps import get_current_household, get_session
from wealthtracker.models import Household, Owner
from wealthtracker.schemas import HouseholdOut, HouseholdUpdate, OwnerCreate, OwnerOut, OwnerUpdate
from wealthtracker.services import accounts as accounts_service

router = APIRouter(prefix="/api/v1", tags=["account"])


@router.get("/household", response_model=HouseholdOut)
async def get_household(
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> Household:
    return await accounts_service.get_household(session, household_id)


@router.patch("/household", response_model=HouseholdOut)
async def update_household(
    payload: HouseholdUpdate,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> Household:
    return await accounts_service.update_household(session, household_id, payload)


@router.get("/owners", response_model=list[OwnerOut])
async def list_owners(
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> list[Owner]:
    return await accounts_service.list_owners(session, household_id)


@router.post("/owners", response_model=OwnerOut)
async def create_owner(
    payload: OwnerCreate,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> Owner:
    return await accounts_service.create_owner(session, household_id, payload)


@router.patch("/owners/{owner_id}", response_model=OwnerOut)
async def update_owner(
    owner_id: int,
    payload: OwnerUpdate,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> Owner:
    return await accounts_service.update_owner(session, household_id, owner_id, payload)
