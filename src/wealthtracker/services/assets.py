"""Asset service: create, value, dispose."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.domain.business import (
    KIND_INVESTMENT,
    KIND_PROFIT,
    KIND_WITHDRAWAL,
    BusinessEntry,
    member_balances,
    owner_key,
    summarize_business,
)
from wealthtracker.domain.dates import business_date, business_today
from wealthtracker.domain.disposal import realised_gain
from wealthtracker.domain.formatting import format_inr, format_percent
from wealthtracker.domain.investments import InvestmentEntry, summarize_investment
from wealthtracker.domain.metals import metal_value_paise, rate_for_purity
from wealthtracker.domain.money import paise, round_paise
from wealthtracker.domain.returns import xirr
from wealthtracker.domain.valuations import DEFAULT_STALE_VALUATION_DAYS, valuation_status
from wealthtracker.models import (
    Asset,
    AssetValuation,
    BusinessTransaction,
    Disposal,
    InvestmentTransaction,
    MetalRate,
)
from wealthtracker.schemas import (
    AssetCreate,
    AssetOut,
    AssetUpdate,
    BusinessTransactionCreate,
    DisposalCreate,
    MetalPurchaseCreate,
    ValuationCreate,
)
from wealthtracker.services import investments as investments_service
from wealthtracker.services.accounts import resolve_owner_name
from wealthtracker.services.audit import record_activity
from wealthtracker.services.errors import DomainError, NotFoundError
from wealthtracker.services.investments import is_investment_category

_METAL_CATEGORIES = ("gold", "silver")
# Annualising a few days of return produces absurd XIRR numbers. Wait for at least a month
# of dated history before showing an annualised return.
MIN_XIRR_DAYS = 30


def asset_staleness(
    asset: Asset,
    *,
    today: date | None = None,
    stale_days: int = DEFAULT_STALE_VALUATION_DAYS,
) -> tuple[int | None, bool]:
    """Return ``(valuation_age_days, valuation_stale)`` for an asset."""
    status = valuation_status(
        category=asset.category,
        status=asset.status,
        valuation_on=asset.valuation_on,
        today=today or business_today(),
        stale_days=stale_days,
    )
    return status.age_days, status.stale


def present_asset(
    asset: Asset,
    *,
    xirr_pct: str | None = None,
    today: date | None = None,
    stale_days: int = DEFAULT_STALE_VALUATION_DAYS,
) -> AssetOut:
    """Serialize an asset with XIRR and computed stale-valuation metadata."""
    age_days, stale = asset_staleness(asset, today=today, stale_days=stale_days)
    return AssetOut.model_validate(asset).model_copy(
        update={
            "xirr_pct": xirr_pct,
            "valuation_age_days": age_days,
            "valuation_stale": stale,
        }
    )


def _decimal_key(value: object) -> str | None:
    if value is None:
        return None
    try:
        return str(Decimal(str(value)).normalize())
    except Exception:  # noqa: BLE001
        return str(value)


def _metal_details_key(details: dict) -> tuple[object, ...]:
    """Value-relevant normalization of metal details (ignore ids and asset_class)."""

    def purchase_key(item: object) -> tuple[object, ...]:
        if not isinstance(item, dict):
            return ()
        return (
            str(item.get("on") or ""),
            _decimal_key(item.get("grams")),
            _decimal_key(item.get("amount_paise")),
            str(item.get("note") or ""),
        )

    purchases = details.get("metal_purchases")
    lot_keys = (
        tuple(
            sorted(
                (purchase_key(item) for item in purchases),
                key=lambda row: tuple(str(part) for part in row),
            )
        )
        if isinstance(purchases, list)
        else ()
    )
    return (_decimal_key(details.get("grams")), str(details.get("purity") or ""), lot_keys)


def _metal_inputs(asset: Asset) -> tuple[Decimal, str] | None:
    details = asset.details or {}
    raw_grams = details.get("grams")
    raw_purity = details.get("purity")
    if raw_grams is None or raw_purity is None:
        return None
    try:
        grams = Decimal(str(raw_grams))
    except Exception:  # noqa: BLE001
        return None
    if grams <= 0:
        return None
    return grams, str(raw_purity)


async def _latest_metal_rate(session: AsyncSession) -> MetalRate | None:
    return await session.scalar(select(MetalRate).order_by(MetalRate.id.desc()).limit(1))


def _rate_effective_date(rate: MetalRate) -> date:
    """Calendar date (Asia/Kolkata) when the metal rate was fetched."""
    return business_date(rate.fetched_at)


def _stored_metal_purchases(asset: Asset) -> list[dict]:
    details = asset.details or {}
    raw = details.get("metal_purchases")
    if not isinstance(raw, list):
        return []
    purchases: list[dict] = []
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            continue
        entry = dict(item)
        entry.setdefault("id", index + 1)
        purchases.append(entry)
    return purchases


def _metal_opening_purchase(asset: Asset) -> dict | None:
    """Synthetic opening lot for gold/silver assets created before purchase lots existed."""
    if asset.category not in _METAL_CATEGORIES or int(asset.invested_paise) <= 0:
        return None
    raw_grams = (asset.details or {}).get("grams")
    if raw_grams is None:
        return None
    try:
        grams = Decimal(str(raw_grams))
    except Exception:  # noqa: BLE001
        return None
    if grams <= 0:
        return None
    return {
        "id": 0,
        "on": asset.acquired_on.isoformat() if asset.acquired_on else None,
        "grams": float(grams),
        "amount_paise": int(asset.invested_paise),
        "note": "Opening holding",
    }


def _metal_purchase_entries(asset: Asset) -> list[dict]:
    stored = _stored_metal_purchases(asset)
    if stored:
        return stored
    opening = _metal_opening_purchase(asset)
    return [opening] if opening is not None else []


def _metal_purchase_flows(asset: Asset) -> list[tuple[date, int]]:
    """Dated purchase outflows (positive amounts) used for metal XIRR."""
    flows: list[tuple[date, int]] = []
    for purchase in _metal_purchase_entries(asset):
        on_value = purchase.get("on")
        amount = int(purchase.get("amount_paise") or 0)
        if not on_value or amount <= 0:
            continue
        try:
            day = date.fromisoformat(str(on_value)[:10])
        except ValueError:
            continue
        flows.append((day, amount))
    return sorted(flows, key=lambda item: item[0])


def _sync_metal_purchases(asset: Asset, purchases: list[dict]) -> None:
    total_grams = sum((Decimal(str(p.get("grams", 0))) for p in purchases), Decimal(0))
    total_invested = sum(int(p.get("amount_paise") or 0) for p in purchases)
    dates: list[date] = []
    for purchase in purchases:
        on_value = purchase.get("on")
        if not on_value:
            continue
        try:
            dates.append(date.fromisoformat(str(on_value)[:10]))
        except ValueError:
            continue
    details = dict(asset.details or {})
    details["metal_purchases"] = purchases
    details["grams"] = float(total_grams)
    asset.details = details
    asset.invested_paise = total_invested
    if dates:
        asset.acquired_on = min(dates)


async def _set_metal_value_from_latest_rate(session: AsyncSession, asset: Asset) -> None:
    rate = await _latest_metal_rate(session)
    computed = _computed_metal_value(asset, rate)
    if rate is not None and computed is not None:
        asset.current_value_paise = computed
        asset.valuation_on = _rate_effective_date(rate)
    else:
        asset.current_value_paise = int(asset.invested_paise)


def _computed_metal_value(asset: Asset, rate: MetalRate | None) -> int | None:
    if asset.category not in _METAL_CATEGORIES or rate is None:
        return None
    inputs = _metal_inputs(asset)
    if inputs is None:
        return None
    grams, purity = inputs
    per_gram = rate_for_purity(
        asset.category,
        purity,
        gold24k=rate.gold24k_per_gram,
        gold22k=rate.gold22k_per_gram,
        gold18k=rate.gold18k_per_gram,
        silver999=rate.silver999_per_gram,
    )
    if per_gram is None:
        return None
    return metal_value_paise(grams, Decimal(per_gram))


async def apply_metal_valuation(session: AsyncSession, asset: Asset) -> None:
    """Set a gold/silver asset's current value from grams/purity and the latest rate."""
    if asset.category not in _METAL_CATEGORIES:
        return
    rate = await _latest_metal_rate(session)
    computed = _computed_metal_value(asset, rate)
    if rate is not None and computed is not None:
        asset.current_value_paise = computed
        asset.valuation_on = _rate_effective_date(rate)


