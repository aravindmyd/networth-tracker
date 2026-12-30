"""Recurring expenses and bills service."""

from __future__ import annotations

import calendar
from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.domain.money import MAX_MONEY_PAISE
from wealthtracker.models import Expense, RecurringExpense
from wealthtracker.services import expenses as expenses_service
from wealthtracker.services.accounts import resolve_owner_name
from wealthtracker.services.audit import record_activity
from wealthtracker.services.errors import DomainError, NotFoundError

VALID_CADENCES: frozenset[str] = frozenset({"monthly", "quarterly", "yearly"})
CADENCE_MONTHS: dict[str, int] = {
    "monthly": 1,
    "quarterly": 3,
    "yearly": 12,
}

_UNSET: Any = object()


def _validate_cadence(cadence: str) -> str:
    value = cadence.strip().lower()
    if value not in VALID_CADENCES:
        allowed = ", ".join(sorted(VALID_CADENCES))
        raise DomainError(f"Invalid cadence '{cadence}'. Must be one of: {allowed}")
    return value


def _validate_day_of_month(day_of_month: int) -> int:
    if day_of_month < 1 or day_of_month > 31:
        raise DomainError("day_of_month must be between 1 and 31")
    return day_of_month


def _validate_label(label: str) -> str:
    cleaned = label.strip()
    if not cleaned:
        raise DomainError("Recurring expense label is required")
    if len(cleaned) > 200:
        raise DomainError("Recurring expense label must be at most 200 characters")
    return cleaned


def _validate_amount(amount_paise: int) -> int:
    if amount_paise <= 0:
        raise DomainError("amount_paise must be greater than zero")
    if amount_paise > MAX_MONEY_PAISE:
        raise DomainError("amount_paise is too large")
    return amount_paise


def advance_due_date(current_date: date, cadence: str, day_of_month: int) -> date:
    """Advance ``current_date`` by one cadence interval, clamping to the target month end."""
    clean_cadence = _validate_cadence(cadence)
    clean_day = _validate_day_of_month(day_of_month)
    months_to_add = CADENCE_MONTHS[clean_cadence]
    total_months = (current_date.year * 12 + (current_date.month - 1)) + months_to_add
    target_year, zero_based_month = divmod(total_months, 12)
    target_month = zero_based_month + 1
    last_day = calendar.monthrange(target_year, target_month)[1]
    return date(target_year, target_month, min(clean_day, last_day))


def _serialize_recurring(row: RecurringExpense) -> dict[str, Any]:
    return {
        "id": row.id,
        "label": row.label,
        "amount_paise": row.amount_paise,
        "category_id": row.category_id,
        "owner": row.owner,
        "payment_method": row.payment_method,
        "credit_card_id": row.credit_card_id,
        "cadence": row.cadence,
        "day_of_month": row.day_of_month,
        "next_due_date": row.next_due_date.isoformat(),
        "note": row.note,
        "active": row.active,
        "last_logged_on": row.last_logged_on.isoformat() if row.last_logged_on else None,
    }


async def list_recurring_expenses(
    session: AsyncSession, household_id: int
) -> list[RecurringExpense]:
    query = (
        select(RecurringExpense)
        .where(RecurringExpense.household_id == household_id)
        .order_by(
            RecurringExpense.active.desc(),
            RecurringExpense.next_due_date.asc(),
            RecurringExpense.id.asc(),
        )
    )
    return list((await session.execute(query)).scalars().all())


async def get_recurring_expense(
    session: AsyncSession, household_id: int, recurring_id: int
) -> RecurringExpense:
    row = await session.scalar(
        select(RecurringExpense).where(
            RecurringExpense.id == recurring_id,
            RecurringExpense.household_id == household_id,
        )
    )
    if row is None:
        raise NotFoundError("Recurring expense not found")
    return row


async def create_recurring_expense(
    session: AsyncSession,
    household_id: int,
    *,
    label: str,
    amount_paise: int,
    category_id: int | None = None,
    owner: str | None = None,
    payment_method: str = "upi",
    credit_card_id: int | None = None,
    cadence: str = "monthly",
    day_of_month: int,
    next_due_date: date,
    note: str | None = None,
    active: bool = True,
) -> RecurringExpense:
    clean_label = _validate_label(label)
    clean_amount = _validate_amount(amount_paise)
    clean_method = expenses_service._validate_payment_method(payment_method)
    clean_cadence = _validate_cadence(cadence)
    clean_day = _validate_day_of_month(day_of_month)
    clean_note = expenses_service._clean_optional_text(note, max_length=500, field="note")

    await expenses_service._validate_expense_refs(
        session,
        household_id,
        category_id=category_id,
        asset_id=None,
        credit_card_id=credit_card_id,
    )
    owner_name = await resolve_owner_name(session, household_id, owner)

    row = RecurringExpense(
        household_id=household_id,
        label=clean_label,
        amount_paise=clean_amount,
        category_id=category_id,
        owner=owner_name,
        payment_method=clean_method,
        credit_card_id=credit_card_id,
        cadence=clean_cadence,
        day_of_month=clean_day,
        next_due_date=next_due_date,
        note=clean_note,
        active=active,
    )
    session.add(row)
    await session.flush()

    await record_activity(
        session,
        household_id=household_id,
        action="recurring_expense.created",
        summary=f"Added recurring expense '{row.label}' ({row.cadence})",
        entity_type="recurring_expense",
        entity_id=row.id,
        after=_serialize_recurring(row),
    )
    await session.commit()
    await session.refresh(row)
    return row


