"""Income service: monthly take-home income per family member."""

from __future__ import annotations

import re
from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.models import IncomeRecord
from wealthtracker.services.accounts import resolve_owner_name
from wealthtracker.services.audit import record_activity
from wealthtracker.services.errors import DomainError

_MONTH_RE = re.compile(r"^[0-9]{4}-(0[1-9]|1[0-2])$", re.ASCII)


def validate_month(month: str) -> None:
    if not _MONTH_RE.match(month):
        raise DomainError("month must be in YYYY-MM format")


async def upsert_income(
    session: AsyncSession,
    household_id: int,
    month: str,
    take_home_paise: int,
    owner: str | None = None,
    *,
    commit: bool = True,
    audit: bool = True,
) -> IncomeRecord:
    """Set one family member's take-home income for a month (owner=None = unassigned)."""
    validate_month(month)
    owner_name = await resolve_owner_name(session, household_id, owner)

    query = select(IncomeRecord).where(
        IncomeRecord.household_id == household_id, IncomeRecord.month == month
    )
    if owner_name is None:
        query = query.where(IncomeRecord.owner.is_(None))
    else:
        query = query.where(func.lower(IncomeRecord.owner) == owner_name.lower())
    row = await session.scalar(query)

    if row is None:
        row = IncomeRecord(
            household_id=household_id,
            month=month,
            owner=owner_name,
            take_home_paise=take_home_paise,
        )
        session.add(row)
    else:
        row.owner = owner_name
        row.take_home_paise = take_home_paise

    who = f" for {owner_name}" if owner_name else ""
    if audit:
        await record_activity(
            session,
            household_id=household_id,
            action="income.updated",
            summary=f"Take-home income for {month}{who} set",
        )
    if commit:
        await session.commit()
    else:
        await session.flush()
    return row


async def list_income(session: AsyncSession, household_id: int) -> list[IncomeRecord]:
    query = (
        select(IncomeRecord)
        .where(IncomeRecord.household_id == household_id)
        .order_by(IncomeRecord.month.desc(), IncomeRecord.owner, IncomeRecord.id)
    )
    return list((await session.execute(query)).scalars().all())


async def latest_income(session: AsyncSession, household_id: int) -> IncomeRecord | None:
    """Most recent income record (kept for callers that need a single legacy value)."""
    query = (
        select(IncomeRecord)
        .where(IncomeRecord.household_id == household_id)
        .order_by(IncomeRecord.month.desc(), IncomeRecord.id.desc())
        .limit(1)
    )
    return await session.scalar(query)


async def latest_income_per_owner(session: AsyncSession, household_id: int) -> list[IncomeRecord]:
    """The most recent record for each owner (including the unassigned bucket)."""
    rows = (
        (
            await session.execute(
                select(IncomeRecord)
                .where(IncomeRecord.household_id == household_id)
                .order_by(IncomeRecord.month.desc(), IncomeRecord.id.desc())
            )
        )
        .scalars()
        .all()
    )
    seen: set[str | None] = set()
    latest: list[IncomeRecord] = []
    for row in rows:
        key = row.owner.lower() if row.owner else None
        if key in seen:
            continue
        seen.add(key)
        latest.append(row)
    latest.sort(key=lambda r: (r.owner is None, (r.owner or "").lower()))
    return latest


async def _owner_latest_income(
    session: AsyncSession, household_id: int, owner: str
) -> int:
    owner_filter = func.lower(IncomeRecord.owner) == owner.strip().lower()
    latest_month = await session.scalar(
        select(func.max(IncomeRecord.month)).where(
            IncomeRecord.household_id == household_id, owner_filter
        )
    )
    if latest_month is None:
        return 0
    total = await session.scalar(
        select(func.coalesce(func.sum(IncomeRecord.take_home_paise), 0)).where(
            IncomeRecord.household_id == household_id,
            IncomeRecord.month == latest_month,
            owner_filter,
        )
    )
    return int(total or 0)


async def income_for_networth(
    session: AsyncSession,
    household_id: int,
    owner: str | None = None,
    owners: Sequence[str] | None = None,
) -> int:
    """Take-home income used for the EMI ratio.

    Household view: sum of all records in the latest month that has any income.
    Owner view: that owner's total in their latest month with income.
    Multi-owner view: sum of each selected owner's latest recorded month income.
    """
    if owners is not None:
        total = 0
        for name in owners:
            if name and name.strip():
                total += await _owner_latest_income(session, household_id, name)
        return total
    if owner is not None:
        return await _owner_latest_income(session, household_id, owner)

    latest_month = await session.scalar(
        select(func.max(IncomeRecord.month)).where(IncomeRecord.household_id == household_id)
    )
    if latest_month is None:
        return 0
    total_value = await session.scalar(
        select(func.coalesce(func.sum(IncomeRecord.take_home_paise), 0)).where(
            IncomeRecord.household_id == household_id, IncomeRecord.month == latest_month
        )
    )
    return int(total_value or 0)