async def revalue_metal_assets(session: AsyncSession, rate: MetalRate | None = None) -> int:
    """Recompute current values for all active gold/silver assets with grams + purity.

    Does not commit; callers commit after recording the new rate.
    """
    active_rate = rate or await _latest_metal_rate(session)
    if active_rate is None:
        return 0
    assets = (
        (
            await session.execute(
                select(Asset).where(
                    Asset.status == "active", Asset.category.in_(list(_METAL_CATEGORIES))
                )
            )
        )
        .scalars()
        .all()
    )
    effective_on = _rate_effective_date(active_rate)
    updated = 0
    for asset in assets:
        computed = _computed_metal_value(asset, active_rate)
        if computed is None:
            continue
        asset.current_value_paise = computed
        asset.valuation_on = effective_on
        updated += 1
    return updated


# --- Business capital-account ledger helpers ---


def _to_entry(transaction: BusinessTransaction) -> BusinessEntry:
    return BusinessEntry(
        kind=transaction.kind,
        owner=transaction.owner,
        on=transaction.on,
        amount_paise=int(transaction.amount_paise),
        reinvested_paise=int(transaction.reinvested_paise or 0),
    )


async def _business_transactions(
    session: AsyncSession, asset_id: int
) -> list[BusinessTransaction]:
    return list(
        (
            await session.execute(
                select(BusinessTransaction)
                .where(BusinessTransaction.asset_id == asset_id)
                .order_by(BusinessTransaction.on, BusinessTransaction.id)
            )
        )
        .scalars()
        .all()
    )


def _owner_display(entries: list[BusinessEntry]) -> dict[str | None, str | None]:
    display: dict[str | None, str | None] = {}
    for entry in entries:
        key = owner_key(entry.owner)
        if key not in display or display[key] is None:
            display[key] = entry.owner
    return display


def _ensure_non_negative(entries: list[BusinessEntry]) -> None:
    display = _owner_display(entries)
    for key, balance in member_balances(entries).items():
        if balance < 0:
            label = display.get(key) or "Unassigned"
            raise DomainError(f"{label}'s capital balance cannot go below zero")


def _validated_reinvested(kind: str, amount_paise: int, reinvested_paise: int) -> int:
    if kind == KIND_PROFIT:
        if reinvested_paise < 0 or reinvested_paise > amount_paise:
            raise DomainError("reinvested amount must be between 0 and the profit amount")
        return reinvested_paise
    if reinvested_paise:
        raise DomainError("reinvested amount only applies to profit entries")
    return 0


