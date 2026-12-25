"""History service: activity feed + monthly net-worth snapshots."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.models import ActivityEvent, MonthlySnapshot
from wealthtracker.services import networth as networth_service
from wealthtracker.services.audit import record_activity
from wealthtracker.services.errors import DomainError
from wealthtracker.services.income import validate_month


async def list_activity(
    session: AsyncSession,
    household_id: int,
    *,
    limit: int = 50,
    entity_type: str | None = None,
    entity_id: int | None = None,
) -> list[ActivityEvent]:
    bounded = min(max(limit, 1), 200)
    query = select(ActivityEvent).where(ActivityEvent.household_id == household_id)
    if entity_type is not None:
        query = query.where(ActivityEvent.entity_type == entity_type)
    if entity_id is not None:
        query = query.where(ActivityEvent.entity_id == entity_id)
    query = query.order_by(ActivityEvent.occurred_at.desc(), ActivityEvent.id.desc()).limit(bounded)
    return list((await session.execute(query)).scalars().all())


async def list_snapshots(session: AsyncSession, household_id: int) -> list[MonthlySnapshot]:
    query = (
        select(MonthlySnapshot)
        .where(MonthlySnapshot.household_id == household_id)
        .order_by(MonthlySnapshot.month)
    )
    return list((await session.execute(query)).scalars().all())


async def generate_snapshot(
    session: AsyncSession,
    household_id: int,
    *,
    month: str,
    note: str | None = None,
    source: str = "manual",
) -> MonthlySnapshot:
    validate_month(month)
    existing = await session.scalar(
        select(MonthlySnapshot).where(
            MonthlySnapshot.household_id == household_id, MonthlySnapshot.month == month
        )
    )
    if existing is not None and existing.locked:
        return existing

    nw = await networth_service.compute_net_worth(session, household_id)
    if existing is None:
        snapshot = MonthlySnapshot(
            household_id=household_id,
            month=month,
            source=source,
            assets_paise=nw["assets_paise"],
            liabilities_paise=nw["liabilities_paise"],
            net_worth_paise=nw["net_worth_paise"],
            invested_paise=nw["invested_paise"],
            note=note,
            locked=False,
        )
        session.add(snapshot)
    else:
        snapshot = existing
        snapshot.source = source
        snapshot.assets_paise = nw["assets_paise"]
        snapshot.liabilities_paise = nw["liabilities_paise"]
        snapshot.net_worth_paise = nw["net_worth_paise"]
        snapshot.invested_paise = nw["invested_paise"]
        snapshot.note = note

    if snapshot.net_worth_paise is None:  # defensive; should never happen
        raise DomainError("snapshot could not be computed")
    await session.flush()
    await record_activity(
        session,
        household_id=household_id,
        action="snapshot.generated",
        summary=f"Snapshot for {month} recorded",
        entity_type="monthly_snapshot",
        entity_id=snapshot.id,
    )
    await session.commit()
    return snapshot
