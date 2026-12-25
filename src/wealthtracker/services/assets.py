"""Asset service: create, value, dispose."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.domain.disposal import realised_gain
from wealthtracker.models import Asset, AssetValuation, Disposal
from wealthtracker.schemas import AssetCreate, AssetUpdate, DisposalCreate, ValuationCreate
from wealthtracker.services.audit import record_activity
from wealthtracker.services.errors import NotFoundError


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
    )
    session.add(asset)
    await session.flush()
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
    for key, value in data.items():
        if value is not None:
            setattr(asset, key, value)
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
