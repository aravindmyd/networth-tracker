"""Income REST routes (monthly take-home income per family member)."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.api.deps import get_current_household, get_session
from wealthtracker.models import IncomeRecord
from wealthtracker.schemas import IncomeOut, IncomeUpsert
from wealthtracker.services import income as income_service

router = APIRouter(prefix="/api/v1/income", tags=["income"])


@router.get("", response_model=list[IncomeOut])
async def list_income(
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> list[IncomeRecord]:
    return await income_service.list_income(session, household_id)


@router.get("/latest", response_model=list[IncomeOut])
async def latest_income(
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> list[IncomeRecord]:
    """Latest income record for each family member (and the unassigned bucket if present)."""
    return await income_service.latest_income_per_owner(session, household_id)


@router.put("/{month}", response_model=IncomeOut)
async def upsert_income(
    month: str,
    payload: IncomeUpsert,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> IncomeRecord:
    return await income_service.upsert_income(
        session, household_id, month, payload.take_home_paise, owner=payload.owner
    )
