"""Insurance REST routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.api.deps import get_current_household, get_session
from wealthtracker.models import InsurancePolicy
from wealthtracker.schemas import (
    PolicyCreate,
    PolicyOut,
    PolicyUpdate,
    PremiumCreate,
    PremiumPaymentOut,
)
from wealthtracker.services import insurance as insurance_service
from wealthtracker.services import views as views_service

router = APIRouter(prefix="/api/v1/insurance-policies", tags=["insurance"])


@router.get("", response_model=list[PolicyOut])
async def list_policies(
    status: str = "active",
    owner: str | None = None,
    view_id: int | None = None,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> list[InsurancePolicy]:
    if owner and owner.strip() and view_id is not None:
        raise HTTPException(status_code=400, detail="use either owner or view_id, not both")
    if view_id is not None:
        members = await views_service.view_members(session, view_id, household_id)
        return await insurance_service.list_policies(
            session, household_id, status, owners=members
        )
    return await insurance_service.list_policies(session, household_id, status, owner)


@router.post("", response_model=PolicyOut)
async def create_policy(
    payload: PolicyCreate,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> InsurancePolicy:
    payload = payload.model_copy(update={"household_id": household_id})
    return await insurance_service.create_policy(session, payload)


@router.get("/{policy_id}", response_model=PolicyOut)
async def get_policy(
    policy_id: int,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> InsurancePolicy:
    return await insurance_service.get_policy(session, policy_id, household_id)


@router.patch("/{policy_id}", response_model=PolicyOut)
async def update_policy(
    policy_id: int,
    payload: PolicyUpdate,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> InsurancePolicy:
    return await insurance_service.update_policy(session, policy_id, household_id, payload)


@router.get("/{policy_id}/premiums", response_model=list[PremiumPaymentOut])
async def list_premiums(
    policy_id: int,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
):
    return await insurance_service.list_premiums(session, policy_id, household_id)


@router.post("/{policy_id}/premiums")
async def record_premium(
    policy_id: int,
    payload: PremiumCreate,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> dict:
    payment = await insurance_service.record_premium(session, policy_id, household_id, payload)
    return {"id": payment.id, "amount_paise": payment.amount_paise}


@router.delete("/{policy_id}")
async def delete_policy(
    policy_id: int,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> dict[str, str]:
    await insurance_service.remove_policy(session, policy_id, household_id)
    return {"status": "removed"}
