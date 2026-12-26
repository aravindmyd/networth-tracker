"""Investment-account ledger service for NPS, EPF, stocks and mutual funds.

Each asset in ``INVESTMENT_CATEGORIES`` keeps dated ledger entries (contribution, redemption,
value update). The ledger is the source of truth for ``invested_paise`` (current cost basis)
and ``current_value_paise``; see ``domain/investments.py`` for the pure replay and return logic.
"""

from __future__ import annotations

from datetime import date

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.domain.dates import business_today
from wealthtracker.domain.formatting import format_inr
from wealthtracker.domain.investments import (
    KIND_INVESTMENT,
    KIND_REDEMPTION,
    KIND_VALUE_UPDATE,
    InvestmentEntry,
    summarize_investment,
)
from wealthtracker.domain.money import paise
from wealthtracker.models import Asset, InvestmentTransaction
from wealthtracker.schemas import InvestmentTransactionCreate
from wealthtracker.services.audit import record_activity
from wealthtracker.services.errors import DomainError, NotFoundError

INVESTMENT_CATEGORIES = ("nps", "epf", "stocks", "mutual_funds")
_SORT_INFINITY = 10**18


def is_investment_category(category: str) -> bool:
    return category in INVESTMENT_CATEGORIES


def _to_entry(transaction: InvestmentTransaction) -> InvestmentEntry:
    return InvestmentEntry(
        kind=transaction.kind,
        on=transaction.on,
        amount_paise=int(transaction.amount_paise),
        note=transaction.note,
        id=transaction.id,
    )


def _sorted(entries: list[InvestmentEntry]) -> list[InvestmentEntry]:
    return sorted(entries, key=lambda e: (e.on, e.id if e.id is not None else _SORT_INFINITY))


def _validate(kind: str, amount_paise: int, on_date: date) -> None:
    if on_date > business_today():
        raise DomainError("transaction date cannot be in the future")
    if kind in (KIND_INVESTMENT, KIND_REDEMPTION):
        if amount_paise <= 0:
            raise DomainError("amount must be positive")
    elif kind == KIND_VALUE_UPDATE:
        if amount_paise < 0:
            raise DomainError("value update cannot be negative")
    else:
        raise DomainError("unknown investment entry kind")


def _summarize(entries: list[InvestmentEntry]) -> dict:
    try:
        return summarize_investment(entries, business_today())
    except ValueError as exc:
        raise DomainError(str(exc)) from exc


async def _get_asset(session: AsyncSession, asset_id: int, household_id: int) -> Asset:
    asset = await session.get(Asset, asset_id)
    if asset is None or asset.household_id != household_id:
        raise NotFoundError("asset not found")
    if not is_investment_category(asset.category):
        raise DomainError(
            "investment ledger is only available for NPS, EPF, stocks and mutual funds"
        )
    return asset


async def _transactions(session: AsyncSession, asset_id: int) -> list[InvestmentTransaction]:
    return list(
        (
            await session.execute(
                select(InvestmentTransaction)
                .where(InvestmentTransaction.asset_id == asset_id)
                .order_by(InvestmentTransaction.on, InvestmentTransaction.id)
            )
        )
        .scalars()
        .all()
    )


async def sync_investment_asset(session: AsyncSession, asset: Asset) -> None:
    """Derive asset invested (cost basis), current value and last value-update date."""
    transactions = await _transactions(session, asset.id)
    summary = _summarize([_to_entry(txn) for txn in transactions])
    asset.invested_paise = summary["invested_paise"]
    asset.current_value_paise = summary["current_value_paise"]
    value_dates = [txn.on for txn in transactions if txn.kind == KIND_VALUE_UPDATE]
    asset.valuation_on = max(value_dates) if value_dates else None


async def record_opening_entries(
    session: AsyncSession, asset: Asset, opening_invested: int, opening_value: int
) -> None:
    """Create opening ledger entries for a newly added investment asset.

    The opening investment is dated ``acquired_on`` or today. A separate opening value update
    is added when the entered current value differs from the opening investment (blank/zero
    current value means "same as opening investment").
    """
    on_date = asset.acquired_on or business_today()
    if on_date > business_today():
        raise DomainError("opening investment date cannot be in the future")
    if opening_invested > 0:
        session.add(
            InvestmentTransaction(
                asset_id=asset.id,
                kind=KIND_INVESTMENT,
                on=on_date,
                amount_paise=opening_invested,
                note="Opening investment",
            )
        )
    desired_value = opening_value if opening_value > 0 else opening_invested
    if desired_value != opening_invested:
        session.add(
            InvestmentTransaction(
                asset_id=asset.id,
                kind=KIND_VALUE_UPDATE,
                on=on_date,
                amount_paise=desired_value,
                note="Opening value",
            )
        )
    await session.flush()
    await sync_investment_asset(session, asset)


