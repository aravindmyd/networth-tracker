"""Income REST routes (monthly take-home income per family member and itemized entries)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.api.deps import get_current_household, get_session
from wealthtracker.models import IncomeEntry, IncomeRecord
from wealthtracker.schemas import (
    IncomeEntryCreate,
    IncomeEntryOut,
    IncomeEntryUpdate,
    IncomeOut,
    IncomeUpsert,
)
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


@router.get("/entries", response_model=list[IncomeEntryOut])
async def list_income_entries(
    month: str | None = Query(default=None),
    owner: str | None = Query(default=None),
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> list[IncomeEntry]:
    return await income_service.list_income_entries(
        session, household_id, month=month, owner=owner
    )


@router.post("/entries", response_model=IncomeEntryOut, status_code=status.HTTP_201_CREATED)
async def create_income_entry(
    payload: IncomeEntryCreate,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> IncomeEntry:
    return await income_service.create_income_entry(
        session,
        household_id,
        month=payload.month,
        owner=payload.owner,
        label=payload.label,
        category=payload.category,
        amount_paise=payload.amount_paise,
        received_on=payload.received_on,
        note=payload.note,
    )


@router.patch("/entries/{entry_id}", response_model=IncomeEntryOut)
async def update_income_entry(
    entry_id: int,
    payload: IncomeEntryUpdate,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> IncomeEntry:
    return await income_service.update_income_entry(
        session,
        household_id,
        entry_id,
        month=payload.month,
        owner=payload.owner,
        label=payload.label,
        category=payload.category,
        amount_paise=payload.amount_paise,
        received_on=payload.received_on,
        note=payload.note,
        fields_set=set(payload.model_fields_set),
    )


@router.delete("/entries/{entry_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_income_entry(
    entry_id: int,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> Response:
    await income_service.delete_income_entry(session, household_id, entry_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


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
