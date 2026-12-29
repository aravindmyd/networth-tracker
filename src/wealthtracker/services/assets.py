"""Asset service: create, value, dispose."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from decimal import Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.domain.asset_classes import (
    asset_group,
    asset_search_text,
    valid_asset_group,
    valid_asset_status_filter,
)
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
from wealthtracker.domain.deposits import (
    DEPOSIT_CATEGORIES,
    DepositValidationError,
    compute_deposit_summary,
    deposit_cash_flows,
    deposit_effective_values,
    normalize_deposit_details,
)
from wealthtracker.domain.disposal import realised_gain
from wealthtracker.domain.formatting import format_inr, format_percent
from wealthtracker.domain.investments import InvestmentEntry, summarize_investment
from wealthtracker.domain.metals import (
    JEWELLERY_DEFAULT_METAL,
    JEWELLERY_DEFAULT_QUALITY,
    JEWELLERY_QUALITIES,
    jewellery_purity,
    metal_value_paise,
    rate_for_purity,
)
from wealthtracker.domain.money import paise, round_paise
from wealthtracker.domain.real_estate import (
    RealEstateValidationError,
    normalize_real_estate_details,
    real_estate_value_paise,
    upsert_rate_history,
)
from wealthtracker.domain.returns import xirr
from wealthtracker.domain.units_nav import (
    UnitsNavError,
    compute_units_nav_value_paise,
    has_units_nav_text,
    is_units_nav_category,
    parse_units_nav_pair,
)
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
    DepositSummaryOut,
    DisposalCreate,
    MetalPurchaseCreate,
    ValuationCreate,
)
from wealthtracker.services import investments as investments_service
from wealthtracker.services.accounts import normalize_owner_allocations, resolve_owner_name
from wealthtracker.services.audit import record_activity
from wealthtracker.services.errors import DomainError, NotFoundError
from wealthtracker.services.investments import is_investment_category

_METAL_CATEGORIES = ("gold", "silver")
_JEWELLERY_CATEGORY = "jewellery"
_LIVE_METAL_CATEGORIES = ("gold", "silver", "jewellery")
_JEWELLERY_METAL_LABELS = {"gold": "Gold", "silver": "Silver", "platinum": "Platinum"}
# Annualising a few days of return produces absurd XIRR numbers. Wait for at least a month
# of dated history before showing an annualised return.
MIN_XIRR_DAYS = 30


def _normalize_real_estate_details(details: object, *, today: date) -> dict:
    try:
        return normalize_real_estate_details(details, today=today)
    except RealEstateValidationError as exc:
        raise DomainError(str(exc)) from exc


def _stored_real_estate_rate(details: dict) -> int | None:
    raw = details.get("rate_paise_per_sqft")
    if isinstance(raw, bool) or raw is None:
        return None
    try:
        value = Decimal(str(raw))
    except Exception:  # noqa: BLE001
        return None
    if not value.is_finite() or value != value.to_integral_value():
        return None
    return int(value)


def _real_estate_valuation_note(details: dict) -> str:
    area = details.get("area_sqft")
    rate = _stored_real_estate_rate(details)
    rate_text = format_inr(paise(rate)) if rate is not None else "rate"
    return f"Area {area} sq.ft × {rate_text}/sq.ft"


def _normalize_deposit_details(details: object, *, category: str, today: date) -> dict:
    try:
        return normalize_deposit_details(details, category=category, today=today)
    except DepositValidationError as exc:
        raise DomainError(str(exc)) from exc


def _safe_deposit_summary(details: object, category: str, *, today: date) -> dict | None:
    try:
        return compute_deposit_summary(details, category, as_of=today)
    except DepositValidationError:
        return None


def effective_asset_values(
    asset: Asset, *, today: date | None = None
) -> tuple[int, int]:
    """Return ``(current_value_paise, invested_paise)`` with live RD/FD accrual.

    Term-driven FD/RD assets accrue by day; their stored columns are refreshed on create/update
    but reads/aggregations use this helper so net worth, lists, snapshots and owner/custom-view
    shares stay current without GET side effects. Legacy/manual deposits and all other
    categories return the stored columns unchanged.
    """
    day = today or business_today()
    if asset.category in DEPOSIT_CATEGORIES and asset.status != "sold":
        values = deposit_effective_values(asset.details or {}, asset.category, as_of=day)
        if values is not None:
            return values
    return int(asset.current_value_paise or 0), int(asset.invested_paise or 0)


def _deposit_summary_for_asset(asset: Asset, *, today: date) -> dict | None:
    if asset.category not in DEPOSIT_CATEGORIES:
        return None
    summary = _safe_deposit_summary(asset.details or {}, asset.category, today=today)
    if summary is None:
        return None
    if asset.status == "sold":
        summary = dict(summary)
        summary["current_value_paise"] = 0
        summary["invested_paise"] = int(asset.invested_paise or 0)
        summary["accrued_interest_paise"] = 0
        summary["status"] = "sold"
    return summary


def _deposit_summary_model(summary: dict | None) -> DepositSummaryOut | None:
    return DepositSummaryOut(**summary) if summary is not None else None


def _scale_deposit_summary(summary: dict, share_pct: Decimal) -> dict:
    scaled = dict(summary)
    for key in (
        "principal_paise",
        "monthly_installment_paise",
        "maturity_value_paise",
        "current_value_paise",
        "invested_paise",
        "total_committed_paise",
        "accrued_interest_paise",
        "total_interest_paise",
    ):
        value = scaled.get(key)
        if value is not None:
            scaled[key] = int(
                round_paise(Decimal(int(value)) * share_pct / Decimal(100))
            )
    return scaled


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


def jewellery_availability(asset: Asset) -> tuple[bool, str | None]:
    """Return ``(current_value_available, message)`` using the asset's stored value."""
    if (
        asset.category != _JEWELLERY_CATEGORY
        or asset.status == "sold"
        or int(asset.current_value_paise or 0) > 0
    ):
        return True, None
    metal = str((asset.details or {}).get("metal_type") or "").strip().lower()
    label = _JEWELLERY_METAL_LABELS.get(metal)
    message = (
        f"{label} rate is not available. Refresh live metal rates or save a "
        "manual override in Settings."
        if label
        else "Metal rate is not available. Refresh live metal rates or save a "
        "manual override in Settings."
    )
    return False, message


