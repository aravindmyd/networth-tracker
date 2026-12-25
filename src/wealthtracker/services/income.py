"""Income service: monthly take-home income."""

from __future__ import annotations

import re

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.models import IncomeRecord
from wealthtracker.services.audit import record_activity
from wealthtracker.services.errors import DomainError

_MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


def validate_month(month: str) -> None:
    if not _MONTH_RE.match(month):
        raise DomainError("month must be in YYYY-MM format")


async def upsert_income(
    session: AsyncSession, household_id: int, month: str, take_home_paise: int
) -> IncomeRecord:
    validate_month(month)
    row = await session.scalar(
        select(IncomeRecord).where(
            IncomeRecord.household_id == household_id, IncomeRecord.month == month
        )
    )
    if row is None:
        row = IncomeRecord(household_id=household_id, month=month, take_home_paise=take_home_paise)
        session.add(row)
    else:
        row.take_home_paise = take_home_paise
    await record_activity(
        session,
        household_id=household_id,
        action="income.updated",
        summary=f"Take-home income for {month} set",
    )
    await session.commit()
    return row


async def list_income(session: AsyncSession, household_id: int) -> list[IncomeRecord]:
    query = (
        select(IncomeRecord)
        .where(IncomeRecord.household_id == household_id)
        .order_by(IncomeRecord.month.desc())
    )
    return list((await session.execute(query)).scalars().all())


async def latest_income(session: AsyncSession, household_id: int) -> IncomeRecord | None:
    query = (
        select(IncomeRecord)
        .where(IncomeRecord.household_id == household_id)
        .order_by(IncomeRecord.month.desc())
        .limit(1)
    )
    return await session.scalar(query)
