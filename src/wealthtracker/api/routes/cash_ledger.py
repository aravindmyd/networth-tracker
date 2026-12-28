"""REST routes for bank/cash transaction ledger and reconciliation (#34)."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.api.deps import get_current_household, get_session
from wealthtracker.schemas import (
    CashLedgerSummaryOut,
    CashTransactionCreate,
    CashTransactionOut,
    CashTransactionUpdate,
)
from wealthtracker.services import cash_ledger as cash_ledger_service

router = APIRouter(prefix="/api/v1", tags=["cash-ledger"])


@router.get("/assets/{asset_id}/cash-transactions", response_model=CashLedgerSummaryOut)
async def list_cash_transactions(
    asset_id: int,
    kind: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> CashLedgerSummaryOut:
    balance, entries = await cash_ledger_service.list_entries(
        session, asset_id, household_id, kind=kind, date_from=date_from, date_to=date_to
    )
    return CashLedgerSummaryOut(
        balance_paise=balance,
        entries=[CashTransactionOut.model_validate(row) for row in entries],
    )


@router.post("/assets/{asset_id}/cash-transactions", response_model=CashTransactionOut)
async def add_cash_transaction(
    asset_id: int,
    payload: CashTransactionCreate,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> CashTransactionOut:
    entry = await cash_ledger_service.add_entry(session, asset_id, household_id, payload)
    return CashTransactionOut.model_validate(entry)


@router.patch(
    "/assets/{asset_id}/cash-transactions/{entry_id}",
    response_model=CashTransactionOut,
)
async def update_cash_transaction(
    asset_id: int,
    entry_id: int,
    payload: CashTransactionUpdate,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> CashTransactionOut:
    entry = await cash_ledger_service.update_entry(
        session, asset_id, entry_id, household_id, payload
    )
    return CashTransactionOut.model_validate(entry)


@router.delete("/assets/{asset_id}/cash-transactions/{entry_id}")
async def delete_cash_transaction(
    asset_id: int,
    entry_id: int,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> dict:
    balance = await cash_ledger_service.delete_entry(
        session, asset_id, entry_id, household_id
    )
    return {"deleted": True, "balance_paise": balance}