def _transaction_action(kind: str) -> str:
    if kind == KIND_INVESTMENT:
        return "business.investment"
    if kind == KIND_PROFIT:
        return "business.profit"
    if kind == KIND_WITHDRAWAL:
        return "business.capital_withdrawal"
    return "business.transaction"


def _transaction_summary(
    kind: str, owner: str | None, amount_paise: int, reinvested_paise: int, name: str
) -> str:
    who = owner or "Unassigned"
    amount = paise(amount_paise)
    if kind == KIND_INVESTMENT:
        return f"{who} invested {format_inr(amount)} in {name}"
    if kind == KIND_PROFIT:
        taken = paise(amount_paise - reinvested_paise)
        return (
            f"Profit of {format_inr(amount)} recorded for {who} from {name} "
            f"({format_inr(paise(reinvested_paise))} reinvested, {format_inr(taken)} taken out)"
        )
    return f"{who} withdrew {format_inr(amount)} capital from {name}"


async def _sync_business_asset(session: AsyncSession, asset: Asset) -> None:
    """Business value = capital balance; invested = out-of-pocket investments."""
    entries = [_to_entry(t) for t in await _business_transactions(session, asset.id)]
    summary = summarize_business(entries, business_today())
    asset.invested_paise = summary["total_invested_paise"]
    asset.current_value_paise = summary["capital_balance_paise"]
    asset.valuation_on = None


def _validate_monthly_investment(category: str, amount: int) -> int:
    if amount < 0:
        raise DomainError("monthly investment amount cannot be negative")
    if amount > 0 and not is_investment_category(category):
        raise DomainError(
            "monthly investments are only available for NPS, EPF, stocks and mutual funds"
        )
    return amount


async def create_asset(
    session: AsyncSession,
    payload: AssetCreate,
    *,
    commit: bool = True,
    audit: bool = True,
    actor: str | None = None,
    source: str = "web",
) -> Asset:
    if (
        (payload.category.value == "business" or is_investment_category(payload.category.value))
        and payload.acquired_on is not None
        and payload.acquired_on > business_today()
    ):
        raise DomainError("opening investment date cannot be in the future")
    monthly_investment = _validate_monthly_investment(
        payload.category.value, int(payload.monthly_investment_paise or 0)
    )
    asset = Asset(
        household_id=payload.household_id,
        category=payload.category.value,
        name=payload.name,
        owner_allocations=payload.owner_allocations,
        acquired_on=payload.acquired_on,
        invested_paise=payload.invested_paise,
        current_value_paise=payload.current_value_paise,
        monthly_investment_paise=monthly_investment,
        # A newly entered current value is as of today unless the caller supplies a date.
        # Ledger-backed assets overwrite this from their own entries below.
        valuation_on=payload.valuation_on or business_today(),
        notes=payload.notes,
        details=payload.details or {},
    )
    session.add(asset)
    await session.flush()
    if asset.category == "business":
        opening_amount = int(asset.invested_paise)
        if opening_amount > 0:
            allocations = asset.owner_allocations or {}
            opening_owner = next(iter(allocations)) if len(allocations) == 1 else None
            session.add(
                BusinessTransaction(
                    asset_id=asset.id,
                    kind=KIND_INVESTMENT,
                    owner=opening_owner,
                    on=asset.acquired_on or business_today(),
                    amount_paise=opening_amount,
                    reinvested_paise=0,
                    note="Opening investment",
                )
            )
            await session.flush()
        # Business value comes from the capital account, never from a manual current value.
        await _sync_business_asset(session, asset)
    elif is_investment_category(asset.category):
        await investments_service.record_opening_entries(
            session,
            asset,
            int(payload.invested_paise),
            int(payload.current_value_paise),
        )
    elif asset.category == "cash" and asset.current_value_paise == 0:
        # Cash has a single balance; a blank current value means the same as the entered amount.
        asset.current_value_paise = asset.invested_paise
    if asset.category in _METAL_CATEGORIES:
        metal_inputs = _metal_inputs(asset)
        if (
            metal_inputs is not None
            and asset.invested_paise > 0
            and not _stored_metal_purchases(asset)
        ):
            grams, _ = metal_inputs
            details = dict(asset.details or {})
            details["metal_purchases"] = [
                {
                    "id": 1,
                    "on": (asset.acquired_on or business_today()).isoformat(),
                    "grams": float(grams),
                    "amount_paise": int(asset.invested_paise),
                    "note": "Opening purchase",
                }
            ]
            asset.details = details
        rate = await _latest_metal_rate(session)
        computed = _computed_metal_value(asset, rate)
        if rate is not None and computed is not None:
            asset.current_value_paise = computed
            asset.valuation_on = _rate_effective_date(rate)
        elif asset.current_value_paise == 0:
            asset.current_value_paise = asset.invested_paise
    if audit:
        await record_activity(
            session,
            household_id=payload.household_id,
            action="asset.created",
            summary=f"{asset.name} added",
            entity_type="asset",
            entity_id=asset.id,
            actor=actor,
            source=source,
        )
    if commit:
        await session.commit()
    else:
        await session.flush()
    return asset


