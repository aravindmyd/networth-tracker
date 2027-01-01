"""MCP tools for expenses, categories/budgets, recurring expenses, and income reads."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from datetime import date
from typing import Any

from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.mcp.auth import require_tool_scope, resolve_household_id
from wealthtracker.models import Expense, ExpenseCategory, IncomeRecord, RecurringExpense
from wealthtracker.services import expenses as expenses_service
from wealthtracker.services import income as income_service
from wealthtracker.services import recurring_expenses as recurring_service
from wealthtracker.services.errors import DomainError, NotFoundError

SessionProvider = Callable[[], AbstractAsyncContextManager[AsyncSession]]


def _category_dict(row: ExpenseCategory) -> dict[str, Any]:
    return {
        "id": row.id,
        "name": row.name,
        "bucket": row.bucket,
        "color": row.color,
        "monthly_budget_paise": row.monthly_budget_paise,
        "sort_order": row.sort_order,
    }


def _expense_dict(row: Expense) -> dict[str, Any]:
    return {
        "id": row.id,
        "on": row.on.isoformat(),
        "label": row.label,
        "amount_paise": row.amount_paise,
        "category_id": row.category_id,
        "owner": row.owner,
        "payment_method": row.payment_method,
        "asset_id": row.asset_id,
        "credit_card_id": row.credit_card_id,
        "note": row.note,
        "source": row.source,
        "external_ref": row.external_ref,
    }


def _recurring_dict(row: RecurringExpense) -> dict[str, Any]:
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


def _income_dict(row: IncomeRecord) -> dict[str, Any]:
    return {
        "id": row.id,
        "month": row.month,
        "owner": row.owner,
        "take_home_paise": row.take_home_paise,
    }


def register_cashflow_tools(mcp: MCPServer, session_provider: SessionProvider) -> None:
    """Register expenses, categories/budgets, recurring bills, and income read tools."""

    # --- Expenses & Summary ---

    @mcp.tool()
    async def list_expenses(
        ctx: Context,
        household_id: int | None = None,
        month: str | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
        category_id: int | None = None,
        bucket: str | None = None,
        owner: str | None = None,
        view_id: int | None = None,
        payment_method: str | None = None,
        credit_card_id: int | None = None,
        q: str | None = None,
        limit: int = 50,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        """List household expenses with optional filters and cursor pagination.

        Amounts are integer paise (100 paise = 1 INR). Use month (YYYY-MM) or date_from/date_to.
        """
        auth = require_tool_scope(ctx, "list_expenses")
        resolved_household = resolve_household_id(auth, household_id)
        async with session_provider() as session:
            try:
                items, next_cursor = await expenses_service.list_expenses_page(
                    session,
                    resolved_household,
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
            except DomainError as exc:
                raise ToolError(str(exc)) from exc
            return {
                "items": [_expense_dict(row) for row in items],
                "next_cursor": next_cursor,
            }

    @mcp.tool()
    async def get_expense(
        ctx: Context, expense_id: int, household_id: int | None = None
    ) -> dict[str, Any]:
        """Return one expense by id (amounts in integer paise)."""
        auth = require_tool_scope(ctx, "get_expense")
        resolved_household = resolve_household_id(auth, household_id)
        async with session_provider() as session:
            try:
                row = await expenses_service.get_expense(
                    session, resolved_household, expense_id
                )
            except NotFoundError:
                return {"error": "expense not found"}
            return _expense_dict(row)

    @mcp.tool()
    async def get_expense_summary(
        ctx: Context,
        household_id: int | None = None,
        month: str | None = None,
        owner: str | None = None,
        view_id: int | None = None,
    ) -> dict[str, Any]:
        """Return Money Flow summary and per-category spend for a month (YYYY-MM) or all time.

        All monetary fields are integer paise (100 paise = 1 INR).
        """
        auth = require_tool_scope(ctx, "get_expense_summary")
        resolved_household = resolve_household_id(auth, household_id)
        async with session_provider() as session:
            try:
                return await expenses_service.compute_money_flow_summary(
                    session,
                    resolved_household,
                    month=month,
                    owner=owner,
                    view_id=view_id,
                )
            except DomainError as exc:
                raise ToolError(str(exc)) from exc

    @mcp.tool()
    async def create_expense(
        ctx: Context,
        on: date,
        label: str,
        amount_paise: int,
        household_id: int | None = None,
        category_id: int | None = None,
        owner: str | None = None,
        payment_method: str = "upi",
        asset_id: int | None = None,
        credit_card_id: int | None = None,
        note: str | None = None,
        external_ref: str | None = None,
    ) -> dict[str, Any]:
        """Create a household expense entry.

        amount_paise must be a positive integer in paise (100 paise = 1 INR).
        payment_method: upi, bank, cash, credit_card, debit_card, or other.
        """
        auth = require_tool_scope(ctx, "create_expense")
        resolved_household = resolve_household_id(auth, household_id)
        async with session_provider() as session:
            try:
                row = await expenses_service.create_expense(
                    session,
                    resolved_household,
                    on=on,
                    label=label,
                    amount_paise=amount_paise,
                    category_id=category_id,
                    owner=owner,
                    payment_method=payment_method,
                    asset_id=asset_id,
                    credit_card_id=credit_card_id,
                    note=note,
                    source="agent",
                    external_ref=external_ref,
                )
            except DomainError as exc:
                raise ToolError(str(exc)) from exc
            return _expense_dict(row)

    @mcp.tool()
    async def update_expense(
        ctx: Context,
        expense_id: int,
        household_id: int | None = None,
        on: date | None = None,
        label: str | None = None,
        amount_paise: int | None = None,
        category_id: int | None = None,
        owner: str | None = None,
        payment_method: str | None = None,
        asset_id: int | None = None,
        credit_card_id: int | None = None,
        note: str | None = None,
    ) -> dict[str, Any]:
        """Update an existing household expense entry (only provided non-null fields change).

        amount_paise is a positive integer in paise (100 paise = 1 INR).
        """
        auth = require_tool_scope(ctx, "update_expense")
        resolved_household = resolve_household_id(auth, household_id)
        kwargs: dict[str, Any] = {}
        if on is not None:
            kwargs["on"] = on
        if label is not None:
            kwargs["label"] = label
        if amount_paise is not None:
            kwargs["amount_paise"] = amount_paise
        if category_id is not None:
            kwargs["category_id"] = category_id
        if owner is not None:
            kwargs["owner"] = owner
        if payment_method is not None:
            kwargs["payment_method"] = payment_method
        if asset_id is not None:
            kwargs["asset_id"] = asset_id
        if credit_card_id is not None:
            kwargs["credit_card_id"] = credit_card_id
        if note is not None:
            kwargs["note"] = note
        async with session_provider() as session:
            try:
                row = await expenses_service.update_expense(
                    session, resolved_household, expense_id, **kwargs
                )
            except DomainError as exc:
                raise ToolError(str(exc)) from exc
            return _expense_dict(row)

    @mcp.tool()
    async def delete_expense(
        ctx: Context, expense_id: int, household_id: int | None = None
    ) -> dict[str, Any]:
        """Delete a household expense entry by id."""
        auth = require_tool_scope(ctx, "delete_expense")
        resolved_household = resolve_household_id(auth, household_id)
        async with session_provider() as session:
            try:
                await expenses_service.delete_expense(
                    session, resolved_household, expense_id
                )
            except DomainError as exc:
                raise ToolError(str(exc)) from exc
            return {"status": "removed", "id": expense_id}

    # --- Expense Categories & Monthly Budgets ---

    @mcp.tool()
    async def list_expense_categories(
        ctx: Context, household_id: int | None = None
    ) -> list[dict[str, Any]]:
        """List expense categories and their monthly budgets (in integer paise)."""
        auth = require_tool_scope(ctx, "list_expense_categories")
        resolved_household = resolve_household_id(auth, household_id)
        async with session_provider() as session:
            rows = await expenses_service.list_categories(session, resolved_household)
            return [_category_dict(row) for row in rows]

    @mcp.tool()
    async def create_expense_category(
        ctx: Context,
        name: str,
        bucket: str,
        household_id: int | None = None,
        color: str | None = None,
        monthly_budget_paise: int | None = None,
        sort_order: int | None = None,
    ) -> dict[str, Any]:
        """Create an expense category.

        bucket: needs, wants, loan, investment, or excluded.
        monthly_budget_paise is an optional non-negative integer in paise (100 paise = 1 INR).
        """
        auth = require_tool_scope(ctx, "create_expense_category")
        resolved_household = resolve_household_id(auth, household_id)
        async with session_provider() as session:
            try:
                row = await expenses_service.create_category(
                    session,
                    resolved_household,
                    name=name,
                    bucket=bucket,
                    color=color,
                    monthly_budget_paise=monthly_budget_paise,
                    sort_order=sort_order,
                )
            except DomainError as exc:
                raise ToolError(str(exc)) from exc
            return _category_dict(row)

    @mcp.tool()
    async def update_expense_category(
        ctx: Context,
        category_id: int,
        household_id: int | None = None,
        name: str | None = None,
        bucket: str | None = None,
        color: str | None = None,
        monthly_budget_paise: int | None = None,
        sort_order: int | None = None,
    ) -> dict[str, Any]:
        """Update an expense category (rename, change bucket, or set monthly budget in paise)."""
        auth = require_tool_scope(ctx, "update_expense_category")
        resolved_household = resolve_household_id(auth, household_id)
        kwargs: dict[str, Any] = {}
        if name is not None:
            kwargs["name"] = name
        if bucket is not None:
            kwargs["bucket"] = bucket
        if color is not None:
            kwargs["color"] = color
        if monthly_budget_paise is not None:
            kwargs["monthly_budget_paise"] = monthly_budget_paise
        if sort_order is not None:
            kwargs["sort_order"] = sort_order
        async with session_provider() as session:
            try:
                row = await expenses_service.update_category(
                    session, resolved_household, category_id, **kwargs
                )
            except DomainError as exc:
                raise ToolError(str(exc)) from exc
            return _category_dict(row)

    @mcp.tool()
    async def delete_expense_category(
        ctx: Context, category_id: int, household_id: int | None = None
    ) -> dict[str, Any]:
        """Delete an unused expense category by id."""
        auth = require_tool_scope(ctx, "delete_expense_category")
        resolved_household = resolve_household_id(auth, household_id)
        async with session_provider() as session:
            try:
                await expenses_service.delete_category(
                    session, resolved_household, category_id
                )
            except DomainError as exc:
                raise ToolError(str(exc)) from exc
            return {"status": "removed", "id": category_id}

    # --- Recurring Expenses ---

    @mcp.tool()
    async def list_recurring_expenses(
        ctx: Context, household_id: int | None = None
    ) -> list[dict[str, Any]]:
        """List recurring expenses and bills (amounts in integer paise)."""
        auth = require_tool_scope(ctx, "list_recurring_expenses")
        resolved_household = resolve_household_id(auth, household_id)
        async with session_provider() as session:
            rows = await recurring_service.list_recurring_expenses(
                session, resolved_household
            )
            return [_recurring_dict(row) for row in rows]

    @mcp.tool()
    async def create_recurring_expense(
        ctx: Context,
        label: str,
        amount_paise: int,
        day_of_month: int,
        next_due_date: date,
        household_id: int | None = None,
        category_id: int | None = None,
        owner: str | None = None,
        payment_method: str = "upi",
        credit_card_id: int | None = None,
        cadence: str = "monthly",
        note: str | None = None,
        active: bool = True,
    ) -> dict[str, Any]:
        """Create a recurring expense or bill template.

        amount_paise must be a positive integer in paise (100 paise = 1 INR).
        cadence: monthly, quarterly, or yearly. day_of_month: 1-31.
        """
        auth = require_tool_scope(ctx, "create_recurring_expense")
        resolved_household = resolve_household_id(auth, household_id)
        async with session_provider() as session:
            try:
                row = await recurring_service.create_recurring_expense(
                    session,
                    resolved_household,
                    label=label,
                    amount_paise=amount_paise,
                    category_id=category_id,
                    owner=owner,
                    payment_method=payment_method,
                    credit_card_id=credit_card_id,
                    cadence=cadence,
                    day_of_month=day_of_month,
                    next_due_date=next_due_date,
                    note=note,
                    active=active,
                )
            except DomainError as exc:
                raise ToolError(str(exc)) from exc
            return _recurring_dict(row)

    @mcp.tool()
    async def update_recurring_expense(
        ctx: Context,
        recurring_id: int,
        household_id: int | None = None,
        label: str | None = None,
        amount_paise: int | None = None,
        category_id: int | None = None,
        owner: str | None = None,
        payment_method: str | None = None,
        credit_card_id: int | None = None,
        cadence: str | None = None,
        day_of_month: int | None = None,
        next_due_date: date | None = None,
        note: str | None = None,
        active: bool | None = None,
    ) -> dict[str, Any]:
        """Update a recurring expense template (only provided non-null fields change).

        amount_paise is a positive integer in paise (100 paise = 1 INR).
        """
        auth = require_tool_scope(ctx, "update_recurring_expense")
        resolved_household = resolve_household_id(auth, household_id)
        kwargs: dict[str, Any] = {}
        if label is not None:
            kwargs["label"] = label
        if amount_paise is not None:
            kwargs["amount_paise"] = amount_paise
        if category_id is not None:
            kwargs["category_id"] = category_id
        if owner is not None:
            kwargs["owner"] = owner
        if payment_method is not None:
            kwargs["payment_method"] = payment_method
        if credit_card_id is not None:
            kwargs["credit_card_id"] = credit_card_id
        if cadence is not None:
            kwargs["cadence"] = cadence
        if day_of_month is not None:
            kwargs["day_of_month"] = day_of_month
        if next_due_date is not None:
            kwargs["next_due_date"] = next_due_date
        if note is not None:
            kwargs["note"] = note
        if active is not None:
            kwargs["active"] = active
        async with session_provider() as session:
            try:
                row = await recurring_service.update_recurring_expense(
                    session, resolved_household, recurring_id, **kwargs
                )
            except DomainError as exc:
                raise ToolError(str(exc)) from exc
            return _recurring_dict(row)

    @mcp.tool()
    async def delete_recurring_expense(
        ctx: Context, recurring_id: int, household_id: int | None = None
    ) -> dict[str, Any]:
        """Delete a recurring expense template by id."""
        auth = require_tool_scope(ctx, "delete_recurring_expense")
        resolved_household = resolve_household_id(auth, household_id)
        async with session_provider() as session:
            try:
                await recurring_service.delete_recurring_expense(
                    session, resolved_household, recurring_id
                )
            except DomainError as exc:
                raise ToolError(str(exc)) from exc
            return {"status": "removed", "id": recurring_id}

    @mcp.tool()
    async def log_recurring_expense(
        ctx: Context,
        recurring_id: int,
        on: date | None = None,
        household_id: int | None = None,
    ) -> dict[str, Any]:
        """Log a recurring expense as a real expense entry and advance next_due_date."""
        auth = require_tool_scope(ctx, "log_recurring_expense")
        resolved_household = resolve_household_id(auth, household_id)
        async with session_provider() as session:
            try:
                recurring, expense = await recurring_service.log_recurring_expense(
                    session, resolved_household, recurring_id, on=on
                )
            except DomainError as exc:
                raise ToolError(str(exc)) from exc
            return {
                "recurring_expense": _recurring_dict(recurring),
                "expense": _expense_dict(expense),
            }

    # --- Income Reads ---

    @mcp.tool()
    async def list_income(
        ctx: Context, household_id: int | None = None
    ) -> list[dict[str, Any]]:
        """List monthly take-home income records (amounts in integer paise)."""
        auth = require_tool_scope(ctx, "list_income")
        resolved_household = resolve_household_id(auth, household_id)
        async with session_provider() as session:
            rows = await income_service.list_income(session, resolved_household)
            return [_income_dict(row) for row in rows]

    @mcp.tool()
    async def get_latest_income(
        ctx: Context, household_id: int | None = None
    ) -> list[dict[str, Any]]:
        """Return the latest monthly take-home income record per owner (amounts in integer paise)."""
        auth = require_tool_scope(ctx, "get_latest_income")
        resolved_household = resolve_household_id(auth, household_id)
        async with session_provider() as session:
            rows = await income_service.latest_income_per_owner(
                session, resolved_household
            )
            return [_income_dict(row) for row in rows]