def present_asset(
    asset: Asset,
    *,
    xirr_pct: str | None = None,
    today: date | None = None,
    stale_days: int = DEFAULT_STALE_VALUATION_DAYS,
) -> AssetOut:
    """Serialize an asset with XIRR, live FD/RD accrual and stale-valuation metadata."""
    day = today or business_today()
    age_days, stale = asset_staleness(asset, today=day, stale_days=stale_days)
    available, message = jewellery_availability(asset)
    current_value, invested = effective_asset_values(asset, today=day)
    summary = _deposit_summary_for_asset(asset, today=day)
    updates: dict[str, object] = {
        "xirr_pct": xirr_pct,
        "valuation_age_days": age_days,
        "valuation_stale": stale,
        "current_value_available": available,
        "valuation_message": message,
        "current_value_paise": current_value,
        "invested_paise": invested,
        "deposit_summary": _deposit_summary_model(summary),
    }
    return AssetOut.model_validate(asset).model_copy(update=updates)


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


def normalise_jewellery_details(details: dict | None) -> dict:
    """Validate and normalise jewellery metal/quality/weight fields.

    Defaults metal type to gold and quality to that metal's default when omitted. Keeps any
    unrelated details (e.g. asset_class chart override) intact.
    """
    incoming = dict(details or {})
    raw_metal = incoming.get("metal_type", JEWELLERY_DEFAULT_METAL)
    if not isinstance(raw_metal, str) or not raw_metal.strip():
        raise DomainError("metal type is required for jewellery")
    metal = raw_metal.strip().lower()
    if metal not in JEWELLERY_QUALITIES:
        raise DomainError("metal type must be one of: gold, silver, platinum")
    raw_quality = incoming.get("quality")
    if raw_quality is None or (isinstance(raw_quality, str) and not raw_quality.strip()):
        quality = JEWELLERY_DEFAULT_QUALITY[metal]
    else:
        if not isinstance(raw_quality, str):
            raise DomainError("quality must be one of the allowed values for the metal")
        quality = raw_quality.strip().upper()
        if quality not in JEWELLERY_QUALITIES[metal]:
            allowed = ", ".join(JEWELLERY_QUALITIES[metal])
            raise DomainError(f"{metal} quality must be one of: {allowed}")
    if metal == "gold" and quality in {"22K", "24K", "18K"}:
        # Already canonical.
        pass
    raw_weight = incoming.get("weight_gms")
    if raw_weight is None:
        raise DomainError("weight in grams is required for jewellery")
    if isinstance(raw_weight, bool):
        raise DomainError("weight in grams must be a positive number")
    try:
        weight = Decimal(str(raw_weight).strip())
    except (InvalidOperation, ValueError) as exc:
        raise DomainError("weight in grams must be a positive number") from exc
    if not weight.is_finite() or weight <= 0:
        raise DomainError("weight in grams must be greater than zero")
    if weight > Decimal("1000000"):
        raise DomainError("weight in grams is too large")
    incoming["metal_type"] = metal
    incoming["quality"] = quality
    # JSON has no decimal type: store a canonical decimal string to avoid float drift.
    incoming["weight_gms"] = format(weight.normalize(), "f")
    return incoming


def validate_jewellery_fields(
    *,
    name: object,
    notes: object,
    invested_paise: object,
    acquired_on: date | None,
    current_value_paise: object = None,
    valuation_on: date | None = None,
) -> str:
    if not isinstance(name, str) or not name.strip():
        raise DomainError("name is required")
    trimmed = name.strip()
    if len(trimmed) > 160:
        raise DomainError("name must be at most 160 characters")
    if notes is not None:
        if not isinstance(notes, str):
            raise DomainError("notes must be text")
        if len(notes) > 1000:
            raise DomainError("notes must be at most 1000 characters")
    if isinstance(invested_paise, bool) or not isinstance(invested_paise, int):
        raise DomainError("buy price must be a whole number of paise")
    if invested_paise < 0:
        raise DomainError("buy price cannot be negative")
    if acquired_on is not None and acquired_on > business_today():
        raise DomainError("purchase date cannot be in the future")
    if current_value_paise not in (None, 0):
        raise DomainError(
            "jewellery current value is calculated from weight and live metal rates and "
            "cannot be set manually"
        )
    if valuation_on is not None:
        raise DomainError(
            "jewellery valuation date comes from the latest metal rate and cannot be set manually"
        )
    return trimmed


def _jewellery_inputs(asset: Asset) -> tuple[str, str, Decimal] | None:
    details = asset.details or {}
    metal = str(details.get("metal_type") or "").strip().lower()
    quality = str(details.get("quality") or "").strip().upper()
    if metal not in JEWELLERY_QUALITIES or quality not in JEWELLERY_QUALITIES[metal]:
        return None
    raw_weight = details.get("weight_gms")
    if raw_weight is None or isinstance(raw_weight, bool):
        return None
    try:
        weight = Decimal(str(raw_weight))
    except (InvalidOperation, ValueError):
        return None
    if not weight.is_finite() or weight <= 0:
        return None
    return metal, quality, weight


def _computed_jewellery_value(
    asset: Asset, rate: MetalRate | None
) -> tuple[int | None, str | None]:
    """Return ``(value_paise, error_message)`` for a jewellery asset."""
    if asset.category != _JEWELLERY_CATEGORY:
        return None, None
    inputs = _jewellery_inputs(asset)
    if inputs is None:
        return None, "Jewellery details are incomplete; edit the item to set metal, quality and weight."
    metal, quality, weight = inputs
    label = _JEWELLERY_METAL_LABELS.get(metal, "Metal")
    if rate is None:
        return None, (
            "No metal rates are available. Refresh live metal rates or save a manual "
            "override in Settings."
        )
    purity = jewellery_purity(metal, quality)
    if purity is None:
        return None, f"{label} quality is invalid; edit the item and choose a valid quality."
    per_gram = rate_for_purity(
        metal,
        purity,
        gold24k=rate.gold24k_per_gram,
        gold22k=rate.gold22k_per_gram,
        gold18k=rate.gold18k_per_gram,
        silver999=rate.silver999_per_gram,
        platinum999=rate.platinum999_per_gram,
    )
    if per_gram is None or Decimal(str(per_gram)) <= 0:
        return None, (
            f"{label} rate is not available. Refresh live metal rates or save a manual "
            "override in Settings."
        )
    return metal_value_paise(weight, Decimal(str(per_gram))), None


def _apply_jewellery_value(asset: Asset, rate: MetalRate | None) -> None:
    if asset.status == "sold":
        # Sold pieces are historical disposals: never revalue or resurrect a disposal value.
        asset.current_value_paise = 0
        asset.valuation_on = None
        return
    value, _error = _computed_jewellery_value(asset, rate)
    if value is not None and rate is not None:
        asset.current_value_paise = value
        asset.valuation_on = _rate_effective_date(rate)
    else:
        # Never fall back to buy price or a stale computed value: unavailable is explicit.
        asset.current_value_paise = 0
        asset.valuation_on = None