async def record_valuation(
    session: AsyncSession,
    asset_id: int,
    payload: ValuationCreate,
    *,
    commit: bool = True,
    audit: bool = True,
    actor: str | None = None,
    source: str = "web",
) -> AssetValuation:
    asset = await session.get(Asset, asset_id)
    if asset is None:
        raise NotFoundError("asset not found")
    if asset.status != "active":
        raise NotFoundError("asset is not active")
    if asset.category == "business":
        raise DomainError(
            "business value comes from its capital account; record investments, profits or withdrawals instead"
        )
    if is_investment_category(asset.category):
        raise DomainError(
            "record a value update in the investment ledger instead of a valuation"
        )
    valuation = AssetValuation(
        asset_id=asset.id,
        on=payload.on or business_today(),
        value_paise=payload.value_paise,
        source=payload.source,
        note=payload.note,
    )
    session.add(valuation)
    # Always append history, but only advance the asset's current value/date when this
    # valuation is at least as new as the stored one (same-date last write wins).
    if asset.valuation_on is None or valuation.on >= asset.valuation_on:
        asset.current_value_paise = payload.value_paise
        asset.valuation_on = valuation.on
    if audit:
        await record_activity(
            session,
            household_id=asset.household_id,
            action="asset.valued",
            summary=f"{asset.name} valued at {payload.value_paise} paise",
            entity_type="asset",
            entity_id=asset.id,
            actor=actor,
            source=source,
        )
    if commit:
        await session.commit()
    else:
        await session.flush()
    return valuation


async def dispose_asset(
    session: AsyncSession,
    asset_id: int,
    payload: DisposalCreate,
    *,
    actor: str | None = None,
    source: str = "web",
) -> Disposal:
    asset = await session.get(Asset, asset_id)
    if asset is None:
        raise NotFoundError("asset not found")
    if asset.status != "active":
        raise NotFoundError("asset is not active")
    if asset.category == "business":
        raise DomainError(
            "businesses are not sold through disposal; record capital withdrawals in the "
            "statement and archive the asset when done"
        )
    if is_investment_category(asset.category):
        raise DomainError(
            "record a redemption in the investment ledger instead of a disposal"
        )

    total_cost = asset.invested_paise
    quantity = Decimal(payload.quantity_sold) if payload.quantity_sold else None
    # v1: full disposal. Proportional cost basis for partial disposals requires a
    # total-quantity field, which is added when quantity tracking lands.
    cost_basis = total_cost
    gain = int(
        realised_gain(
            paise(payload.proceeds_paise), paise(payload.expenses_paise), paise(cost_basis)
        )
    )
    disposal = Disposal(
        asset_id=asset.id,
        on=payload.on or business_today(),
        quantity_sold=quantity,
        proceeds_paise=payload.proceeds_paise,
        expenses_paise=payload.expenses_paise,
        cost_basis_paise=cost_basis,
        note=payload.note,
    )
    asset.status = "sold"
    asset.current_value_paise = 0
    session.add(disposal)
    await record_activity(
        session,
        household_id=asset.household_id,
        action="asset.sold",
        summary=f"{asset.name} sold, realised gain {gain} paise",
        entity_type="asset",
        entity_id=asset.id,
        actor=actor,
        source=source,
    )
    await session.commit()
    return disposal


async def _get_asset(session: AsyncSession, asset_id: int, household_id: int) -> Asset:
    asset = await session.get(Asset, asset_id)
    if asset is None or asset.household_id != household_id:
        raise NotFoundError("asset not found")
    return asset


async def update_asset(
    session: AsyncSession, asset_id: int, household_id: int, payload: AssetUpdate
) -> Asset:
    asset = await _get_asset(session, asset_id, household_id)
    data = payload.model_dump(exclude_unset=True)
    if data.get("category") is not None:
        data["category"] = data["category"].value
    new_category = data.get("category")
    stored_metal = (
        _stored_metal_purchases(asset)
        if asset.category in _METAL_CATEGORIES
        and (new_category is None or new_category in _METAL_CATEGORIES)
        else []
    )
    if len(stored_metal) > 1:
        # With multiple purchase lots, the lots are authoritative for total grams, invested
        # cost and opening date. Use the purchase panel to add/remove lots.
        data.pop("invested_paise", None)
        data.pop("acquired_on", None)
        if data.get("details") is not None:
            incoming_details = dict(data["details"])
            lots = incoming_details.get("metal_purchases") or stored_metal
            incoming_details["metal_purchases"] = lots
            incoming_details["grams"] = float(
                sum((Decimal(str(p.get("grams", 0))) for p in lots), Decimal(0))
            )
            data["details"] = incoming_details
    elif len(stored_metal) == 1:
        # A single opening purchase can still be corrected from the normal edit form.
        lot = dict(stored_metal[0])
        if data.get("details") is not None:
            incoming_details = dict(data["details"])
            if incoming_details.get("grams") is not None:
                lot["grams"] = float(Decimal(str(incoming_details["grams"])))
            incoming_details["metal_purchases"] = [lot]
            data["details"] = incoming_details
        if data.get("invested_paise") is not None:
            lot["amount_paise"] = int(data["invested_paise"])
        if data.get("acquired_on") is not None:
            lot["on"] = data["acquired_on"].isoformat()
        # Keep the lot in sync even when the edit only touched notes/name.
        if data.get("details") is None:
            data["details"] = {**(asset.details or {}), "metal_purchases": [lot]}
        else:
            data["details"]["metal_purchases"] = [lot]
    previous_category = asset.category
    previous_current_value = int(asset.current_value_paise or 0)
    previous_invested = int(asset.invested_paise or 0)
    previous_acquired_on = asset.acquired_on
    previous_details = dict(asset.details or {})
    if new_category is not None and new_category != asset.category:
        if asset.category == "business" or new_category == "business":
            raise DomainError("business assets cannot be changed to or from another category")
        if is_investment_category(asset.category) or is_investment_category(new_category):
            raise DomainError(
                "investment account assets cannot be changed to or from another category"
            )
    if asset.category == "business":
        for field in ("invested_paise", "current_value_paise", "valuation_on"):
            if data.get(field) is not None:
                raise DomainError(
                    "business value comes from its capital account; record investments, profits or withdrawals instead"
                )
    if is_investment_category(asset.category):
        for field in ("invested_paise", "current_value_paise", "valuation_on"):
            if data.get(field) is not None:
                raise DomainError(
                    "investment values come from the investment ledger; record investments, "
                    "redemptions or value updates instead"
                )
    if data.get("monthly_investment_paise") is not None:
        data["monthly_investment_paise"] = _validate_monthly_investment(
            asset.category, int(data["monthly_investment_paise"])
        )
    if "status" in data and data["status"] is not None:
        new_status = data["status"].value if hasattr(data["status"], "value") else str(data["status"])
        if new_status == "sold":
            raise DomainError("use a disposal to mark an asset as sold")
        if asset.status == "sold":
            raise DomainError("sold assets cannot be restored; add a new asset instead")
        data["status"] = new_status
    for key, value in data.items():
        if value is not None:
            setattr(asset, key, value)
    metal_inputs_changed = asset.category in _METAL_CATEGORIES and (
        asset.category != previous_category
        or int(asset.invested_paise or 0) != previous_invested
        or int(asset.current_value_paise or 0) != previous_current_value
        or asset.acquired_on != previous_acquired_on
        or _metal_details_key(asset.details or {}) != _metal_details_key(previous_details)
    )
    if (
        data.get("current_value_paise") is not None
        and int(data["current_value_paise"]) != previous_current_value
        and data.get("valuation_on") is None
    ):
        # Directly correcting the current value is a fresh valuation as of today.
        asset.valuation_on = business_today()
    if metal_inputs_changed:
        await apply_metal_valuation(session, asset)
    await record_activity(
        session,
        household_id=household_id,
        action="asset.updated",
        summary=f"{asset.name} updated",
        entity_type="asset",
        entity_id=asset.id,
    )
    await session.commit()
    return asset