async def update_recurring_expense(
    session: AsyncSession,
    household_id: int,
    recurring_id: int,
    *,
    label: str = _UNSET,
    amount_paise: int = _UNSET,
    category_id: int | None = _UNSET,
    owner: str | None = _UNSET,
    payment_method: str = _UNSET,
    credit_card_id: int | None = _UNSET,
    cadence: str = _UNSET,
    day_of_month: int = _UNSET,
    next_due_date: date = _UNSET,
    note: str | None = _UNSET,
    active: bool = _UNSET,
) -> RecurringExpense:
    row = await get_recurring_expense(session, household_id, recurring_id)
    before = _serialize_recurring(row)

    new_category_id = row.category_id if category_id is _UNSET else category_id
    new_credit_card_id = row.credit_card_id if credit_card_id is _UNSET else credit_card_id
    if category_id is not _UNSET or credit_card_id is not _UNSET:
        await expenses_service._validate_expense_refs(
            session,
            household_id,
            category_id=new_category_id,
            asset_id=None,
            credit_card_id=new_credit_card_id,
        )

    if label is not _UNSET:
        row.label = _validate_label(label)
    if amount_paise is not _UNSET:
        row.amount_paise = _validate_amount(amount_paise)
    if category_id is not _UNSET:
        row.category_id = category_id
    if owner is not _UNSET:
        row.owner = await resolve_owner_name(session, household_id, owner)
    if payment_method is not _UNSET:
        row.payment_method = expenses_service._validate_payment_method(payment_method)
    if credit_card_id is not _UNSET:
        row.credit_card_id = credit_card_id
    if cadence is not _UNSET:
        row.cadence = _validate_cadence(cadence)
    if day_of_month is not _UNSET:
        row.day_of_month = _validate_day_of_month(day_of_month)
    if next_due_date is not _UNSET:
        row.next_due_date = next_due_date
    if note is not _UNSET:
        row.note = expenses_service._clean_optional_text(note, max_length=500, field="note")
    if active is not _UNSET:
        row.active = bool(active)

    await record_activity(
        session,
        household_id=household_id,
        action="recurring_expense.updated",
        summary=f"Updated recurring expense '{row.label}'",
        entity_type="recurring_expense",
        entity_id=row.id,
        before=before,
        after=_serialize_recurring(row),
    )
    await session.commit()
    await session.refresh(row)
    return row


async def delete_recurring_expense(
    session: AsyncSession, household_id: int, recurring_id: int
) -> None:
    row = await get_recurring_expense(session, household_id, recurring_id)
    before = _serialize_recurring(row)
    await record_activity(
        session,
        household_id=household_id,
        action="recurring_expense.deleted",
        summary=f"Deleted recurring expense '{row.label}'",
        entity_type="recurring_expense",
        entity_id=row.id,
        before=before,
    )
    await session.delete(row)
    await session.commit()


async def log_recurring_expense(
    session: AsyncSession,
    household_id: int,
    recurring_id: int,
    *,
    on: date | None = None,
) -> tuple[RecurringExpense, Expense]:
    """Create a real expense entry from a recurring template and advance next_due_date."""
    row = await get_recurring_expense(session, household_id, recurring_id)
    before = _serialize_recurring(row)
    logged_on = on or row.next_due_date

    expense = await expenses_service.create_expense(
        session,
        household_id,
        on=logged_on,
        label=row.label,
        amount_paise=row.amount_paise,
        category_id=row.category_id,
        owner=row.owner,
        payment_method=row.payment_method,
        credit_card_id=row.credit_card_id,
        note=row.note,
        source="web",
        commit=False,
        audit=True,
    )

    row.last_logged_on = logged_on
    row.next_due_date = advance_due_date(row.next_due_date, row.cadence, row.day_of_month)

    await record_activity(
        session,
        household_id=household_id,
        action="recurring_expense.logged",
        summary=f"Logged recurring expense '{row.label}' for {logged_on.isoformat()}",
        entity_type="recurring_expense",
        entity_id=row.id,
        before=before,
        after=_serialize_recurring(row),
    )
    await session.commit()
    await session.refresh(row)
    await session.refresh(expense)
    return row, expense
