"""Bank/cash transaction ledger service with replay validation and balance sync."""

from __future__ import annotations

from datetime import date

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.domain.dates import business_today
from wealthtracker.models import Asset, CashTransaction
from wealthtracker.schemas import CashTransactionCreate, CashTransactionUpdate
from wealthtracker.services.audit import record_activity
from wealthtracker.services.errors import DomainError, NotFoundError

CASH_CATEGORIES = frozenset({"bank", "cash"})
VALID_KINDS = frozenset({"opening", "deposit", "withdrawal", "interest", "adjustment"})


def compute_cash_balance(entries: list[CashTransaction]) -> int:
    """Replay cash ledger entries chronologically to compute the current balance in paise."""
    ordered = sorted(entries, key=lambda row: (row.on, row.id))
    balance = 0
    for entry in ordered:
        if entry.kind in ("opening", "deposit", "interest", "adjustment"):
            balance += int(entry.amount_paise)
        elif entry.kind == "withdrawal":
            balance -= int(entry.amount_paise)
        else:
            raise DomainError(f"unsupported cash transaction kind: {entry.kind}")
    return balance


def _validate_amount(kind: str, amount_paise: int) -> None:
    if kind not in VALID_KINDS:
        raise DomainError(f"unsupported cash transaction kind: {kind}")
    if kind == "adjustment":
        if amount_paise == 0:
            raise DomainError("adjustment amount_paise cannot be zero")
    elif amount_paise <= 0:
        raise DomainError("amount_paise must be greater than zero")


async def _get_cash_asset(session: AsyncSession, asset_id: int, household_id: int) -> Asset:
    asset = await session.get(Asset, asset_id)
    if asset is None or asset.household_id != household_id:
        raise NotFoundError("asset not found")
    if asset.category not in CASH_CATEGORIES:
        raise DomainError("cash transaction ledger is only available for bank and cash assets")
    return asset


async def _all_entries(session: AsyncSession, asset_id: int) -> list[CashTransaction]:
    query = (
        select(CashTransaction)
        .where(CashTransaction.asset_id == asset_id)
        .order_by(CashTransaction.on.asc(), CashTransaction.id.asc())
    )
    return list((await session.execute(query)).scalars().all())


async def _sync_balance(session: AsyncSession, asset: Asset) -> int:
    entries = await _all_entries(session, asset.id)
    balance = compute_cash_balance(entries)
    asset.current_value_paise = balance
    if entries:
        asset.valuation_on = max(entry.on for entry in entries)
    return balance


async def list_entries(
    session: AsyncSession,
    asset_id: int,
    household_id: int,
    *,
    kind: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> tuple[int, list[CashTransaction]]:
    asset = await _get_cash_asset(session, asset_id, household_id)
    if date_from is not None and date_to is not None and date_from > date_to:
        raise DomainError("date_from must be on or before date_to")
    all_rows = await _all_entries(session, asset.id)
    balance = compute_cash_balance(all_rows)
    filtered = [
        row
        for row in all_rows
        if (kind is None or row.kind == kind)
        and (date_from is None or row.on >= date_from)
        and (date_to is None or row.on <= date_to)
    ]
    return balance, filtered


async def add_entry(
    session: AsyncSession,
    asset_id: int,
    household_id: int,
    payload: CashTransactionCreate,
    *,
    actor: str | None = None,
    source: str = "web",
) -> CashTransaction:
    asset = await _get_cash_asset(session, asset_id, household_id)
    _validate_amount(payload.kind, payload.amount_paise)
    entry_on = payload.on or business_today()
    entry = CashTransaction(
        asset_id=asset.id,
        kind=payload.kind,
        on=entry_on,
        amount_paise=payload.amount_paise,
        counterparty=(payload.counterparty.strip() or None) if payload.counterparty else None,
        note=(payload.note.strip() or None) if payload.note else None,
    )
    session.add(entry)
    await session.flush()
    balance = await _sync_balance(session, asset)
    await record_activity(
        session,
        household_id=household_id,
        action="cash.transaction_added",
        summary=f"{asset.name}: {entry.kind} of {entry.amount_paise} paise (balance {balance})",
        entity_type="asset",
        entity_id=asset.id,
        actor=actor,
        source=source,
    )
    await session.commit()
    return entry


async def update_entry(
    session: AsyncSession,
    asset_id: int,
    entry_id: int,
    household_id: int,
    payload: CashTransactionUpdate,
    *,
    actor: str | None = None,
    source: str = "web",
) -> CashTransaction:
    asset = await _get_cash_asset(session, asset_id, household_id)
    entry = await session.get(CashTransaction, entry_id)
    if entry is None or entry.asset_id != asset.id:
        raise NotFoundError("cash transaction not found")

    new_kind = payload.kind if payload.kind is not None else entry.kind
    new_amount = payload.amount_paise if payload.amount_paise is not None else entry.amount_paise
    _validate_amount(new_kind, new_amount)
    entry.kind = new_kind
    entry.amount_paise = new_amount
    if payload.on is not None:
        entry.on = payload.on
    if payload.counterparty is not None:
        entry.counterparty = payload.counterparty.strip() or None
    if payload.note is not None:
        entry.note = payload.note.strip() or None

    await session.flush()
    balance = await _sync_balance(session, asset)
    await record_activity(
        session,
        household_id=household_id,
        action="cash.transaction_updated",
        summary=f"{asset.name}: {entry.kind} updated (balance {balance})",
        entity_type="asset",
        entity_id=asset.id,
        actor=actor,
        source=source,
    )
    await session.commit()
    return entry


async def delete_entry(
    session: AsyncSession,
    asset_id: int,
    entry_id: int,
    household_id: int,
    *,
    actor: str | None = None,
    source: str = "web",
) -> int:
    asset = await _get_cash_asset(session, asset_id, household_id)
    entry = await session.get(CashTransaction, entry_id)
    if entry is None or entry.asset_id != asset.id:
        raise NotFoundError("cash transaction not found")
    await session.delete(entry)
    await session.flush()
    balance = await _sync_balance(session, asset)
    await record_activity(
        session,
        household_id=household_id,
        action="cash.transaction_removed",
        summary=f"{asset.name}: transaction removed (balance {balance})",
        entity_type="asset",
        entity_id=asset.id,
        actor=actor,
        source=source,
    )
    await session.commit()
    return balance