async def add_metal_purchase(
    session: AsyncSession,
    asset_id: int,
    household_id: int,
    payload: MetalPurchaseCreate,
) -> Asset:
    """Add a gold/silver purchase lot; invested cost and grams are rebuilt from all lots."""
    asset = await _get_asset(session, asset_id, household_id)
    if asset.category not in _METAL_CATEGORIES:
        raise DomainError("metal purchases are only supported for gold and silver assets")
    if asset.status != "active":
        raise DomainError("purchases can only be added to an active gold or silver holding")
    grams = Decimal(str(payload.grams))
    if grams <= 0:
        raise DomainError("grams must be positive")
    if payload.amount_paise <= 0:
        raise DomainError("purchase amount must be positive")
    on_date = payload.on or business_today()
    if on_date > business_today():
        raise DomainError("purchase date cannot be in the future")

    purchases = _stored_metal_purchases(asset)
    if not purchases:
        opening = _metal_opening_purchase(asset)
        if opening is not None:
            if not opening.get("on"):
                opening["on"] = on_date.isoformat()
            purchases = [opening]
    next_id = max((int(p.get("id") or 0) for p in purchases), default=0) + 1
    purchases.append(
        {
            "id": next_id,
            "on": on_date.isoformat(),
            "grams": float(grams),
            "amount_paise": int(payload.amount_paise),
            "note": (payload.note or "").strip() or None,
        }
    )
    purchases.sort(key=lambda p: (str(p.get("on") or ""), int(p.get("id") or 0)))
    _sync_metal_purchases(asset, purchases)
    await _set_metal_value_from_latest_rate(session, asset)
    await record_activity(
        session,
        household_id=household_id,
        action="asset.metal_purchase",
        summary=(
            f"Added {grams.normalize()} g {asset.category} to {asset.name} for "
            f"{format_inr(paise(payload.amount_paise))}"
        ),
        entity_type="asset",
        entity_id=asset.id,
    )
    await session.commit()
    return asset


async def remove_metal_purchase(
    session: AsyncSession, asset_id: int, purchase_id: int, household_id: int
) -> Asset:
    asset = await _get_asset(session, asset_id, household_id)
    if asset.category not in _METAL_CATEGORIES:
        raise DomainError("metal purchases are only supported for gold and silver assets")
    if asset.status != "active":
        raise DomainError("purchases can only be removed from an active gold or silver holding")
    purchases = _stored_metal_purchases(asset)
    target = next((p for p in purchases if int(p.get("id") or 0) == purchase_id), None)
    if target is None:
        raise NotFoundError("purchase not found")
    if len(purchases) <= 1:
        raise DomainError(
            "cannot remove the only purchase; record a sale or archive the asset instead"
        )
    remaining = [p for p in purchases if int(p.get("id") or 0) != purchase_id]
    _sync_metal_purchases(asset, remaining)
    await _set_metal_value_from_latest_rate(session, asset)
    await record_activity(
        session,
        household_id=household_id,
        action="asset.metal_purchase_removed",
        summary=f"Removed a {asset.category} purchase from {asset.name}",
        entity_type="asset",
        entity_id=asset.id,
    )
    await session.commit()
    return asset


