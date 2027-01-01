"""Income service: monthly take-home income per family member and itemized entries."""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.models import IncomeEntry, IncomeRecord
from wealthtracker.services.accounts import resolve_owner_name
from wealthtracker.services.audit import record_activity
from wealthtracker.services.errors import DomainError, NotFoundError

_MONTH_RE = re.compile(r"^[0-9]{4}-(0[1-9]|1[0-2])$", re.ASCII)

INCOME_CATEGORIES = (
    "salary",
    "freelance",
    "bonus",
    "rental",
    "dividend",
    "interest",
    "gift",
    "other",
)


def validate_month(month: str) -> None:
    if not _MONTH_RE.match(month):
        raise DomainError("month must be in YYYY-MM format")


def validate_category(category: str) -> str:
    value = category.strip().lower()
    if value not in INCOME_CATEGORIES:
        allowed = ", ".join(INCOME_CATEGORIES)
        raise DomainError(f"category must be one of: {allowed}")
    return value


def _validate_label(label: str) -> str:
    cleaned = label.strip()
    if not cleaned:
        raise DomainError("label is required")
    if len(cleaned) > 120:
        raise DomainError("label must be 120 characters or fewer")
    return cleaned


def _validate_note(note: str | None) -> str | None:
    if note is None:
        return None
    cleaned = note.strip()
    if not cleaned:
        return None
    if len(cleaned) > 500:
        raise DomainError("note must be 500 characters or fewer")
    return cleaned


def _validate_amount(amount_paise: int) -> int:
    if amount_paise <= 0:
        raise DomainError("amount_paise must be greater than zero")
    return amount_paise


def _owner_filter(column, owner_name: str | None):  # type: ignore[no-untyped-def]
    if owner_name is None:
        return column.is_(None)
    return func.lower(column) == owner_name.lower()


async def _find_income_record(
    session: AsyncSession, household_id: int, month: str, owner_name: str | None
) -> IncomeRecord | None:
    query = select(IncomeRecord).where(
        IncomeRecord.household_id == household_id,
        IncomeRecord.month == month,
        _owner_filter(IncomeRecord.owner, owner_name),
    )
    return await session.scalar(query)


async def _sync_income_record(
    session: AsyncSession, household_id: int, month: str, owner_name: str | None
) -> IncomeRecord | None:
    """Recompute income_records.take_home_paise from income_entries for (month, owner)."""
    total_value = await session.scalar(
        select(func.coalesce(func.sum(IncomeEntry.amount_paise), 0)).where(
            IncomeEntry.household_id == household_id,
            IncomeEntry.month == month,
            _owner_filter(IncomeEntry.owner, owner_name),
        )
    )
    total = int(total_value or 0)
    existing = await _find_income_record(session, household_id, month, owner_name)
    if total > 0:
        if existing is None:
            existing = IncomeRecord(
                household_id=household_id,
                month=month,
                owner=owner_name,
                take_home_paise=total,
            )
            session.add(existing)
        else:
            existing.owner = owner_name
            existing.take_home_paise = total
        await session.flush()
        return existing
    if existing is not None:
        await session.delete(existing)
        await session.flush()
    return None


async def list_income_entries(
    session: AsyncSession,
    household_id: int,
    *,
    month: str | None = None,
    owner: str | None = None,
) -> list[IncomeEntry]:
    query = select(IncomeEntry).where(IncomeEntry.household_id == household_id)
    if month is not None:
        validate_month(month)
        query = query.where(IncomeEntry.month == month)
    if owner is not None:
        cleaned_owner = owner.strip()
        if cleaned_owner == "":
            query = query.where(IncomeEntry.owner.is_(None))
        else:
            query = query.where(func.lower(IncomeEntry.owner) == cleaned_owner.lower())
    query = query.order_by(
        IncomeEntry.month.desc(),
        IncomeEntry.owner,
        IncomeEntry.received_on.desc().nullslast(),
        IncomeEntry.id.desc(),
    )
    return list((await session.execute(query)).scalars().all())


