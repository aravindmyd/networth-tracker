"""Asset service: create, value, dispose."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.domain.disposal import realised_gain
from wealthtracker.domain.formatting import format_inr, format_percent
from wealthtracker.domain.metals import metal_value_paise, rate_for_purity
from wealthtracker.models import (
    Asset,
    AssetValuation,
    BusinessTransaction,
    Disposal,
    MetalRate,
)
from wealthtracker.schemas import (
    AssetCreate,
    AssetUpdate,
    BusinessTransactionCreate,
    DisposalCreate,
    ValuationCreate,
)
from wealthtracker.services.accounts import resolve_owner_name
from wealthtracker.services.audit import record_activity
from wealthtracker.services.errors import DomainError, NotFoundError

_METAL_CATEGORIES = ("gold", "silver")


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
    if computed is not None:
        asset.current_value_paise = computed
        asset.valuation_on = date.today()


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
    updated = 0
    for asset in assets:
        computed = _computed_metal_value(asset, active_rate)
        if computed is None:
            continue
        asset.current_value_paise = computed
        asset.valuation_on = date.today()
        updated += 1
    return updated


async def create_asset(session: AsyncSession, payload: AssetCreate) -> Asset:
    asset = Asset(
        household_id=payload.household_id,
        category=payload.category.value,
        name=payload.name,
        owner_allocations=payload.owner_allocations,
        acquired_on=payload.acquired_on,
        invested_paise=payload.invested_paise,
        current_value_paise=payload.current_value_paise,
        valuation_on=payload.valuation_on or payload.acquired_on,
        notes=payload.notes,
        details=payload.details or {},
    )
    session.add(asset)
    await session.flush()
    if asset.category == "business" and asset.invested_paise > 0:
        # Opening capital is recorded as the first business transaction. When the business
        # has a single owner, attribute the opening investment to that family member.
        allocations = asset.owner_allocations or {}
        opening_owner = next(iter(allocations)) if len(allocations) == 1 else None
        session.add(
            BusinessTransaction(
                asset_id=asset.id,
                kind="investment",
                owner=opening_owner,
                on=asset.acquired_on or date.today(),
                amount_paise=int(asset.invested_paise),
                note="Opening investment",
            )
        )
    if asset.category in _METAL_CATEGORIES:
        rate = await _latest_metal_rate(session)
        computed = _computed_metal_value(asset, rate)
        if computed is not None:
            asset.current_value_paise = computed
            asset.valuation_on = date.today()
        elif asset.current_value_paise == 0:
            asset.current_value_paise = asset.invested_paise
    await record_activity(
        session,
        household_id=payload.household_id,
        action="asset.created",
        summary=f"{asset.name} added",
        entity_type="asset",
        entity_id=asset.id,
    )
    await session.commit()
    return asset


async def record_valuation(session: AsyncSession, asset_id: int, payload: ValuationCreate) -> AssetValuation:
    asset = await session.get(Asset, asset_id)
    if asset is None:
        raise NotFoundError("asset not found")
    valuation = AssetValuation(
        asset_id=asset.id,
        on=payload.on or date.today(),
        value_paise=payload.value_paise,
        source=payload.source,
        note=payload.note,
    )
    asset.current_value_paise = payload.value_paise
    asset.valuation_on = valuation.on
    session.add(valuation)
    await record_activity(
        session,
        household_id=asset.household_id,
        action="asset.valued",
        summary=f"{asset.name} valued at {payload.value_paise} paise",
        entity_type="asset",
        entity_id=asset.id,
    )
    await session.commit()
    return valuation


async def dispose_asset(session: AsyncSession, asset_id: int, payload: DisposalCreate) -> Disposal:
    asset = await session.get(Asset, asset_id)
    if asset is None:
        raise NotFoundError("asset not found")
    if asset.status != "active":
        raise NotFoundError("asset is not active")

    total_cost = asset.invested_paise
    quantity = Decimal(payload.quantity_sold) if payload.quantity_sold else None
    # v1: full disposal. Proportional cost basis for partial disposals requires a
    # total-quantity field, which is added when quantity tracking lands.
    cost_basis = total_cost
    gain = int(realised_gain(payload.proceeds_paise, payload.expenses_paise, cost_basis))
    disposal = Disposal(
        asset_id=asset.id,
        on=payload.on or date.today(),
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
    if asset.category in _METAL_CATEGORIES:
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
    """Log capital invested in, or profit received from, a business asset."""
    asset = await _get_asset(session, asset_id, household_id)
    if asset.category != "business":
        raise DomainError("business transactions are only supported for business assets")
    if payload.amount_paise <= 0:
        raise DomainError("amount must be positive")
    owner = await resolve_owner_name(session, asset.household_id, payload.owner)

    transaction = BusinessTransaction(
        asset_id=asset.id,
        kind=payload.kind,
        owner=owner,
        on=payload.on or date.today(),
        amount_paise=payload.amount_paise,
        note=payload.note,
    )
    session.add(transaction)
    if payload.kind == "investment":
        # New capital increases both what is invested and what the business is worth.
        asset.invested_paise = int(asset.invested_paise) + payload.amount_paise
        asset.current_value_paise = int(asset.current_value_paise) + payload.amount_paise
        summary = f"{format_inr(payload.amount_paise)} invested in {asset.name}"
        action = "business.investment"
    else:
        # Profit received is a realised return; the business value is unchanged.
        summary = f"Profit of {format_inr(payload.amount_paise)} received from {asset.name}"
        action = "business.profit"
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


async def get_business_summary(session: AsyncSession, asset_id: int, household_id: int) -> dict:
    """Transactions, capital invested, profit received and cash return on invested capital."""
    asset = await _get_asset(session, asset_id, household_id)
    if asset.category != "business":
        raise DomainError("business transactions are only supported for business assets")
    transactions = list(
        (
            await session.execute(
                select(BusinessTransaction)
                .where(BusinessTransaction.asset_id == asset.id)
                .order_by(BusinessTransaction.on, BusinessTransaction.id)
            )
        )
        .scalars()
        .all()
    )
    total_profit = sum(int(item.amount_paise) for item in transactions if item.kind == "profit")
    total_invested = int(asset.invested_paise)
    return_pct = (
        format_percent(Decimal(total_profit) / Decimal(total_invested) * 100)
        if total_invested > 0
        else None
    )

    # Per-family-member breakdown: investments and profits grouped by owner.
    groups: dict[str | None, list[int]] = {}

    def bucket(key: str | None) -> list[int]:
        if key not in groups:
            groups[key] = [0, 0]
        return groups[key]

    transaction_invested = 0
    for item in transactions:
        entry = bucket(item.owner)
        if item.kind == "investment":
            entry[0] += int(item.amount_paise)
            transaction_invested += int(item.amount_paise)
        else:
            entry[1] += int(item.amount_paise)
    # Capital recorded before transactions existed is kept as unassigned capital.
    unbacked = total_invested - transaction_invested
    if unbacked > 0:
        bucket(None)[0] += unbacked

    by_owner = []
    for owner_name, (invested, profit) in groups.items():
        if invested == 0 and profit == 0:
            continue
        by_owner.append(
            {
                "owner": owner_name,
                "invested_paise": invested,
                "profit_paise": profit,
                "return_pct": (
                    format_percent(Decimal(profit) / Decimal(invested) * 100)
                    if invested > 0
                    else None
                ),
            }
        )
    by_owner.sort(key=lambda row: (row["owner"] is None, (row["owner"] or "").lower()))

    return {
        "transactions": transactions,
        "total_invested_paise": total_invested,
        "total_profit_paise": total_profit,
        "return_pct": return_pct,
        "by_owner": by_owner,
    }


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
    """Edit a business transaction and apply the net change to capital invested/value."""
    asset, transaction = await _get_business_transaction(
        session, asset_id, transaction_id, household_id
    )
    if payload.amount_paise <= 0:
        raise DomainError("amount must be positive")
    owner = await resolve_owner_name(session, asset.household_id, payload.owner)

    old_effect = int(transaction.amount_paise) if transaction.kind == "investment" else 0
    new_effect = payload.amount_paise if payload.kind == "investment" else 0
    delta = new_effect - old_effect
    new_invested = int(asset.invested_paise) + delta
    new_current = int(asset.current_value_paise) + delta
    if new_invested < 0 or new_current < 0:
        raise DomainError("this change would make invested capital or current value negative")
    asset.invested_paise = new_invested
    asset.current_value_paise = new_current

    transaction.kind = payload.kind
    transaction.owner = owner
    transaction.amount_paise = payload.amount_paise
    if payload.on is not None:
        transaction.on = payload.on
    transaction.note = payload.note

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
    """Delete a business transaction and reverse its effect on capital invested/value."""
    asset, transaction = await _get_business_transaction(
        session, asset_id, transaction_id, household_id
    )
    if transaction.kind == "investment":
        new_invested = int(asset.invested_paise) - int(transaction.amount_paise)
        new_current = int(asset.current_value_paise) - int(transaction.amount_paise)
        if new_invested < 0 or new_current < 0:
            raise DomainError(
                "removing this investment would make invested capital or current value negative"
            )
        asset.invested_paise = new_invested
        asset.current_value_paise = new_current

    await session.delete(transaction)
    await record_activity(
        session,
        household_id=household_id,
        action="business.transaction_removed",
        summary=f"Business transaction removed from {asset.name}",
        entity_type="asset",
        entity_id=asset.id,
    )
    await session.commit()