async def list_valuations(
    session: AsyncSession, asset_id: int, household_id: int
) -> list[AssetValuation]:
    await _get_asset(session, asset_id, household_id)
    query = (
        select(AssetValuation)
        .where(AssetValuation.asset_id == asset_id)
        .order_by(AssetValuation.on.desc(), AssetValuation.id.desc())
    )
    return list((await session.execute(query)).scalars().all())


async def add_business_transaction(
    session: AsyncSession, asset_id: int, household_id: int, payload: BusinessTransactionCreate
) -> BusinessTransaction:
    """Record an investment, profit (reinvested / taken out) or capital withdrawal."""
    asset = await _get_asset(session, asset_id, household_id)
    if asset.category != "business":
        raise DomainError("business transactions are only supported for business assets")
    if asset.status != "active":
        raise DomainError("transactions can only be added to an active business")
    if payload.amount_paise <= 0:
        raise DomainError("amount must be positive")
    on_date = payload.on or business_today()
    if on_date > business_today():
        raise DomainError("transaction date cannot be in the future")
    owner = await resolve_owner_name(session, asset.household_id, payload.owner)
    reinvested = _validated_reinvested(payload.kind, payload.amount_paise, payload.reinvested_paise)

    existing = [_to_entry(t) for t in await _business_transactions(session, asset.id)]
    candidate = BusinessEntry(
        kind=payload.kind,
        owner=owner,
        on=on_date,
        amount_paise=payload.amount_paise,
        reinvested_paise=reinvested,
    )
    _ensure_non_negative([*existing, candidate])

    transaction = BusinessTransaction(
        asset_id=asset.id,
        kind=payload.kind,
        owner=owner,
        on=on_date,
        amount_paise=payload.amount_paise,
        reinvested_paise=reinvested,
        note=payload.note,
    )
    session.add(transaction)
    await session.flush()
    await _sync_business_asset(session, asset)
    await record_activity(
        session,
        household_id=household_id,
        action=_transaction_action(payload.kind),
        summary=_transaction_summary(
            payload.kind, owner, payload.amount_paise, reinvested, asset.name
        ),
        entity_type="asset",
        entity_id=asset.id,
    )
    await session.commit()
    return transaction


async def get_business_summary(session: AsyncSession, asset_id: int, household_id: int) -> dict:
    """Statement totals: capital, profits, XIRR, per-member and monthly summaries."""
    asset = await _get_asset(session, asset_id, household_id)
    if asset.category != "business":
        raise DomainError("business transactions are only supported for business assets")
    transactions = await _business_transactions(session, asset.id)
    entries = [_to_entry(t) for t in transactions]
    summary = summarize_business(entries, business_today())
    return {"transactions": transactions, **summary}


async def _get_business_transaction(
    session: AsyncSession, asset_id: int, transaction_id: int, household_id: int
) -> tuple[Asset, BusinessTransaction]:
    asset = await _get_asset(session, asset_id, household_id)
    if asset.category != "business":
        raise DomainError("business transactions are only supported for business assets")
    transaction = await session.get(BusinessTransaction, transaction_id)
    if transaction is None or transaction.asset_id != asset.id:
        raise NotFoundError("business transaction not found")
    return asset, transaction


async def update_business_transaction(
    session: AsyncSession,
    asset_id: int,
    transaction_id: int,
    household_id: int,
    payload: BusinessTransactionCreate,
) -> BusinessTransaction:
    """Edit a ledger entry; capital balances must stay non-negative."""
    asset, transaction = await _get_business_transaction(
        session, asset_id, transaction_id, household_id
    )
    if asset.status != "active":
        raise DomainError("transactions can only be edited on an active business")
    if payload.amount_paise <= 0:
        raise DomainError("amount must be positive")
    on_date = payload.on or transaction.on
    if on_date > business_today():
        raise DomainError("transaction date cannot be in the future")
    owner = await resolve_owner_name(session, asset.household_id, payload.owner)
    reinvested = _validated_reinvested(payload.kind, payload.amount_paise, payload.reinvested_paise)

    others = [
        _to_entry(t)
        for t in await _business_transactions(session, asset.id)
        if t.id != transaction.id
    ]
    updated_entry = BusinessEntry(
        kind=payload.kind,
        owner=owner,
        on=on_date,
        amount_paise=payload.amount_paise,
        reinvested_paise=reinvested,
    )
    _ensure_non_negative([*others, updated_entry])

    transaction.kind = payload.kind
    transaction.owner = owner
    transaction.on = on_date
    transaction.amount_paise = payload.amount_paise
    transaction.reinvested_paise = reinvested
    transaction.note = payload.note
    await _sync_business_asset(session, asset)
    await record_activity(
        session,
        household_id=household_id,
        action="business.transaction_updated",
        summary=f"Business transaction updated for {asset.name}",
        entity_type="asset",
        entity_id=asset.id,
    )
    await session.commit()
    return transaction


async def remove_business_transaction(
    session: AsyncSession, asset_id: int, transaction_id: int, household_id: int
) -> None:
    """Remove a ledger entry if capital balances stay non-negative, then re-sync."""
    asset, transaction = await _get_business_transaction(
        session, asset_id, transaction_id, household_id
    )
    if asset.status != "active":
        raise DomainError("transactions can only be removed from an active business")
    remaining = [
        _to_entry(t)
        for t in await _business_transactions(session, asset.id)
        if t.id != transaction.id
    ]
    _ensure_non_negative(remaining)
    await session.delete(transaction)
    await session.flush()
    await _sync_business_asset(session, asset)
    await record_activity(
        session,
        household_id=household_id,
        action="business.transaction_removed",
        summary=f"Business transaction removed from {asset.name}",
        entity_type="asset",
        entity_id=asset.id,
    )
    await session.commit()


