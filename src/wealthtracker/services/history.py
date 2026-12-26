"""History service: activity feed + monthly net-worth snapshots."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.domain.dates import business_today
from wealthtracker.models import ActivityEvent, Household, MonthlySnapshot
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
    query = select(ActivityEvent).where(
        ActivityEvent.household_id == household_id,
        ~ActivityEvent.action.like("reminder.%"),
        ~ActivityEvent.action.like("reminders.%"),
    )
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


def current_month_ist() -> str:
    """Current month in the business timezone, as YYYY-MM."""
    return business_today().strftime("%Y-%m")


async def generate_auto_snapshots(
    session: AsyncSession, month: str | None = None
) -> int:
    """Upsert the month-end snapshot for every household (skipping locked months).

    Called by the month-end scheduler job. Returns the number of households written.
    """
    target_month = month or current_month_ist()
    validate_month(target_month)
    household_ids = list((await session.execute(select(Household.id))).scalars().all())
    written = 0
    for household_id in household_ids:
        existing = await session.scalar(
            select(MonthlySnapshot).where(
                MonthlySnapshot.household_id == household_id,
                MonthlySnapshot.month == target_month,
            )
        )
        if existing is not None and existing.locked:
            continue
        await generate_snapshot(
            session,
            household_id,
            month=target_month,
            note=existing.note if existing is not None else None,
            source="auto",
        )
        written += 1
    return written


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