def _activity(kind: str, amount_paise: int, name: str) -> tuple[str, str]:
    amount = paise(amount_paise)
    if kind == KIND_INVESTMENT:
        return "asset.investment", f"Invested {format_inr(amount)} in {name}"
    if kind == KIND_REDEMPTION:
        return "asset.redemption", f"Redeemed {format_inr(amount)} from {name}"
    return "asset.value_update", f"{name} value updated to {format_inr(amount)}"


async def add_investment_transaction(
    session: AsyncSession, asset_id: int, household_id: int, payload: InvestmentTransactionCreate
) -> InvestmentTransaction:
    asset = await _get_asset(session, asset_id, household_id)
    if asset.status != "active":
        raise DomainError("entries can only be added to an active investment")
    on_date = payload.on or business_today()
    _validate(payload.kind, payload.amount_paise, on_date)

    existing = [_to_entry(txn) for txn in await _transactions(session, asset.id)]
    candidate = InvestmentEntry(
        kind=payload.kind,
        on=on_date,
        amount_paise=int(payload.amount_paise),
        note=payload.note,
    )
    _summarize(_sorted([*existing, candidate]))

    transaction = InvestmentTransaction(
        asset_id=asset.id,
        kind=payload.kind,
        on=on_date,
        amount_paise=int(payload.amount_paise),
        note=payload.note,
    )
    session.add(transaction)
    await session.flush()
    await sync_investment_asset(session, asset)
    action, summary = _activity(payload.kind, int(payload.amount_paise), asset.name)
    await record_activity(
        session,
        household_id=household_id,
        action=action,
        summary=summary,
        entity_type="asset",
        entity_id=asset.id,
    )
    await session.commit()
    return transaction


async def get_investment_summary(
    session: AsyncSession, asset_id: int, household_id: int
) -> dict:
    asset = await _get_asset(session, asset_id, household_id)
    transactions = await _transactions(session, asset.id)
    summary = _summarize([_to_entry(txn) for txn in transactions])
    rows = summary.pop("rows")
    return {
        **summary,
        "transactions": [
            {
                "id": txn.id,
                "kind": txn.kind,
                "on": txn.on,
                "amount_paise": int(txn.amount_paise),
                "note": txn.note,
                "invested_after_paise": row.invested_after_paise,
                "value_after_paise": row.value_after_paise,
                "amount_delta_paise": row.amount_delta_paise,
                "realised_gain_paise": row.realised_gain_paise,
            }
            for txn, row in zip(transactions, rows, strict=True)
        ],
    }


async def _get_transaction(
    session: AsyncSession, asset_id: int, transaction_id: int, household_id: int
) -> tuple[Asset, InvestmentTransaction]:
    asset = await _get_asset(session, asset_id, household_id)
    transaction = await session.get(InvestmentTransaction, transaction_id)
    if transaction is None or transaction.asset_id != asset.id:
        raise NotFoundError("investment transaction not found")
    return asset, transaction


async def update_investment_transaction(
    session: AsyncSession,
    asset_id: int,
    transaction_id: int,
    household_id: int,
    payload: InvestmentTransactionCreate,
) -> InvestmentTransaction:
    asset, transaction = await _get_transaction(session, asset_id, transaction_id, household_id)
    if asset.status != "active":
        raise DomainError("entries can only be edited on an active investment")
    on_date = payload.on or transaction.on
    _validate(payload.kind, payload.amount_paise, on_date)

    entries = [
        _to_entry(txn) for txn in await _transactions(session, asset.id) if txn.id != transaction.id
    ]
    entries.append(
        InvestmentEntry(
            kind=payload.kind,
            on=on_date,
            amount_paise=int(payload.amount_paise),
            note=payload.note,
            id=transaction.id,
        )
    )
    _summarize(_sorted(entries))

    transaction.kind = payload.kind
    transaction.on = on_date
    transaction.amount_paise = int(payload.amount_paise)
    transaction.note = payload.note
    await session.flush()
    await sync_investment_asset(session, asset)
    await record_activity(
        session,
        household_id=household_id,
        action="asset.investment_updated",
        summary=f"Investment entry updated for {asset.name}",
        entity_type="asset",
        entity_id=asset.id,
    )
    await session.commit()
    return transaction


async def remove_investment_transaction(
    session: AsyncSession, asset_id: int, transaction_id: int, household_id: int
) -> None:
    asset, transaction = await _get_transaction(session, asset_id, transaction_id, household_id)
    if asset.status != "active":
        raise DomainError("entries can only be removed from an active investment")
    remaining = [
        _to_entry(txn) for txn in await _transactions(session, asset.id) if txn.id != transaction.id
    ]
    _summarize(remaining)
    await session.delete(transaction)
    await session.flush()
    await sync_investment_asset(session, asset)
    await record_activity(
        session,
        household_id=household_id,
        action="asset.investment_removed",
        summary=f"Investment entry removed from {asset.name}",
        entity_type="asset",
        entity_id=asset.id,
    )
    await session.commit()