async def _investment_transactions(
    session: AsyncSession, asset_id: int
) -> list[InvestmentTransaction]:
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


def _format_xirr(rate: float | None) -> str | None:
    if rate is None:
        return None
    return format_percent(Decimal(str(rate * 100)))


async def asset_xirr_pct(
    session: AsyncSession,
    asset: Asset,
    invested_paise: int | None = None,
    current_value_paise: int | None = None,
) -> str | None:
    """Annualised money-weighted return for an asset.

    Ledger-backed businesses and investment accounts use their full cash-flow history.
    Simple assets use the purchase outflow and the latest valuation as the terminal inflow.
    Returns ``None`` when dates/history are missing or cover less than 30 days, so a freshly
    entered asset never shows an absurd one-day annualised return.
    """
    today = business_today()
    if asset.category == "business":
        business_entries = [_to_entry(t) for t in await _business_transactions(session, asset.id)]
        if not business_entries or (today - min(e.on for e in business_entries)).days < MIN_XIRR_DAYS:
            return None
        return summarize_business(business_entries, today)["xirr_pct"]
    if is_investment_category(asset.category):
        transactions = await _investment_transactions(session, asset.id)
        investment_entries = [
            InvestmentEntry(
                kind=txn.kind,
                on=txn.on,
                amount_paise=int(txn.amount_paise),
                note=txn.note,
                id=txn.id,
            )
            for txn in transactions
        ]
        flow_dates = [
            entry.on
            for entry in investment_entries
            if entry.kind in ("investment", "redemption")
        ]
        if not flow_dates or (today - min(flow_dates)).days < MIN_XIRR_DAYS:
            return None
        return summarize_investment(investment_entries, today)["xirr_pct"]

    if asset.category in _METAL_CATEGORIES:
        purchase_flows = _metal_purchase_flows(asset)
        current = int(
            asset.current_value_paise if current_value_paise is None else current_value_paise
        )
        if purchase_flows and current > 0:
            if (today - purchase_flows[0][0]).days < MIN_XIRR_DAYS:
                return None
            flows = [(day, -amount) for day, amount in purchase_flows]
            flows.append((today, current))
            return _format_xirr(xirr(flows))

    invested = int(asset.invested_paise if invested_paise is None else invested_paise)
    current = int(
        asset.current_value_paise if current_value_paise is None else current_value_paise
    )
    if invested <= 0 or current <= 0 or asset.acquired_on is None:
        return None
    as_of = asset.valuation_on
    # Older records defaulted valuation_on to acquired_on (or it was never updated). Treat
    # the latest known current value as of today when there is no meaningful valuation date,
    # otherwise a perfectly valid acquired date would hide XIRR forever.
    if as_of is None or (as_of - asset.acquired_on).days < MIN_XIRR_DAYS:
        as_of = today
    if (as_of - asset.acquired_on).days < MIN_XIRR_DAYS:
        return None
    return _format_xirr(xirr([(asset.acquired_on, -invested), (as_of, current)]))


def _scale_paise(amount_paise: int, share_pct: Decimal) -> int:
    return int(round_paise(Decimal(int(amount_paise)) * share_pct / Decimal(100)))


async def portfolio_xirr(
    session: AsyncSession,
    household_id: int,
    owners: Sequence[str] | None = None,
) -> dict:
    """Money-weighted XIRR of all active assets, combining their dated cash flows.

    Assets without a purchase/opening date or contribution history cannot contribute dated
    cash flows, so they are excluded from the return and reported in the coverage counts.
    For an owner/view filter, non-business assets are scaled by the selected ownership share
    and business cash flows are limited to the selected members.
    """
    selected: set[str] | None = None
    if owners is not None:
        selected = {
            key for key in (owner_key(str(name)) for name in owners if str(name).strip()) if key
        }
    assets = list(
        (
            await session.execute(
                select(Asset)
                .where(Asset.household_id == household_id, Asset.status == "active")
                .order_by(Asset.current_value_paise.desc(), Asset.id)
            )
        )
        .scalars()
        .all()
    )
    as_of = business_today()
    flows: dict[date, int] = {}
    covered = 0
    visible = 0

    def add(day: date, amount: int) -> None:
        if amount:
            flows[day] = flows.get(day, 0) + amount

    for asset in assets:
        if asset.category == "business":
            transactions = await _business_transactions(session, asset.id)
            capital = 0
            business_flows: list[tuple[date, int]] = []
            matched = False
            for txn in transactions:
                if selected is not None and owner_key(txn.owner) not in selected:
                    continue
                matched = True
                amount = int(txn.amount_paise)
                if txn.kind == KIND_INVESTMENT:
                    capital += amount
                    business_flows.append((txn.on, -amount))
                elif txn.kind == KIND_PROFIT:
                    reinvested = int(txn.reinvested_paise or 0)
                    taken = amount - reinvested
                    capital += reinvested
                    if taken > 0:
                        business_flows.append((txn.on, taken))
                elif txn.kind == KIND_WITHDRAWAL:
                    capital -= amount
                    business_flows.append((txn.on, amount))
            if selected is not None and not matched:
                continue
            visible += 1
            if capital > 0:
                business_flows.append((as_of, capital))
            if business_flows:
                covered += 1
                for day, amount in business_flows:
                    add(day, amount)
            continue

        if selected is None:
            share = Decimal(100)
        else:
            share = sum(
                (
                    Decimal(str(value))
                    for key, value in (asset.owner_allocations or {}).items()
                    if owner_key(str(key)) in selected and value not in (None, "")
                ),
                Decimal(0),
            )
        if share <= 0:
            continue
        visible += 1

        if is_investment_category(asset.category):
            asset_flows: list[tuple[date, int]] = []
            for inv_txn in await _investment_transactions(session, asset.id):
                amount = _scale_paise(int(inv_txn.amount_paise), share)
                if inv_txn.kind == "investment":
                    asset_flows.append((inv_txn.on, -amount))
                elif inv_txn.kind == "redemption":
                    asset_flows.append((inv_txn.on, amount))
            value = _scale_paise(int(asset.current_value_paise), share)
            if value > 0:
                asset_flows.append((as_of, value))
            if asset_flows:
                covered += 1
                for day, amount in asset_flows:
                    add(day, amount)
            continue

        if asset.category in _METAL_CATEGORIES:
            purchase_flows = _metal_purchase_flows(asset)
            value = _scale_paise(int(asset.current_value_paise), share)
            if purchase_flows and value > 0:
                covered += 1
                for day, amount in purchase_flows:
                    add(day, -_scale_paise(amount, share))
                add(as_of, value)
                continue

        if asset.acquired_on is None:
            continue
        invested = _scale_paise(int(asset.invested_paise), share)
        value = _scale_paise(int(asset.current_value_paise), share)
        if invested <= 0 or value <= 0:
            continue
        covered += 1
        add(asset.acquired_on, -invested)
        add(as_of, value)

    flow_items = sorted(flows.items())
    rate = xirr(flow_items)
    if rate is not None and (as_of - flow_items[0][0]).days < MIN_XIRR_DAYS:
        rate = None
    return {
        "portfolio_xirr_pct": _format_xirr(rate),
        "xirr_asset_count": covered,
        "asset_count": visible,
    }


