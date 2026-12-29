"""Investment-account ledger service for NPS, EPF, stocks and mutual funds.

Each asset in ``INVESTMENT_CATEGORIES`` keeps dated ledger entries (contribution, redemption,
value update). The ledger is the source of truth for ``invested_paise`` (current cost basis)
and ``current_value_paise``; see ``domain/investments.py`` for the pure replay and return logic.

An asset can also carry an optional fixed ``monthly_investment_paise``. The
``run_monthly_investments`` scheduler job creates one ``investment`` entry per active ledger
asset per business month (Asia/Kolkata), using the existing ``investment_transactions`` table
and an ``activity_events`` dedupe marker (no schema migration). Existing month entries created
manually with note ``"Monthly investment"`` are respected, and once an auto entry has been
created for a month it is not recreated if the user later edits or removes it.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.domain.dates import business_today
from wealthtracker.domain.formatting import format_date, format_inr
from wealthtracker.domain.investments import (
    KIND_INVESTMENT,
    KIND_REDEMPTION,
    KIND_VALUE_UPDATE,
    InvestmentEntry,
    format_share_pct,
    parse_member_shares,
    summarize_investment,
    summarize_member_investments,
    xirr_with_coverage,
)
from wealthtracker.domain.money import paise
from wealthtracker.domain.units_nav import (
    UnitsNavError,
    compute_units_nav_value_paise,
    format_decimal_plain,
    is_units_nav_category,
    parse_units_nav_pair,
)
from wealthtracker.models import ActivityEvent, Asset, Household, InvestmentTransaction, Owner
from wealthtracker.schemas import InvestmentTransactionCreate, UnitsNavUpdate
from wealthtracker.services.audit import record_activity
from wealthtracker.services.errors import DomainError, NotFoundError

logger = logging.getLogger(__name__)

INVESTMENT_CATEGORIES = ("nps", "epf", "stocks", "mutual_funds")
MONTHLY_INVESTMENT_NOTE = "Monthly investment"
_SORT_INFINITY = 10**18


@dataclass
class MonthlyInvestmentRunSummary:
    households: int = 0
    assets_checked: int = 0
    created: int = 0
    skipped: int = 0
    errors: int = 0


def is_investment_category(category: str) -> bool:
    return category in INVESTMENT_CATEGORIES


def _to_entry(transaction: InvestmentTransaction) -> InvestmentEntry:
    return InvestmentEntry(
        kind=transaction.kind,
        on=transaction.on,
        amount_paise=int(transaction.amount_paise),
        note=transaction.note,
        id=transaction.id,
        units=transaction.units,
        nav_paise=transaction.nav_paise,
    )


def _sorted(entries: list[InvestmentEntry]) -> list[InvestmentEntry]:
    return sorted(entries, key=lambda e: (e.on, e.id if e.id is not None else _SORT_INFINITY))


def _validate(
    kind: str, amount_paise: int, on_date: date, *, today: date | None = None
) -> None:
    if on_date > (today or business_today()):
        raise DomainError("transaction date cannot be in the future")
    if kind in (KIND_INVESTMENT, KIND_REDEMPTION):
        if amount_paise <= 0:
            raise DomainError("amount must be positive")
    elif kind == KIND_VALUE_UPDATE:
        if amount_paise < 0:
            raise DomainError("value update cannot be negative")
    else:
        raise DomainError("unknown investment entry kind")


def _summarize(entries: list[InvestmentEntry], *, today: date | None = None) -> dict:
    try:
        return summarize_investment(entries, today or business_today())
    except ValueError as exc:
        raise DomainError(str(exc)) from exc


def _month_key(day: date) -> str:
    return day.strftime("%Y-%m")


def _monthly_dedupe_key(asset_id: int, month: str) -> str:
    return f"monthly_investment:asset:{asset_id}:{month}"


def _monthly_match(
    transactions: list[InvestmentTransaction], month: str
) -> InvestmentTransaction | None:
    for transaction in transactions:
        if (
            transaction.kind == KIND_INVESTMENT
            and transaction.note == MONTHLY_INVESTMENT_NOTE
            and _month_key(transaction.on) == month
        ):
            return transaction
    return None


async def _monthly_auto_events(
    session: AsyncSession, household_id: int, asset_id: int
) -> list[ActivityEvent]:
    return list(
        (
            await session.execute(
                select(ActivityEvent)
                .where(
                    ActivityEvent.household_id == household_id,
                    ActivityEvent.action == "asset.investment",
                    ActivityEvent.entity_type == "asset",
                    ActivityEvent.entity_id == asset_id,
                    ActivityEvent.source == "system",
                )
                .order_by(ActivityEvent.id)
            )
        )
        .scalars()
        .all()
    )


def _find_monthly_marker(
    events: list[ActivityEvent], asset_id: int, month: str
) -> ActivityEvent | None:
    key = _monthly_dedupe_key(asset_id, month)
    for event in events:
        after = event.after_json if isinstance(event.after_json, dict) else {}
        if after.get("dedupe_key") == key:
            return event
    return None


def _timestamp_fingerprint(value: datetime | None) -> str | None:
    if value is None:
        return None
    if not isinstance(value, datetime):
        return str(value)
    value = value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
    return value.isoformat(timespec="microseconds")


def _transaction_fingerprint(transaction: InvestmentTransaction) -> dict:
    """Creation-identity fingerprint for an auto-created monthly ledger row.

    ``id`` alone is unsafe on SQLite because rowids can be reused after deletion. The
    fingerprint includes the immutable creation timestamp plus asset/kind/note; mutable
    amount/date edits keep the same row identity, while a replacement row (even with a reused
    id and identical month/amount/note) has a new creation timestamp.
    """
    return {
        "id": transaction.id,
        "asset_id": transaction.asset_id,
        "kind": transaction.kind,
        "note": transaction.note,
        "created_at": _timestamp_fingerprint(transaction.created_at),
    }


def _marker_matches_transaction(
    marker: ActivityEvent | None, transaction: InvestmentTransaction
) -> bool:
    if marker is None:
        return False
    after = marker.after_json if isinstance(marker.after_json, dict) else {}
    fingerprint = after.get("transaction_fingerprint")
    return isinstance(fingerprint, dict) and fingerprint == _transaction_fingerprint(transaction)


def _monthly_plan_state(
    asset: Asset,
    transactions: list[InvestmentTransaction],
    marker: ActivityEvent | None,
    today: date,
) -> dict:
    amount = int(asset.monthly_investment_paise or 0)
    month = _month_key(today)
    matched = _monthly_match(transactions, month)
    state: dict = {
        "amount_paise": amount,
        "month": month,
        "status": "pending",
        "source": None,
        "recorded_transaction_id": None,
        "recorded_paise": None,
        "recorded_on": None,
    }
    if amount <= 0:
        state["amount_paise"] = 0
        state["status"] = "unset"
        return state
    if matched is not None:
        state.update(
            {
                "status": "recorded",
                "source": "auto" if _marker_matches_transaction(marker, matched) else "manual",
                "recorded_transaction_id": matched.id,
                "recorded_paise": int(matched.amount_paise),
                "recorded_on": matched.on,
            }
        )
        return state
    if asset.status != "active":
        state["status"] = "inactive"
    elif marker is not None:
        state["status"] = "skipped"
    return state


async def _get_asset(session: AsyncSession, asset_id: int, household_id: int) -> Asset:
    asset = await session.get(Asset, asset_id)
    if asset is None or asset.household_id != household_id:
        raise NotFoundError("asset not found")
    if not is_investment_category(asset.category):
        raise DomainError(
            "investment ledger is only available for NPS, EPF, stocks and mutual funds"
        )
    return asset


def _asset_lock_statement(asset_id: int, household_id: int):
    """Row-locking asset read for ledger mutations (PostgreSQL FOR UPDATE; SQLite no-op)."""
    return (
        select(Asset)
        .where(Asset.id == asset_id, Asset.household_id == household_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


async def _locked_asset(session: AsyncSession, asset_id: int, household_id: int) -> Asset:
    asset = await session.scalar(_asset_lock_statement(asset_id, household_id))
    if asset is None:
        raise NotFoundError("asset not found")
    return asset


async def _get_asset_for_update(
    session: AsyncSession, asset_id: int, household_id: int
) -> Asset:
    asset = await _locked_asset(session, asset_id, household_id)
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


async def sync_investment_asset(
    session: AsyncSession, asset: Asset, *, today: date | None = None
) -> None:
    """Derive asset invested (cost basis), value, valuation date and units/NAV snapshot.

    ``asset.units``/``asset.nav_paise`` mirror the chronologically latest ``value_update``
    row (by ``on`` then ``id``) when it carries a units/NAV snapshot; otherwise they are
    cleared (legacy rupee-only ledger).
    """
    transactions = await _transactions(session, asset.id)
    summary = _summarize([_to_entry(txn) for txn in transactions], today=today)
    asset.invested_paise = summary["invested_paise"]
    asset.current_value_paise = summary["current_value_paise"]
    value_updates = [txn for txn in transactions if txn.kind == KIND_VALUE_UPDATE]
    asset.valuation_on = max((txn.on for txn in value_updates), default=None)
    if value_updates:
        latest = max(value_updates, key=lambda txn: (txn.on, txn.id or 0))
        if latest.units is not None and latest.nav_paise is not None:
            asset.units = Decimal(latest.units)
            asset.nav_paise = Decimal(latest.nav_paise)
        else:
            asset.units = None
            asset.nav_paise = None
    else:
        asset.units = None
        asset.nav_paise = None


async def record_opening_entries(
    session: AsyncSession,
    asset: Asset,
    opening_invested: int,
    opening_value: int,
    *,
    units: Decimal | None = None,
    nav_paise: Decimal | None = None,
    units_value_paise: int | None = None,
) -> None:
    """Create opening ledger entries for a newly added investment asset.

    The opening investment is dated ``acquired_on`` or today. A separate opening value update
    is added when the entered current value differs from the opening investment (blank/zero
    current value means "same as opening investment"). When opening ``units``/``nav_paise``
    are supplied, the value update is always recorded with that snapshot so the units/NAV
    valuation history starts at acquisition, even when the computed value equals the opening
    contribution.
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
    units_snapshot = units is not None and nav_paise is not None
    if units_snapshot:
        assert units is not None and nav_paise is not None
        desired_value = (
            int(units_value_paise)
            if units_value_paise is not None
            else compute_units_nav_value_paise(units, nav_paise)
        )
    else:
        desired_value = opening_value if opening_value > 0 else opening_invested
    if units_snapshot or desired_value != opening_invested:
        session.add(
            InvestmentTransaction(
                asset_id=asset.id,
                kind=KIND_VALUE_UPDATE,
                on=on_date,
                amount_paise=desired_value,
                units=units if units_snapshot else None,
                nav_paise=nav_paise if units_snapshot else None,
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
    session: AsyncSession,
    asset_id: int,
    household_id: int,
    payload: InvestmentTransactionCreate,
    *,
    commit: bool = True,
    audit: bool = True,
) -> InvestmentTransaction:
    asset = await _get_asset_for_update(session, asset_id, household_id)
    if asset.status != "active":
        raise DomainError("entries can only be added to an active investment")
    if payload.kind == KIND_VALUE_UPDATE and asset.units is not None:
        raise DomainError(
            "this asset is tracked by units and NAV; update units and NAV instead of "
            "adding a manual value update"
        )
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
    if audit:
        action, summary = _activity(payload.kind, int(payload.amount_paise), asset.name)
        await record_activity(
            session,
            household_id=household_id,
            action=action,
            summary=summary,
            entity_type="asset",
            entity_id=asset.id,
        )
    if commit:
        await session.commit()
    else:
        await session.flush()
    return transaction


async def _record_monthly_investment(
    session: AsyncSession, asset: Asset, as_of: date
) -> InvestmentTransaction | None:
    """Create this month's fixed contribution for one active asset if still due."""
    amount = int(asset.monthly_investment_paise or 0)
    if (
        amount <= 0
        or asset.status != "active"
        or not is_investment_category(asset.category)
    ):
        return None
    month = _month_key(as_of)
    transactions = await _transactions(session, asset.id)
    if _monthly_match(transactions, month) is not None:
        return None
    events = await _monthly_auto_events(session, asset.household_id, asset.id)
    if _find_monthly_marker(events, asset.id, month) is not None:
        return None

    _validate(KIND_INVESTMENT, amount, as_of, today=as_of)
    existing = [_to_entry(txn) for txn in transactions]
    candidate = InvestmentEntry(
        kind=KIND_INVESTMENT,
        on=as_of,
        amount_paise=amount,
        note=MONTHLY_INVESTMENT_NOTE,
    )
    _summarize(_sorted([*existing, candidate]), today=as_of)

    created_at = datetime.now(UTC)
    if created_at.microsecond == 0:
        # Keep the timestamp distinguishable from SQLite's second-precision CURRENT_TIMESTAMP
        # even in the unlikely event the clock lands exactly on a whole second.
        created_at = created_at.replace(microsecond=1)
    transaction = InvestmentTransaction(
        asset_id=asset.id,
        kind=KIND_INVESTMENT,
        on=as_of,
        amount_paise=amount,
        note=MONTHLY_INVESTMENT_NOTE,
        # Explicit high-precision UTC timestamp makes the marker fingerprint distinct even
        # when SQLite reuses a deleted row's id within the same second as a manual insert.
        created_at=created_at,
    )
    session.add(transaction)
    await session.flush()
    await sync_investment_asset(session, asset, today=as_of)
    await record_activity(
        session,
        household_id=asset.household_id,
        action="asset.investment",
        summary=f"Monthly investment of {format_inr(paise(amount))} recorded in {asset.name}",
        entity_type="asset",
        entity_id=asset.id,
        actor="scheduler",
        source="system",
        after={
            "monthly_investment": True,
            "month": month,
            "dedupe_key": _monthly_dedupe_key(asset.id, month),
            "transaction_id": transaction.id,
            "transaction_fingerprint": _transaction_fingerprint(transaction),
            "amount_paise": amount,
        },
    )
    return transaction


def _household_lock_statement(household_id: int):
    """Per-household row lock used to serialize monthly-plan runs across workers (PostgreSQL)."""
    return select(Household).where(Household.id == household_id).with_for_update()


async def _ensure_sqlite_outer_transaction(session: AsyncSession) -> None:
    """Work around pysqlite legacy mode not starting a transaction for SELECTs.

    Without an explicit outer transaction, releasing the first per-asset SAVEPOINT would
    commit it on SQLite, so a later household rollback (or commit failure) could not undo
    earlier assets. PostgreSQL already has an outer transaction from the row-lock SELECT.
    """
    bind = session.get_bind()
    if bind is not None and bind.dialect.name == "sqlite":
        await session.execute(text("BEGIN"))


async def run_monthly_investments(
    session: AsyncSession, *, today: date | None = None
) -> MonthlyInvestmentRunSummary:
    """Create the current month's fixed contribution for every eligible investment asset.

    The job is safe to rerun (idempotent per asset/month), processes each household under a
    ``SELECT ... FOR UPDATE`` row lock (PostgreSQL; SQLite ignores it), isolates asset and
    household failures with savepoints/rollbacks, and only ever handles the current business
    month (Asia/Kolkata). Missed closed months are skipped rather than backfilled.
    """
    as_of = today or business_today()
    summary = MonthlyInvestmentRunSummary()
    household_ids = list(
        (await session.execute(select(Household.id).order_by(Household.id))).scalars().all()
    )
    # End the id-list transaction so each household lock starts a fresh transaction.
    await session.commit()

    for household_id in household_ids:
        summary.households += 1
        household_checked = 0
        household_created = 0
        household_skipped = 0
        household_errors = 0
        try:
            household = await session.scalar(_household_lock_statement(household_id))
            if household is None:
                await session.commit()
                continue
            assets = list(
                (
                    await session.execute(
                        select(Asset)
                        .where(
                            Asset.household_id == household_id,
                            Asset.status == "active",
                            Asset.category.in_(list(INVESTMENT_CATEGORIES)),
                            Asset.monthly_investment_paise > 0,
                        )
                        .order_by(Asset.id)
                    )
                )
                .scalars()
                .all()
            )
            if assets:
                await _ensure_sqlite_outer_transaction(session)
            for asset in assets:
                household_checked += 1
                asset_id = asset.id
                try:
                    async with session.begin_nested():
                        transaction = await _record_monthly_investment(session, asset, as_of)
                except Exception as exc:  # noqa: BLE001
                    household_errors += 1
                    logger.warning(
                        "Monthly investment failed for asset %s in household %s (%s)",
                        asset_id,
                        household_id,
                        type(exc).__name__,
                    )
                    continue
                if transaction is not None:
                    household_created += 1
                else:
                    household_skipped += 1
            await session.commit()
        except Exception as exc:  # noqa: BLE001
            await session.rollback()
            summary.errors += 1
            logger.warning(
                "Monthly investment run failed for household %s (%s)",
                household_id,
                type(exc).__name__,
            )
            continue
        # Only count creations/skips after the household transaction commits, so rolled-back
        # rows are never reported as created.
        summary.assets_checked += household_checked
        summary.created += household_created
        summary.skipped += household_skipped
        summary.errors += household_errors
    return summary


async def get_investment_summary(
    session: AsyncSession,
    asset_id: int,
    household_id: int,
    *,
    today: date | None = None,
) -> dict:
    asset = await _get_asset(session, asset_id, household_id)
    transactions = await _transactions(session, asset.id)
    as_of = today or business_today()
    summary = _summarize([_to_entry(txn) for txn in transactions], today=as_of)
    rows = summary.pop("rows")
    events = await _monthly_auto_events(session, household_id, asset.id)
    marker = _find_monthly_marker(events, asset.id, _month_key(as_of))
    return {
        **summary,
        "units": format_decimal_plain(asset.units),
        "nav_paise": format_decimal_plain(asset.nav_paise),
        "monthly_plan": _monthly_plan_state(asset, transactions, marker, as_of),
        "transactions": [
            {
                "id": txn.id,
                "kind": txn.kind,
                "on": txn.on,
                "amount_paise": int(txn.amount_paise),
                "units": format_decimal_plain(txn.units),
                "nav_paise": format_decimal_plain(txn.nav_paise),
                "note": txn.note,
                "invested_after_paise": row.invested_after_paise,
                "value_after_paise": row.value_after_paise,
                "amount_delta_paise": row.amount_delta_paise,
                "realised_gain_paise": row.realised_gain_paise,
            }
            for txn, row in zip(transactions, rows, strict=True)
        ],
    }


async def get_investment_member_ledgers(
    session: AsyncSession,
    asset_id: int,
    household_id: int,
    *,
    owner: str | None = None,
    today: date | None = None,
) -> dict:
    """Derive per-member sub-ledgers from the household ledger and current ownership shares.

    Historical flows are scaled by the asset's current ``owner_allocations`` split (same
    semantics as owner-filtered net worth/asset lists). Validated splits sum to 100% and member
    totals reconcile penny-exact to the household ledger; the household block is always the
    full account ledger. An optional case-insensitive ``owner`` filter narrows the returned
    ``members`` list only; reconciliation still describes the full ownership split.
    """
    asset = await _get_asset(session, asset_id, household_id)
    transactions = await _transactions(session, asset.id)
    entries = [_to_entry(txn) for txn in transactions]
    as_of = today or business_today()
    try:
        summary = summarize_investment(entries, as_of)
        shares = parse_member_shares(asset.owner_allocations or {})
        members = summarize_member_investments(entries, shares, as_of)
    except ValueError as exc:
        raise DomainError(str(exc)) from exc

    household_xirr, household_flow_count, household_covered = xirr_with_coverage(entries, as_of)
    household = {
        "total_contributions_paise": int(summary["total_contributions_paise"]),
        "total_redemptions_paise": int(summary["total_redemptions_paise"]),
        "total_realised_gain_paise": int(summary["total_realised_gain_paise"]),
        "invested_paise": int(summary["invested_paise"]),
        "current_value_paise": int(summary["current_value_paise"]),
        "gain_paise": int(summary["gain_paise"]),
        "simple_return_pct": summary["simple_return_pct"],
        "xirr_pct": household_xirr,
        "xirr_cash_flow_count": household_flow_count,
        "xirr_covered": household_covered,
    }

    owners = list(
        (
            await session.execute(
                select(Owner).where(Owner.household_id == household_id).order_by(Owner.id)
            )
        )
        .scalars()
        .all()
    )
    active_by_key: dict[str, bool] = {}
    for row in owners:
        key = row.name.strip().casefold()
        if key in active_by_key:
            active_by_key[key] = False
        else:
            active_by_key[key] = bool(row.active)
    for member in members:
        key = str(member["owner"]).strip().casefold()
        member["owner_active"] = active_by_key.get(key, False)

    share_total = sum((share for _, share in shares), Decimal(0))
    if not shares or share_total <= 0:
        ownership_state = "unassigned"
    elif share_total == Decimal(100):
        ownership_state = "allocated"
    elif share_total < Decimal(100):
        ownership_state = "partial"
    else:
        ownership_state = "over_allocated"
    unallocated_share = max(Decimal(0), Decimal(100) - share_total)

    member_value_total = sum(int(m["current_value_paise"]) for m in members)
    member_invested_total = sum(int(m["invested_paise"]) for m in members)
    member_contributions_total = sum(int(m["total_contributions_paise"]) for m in members)
    member_redemptions_total = sum(int(m["total_redemptions_paise"]) for m in members)
    member_gain_total = sum(int(m["gain_paise"]) for m in members)
    value_difference = int(household["current_value_paise"]) - member_value_total
    invested_difference = int(household["invested_paise"]) - member_invested_total
    contributions_difference = (
        int(household["total_contributions_paise"]) - member_contributions_total
    )
    redemptions_difference = (
        int(household["total_redemptions_paise"]) - member_redemptions_total
    )
    gain_difference = int(household["gain_paise"]) - member_gain_total
    reconciles = all(
        difference == 0
        for difference in (
            value_difference,
            invested_difference,
            contributions_difference,
            redemptions_difference,
            gain_difference,
        )
    )
    reconciliation = {
        "share_total_pct": format_share_pct(share_total),
        "unallocated_share_pct": format_share_pct(unallocated_share),
        "member_current_value_total_paise": member_value_total,
        "member_invested_total_paise": member_invested_total,
        "value_difference_paise": value_difference,
        "invested_difference_paise": invested_difference,
        "contributions_difference_paise": contributions_difference,
        "redemptions_difference_paise": redemptions_difference,
        "gain_difference_paise": gain_difference,
        "reconciles": reconciles,
    }

    filtered_owner_text = (owner or "").strip()
    filtered_owner = filtered_owner_text or None
    if filtered_owner is not None:
        owner_key = filtered_owner.casefold()
        returned_members = [
            member
            for member in members
            if str(member["owner"]).strip().casefold() == owner_key
        ]
    else:
        returned_members = list(members)

    return {
        "asset_id": asset.id,
        "asset_name": asset.name,
        "category": asset.category,
        "status": asset.status,
        "as_of": as_of,
        "ownership_state": ownership_state,
        "filtered_owner": filtered_owner,
        "member_count": len(returned_members),
        "xirr_member_count": sum(
            1 for member in returned_members if member["xirr_covered"]
        ),
        "household": household,
        "members": returned_members,
        "reconciliation": reconciliation,
    }


def _activity_before_after_units(asset: Asset) -> dict:
    return {
        "units": format_decimal_plain(asset.units),
        "nav_paise": format_decimal_plain(asset.nav_paise),
        "current_value_paise": int(asset.current_value_paise or 0),
        "valuation_on": asset.valuation_on.isoformat() if asset.valuation_on else None,
    }


async def record_units_nav_update(
    session: AsyncSession,
    asset_id: int,
    household_id: int,
    payload: UnitsNavUpdate,
    *,
    commit: bool = True,
    audit: bool = True,
    actor: str | None = None,
    source: str = "web",
) -> Asset:
    """Record a stocks/mutual-fund valuation from units and NAV per unit.

    Appends a ``value_update`` ledger entry whose ``amount_paise`` is
    ``round_half_up(units × nav_paise)`` and stores the units/NAV snapshot on that row, then
    re-syncs the asset. Contributions, redemptions, cost basis and XIRR semantics are
    unchanged (a valuation entry is not a cash flow).
    """
    asset = await _locked_asset(session, asset_id, household_id)
    if not is_units_nav_category(asset.category):
        raise DomainError(
            "units and NAV tracking is only available for stocks and mutual funds"
        )
    if asset.status != "active":
        raise DomainError("units and NAV can only be updated on an active investment")
    if payload.note is not None and len(payload.note) > 500:
        raise DomainError("note must be at most 500 characters")
    today = business_today()
    on_date = payload.on or today
    if on_date > today:
        raise DomainError("valuation date cannot be in the future")
    try:
        parsed = parse_units_nav_pair(payload.units, payload.nav_paise)
    except UnitsNavError as exc:
        raise DomainError(str(exc)) from exc
    if parsed is None:
        raise DomainError("units and nav_paise are required")
    units, nav_paise = parsed
    computed_value = compute_units_nav_value_paise(units, nav_paise)
    transactions = await _transactions(session, asset.id)
    latest_value_date = max(
        (txn.on for txn in transactions if txn.kind == KIND_VALUE_UPDATE), default=None
    )
    if latest_value_date is not None and on_date < latest_value_date:
        raise DomainError(
            "valuation date cannot be before the latest value update "
            f"({format_date(latest_value_date)})"
        )
    entries = [_to_entry(txn) for txn in transactions]
    candidate = InvestmentEntry(
        kind=KIND_VALUE_UPDATE,
        on=on_date,
        amount_paise=computed_value,
        note=payload.note,
        units=units,
        nav_paise=nav_paise,
    )
    _summarize(_sorted([*entries, candidate]))
    before = _activity_before_after_units(asset)
    transaction = InvestmentTransaction(
        asset_id=asset.id,
        kind=KIND_VALUE_UPDATE,
        on=on_date,
        amount_paise=computed_value,
        units=units,
        nav_paise=nav_paise,
        note=payload.note,
    )
    session.add(transaction)
    await session.flush()
    await sync_investment_asset(session, asset)
    if audit:
        units_text = format_decimal_plain(units)
        nav_text = format_decimal_plain(nav_paise)
        await record_activity(
            session,
            household_id=household_id,
            action="asset.units_nav_updated",
            summary=(
                f"{asset.name} valued at {format_inr(paise(computed_value))} "
                f"({units_text} units × {nav_text} paise/unit)"
            ),
            entity_type="asset",
            entity_id=asset.id,
            actor=actor,
            source=source,
            before=before,
            after={
                **_activity_before_after_units(asset),
                "transaction_id": transaction.id,
                "units_value_paise": computed_value,
            },
        )
    if commit:
        await session.commit()
    else:
        await session.flush()
    return asset


async def get_units_nav_history(
    session: AsyncSession, asset_id: int, household_id: int
) -> list[dict]:
    """Return units/NAV valuation snapshots newest-first for a stocks/mutual-fund asset."""
    asset = await _get_asset(session, asset_id, household_id)
    if not is_units_nav_category(asset.category):
        raise DomainError(
            "units and NAV tracking is only available for stocks and mutual funds"
        )
    transactions = await _transactions(session, asset.id)
    snapshots = [
        txn
        for txn in transactions
        if txn.kind == KIND_VALUE_UPDATE
        and txn.units is not None
        and txn.nav_paise is not None
    ]
    snapshots.sort(key=lambda txn: (txn.on, txn.id or 0), reverse=True)
    return [
        {
            "id": txn.id,
            "on": txn.on,
            "units": format_decimal_plain(txn.units),
            "nav_paise": format_decimal_plain(txn.nav_paise),
            "value_paise": int(txn.amount_paise),
            "note": txn.note,
        }
        for txn in snapshots
    ]


async def _get_transaction(
    session: AsyncSession, asset_id: int, transaction_id: int, household_id: int
) -> tuple[Asset, InvestmentTransaction]:
    asset = await _get_asset_for_update(session, asset_id, household_id)
    transaction = await session.get(
        InvestmentTransaction, transaction_id, populate_existing=True
    )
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
    if transaction.units is not None or transaction.nav_paise is not None:
        raise DomainError(
            "units and NAV valuation entries cannot be edited; record a new units and NAV "
            "update instead"
        )
    if payload.kind == KIND_VALUE_UPDATE and asset.units is not None:
        raise DomainError(
            "this asset is tracked by units and NAV; update units and NAV instead of "
            "editing a value update"
        )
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