def apply_jewellery_valuation(asset: Asset, rate: MetalRate | None) -> None:
    """Public helper to recompute and apply a jewellery asset's live value."""
    _apply_jewellery_value(asset, rate)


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
    if per_gram is None or Decimal(str(per_gram)) <= 0:
        return None
    return metal_value_paise(grams, Decimal(str(per_gram)))


async def apply_metal_valuation(session: AsyncSession, asset: Asset) -> None:
    """Set a gold/silver/jewellery asset's current value from the latest rate."""
    if asset.category not in _LIVE_METAL_CATEGORIES:
        return
    rate = await _latest_metal_rate(session)
    if asset.category == _JEWELLERY_CATEGORY:
        _apply_jewellery_value(asset, rate)
        return
    computed = _computed_metal_value(asset, rate)
    if rate is not None and computed is not None:
        asset.current_value_paise = computed
        asset.valuation_on = _rate_effective_date(rate)


async def revalue_metal_assets(session: AsyncSession, rate: MetalRate | None = None) -> int:
    """Recompute current values for all active gold/silver/platinum jewellery assets.

    Does not commit; callers commit after recording the new rate. Jewellery with a missing
    metal rate is explicitly marked unavailable (value 0, no valuation date) instead of
    keeping a stale or buy-price value.
    """
    active_rate = rate or await _latest_metal_rate(session)
    if active_rate is None:
        return 0
    assets = (
        (
            await session.execute(
                select(Asset).where(
                    Asset.status == "active", Asset.category.in_(list(_LIVE_METAL_CATEGORIES))
                )
            )
        )
        .scalars()
        .all()
    )
    effective_on = _rate_effective_date(active_rate)
    updated = 0
    for asset in assets:
        if asset.category == _JEWELLERY_CATEGORY:
            _apply_jewellery_value(asset, active_rate)
            updated += 1
            continue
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
    today = business_today()
    details = dict(payload.details or {})
    current_value_paise = int(payload.current_value_paise)
    invested_paise = int(payload.invested_paise or 0)
    parsed_units: Decimal | None = None
    parsed_nav_paise: Decimal | None = None
    units_value_paise: int | None = None
    if is_units_nav_category(payload.category.value):
        try:
            parsed_units_nav = parse_units_nav_pair(payload.units, payload.nav_paise)
        except UnitsNavError as exc:
            raise DomainError(str(exc)) from exc
    elif has_units_nav_text(payload.units) or has_units_nav_text(payload.nav_paise):
        raise DomainError(
            "units and NAV tracking is only available for stocks and mutual funds"
        )
    else:
        parsed_units_nav = None
    if parsed_units_nav is not None:
        parsed_units, parsed_nav_paise = parsed_units_nav
        units_value_paise = compute_units_nav_value_paise(parsed_units, parsed_nav_paise)
        if current_value_paise not in (0, units_value_paise):
            raise DomainError(
                "current_value_paise is calculated as units × nav_paise "
                f"({units_value_paise} paise); leave it blank or match the calculated value"
            )
        current_value_paise = units_value_paise
    acquired_on = payload.acquired_on
    valuation_on: date | None = payload.valuation_on or today
    name = payload.name
    if payload.category.value == _JEWELLERY_CATEGORY:
        name = validate_jewellery_fields(
            name=payload.name,
            notes=payload.notes,
            invested_paise=int(payload.invested_paise or 0),
            acquired_on=payload.acquired_on,
            current_value_paise=payload.current_value_paise,
            valuation_on=payload.valuation_on,
        )
        details = normalise_jewellery_details(details)
    if payload.category.value == "real_estate":
        details = _normalize_real_estate_details(details, today=today)
        computed = real_estate_value_paise(details)
        if computed is not None:
            if current_value_paise not in (0, computed):
                raise DomainError(
                    "current_value_paise is calculated as area_sqft × rate_paise_per_sqft "
                    f"({computed} paise); leave it blank or match the calculated value"
                )
            if payload.valuation_on is not None and payload.valuation_on > today:
                raise DomainError("valuation_on cannot be in the future for rate-driven real estate")
            effective_on = payload.valuation_on or today
            details = _normalize_real_estate_details(
                upsert_rate_history(
                    details,
                    on=effective_on,
                    rate_paise_per_sqft=int(details["rate_paise_per_sqft"]),
                ),
                today=today,
            )
            current_value_paise = computed
    if payload.category.value in DEPOSIT_CATEGORIES:
        details = _normalize_deposit_details(
            details, category=payload.category.value, today=today
        )
        deposit_summary = _safe_deposit_summary(
            details, payload.category.value, today=today
        )
        if deposit_summary is not None:
            computed = int(deposit_summary["current_value_paise"])
            if current_value_paise not in (0, computed):
                raise DomainError(
                    "current_value_paise is calculated from the deposit terms "
                    f"({computed} paise); leave it blank or match the calculated value"
                )
            if payload.valuation_on is not None and payload.valuation_on > today:
                raise DomainError("valuation_on cannot be in the future for term deposits")
            current_value_paise = computed
            invested_paise = int(deposit_summary["invested_paise"])
            acquired_on = date.fromisoformat(deposit_summary["start_on"])
            # Term-driven deposits accrue daily and are valued on read, so no stale date.
            valuation_on = None
    owner_allocations = await normalize_owner_allocations(
        session, payload.household_id, payload.owner_allocations
    )
    asset = Asset(
        household_id=payload.household_id,
        category=payload.category.value,
        name=name,
        owner_allocations=owner_allocations,
        acquired_on=acquired_on,
        invested_paise=invested_paise,
        current_value_paise=current_value_paise,
        monthly_investment_paise=monthly_investment,
        units=parsed_units,
        nav_paise=parsed_nav_paise,
        quantity_total=_parse_quantity_total(payload.quantity_total),
        quantity_unit=(payload.quantity_unit.strip() or None) if payload.quantity_unit else None,
        # A newly entered current value is as of today unless the caller supplies a date.
        # Ledger-backed assets overwrite this from their own entries below.
        valuation_on=valuation_on,
        notes=payload.notes,
        details=details,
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
            units=parsed_units,
            nav_paise=parsed_nav_paise,
            units_value_paise=units_value_paise,
        )
    elif asset.category == "cash" and asset.current_value_paise == 0:
        # Cash has a single balance; a blank current value means the same as the entered amount.
        asset.current_value_paise = asset.invested_paise
    elif asset.category == _JEWELLERY_CATEGORY:
        await apply_metal_valuation(session, asset)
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
    household_id: int,
    commit: bool = True,
    audit: bool = True,
    actor: str | None = None,
    source: str = "web",
) -> AssetValuation:
    asset = await _get_asset(session, asset_id, household_id)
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
    if asset.category == _JEWELLERY_CATEGORY:
        raise DomainError(
            "jewellery is valued automatically from weight, quality and live metal rates; "
            "edit the item or update metal rates instead"
        )
    if (
        asset.category == "real_estate"
        and real_estate_value_paise(asset.details or {}) is not None
    ):
        raise DomainError(
            "current value is calculated from area × rate for this property; "
            "update the rate or area instead"
        )
    if (
        asset.category in DEPOSIT_CATEGORIES
        and deposit_effective_values(asset.details or {}, asset.category) is not None
    ):
        raise DomainError(
            "current value is accrual-calculated from the deposit terms for this FD/RD; "
            "edit the deposit details instead"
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
    household_id: int,
    actor: str | None = None,
    source: str = "web",
) -> Disposal:
    asset = await _get_asset(session, asset_id, household_id)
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
    if asset.category == _JEWELLERY_CATEGORY and int(asset.invested_paise or 0) <= 0:
        raise DomainError(
            "record a buy price for this jewellery item before recording a sale so gain/loss "
            "can be calculated"
        )

    disposal_on = payload.on or business_today()
    if asset.category in DEPOSIT_CATEGORIES:
        deposit_values = deposit_effective_values(
            asset.details or {}, asset.category, as_of=disposal_on
        )
        if deposit_values is not None:
            asset.current_value_paise = deposit_values[0]
            asset.invested_paise = deposit_values[1]
    total_cost = asset.invested_paise
    quantity = _parse_quantity_sold(payload.quantity_sold)
    is_partial = False
    if quantity is not None and asset.quantity_total is not None:
        if quantity > asset.quantity_total:
            raise DomainError("quantity_sold cannot exceed remaining quantity")
        if quantity < asset.quantity_total:
            is_partial = True
            remaining_qty = asset.quantity_total - quantity
            cost_basis = int(
                round_paise(Decimal(total_cost) * quantity / asset.quantity_total)
            )
            new_current = int(
                round_paise(Decimal(asset.current_value_paise) * remaining_qty / asset.quantity_total)
            )
            asset.quantity_total = remaining_qty
            asset.invested_paise = max(0, total_cost - cost_basis)
            asset.current_value_paise = new_current
        else:
            cost_basis = total_cost
            asset.quantity_total = Decimal("0")
            asset.status = "sold"
            asset.current_value_paise = 0
    else:
        cost_basis = total_cost
        asset.status = "sold"
        asset.current_value_paise = 0

    gain = int(
        realised_gain(
            paise(payload.proceeds_paise), paise(payload.expenses_paise), paise(cost_basis)
        )
    )
    disposal = Disposal(
        asset_id=asset.id,
        on=disposal_on,
        quantity_sold=quantity,
        proceeds_paise=payload.proceeds_paise,
        expenses_paise=payload.expenses_paise,
        cost_basis_paise=cost_basis,
        note=payload.note,
    )
    if not is_partial and (
        asset.category == _JEWELLERY_CATEGORY or asset.category in DEPOSIT_CATEGORIES
    ):
        asset.valuation_on = None
    session.add(disposal)
    action = "asset.partially_sold" if is_partial else "asset.sold"
    verb = "partially sold" if is_partial else "sold"
    await record_activity(
        session,
        household_id=asset.household_id,
        action=action,
        summary=f"{asset.name} {verb}, realised gain {gain} paise",
        entity_type="asset",
        entity_id=asset.id,
        actor=actor,
        source=source,
    )
    await session.commit()
    return disposal