async def list_assets_for_owner(
    session: AsyncSession,
    household_id: int,
    status: str,
    owner: str = "",
    category: str | None = None,
    owners: Sequence[str] | None = None,
    stale_days: int = DEFAULT_STALE_VALUATION_DAYS,
) -> list[AssetOut]:
    """List assets visible to selected members, valued at their combined share.

    Members come from ``owners`` (custom view) or a single ``owner`` name; with neither the
    full household list is returned. Non-business assets use the sum of the selected members'
    ``owner_allocations`` percentages (only positive total share included, value and invested
    scaled). Business assets use the sum of the selected members' capital-account balances and
    contributed investments (included when their combined capital balance is positive). An
    optional ``category`` filters by asset type. The full asset record remains available from
    the detail endpoint; this is a list view only.
    """
    query = select(Asset).where(Asset.household_id == household_id)
    if status != "all":
        query = query.where(Asset.status == status)
    if category and category.strip():
        query = query.where(Asset.category == category.strip())
    query = query.order_by(Asset.current_value_paise.desc(), Asset.id)
    assets = list((await session.execute(query)).scalars().all())
    selected = {
        key
        for key in (
            [owner_key(str(name)) for name in owners if name and str(name).strip()]
            if owners is not None
            else ([owner_key(owner)] if owner_key(owner) else [])
        )
        if key
    }
    today = business_today()
    if not selected:
        return [
            present_asset(
                asset,
                xirr_pct=await asset_xirr_pct(session, asset),
                today=today,
                stale_days=stale_days,
            )
            for asset in assets
        ]

    visible: list[AssetOut] = []
    for asset in assets:
        if asset.category == "business":
            transactions = (
                (
                    await session.execute(
                        select(BusinessTransaction).where(
                            BusinessTransaction.asset_id == asset.id
                        )
                    )
                )
                .scalars()
                .all()
            )
            capital = 0
            contributed = 0
            for txn in transactions:
                if owner_key(txn.owner) not in selected:
                    continue
                amount = int(txn.amount_paise)
                if txn.kind == KIND_INVESTMENT:
                    capital += amount
                    contributed += amount
                elif txn.kind == KIND_PROFIT:
                    capital += int(txn.reinvested_paise or 0)
                elif txn.kind == KIND_WITHDRAWAL:
                    capital -= amount
            if capital <= 0:
                continue
            age_days, stale = asset_staleness(asset, today=today, stale_days=stale_days)
            visible.append(
                AssetOut.model_validate(asset).model_copy(
                    update={
                        "current_value_paise": capital,
                        "invested_paise": contributed,
                        "valuation_on": None,
                        "xirr_pct": await asset_xirr_pct(session, asset),
                        "valuation_age_days": age_days,
                        "valuation_stale": stale,
                    }
                )
            )
            continue

        share = Decimal(0)
        for key, value in (asset.owner_allocations or {}).items():
            if owner_key(str(key)) in selected and value not in (None, ""):
                share += Decimal(str(value))
        if share <= 0:
            continue
        value = int(round_paise(Decimal(int(asset.current_value_paise)) * share / Decimal(100)))
        invested = int(round_paise(Decimal(int(asset.invested_paise)) * share / Decimal(100)))
        age_days, stale = asset_staleness(asset, today=today, stale_days=stale_days)
        visible.append(
            AssetOut.model_validate(asset).model_copy(
                update={
                    "current_value_paise": value,
                    "invested_paise": invested,
                    "xirr_pct": await asset_xirr_pct(session, asset, invested, value),
                    "valuation_age_days": age_days,
                    "valuation_stale": stale,
                }
            )
        )
    visible.sort(key=lambda item: (-item.current_value_paise, item.name.lower()))
    return visible