async def create_income_entry(
    session: AsyncSession,
    household_id: int,
    *,
    month: str,
    label: str,
    amount_paise: int,
    category: str = "salary",
    owner: str | None = None,
    received_on: date | None = None,
    note: str | None = None,
) -> IncomeEntry:
    """Create an itemized income entry and sync the corresponding income_records row.

    If the (month, owner) bucket currently has zero itemized entries and a legacy
    income_records row with take_home_paise > 0, preserve it as a "Base income"
    entry first so splitting an existing total never loses it.
    """
    validate_month(month)
    owner_name = await resolve_owner_name(session, household_id, owner)
    cleaned_label = _validate_label(label)
    cleaned_category = validate_category(category)
    validated_amount = _validate_amount(amount_paise)
    cleaned_note = _validate_note(note)

    existing_count = await session.scalar(
        select(func.count(IncomeEntry.id)).where(
            IncomeEntry.household_id == household_id,
            IncomeEntry.month == month,
            _owner_filter(IncomeEntry.owner, owner_name),
        )
    )
    if int(existing_count or 0) == 0:
        legacy = await _find_income_record(session, household_id, month, owner_name)
        if legacy is not None and legacy.take_home_paise > 0:
            session.add(
                IncomeEntry(
                    household_id=household_id,
                    month=month,
                    owner=owner_name,
                    label="Base income",
                    category="salary",
                    amount_paise=legacy.take_home_paise,
                )
            )
            await session.flush()

    entry = IncomeEntry(
        household_id=household_id,
        month=month,
        owner=owner_name,
        label=cleaned_label,
        category=cleaned_category,
        amount_paise=validated_amount,
        received_on=received_on,
        note=cleaned_note,
    )
    session.add(entry)
    await session.flush()

    await _sync_income_record(session, household_id, month, owner_name)

    who = f" for {owner_name}" if owner_name else ""
    await record_activity(
        session,
        household_id=household_id,
        action="income_entry.created",
        entity_type="income_entry",
        entity_id=entry.id,
        summary=f"Income entry '{cleaned_label}' ({cleaned_category}) added for {month}{who}",
    )
    await session.commit()
    await session.refresh(entry)
    return entry


async def update_income_entry(
    session: AsyncSession,
    household_id: int,
    entry_id: int,
    *,
    month: str | None = None,
    owner: str | None = None,
    label: str | None = None,
    category: str | None = None,
    amount_paise: int | None = None,
    received_on: date | None = None,
    note: str | None = None,
    fields_set: set[str] | None = None,
) -> IncomeEntry:
    entry = await session.scalar(
        select(IncomeEntry).where(
            IncomeEntry.id == entry_id,
            IncomeEntry.household_id == household_id,
        )
    )
    if entry is None:
        raise NotFoundError("Income entry not found")

    old_month = entry.month
    old_owner = entry.owner
    provided = fields_set if fields_set is not None else set()

    if "month" in provided or month is not None:
        if month is None:
            raise DomainError("month must be in YYYY-MM format")
        validate_month(month)
        entry.month = month
    if "owner" in provided or owner is not None:
        entry.owner = await resolve_owner_name(session, household_id, owner)
    if "label" in provided or label is not None:
        if label is None:
            raise DomainError("label is required")
        entry.label = _validate_label(label)
    if "category" in provided or category is not None:
        if category is None:
            raise DomainError("category is required")
        entry.category = validate_category(category)
    if "amount_paise" in provided or amount_paise is not None:
        if amount_paise is None:
            raise DomainError("amount_paise must be greater than zero")
        entry.amount_paise = _validate_amount(amount_paise)
    if "received_on" in provided:
        entry.received_on = received_on
    if "note" in provided:
        entry.note = _validate_note(note)

    await session.flush()

    await _sync_income_record(session, household_id, old_month, old_owner)
    same_owner = (old_owner or "").lower() == (entry.owner or "").lower() and (
        (old_owner is None) == (entry.owner is None)
    )
    if old_month != entry.month or not same_owner:
        await _sync_income_record(session, household_id, entry.month, entry.owner)

    who = f" for {entry.owner}" if entry.owner else ""
    await record_activity(
        session,
        household_id=household_id,
        action="income_entry.updated",
        entity_type="income_entry",
        entity_id=entry.id,
        summary=f"Income entry '{entry.label}' updated for {entry.month}{who}",
    )
    await session.commit()
    await session.refresh(entry)
    return entry


async def delete_income_entry(
    session: AsyncSession,
    household_id: int,
    entry_id: int,
) -> None:
    entry = await session.scalar(
        select(IncomeEntry).where(
            IncomeEntry.id == entry_id,
            IncomeEntry.household_id == household_id,
        )
    )
    if entry is None:
        raise NotFoundError("Income entry not found")

    old_month = entry.month
    old_owner = entry.owner
    label = entry.label
    await session.delete(entry)
    await session.flush()

    await _sync_income_record(session, household_id, old_month, old_owner)

    who = f" for {old_owner}" if old_owner else ""
    await record_activity(
        session,
        household_id=household_id,
        action="income_entry.deleted",
        entity_type="income_entry",
        entity_id=entry_id,
        summary=f"Income entry '{label}' deleted for {old_month}{who}",
    )
    await session.commit()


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

    row = await _find_income_record(session, household_id, month, owner_name)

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
