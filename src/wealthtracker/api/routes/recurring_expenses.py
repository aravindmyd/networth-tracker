"""Recurring expenses and bills REST routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.api.deps import get_current_household, get_session
from wealthtracker.models import RecurringExpense
from wealthtracker.schemas import (
    ExpenseOut,
    RecurringExpenseCreate,
    RecurringExpenseLogIn,
    RecurringExpenseLogOut,
    RecurringExpenseOut,
    RecurringExpenseUpdate,
)
from wealthtracker.services import recurring_expenses as recurring_service
from wealthtracker.services.errors import DomainError

router = APIRouter(prefix="/api/v1/recurring-expenses", tags=["recurring-expenses"])


@router.get("", response_model=list[RecurringExpenseOut])
async def list_recurring_expenses(
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> list[RecurringExpense]:
    return await recurring_service.list_recurring_expenses(session, household_id)


@router.post("", response_model=RecurringExpenseOut)
async def create_recurring_expense(
    payload: RecurringExpenseCreate,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> RecurringExpense:
    return await recurring_service.create_recurring_expense(
        session,
        household_id,
        label=payload.label,
        amount_paise=payload.amount_paise,
        category_id=payload.category_id,
        owner=payload.owner,
        payment_method=payload.payment_method,
        credit_card_id=payload.credit_card_id,
        cadence=payload.cadence,
        day_of_month=payload.day_of_month,
        next_due_date=payload.next_due_date,
        note=payload.note,
        active=payload.active,
    )


@router.patch("/{recurring_id}", response_model=RecurringExpenseOut)
async def update_recurring_expense(
    recurring_id: int,
    payload: RecurringExpenseUpdate,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> RecurringExpense:
    fields = payload.model_fields_set
    kwargs: dict[str, Any] = {}
    if "label" in fields:
        if payload.label is None:
            raise DomainError("Recurring expense label is required")
        kwargs["label"] = payload.label
    if "amount_paise" in fields:
        if payload.amount_paise is None:
            raise DomainError("amount_paise is required")
        kwargs["amount_paise"] = payload.amount_paise
    if "category_id" in fields:
        kwargs["category_id"] = payload.category_id
    if "owner" in fields:
        kwargs["owner"] = payload.owner
    if "payment_method" in fields:
        if payload.payment_method is None:
            raise DomainError("payment_method is required")
        kwargs["payment_method"] = payload.payment_method
    if "credit_card_id" in fields:
        kwargs["credit_card_id"] = payload.credit_card_id
    if "cadence" in fields:
        if payload.cadence is None:
            raise DomainError("cadence is required")
        kwargs["cadence"] = payload.cadence
    if "day_of_month" in fields:
        if payload.day_of_month is None:
            raise DomainError("day_of_month is required")
        kwargs["day_of_month"] = payload.day_of_month
    if "next_due_date" in fields:
        if payload.next_due_date is None:
            raise DomainError("next_due_date is required")
        kwargs["next_due_date"] = payload.next_due_date
    if "note" in fields:
        kwargs["note"] = payload.note
    if "active" in fields:
        if payload.active is None:
            raise DomainError("active cannot be null")
        kwargs["active"] = payload.active
    return await recurring_service.update_recurring_expense(
        session, household_id, recurring_id, **kwargs
    )


@router.delete("/{recurring_id}")
async def delete_recurring_expense(
    recurring_id: int,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> dict[str, str]:
    await recurring_service.delete_recurring_expense(session, household_id, recurring_id)
    return {"status": "removed"}


@router.post("/{recurring_id}/log", response_model=RecurringExpenseLogOut)
async def log_recurring_expense(
    recurring_id: int,
    payload: RecurringExpenseLogIn | None = None,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> RecurringExpenseLogOut:
    recurring, expense = await recurring_service.log_recurring_expense(
        session,
        household_id,
        recurring_id,
        on=payload.on if payload is not None else None,
    )
    return RecurringExpenseLogOut(
        recurring_expense=RecurringExpenseOut.model_validate(recurring),
        expense=ExpenseOut.model_validate(expense),
    )
