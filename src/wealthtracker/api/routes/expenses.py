"""Expenses, expense categories, and Money Flow summary REST routes."""

from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.api.deps import get_current_household, get_session
from wealthtracker.models import Expense, ExpenseCategory
from wealthtracker.schemas import (
    ExpenseBucket,
    ExpenseCalendarPageOut,
    ExpenseCalendarTotalsOut,
    ExpenseCategoryCreate,
    ExpenseCategoryOut,
    ExpenseCategoryUpdate,
    ExpenseCreate,
    ExpenseOut,
    ExpensePageOut,
    ExpensePaymentMethod,
    ExpenseUpdate,
    MoneyFlowSummaryOut,
)
from wealthtracker.services import expense_calendar
from wealthtracker.services import expenses as expenses_service
from wealthtracker.services.errors import DomainError

router = APIRouter(prefix="/api/v1", tags=["expenses"])


def _reject_owner_and_view(owner: str | None, view_id: int | None) -> None:
    if owner and owner.strip() and view_id is not None:
        raise HTTPException(status_code=400, detail="use either owner or view_id, not both")


# ---------------------------------------------------------------------------
# Categories
# ---------------------------------------------------------------------------


@router.get("/expense-categories", response_model=list[ExpenseCategoryOut])
async def list_expense_categories(
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> list[ExpenseCategory]:
    return await expenses_service.list_categories(session, household_id)


@router.post("/expense-categories", response_model=ExpenseCategoryOut)
async def create_expense_category(
    payload: ExpenseCategoryCreate,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> ExpenseCategory:
    return await expenses_service.create_category(
        session,
        household_id,
        name=payload.name,
        bucket=payload.bucket,
        color=payload.color,
        monthly_budget_paise=payload.monthly_budget_paise,
        sort_order=payload.sort_order,
    )


@router.patch("/expense-categories/{category_id}", response_model=ExpenseCategoryOut)
async def update_expense_category(
    category_id: int,
    payload: ExpenseCategoryUpdate,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> ExpenseCategory:
    fields = payload.model_fields_set
    kwargs: dict[str, Any] = {}
    if "name" in fields:
        if payload.name is None:
            raise DomainError("Category name is required")
        kwargs["name"] = payload.name
    if "bucket" in fields:
        if payload.bucket is None:
            raise DomainError("Category bucket is required")
        kwargs["bucket"] = payload.bucket
    if "color" in fields:
        kwargs["color"] = payload.color
    if "monthly_budget_paise" in fields:
        kwargs["monthly_budget_paise"] = payload.monthly_budget_paise
    if "sort_order" in fields:
        if payload.sort_order is None:
            raise DomainError("sort_order cannot be null")
        kwargs["sort_order"] = payload.sort_order
    return await expenses_service.update_category(
        session, household_id, category_id, **kwargs
    )


@router.delete("/expense-categories/{category_id}")
async def delete_expense_category(
    category_id: int,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> dict[str, str]:
    await expenses_service.delete_category(session, household_id, category_id)
    return {"status": "removed"}


# ---------------------------------------------------------------------------
# Money Flow Summary (must be registered BEFORE /expenses/{expense_id})
# ---------------------------------------------------------------------------


@router.get("/expenses/summary", response_model=MoneyFlowSummaryOut)
async def get_money_flow_summary(
    month: str | None = None,
    owner: str | None = None,
    view_id: int | None = None,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> MoneyFlowSummaryOut:
    _reject_owner_and_view(owner, view_id)
    summary = await expenses_service.compute_money_flow_summary(
        session, household_id, month=month, owner=owner, view_id=view_id
    )
    return MoneyFlowSummaryOut.model_validate(summary)


# ---------------------------------------------------------------------------
# Expenses CRUD + cursor pagination
# ---------------------------------------------------------------------------


@router.get("/expenses/calendar/totals", response_model=ExpenseCalendarTotalsOut)
async def get_calendar_totals(
    date_from: date,
    date_to: date,
    category_id: int | None = None,
    bucket: ExpenseBucket | None = None,
    owner: str | None = None,
    view_id: int | None = None,
    payment_method: ExpensePaymentMethod | None = None,
    credit_card_id: int | None = None,
    q: str | None = None,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> ExpenseCalendarTotalsOut:
    _reject_owner_and_view(owner, view_id)
    days = await expense_calendar.calendar_totals(
        session, household_id, date_from=date_from, date_to=date_to, category_id=category_id,
        bucket=bucket, owner=owner, view_id=view_id, payment_method=payment_method,
        credit_card_id=credit_card_id, q=q,
    )
    return ExpenseCalendarTotalsOut(days=days)


@router.get("/expenses/calendar/entries", response_model=ExpenseCalendarPageOut)
async def get_calendar_entries(
    on: date,
    category_id: int | None = None,
    bucket: ExpenseBucket | None = None,
    owner: str | None = None,
    view_id: int | None = None,
    payment_method: ExpensePaymentMethod | None = None,
    credit_card_id: int | None = None,
    q: str | None = None,
    limit: int = Query(default=50, ge=1, le=500),
    cursor: str | None = None,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> ExpenseCalendarPageOut:
    _reject_owner_and_view(owner, view_id)
    items, next_cursor = await expense_calendar.calendar_entries(
        session, household_id, on=on, category_id=category_id, bucket=bucket, owner=owner,
        view_id=view_id, payment_method=payment_method, credit_card_id=credit_card_id,
        q=q, limit=limit, cursor=cursor,
    )
    return ExpenseCalendarPageOut(items=items, next_cursor=next_cursor)


@router.get("/expenses", response_model=ExpensePageOut)
async def list_expenses(
    month: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    category_id: int | None = None,
    bucket: ExpenseBucket | None = None,
    owner: str | None = None,
    view_id: int | None = None,
    payment_method: ExpensePaymentMethod | None = None,
    credit_card_id: int | None = None,
    q: str | None = None,
    limit: int = Query(default=50, ge=1, le=500),
    cursor: str | None = None,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> ExpensePageOut:
    _reject_owner_and_view(owner, view_id)
    items, next_cursor = await expenses_service.list_expenses_page(
        session,
        household_id,
        month=month,
        date_from=date_from,
        date_to=date_to,
        category_id=category_id,
        bucket=bucket,
        owner=owner,
        view_id=view_id,
        payment_method=payment_method,
        credit_card_id=credit_card_id,
        q=q,
        limit=limit,
        cursor=cursor,
    )
    return ExpensePageOut(
        items=[ExpenseOut.model_validate(item) for item in items],
        next_cursor=next_cursor,
    )


@router.post("/expenses", response_model=ExpenseOut)
async def create_expense(
    payload: ExpenseCreate,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> Expense:
    return await expenses_service.create_expense(
        session,
        household_id,
        on=payload.on,
        label=payload.label,
        amount_paise=payload.amount_paise,
        category_id=payload.category_id,
        owner=payload.owner,
        payment_method=payload.payment_method,
        asset_id=payload.asset_id,
        credit_card_id=payload.credit_card_id,
        note=payload.note,
        source=payload.source,
        external_ref=payload.external_ref,
    )


@router.get("/expenses/{expense_id}", response_model=ExpenseOut)
async def get_expense(
    expense_id: int,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> Expense:
    return await expenses_service.get_expense(session, household_id, expense_id)


@router.patch("/expenses/{expense_id}", response_model=ExpenseOut)
async def update_expense(
    expense_id: int,
    payload: ExpenseUpdate,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> Expense:
    fields = payload.model_fields_set
    kwargs: dict[str, Any] = {}
    if "on" in fields:
        if payload.on is None:
            raise DomainError("Expense date is required")
        kwargs["on"] = payload.on
    if "label" in fields:
        if payload.label is None:
            raise DomainError("Expense label is required")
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
    if "asset_id" in fields:
        kwargs["asset_id"] = payload.asset_id
    if "credit_card_id" in fields:
        kwargs["credit_card_id"] = payload.credit_card_id
    if "note" in fields:
        kwargs["note"] = payload.note
    return await expenses_service.update_expense(
        session, household_id, expense_id, **kwargs
    )


@router.delete("/expenses/{expense_id}")
async def delete_expense(
    expense_id: int,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> dict[str, str]:
    await expenses_service.delete_expense(session, household_id, expense_id)
    return {"status": "removed"}