def _parse_quantity_total(raw: str | None) -> Decimal | None:
    if raw is None or not raw.strip():
        return None
    try:
        value = Decimal(raw.strip())
    except Exception as exc:
        raise DomainError("quantity_total must be a positive number") from exc
    if not value.is_finite() or value <= 0:
        raise DomainError("quantity_total must be greater than zero")
    return value


def _parse_quantity_sold(raw: str | None) -> Decimal | None:
    if raw is None or not raw.strip():
        return None
    try:
        value = Decimal(raw.strip())
    except Exception as exc:
        raise DomainError("quantity_sold must be a positive number") from exc
    if not value.is_finite() or value <= 0:
        raise DomainError("quantity_sold must be greater than zero")
    return value


def _asset_for_update_query(asset_id: int, household_id: int):
    """Row-locking read for asset updates (PostgreSQL FOR UPDATE; SQLite ignores it)."""
    return (
        select(Asset)
        .where(Asset.id == asset_id, Asset.household_id == household_id)
        .with_for_update()
    )


async def _get_asset(
    session: AsyncSession, asset_id: int, household_id: int, *, for_update: bool = False
) -> Asset:
    if for_update:
        asset = await session.scalar(_asset_for_update_query(asset_id, household_id))
    else:
        asset = await session.scalar(
            select(Asset).where(Asset.id == asset_id, Asset.household_id == household_id)
        )
    if asset is None:
        raise NotFoundError("asset not found")
    return asset


def _asset_lock_statement(asset_id: int, household_id: int):
    """Row-lock select used by asset update paths (PostgreSQL; SQLite no-ops the lock)."""
    return (
        select(Asset)
        .where(Asset.id == asset_id, Asset.household_id == household_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


async def _get_asset_for_update(
    session: AsyncSession, asset_id: int, household_id: int
) -> Asset:
    """Load an asset with a row lock so concurrent Postgres updates serialize.

    SQLite ignores FOR UPDATE (single writer); populate_existing refreshes an identity-map row
    after a waiting Postgres transaction commits so audit ``before`` values are current.
    """
    asset = await session.scalar(_asset_lock_statement(asset_id, household_id))
    if asset is None:
        raise NotFoundError("asset not found")
    return asset


def _owner_allocations_label(allocations: Mapping[str, object]) -> str:
    if not allocations:
        return "Unassigned"
    return ", ".join(f"{name} {share}%" for name, share in allocations.items())


async def _record_owner_update(
    session: AsyncSession,
    asset: Asset,
    household_id: int,
    before: Mapping[str, object],
    after: Mapping[str, object],
    *,
    actor: str | None,
    source: str,
) -> None:
    await record_activity(
        session,
        household_id=household_id,
        action="asset.owners_updated",
        summary=(
            f"{asset.name} ownership updated to {_owner_allocations_label(after)} "
            f"(was {_owner_allocations_label(before)})"
        ),
        entity_type="asset",
        entity_id=asset.id,
        actor=actor,
        source=source,
        before={"owner_allocations": dict(before)},
        after={"owner_allocations": dict(after)},
    )


async def update_asset(
    session: AsyncSession,
    asset_id: int,
    household_id: int,
    payload: AssetUpdate,
    *,
    commit: bool = True,
    audit: bool = True,
    actor: str | None = None,
    source: str = "web",
) -> Asset:
    asset = await _get_asset_for_update(session, asset_id, household_id)
    data = payload.model_dump(exclude_unset=True)
    if "units" in data or "nav_paise" in data:
        raise DomainError(
            "update units and NAV with POST /api/v1/assets/{id}/units-nav to keep "
            "valuation history"
        )
    if data.get("category") is not None:
        data["category"] = data["category"].value
    previous_allocations = dict(asset.owner_allocations or {})
    owners_changed = False
    if "owner_allocations" in data and data["owner_allocations"] is not None:
        normalized_allocations = await normalize_owner_allocations(
            session, household_id, data["owner_allocations"]
        )
        owners_changed = normalized_allocations != previous_allocations
        data["owner_allocations"] = normalized_allocations
    elif "owner_allocations" in data and data["owner_allocations"] is None:
        # Null means "leave unchanged" like other optional update fields; use {} to clear.
        data.pop("owner_allocations", None)
    # Capture caller-supplied metadata before the metal normalization block injects internal
    # details (so ownership-only PATCHes on single-lot metals do not look like metadata edits).
    supplied_other_fields = any(key != "owner_allocations" for key in data)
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
    previous_valuation_on = asset.valuation_on
    previous_details = dict(asset.details or {})
    previous_status = asset.status
    target_category = new_category or asset.category
    if target_category == _JEWELLERY_CATEGORY:
        incoming_details = dict(data["details"]) if data.get("details") is not None else {}
        merged_details = {**dict(asset.details or {}), **incoming_details}
        if "asset_class" in incoming_details and not incoming_details.get("asset_class"):
            merged_details.pop("asset_class", None)
        normalised_details = normalise_jewellery_details(merged_details)
        candidate_name = data.get("name", asset.name)
        candidate_notes = data.get("notes", asset.notes)
        candidate_invested = (
            data["invested_paise"]
            if data.get("invested_paise") is not None
            else int(asset.invested_paise or 0)
        )
        candidate_acquired = data.get("acquired_on", asset.acquired_on)
        if data.get("current_value_paise") is not None:
            raise DomainError(
                "jewellery current value is calculated from weight and live metal rates and "
                "cannot be set manually"
            )
        if data.get("valuation_on") is not None:
            raise DomainError(
                "jewellery valuation date comes from the latest metal rate and cannot be set manually"
            )
        trimmed_name = validate_jewellery_fields(
            name=candidate_name,
            notes=candidate_notes,
            invested_paise=candidate_invested,
            acquired_on=candidate_acquired,
            current_value_paise=data.get("current_value_paise"),
            valuation_on=data.get("valuation_on"),
        )
        data["name"] = trimmed_name
        data["details"] = normalised_details
        data.pop("current_value_paise", None)
        data.pop("valuation_on", None)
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

    today = business_today()
    resulting_category = str(new_category if new_category is not None else asset.category)
    if (
        asset.status == "sold"
        and new_category is not None
        and new_category != asset.category
        and (
            (
                asset.category in DEPOSIT_CATEGORIES
                and deposit_effective_values(
                    previous_details, asset.category, as_of=today
                )
                is not None
            )
            or (
                resulting_category in DEPOSIT_CATEGORIES
                and deposit_effective_values(
                    previous_details, resulting_category, as_of=today
                )
                is not None
            )
        )
    ):
        raise DomainError(
            "sold term deposits cannot change category; only metadata can be changed"
        )
    if (
        asset.status == "sold"
        and resulting_category == "real_estate"
        and real_estate_value_paise(asset.details or {}) is not None
        and any(field in data for field in ("details", "current_value_paise", "valuation_on"))
    ):
        raise DomainError("sold assets cannot be revalued; only metadata can be changed")
    if (
        asset.status == "sold"
        and resulting_category in DEPOSIT_CATEGORIES
        and deposit_effective_values(asset.details or {}, resulting_category) is not None
        and any(field in data for field in ("details", "current_value_paise", "valuation_on"))
    ):
        raise DomainError("sold assets cannot be revalued; only metadata can be changed")
    computed_real_estate: int | None = None
    rate_changed = False
    valuation_date_changed = False
    if resulting_category == "real_estate":
        incoming_estate_details = data.get("details")
        if incoming_estate_details is not None:
            if isinstance(incoming_estate_details, dict):
                merged_details = dict(previous_details)
                for key, value in incoming_estate_details.items():
                    if value is None:
                        merged_details.pop(key, None)
                    else:
                        merged_details[key] = value
                details_source: object = merged_details
            else:
                details_source = incoming_estate_details
            normalized = _normalize_real_estate_details(details_source, today=today)
            previous_rate = (
                _stored_real_estate_rate(previous_details)
                if previous_category == "real_estate"
                else None
            )
            new_rate = _stored_real_estate_rate(normalized)
            rate_changed = new_rate is not None and new_rate != previous_rate
            computed = real_estate_value_paise(normalized)
            if computed is not None:
                explicit_valuation_on = data.get("valuation_on")
                effective_valuation_on = explicit_valuation_on or previous_valuation_on
                if (
                    asset.status != "sold"
                    and effective_valuation_on is not None
                    and effective_valuation_on > today
                ):
                    raise DomainError(
                        "valuation_on cannot be in the future for rate-driven real estate"
                    )
                if data.get("current_value_paise") is not None and int(
                    data["current_value_paise"]
                ) not in (0, computed):
                    raise DomainError(
                        "current_value_paise is calculated as area_sqft × "
                        f"rate_paise_per_sqft ({computed} paise); leave it unchanged or "
                        "match the calculated value"
                    )
                valuation_date_changed = (
                    explicit_valuation_on is not None
                    and explicit_valuation_on != previous_valuation_on
                )
                if (rate_changed or valuation_date_changed) and new_rate is not None:
                    effective_on = explicit_valuation_on or today
                    normalized = _normalize_real_estate_details(
                        upsert_rate_history(
                            normalized,
                            on=effective_on,
                            rate_paise_per_sqft=new_rate,
                        ),
                        today=today,
                    )
            data["details"] = normalized
            computed_real_estate = computed
        else:
            previous_normalized: dict | None
            try:
                previous_normalized = _normalize_real_estate_details(
                    previous_details, today=today
                )
            except DomainError:
                if previous_category != "real_estate":
                    raise
                previous_normalized = None
            if previous_normalized is not None:
                computed = real_estate_value_paise(previous_normalized)
                if computed is not None:
                    explicit_valuation_on = data.get("valuation_on")
                    effective_valuation_on = explicit_valuation_on or previous_valuation_on
                    if (
                        asset.status != "sold"
                        and effective_valuation_on is not None
                        and effective_valuation_on > today
                    ):
                        raise DomainError(
                            "valuation_on cannot be in the future for rate-driven real estate"
                        )
                    if data.get("current_value_paise") is not None and int(
                        data["current_value_paise"]
                    ) not in (0, computed):
                        raise DomainError(
                            "current_value_paise is calculated as area_sqft × "
                            f"rate_paise_per_sqft ({computed} paise); leave it unchanged or "
                            "match the calculated value"
                        )
                    computed_real_estate = computed
                    valuation_date_changed = (
                        explicit_valuation_on is not None
                        and explicit_valuation_on != previous_valuation_on
                    )
                    new_rate = _stored_real_estate_rate(previous_normalized)
                    if valuation_date_changed and new_rate is not None:
                        effective_on = explicit_valuation_on or today
                        previous_normalized = _normalize_real_estate_details(
                            upsert_rate_history(
                                previous_normalized,
                                on=effective_on,
                                rate_paise_per_sqft=new_rate,
                            ),
                            today=today,
                        )
                        data["details"] = previous_normalized

    computed_deposit: int | None = None
    computed_deposit_invested: int | None = None
    computed_deposit_start: date | None = None
    deposit_terms_removed = False
    cleared_deposit_values: tuple[int, int] | None = None
    if resulting_category in DEPOSIT_CATEGORIES:
        previous_deposit_category = (
            previous_category
            if previous_category in DEPOSIT_CATEGORIES
            else resulting_category
        )
        previous_had_deposit_terms = (
            _safe_deposit_summary(
                previous_details, previous_deposit_category, today=today
            )
            is not None
        )
        incoming_deposit_details = data.get("details")
        normalized_deposit: dict | None = None
        if incoming_deposit_details is not None:
            if isinstance(incoming_deposit_details, dict):
                merged_details = dict(previous_details)
                for key, value in incoming_deposit_details.items():
                    if value is None:
                        merged_details.pop(key, None)
                    else:
                        merged_details[key] = value
                # Switching between FD and RD (or replacing FD/RD terms) drops the other
                # kind's amount key unless the caller explicitly supplied it.
                if (
                    resulting_category == "fd"
                    and "principal_paise" in incoming_deposit_details
                    and "monthly_installment_paise" not in incoming_deposit_details
                ):
                    merged_details.pop("monthly_installment_paise", None)
                if (
                    resulting_category == "rd"
                    and "monthly_installment_paise" in incoming_deposit_details
                    and "principal_paise" not in incoming_deposit_details
                ):
                    merged_details.pop("principal_paise", None)
                # Changing start/tenure recomputes maturity unless maturity_on is also sent;
                # supplying maturity_on alone re-derives tenure.
                if (
                    "start_on" in incoming_deposit_details
                    or "tenure_months" in incoming_deposit_details
                ) and "maturity_on" not in incoming_deposit_details:
                    merged_details.pop("maturity_on", None)
                if (
                    "maturity_on" in incoming_deposit_details
                    and "tenure_months" not in incoming_deposit_details
                ):
                    merged_details.pop("tenure_months", None)
                deposit_source: object = merged_details
            else:
                deposit_source = incoming_deposit_details
            normalized_deposit = _normalize_deposit_details(
                deposit_source, category=resulting_category, today=today
            )
            data["details"] = normalized_deposit
        else:
            try:
                previous_normalized = _normalize_deposit_details(
                    previous_details, category=resulting_category, today=today
                )
            except DomainError:
                if previous_category != resulting_category:
                    raise
                previous_normalized = None
            if previous_normalized is not None:
                normalized_deposit = previous_normalized
        deposit_summary = (
            _safe_deposit_summary(normalized_deposit, resulting_category, today=today)
            if normalized_deposit is not None
            else None
        )
        if deposit_summary is not None:
            if asset.status == "sold" and any(
                field in data for field in ("details", "current_value_paise", "valuation_on")
            ):
                raise DomainError(
                    "sold assets cannot be revalued; only metadata can be changed"
                )
            computed = int(deposit_summary["current_value_paise"])
            if asset.status != "sold":
                explicit_valuation_on = data.get("valuation_on")
                if explicit_valuation_on is not None and explicit_valuation_on > today:
                    raise DomainError("valuation_on cannot be in the future for term deposits")
                if data.get("current_value_paise") is not None and int(
                    data["current_value_paise"]
                ) not in (0, computed):
                    raise DomainError(
                        "current_value_paise is calculated from the deposit terms "
                        f"({computed} paise); leave it unchanged or match the calculated value"
                    )
                computed_deposit = computed
                computed_deposit_invested = int(deposit_summary["invested_paise"])
                computed_deposit_start = date.fromisoformat(deposit_summary["start_on"])
        elif previous_had_deposit_terms and incoming_deposit_details is not None:
            deposit_terms_removed = True
            cleared_deposit_values = deposit_effective_values(
                previous_details, previous_deposit_category, as_of=today
            )

    for key, value in data.items():
        if value is not None or (
            target_category == _JEWELLERY_CATEGORY and key in {"notes", "acquired_on"}
        ):
            setattr(asset, key, value)

    rate_driven_value_changed = False
    if (
        resulting_category == "real_estate"
        and computed_real_estate is not None
        and asset.status != "sold"
    ):
        asset.current_value_paise = computed_real_estate
        if (
            rate_changed
            or valuation_date_changed
            or computed_real_estate != previous_current_value
        ):
            rate_driven_value_changed = True
            if data.get("valuation_on") is None:
                asset.valuation_on = today
            session.add(
                AssetValuation(
                    asset_id=asset.id,
                    on=asset.valuation_on or today,
                    value_paise=computed_real_estate,
                    source="rate",
                    note=_real_estate_valuation_note(dict(asset.details or {})),
                )
            )

    metal_inputs_changed = asset.category in _METAL_CATEGORIES and (
        asset.category != previous_category
        or int(asset.invested_paise or 0) != previous_invested
        or int(asset.current_value_paise or 0) != previous_current_value
        or asset.acquired_on != previous_acquired_on
        or _metal_details_key(asset.details or {}) != _metal_details_key(previous_details)
    )
    if (
        computed_real_estate is None
        and computed_deposit is None
        and data.get("current_value_paise") is not None
        and int(data["current_value_paise"]) != previous_current_value
        and data.get("valuation_on") is None
    ):
        # Directly correcting the current value is a fresh valuation as of today.
        asset.valuation_on = today
    if resulting_category in DEPOSIT_CATEGORIES and asset.status != "sold":
        if computed_deposit is not None and computed_deposit_invested is not None:
            asset.current_value_paise = computed_deposit
            asset.invested_paise = computed_deposit_invested
            # Term-driven deposits are valued on read as of business today; no stale date.
            asset.valuation_on = None
            if computed_deposit_start is not None:
                asset.acquired_on = computed_deposit_start
        elif deposit_terms_removed:
            # Return to manual FD/RD mode: freeze today's accrued value/invested amounts
            # unless the caller explicitly supplied manual replacements.
            if cleared_deposit_values is not None:
                if data.get("current_value_paise") is None:
                    asset.current_value_paise = cleared_deposit_values[0]
                if data.get("invested_paise") is None:
                    asset.invested_paise = cleared_deposit_values[1]
            if data.get("valuation_on") is None:
                asset.valuation_on = today
    if metal_inputs_changed:
        await apply_metal_valuation(session, asset)
    if asset.category == _JEWELLERY_CATEGORY and (
        previous_category != _JEWELLERY_CATEGORY
        or "details" in data
        or asset.status != previous_status
    ):
        # Always recompute on edits/status transitions (notably archive -> restore after
        # rates changed or the required metal rate disappeared) so stale values never return.
        await apply_metal_valuation(session, asset)
    summary = f"{asset.name} updated"
    if rate_driven_value_changed and computed_real_estate is not None:
        summary = (
            f"{asset.name} updated; valued at {format_inr(paise(computed_real_estate))} "
            "from area × rate"
        )
    if audit:
        if supplied_other_fields:
            await record_activity(
                session,
                household_id=household_id,
                action="asset.updated",
                summary=summary,
                entity_type="asset",
                entity_id=asset.id,
                actor=actor,
                source=source,
            )
        if owners_changed:
            await _record_owner_update(
                session,
                asset,
                household_id,
                previous_allocations,
                dict(asset.owner_allocations or {}),
                actor=actor,
                source=source,
            )
        if rate_driven_value_changed and computed_real_estate is not None:
            await record_activity(
                session,
                household_id=household_id,
                action="asset.valued",
                summary=(
                    f"{asset.name} valued at {format_inr(paise(computed_real_estate))} "
                    "from area × rate"
                ),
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


async def update_asset_owners(
    session: AsyncSession,
    asset_id: int,
    household_id: int,
    owner_allocations: Mapping[str, object],
    *,
    commit: bool = True,
    audit: bool = True,
    actor: str | None = None,
    source: str = "web",
) -> Asset:
    """Replace an existing asset's ownership split with validated household owners.

    An empty mapping intentionally marks the asset Unassigned; any non-empty split must name
    existing household owners with positive whole-number percentages totaling 100. Editing an
    archived/sold asset is allowed like other asset edits; they stay excluded from active net
    worth until restored (sold cannot be restored). Past monthly snapshots are not rewritten;
    current net-worth and owner-filter/list reads reflect the split immediately.
    """
    asset = await _get_asset_for_update(session, asset_id, household_id)
    previous_allocations = dict(asset.owner_allocations or {})
    normalized_allocations = await normalize_owner_allocations(
        session, household_id, owner_allocations
    )
    if normalized_allocations == previous_allocations:
        return asset
    asset.owner_allocations = normalized_allocations
    if audit:
        await _record_owner_update(
            session,
            asset,
            household_id,
            previous_allocations,
            normalized_allocations,
            actor=actor,
            source=source,
        )
    if commit:
        await session.commit()
    else:
        await session.flush()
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
    session: AsyncSession,
    asset_id: int,
    household_id: int,
    payload: BusinessTransactionCreate,
    *,
    commit: bool = True,
    audit: bool = True,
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
    if audit:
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
    if commit:
        await session.commit()
    else:
        await session.flush()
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

    if asset.category in DEPOSIT_CATEGORIES:
        if asset.status == "sold":
            return None
        try:
            deposit_flows = deposit_cash_flows(
                asset.details or {}, asset.category, as_of=today
            )
        except DepositValidationError:
            deposit_flows = None
        if deposit_flows is not None:
            if not deposit_flows:
                return None
            first_day = min(day for day, _ in deposit_flows)
            if (today - first_day).days < MIN_XIRR_DAYS:
                return None
            return _format_xirr(xirr(deposit_flows))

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


def _selected_owner_keys(owner: str, owners: Sequence[str] | None) -> set[str] | None:
    """Normalize owner/view names to lower-case member keys (None = whole household).

    Whitespace-only owner names mean "no owner filter" (matching net-worth/loan filters and
    the Assets page), and surrounding whitespace is trimmed like other owner resolution.
    """
    if owners is not None:
        names = [str(name).strip() for name in owners if str(name).strip()]
    elif owner and str(owner).strip():
        names = [str(owner).strip()]
    else:
        return None
    selected = {key for key in (owner_key(name) for name in names) if key}
    return selected or None


def _owner_share_for(asset: Asset, selected: set[str] | None) -> Decimal:
    if selected is None:
        return Decimal(100)
    share = Decimal(0)
    for key, value in (asset.owner_allocations or {}).items():
        if owner_key(str(key)) in selected and value not in (None, ""):
            share += Decimal(str(value))
    return share


def _business_selected_capital(
    transactions: Sequence[BusinessTransaction], selected: set[str]
) -> int:
    """Selected members' capital balance for visibility matching the Assets list."""
    capital = 0
    for txn in transactions:
        if owner_key(txn.owner) not in selected:
            continue
        amount = int(txn.amount_paise)
        if txn.kind == KIND_INVESTMENT:
            capital += amount
        elif txn.kind == KIND_PROFIT:
            capital += int(txn.reinvested_paise or 0)
        elif txn.kind == KIND_WITHDRAWAL:
            capital -= amount
    return capital


async def _portfolio_xirr_result(
    session: AsyncSession,
    assets: Sequence[Asset],
    selected: set[str] | None,
    as_of: date,
    *,
    business_transactions: Mapping[int, Sequence[BusinessTransaction]] | None = None,
) -> dict:
    """Accumulate combined dated cash flows for ``assets`` and compute money-weighted XIRR.

    Shared by household portfolio XIRR and the filtered Assets summary endpoint. Assets
    without dated flows are excluded from the return and reported in the coverage count.
    A caller that already loaded business ledgers for owner visibility can pass them via
    ``business_transactions`` so each business is queried at most once.
    """
    flows: dict[date, int] = {}
    covered = 0
    visible = 0

    def add(day: date, amount: int) -> None:
        if amount:
            flows[day] = flows.get(day, 0) + amount

    for asset in assets:
        if asset.category == "business":
            if business_transactions is not None and asset.id in business_transactions:
                transactions: Sequence[BusinessTransaction] = business_transactions[asset.id]
            else:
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

        share = _owner_share_for(asset, selected)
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

        if asset.category in DEPOSIT_CATEGORIES:
            try:
                deposit_flows = deposit_cash_flows(
                    asset.details or {}, asset.category, as_of=as_of
                )
            except DepositValidationError:
                deposit_flows = None
            if deposit_flows is not None:
                if not deposit_flows:
                    continue
                covered += 1
                for day, amount in deposit_flows:
                    scaled = _scale_paise(abs(amount), share)
                    add(day, -scaled if amount < 0 else scaled)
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
    selected = None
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
    return await _portfolio_xirr_result(session, assets, selected, business_today())


async def _filtered_visible_assets(
    session: AsyncSession,
    household_id: int,
    *,
    status: str,
    group: str,
    search: str | None,
    selected: set[str] | None,
) -> tuple[list[Asset], dict[int, list[BusinessTransaction]]]:
    """Assets in the Assets-page filter scope, using list visibility rules.

    Status is filtered in SQL. Group and search stay in Python because a valid
    ``details.asset_class`` override and the derived label search text depend on JSON
    metadata/label maps; doing them in Python preserves exact parity with the Assets page.
    Business ledgers loaded for member visibility are returned for reuse by XIRR flows.
    """
    query = select(Asset).where(Asset.household_id == household_id)
    if status != "all":
        query = query.where(Asset.status == status)
    query = query.order_by(Asset.current_value_paise.desc(), Asset.id)
    assets = list((await session.execute(query)).scalars().all())
    needle = (search or "").strip().lower()
    visible: list[Asset] = []
    business_transactions: dict[int, list[BusinessTransaction]] = {}
    for asset in assets:
        if group != "all" and asset_group(asset.category, asset.details) != group:
            continue
        if needle:
            haystack = asset_search_text(
                name=asset.name,
                category=asset.category,
                details=asset.details,
                owner_names=list((asset.owner_allocations or {}).keys()),
                status=asset.status,
            ).lower()
            if needle not in haystack:
                continue
        if selected is not None:
            if asset.category == "business":
                transactions = await _business_transactions(session, asset.id)
                business_transactions[asset.id] = transactions
                if _business_selected_capital(transactions, selected) <= 0:
                    continue
            elif _owner_share_for(asset, selected) <= 0:
                continue
        visible.append(asset)
    return visible, business_transactions


async def filtered_asset_xirr(
    session: AsyncSession,
    household_id: int,
    *,
    status: str = "active",
    group: str = "all",
    search: str | None = None,
    owner: str = "",
    owners: Sequence[str] | None = None,
) -> dict:
    """Money-weighted XIRR for the Assets page's current filter scope.

    ``group`` uses the frontend Assets filter groups (honoring valid ``details.asset_class``
    overrides) and ``search`` mirrors the page's searchable fields. Owner/view scope applies
    the same visibility and share scaling as the Assets list. XIRR is defined for active
    assets only: sold/archived/all statuses return ``xirr_pct=null`` with
    ``xirr_applicable=false`` and still report the filtered ``asset_count``.
    """
    if not valid_asset_status_filter(status):
        raise DomainError("status must be one of: active, sold, archived, all")
    if not valid_asset_group(group):
        raise DomainError(
            "group must be one of: all, real_estate, business, equity, debt, coins, "
            "jewellery, other"
        )
    selected = _selected_owner_keys(owner, owners)
    assets, business_transactions = await _filtered_visible_assets(
        session,
        household_id,
        status=status,
        group=group,
        search=search,
        selected=selected,
    )
    result: dict[str, object] = {
        "xirr_pct": None,
        "xirr_asset_count": 0,
        "asset_count": len(assets),
        "status": status,
        "group": group,
        "xirr_applicable": status == "active",
    }
    if status != "active":
        return result
    summary = await _portfolio_xirr_result(
        session,
        assets,
        selected,
        business_today(),
        business_transactions=business_transactions,
    )
    result["xirr_pct"] = summary["portfolio_xirr_pct"]
    result["xirr_asset_count"] = summary["xirr_asset_count"]
    return result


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
    selected = _selected_owner_keys(owner, owners)
    today = business_today()
    if not selected:
        presented = [
            present_asset(
                asset,
                xirr_pct=await asset_xirr_pct(session, asset),
                today=today,
                stale_days=stale_days,
            )
            for asset in assets
        ]
        presented.sort(key=lambda item: (-item.current_value_paise, item.id))
        return presented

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
        effective_value, effective_invested = effective_asset_values(asset, today=today)
        value = int(round_paise(Decimal(int(effective_value)) * share / Decimal(100)))
        invested = int(
            round_paise(Decimal(int(effective_invested)) * share / Decimal(100))
        )
        age_days, stale = asset_staleness(asset, today=today, stale_days=stale_days)
        available, message = jewellery_availability(asset)
        summary = _deposit_summary_for_asset(asset, today=today)
        if summary is not None:
            summary = _scale_deposit_summary(summary, share)
        visible.append(
            AssetOut.model_validate(asset).model_copy(
                update={
                    "current_value_paise": value,
                    "invested_paise": invested,
                    "deposit_summary": _deposit_summary_model(summary),
                    "xirr_pct": await asset_xirr_pct(session, asset, invested, value),
                    "valuation_age_days": age_days,
                    "valuation_stale": stale,
                    "current_value_available": available,
                    "valuation_message": message,
                }
            )
        )
    visible.sort(key=lambda item: (-item.current_value_paise, item.name.lower()))
    return visible
