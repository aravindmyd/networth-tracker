"""MCP tools for Credit Cards & Bills and Financial Goals."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from datetime import date
from typing import Any

from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.config import Settings
from wealthtracker.mcp.auth import require_tool_scope, resolve_household_id
from wealthtracker.schemas import (
    CreditCardBillSplitIn,
    CreditCardBillUpsert,
    CreditCardCreate,
    CreditCardUpdate,
    GoalCreate,
    GoalDetailOut,
    GoalLinkIn,
    GoalListOut,
    GoalSummaryOut,
    GoalUpdate,
)
from wealthtracker.services import credit_cards as credit_cards_service
from wealthtracker.services import goals as goals_service
from wealthtracker.services.errors import ConflictError, DomainError, NotFoundError

SessionFactory = Callable[[], AbstractAsyncContextManager[AsyncSession]]

_CARD_STATUSES = frozenset({"active", "closed"})
_GOAL_STATUSES = frozenset({"active", "achieved", "paused", "archived"})


def _reject_owner_and_view(owner: str | None, view_id: int | None) -> None:
    if owner and owner.strip() and view_id is not None:
        raise ToolError("use either owner or view_id, not both")


def register_cards_goals_tools(mcp: MCPServer, session_ctx: SessionFactory) -> None:
    """Register Credit Cards & Bills (9 tools) and Goals (6 tools) on ``mcp``."""

    # --- Credit Cards & Bills ---

    @mcp.tool()
    async def list_credit_cards(
        ctx: Context,
        household_id: int | None = None,
        status: str | None = None,
    ) -> list[dict[str, Any]]:
        """List credit cards for a household, optionally filtered by status (active/closed).

        Monetary fields are integer paise. Statement passwords and encrypted password blobs
        are never returned; only the boolean ``has_statement_password`` flag is included.
        """
        auth = require_tool_scope(ctx, "list_credit_cards")
        resolved_household = resolve_household_id(auth, household_id)
        if status is not None and status not in _CARD_STATUSES:
            raise ToolError("status must be one of: active, closed")
        async with session_ctx() as session:
            cards = await credit_cards_service.list_cards(
                session, resolved_household, status=status
            )
            return [card.model_dump(mode="json") for card in cards]

    @mcp.tool()
    async def create_credit_card(
        ctx: Context,
        name: str,
        due_day: int,
        household_id: int | None = None,
        issuer: str | None = None,
        last4: str | None = None,
        owner: str | None = None,
        credit_limit_paise: int | None = None,
        statement_day: int | None = None,
        annual_fee_paise: int = 0,
        fee_waiver_spend_paise: int | None = None,
        fee_renewal_month: int | None = None,
        notes: str | None = None,
        status: str = "active",
    ) -> dict[str, Any]:
        """Create a credit card for a household.

        All monetary amounts (``credit_limit_paise``, ``annual_fee_paise``,
        ``fee_waiver_spend_paise``) are integer paise. Statement passwords cannot be set or
        retrieved via MCP; manage them only through the interactive web session.
        """
        auth = require_tool_scope(ctx, "create_credit_card")
        resolved_household = resolve_household_id(auth, household_id)
        try:
            payload = CreditCardCreate(
                name=name,
                issuer=issuer,
                last4=last4,
                owner=owner,
                credit_limit_paise=credit_limit_paise,
                statement_day=statement_day,
                due_day=due_day,
                annual_fee_paise=annual_fee_paise,
                fee_waiver_spend_paise=fee_waiver_spend_paise,
                fee_renewal_month=fee_renewal_month,
                notes=notes,
                status=status,  # type: ignore[arg-type]
            )
        except ValidationError as exc:
            raise ToolError(str(exc)) from exc
        async with session_ctx() as session:
            try:
                card = await credit_cards_service.create_card(
                    session,
                    resolved_household,
                    payload,
                    secret_key=Settings().secret_key,
                )
            except (DomainError, NotFoundError) as exc:
                raise ToolError(str(exc)) from exc
            return card.model_dump(mode="json")

    @mcp.tool()
    async def update_credit_card(
        ctx: Context,
        card_id: int,
        household_id: int | None = None,
        name: str | None = None,
        issuer: str | None = None,
        last4: str | None = None,
        owner: str | None = None,
        credit_limit_paise: int | None = None,
        statement_day: int | None = None,
        due_day: int | None = None,
        annual_fee_paise: int | None = None,
        fee_waiver_spend_paise: int | None = None,
        fee_renewal_month: int | None = None,
        notes: str | None = None,
        status: str | None = None,
    ) -> dict[str, Any]:
        """Update a credit card, including closing/reopening (status) and fee waiver fields.

        Only provided (non-null) fields are updated. All monetary amounts are integer paise.
        Setting ``status`` to ``closed`` sets ``closed_on``; setting it back to ``active``
        clears ``closed_on``.
        """
        auth = require_tool_scope(ctx, "update_credit_card")
        resolved_household = resolve_household_id(auth, household_id)
        updates: dict[str, Any] = {}
        for key, value in (
            ("name", name),
            ("issuer", issuer),
            ("last4", last4),
            ("owner", owner),
            ("credit_limit_paise", credit_limit_paise),
            ("statement_day", statement_day),
            ("due_day", due_day),
            ("annual_fee_paise", annual_fee_paise),
            ("fee_waiver_spend_paise", fee_waiver_spend_paise),
            ("fee_renewal_month", fee_renewal_month),
            ("notes", notes),
            ("status", status),
        ):
            if value is not None:
                updates[key] = value
        try:
            payload = CreditCardUpdate(**updates)
        except ValidationError as exc:
            raise ToolError(str(exc)) from exc
        async with session_ctx() as session:
            try:
                card = await credit_cards_service.update_card(
                    session,
                    resolved_household,
                    card_id,
                    payload,
                    secret_key=Settings().secret_key,
                )
            except (DomainError, NotFoundError) as exc:
                raise ToolError(str(exc)) from exc
            return card.model_dump(mode="json")

    @mcp.tool()
    async def delete_credit_card(
        ctx: Context,
        card_id: int,
        household_id: int | None = None,
    ) -> dict[str, Any]:
        """Delete a credit card and all of its bills and splits."""
        auth = require_tool_scope(ctx, "delete_credit_card")
        resolved_household = resolve_household_id(auth, household_id)
        async with session_ctx() as session:
            try:
                await credit_cards_service.delete_card(
                    session, resolved_household, card_id
                )
            except (DomainError, NotFoundError) as exc:
                raise ToolError(str(exc)) from exc
            return {"status": "removed", "id": card_id}

    @mcp.tool()
    async def list_credit_card_bills(
        ctx: Context,
        household_id: int | None = None,
        billing_month: str | None = None,
        status: str | None = None,
    ) -> list[dict[str, Any]]:
        """List credit card bills for a household.

        Optional filters: ``billing_month`` (YYYY-MM) and ``status`` (unpaid/partial/paid).
        All monetary amounts are integer paise.
        """
        auth = require_tool_scope(ctx, "list_credit_card_bills")
        resolved_household = resolve_household_id(auth, household_id)
        async with session_ctx() as session:
            try:
                bills = await credit_cards_service.list_bills(
                    session,
                    resolved_household,
                    billing_month=billing_month,
                    status=status,
                )
            except (DomainError, NotFoundError) as exc:
                raise ToolError(str(exc)) from exc
            return [bill.model_dump(mode="json") for bill in bills]

    @mcp.tool()
    async def upsert_credit_card_bill(
        ctx: Context,
        card_id: int,
        billing_month: str,
        statement_amount_paise: int,
        household_id: int | None = None,
        statement_date: date | None = None,
        due_date: date | None = None,
        paid_amount_paise: int | None = None,
        paid_on: date | None = None,
        paid_via_app: str | None = None,
        paid_from_asset_id: int | None = None,
        status: str | None = None,
        note: str | None = None,
        splits: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Create or update a monthly statement bill for a credit card.

        ``billing_month`` must be YYYY-MM. All monetary amounts are integer paise.
        Each item in ``splits`` accepts ``member_label``, ``amount_paise``, optional
        ``reimbursed`` (bool), and optional ``note``.
        """
        auth = require_tool_scope(ctx, "upsert_credit_card_bill")
        resolved_household = resolve_household_id(auth, household_id)
        try:
            split_models = [CreditCardBillSplitIn(**item) for item in (splits or [])]
            payload = CreditCardBillUpsert(
                statement_date=statement_date,
                due_date=due_date,
                statement_amount_paise=statement_amount_paise,
                paid_amount_paise=paid_amount_paise,
                paid_on=paid_on,
                paid_via_app=paid_via_app,
                paid_from_asset_id=paid_from_asset_id,
                status=status,  # type: ignore[arg-type]
                note=note,
                splits=split_models,
            )
        except (TypeError, ValidationError) as exc:
            raise ToolError(str(exc)) from exc
        async with session_ctx() as session:
            try:
                bill = await credit_cards_service.upsert_bill(
                    session, resolved_household, card_id, billing_month, payload
                )
            except (DomainError, NotFoundError) as exc:
                raise ToolError(str(exc)) from exc
            return bill.model_dump(mode="json")

    @mcp.tool()
    async def mark_credit_card_bill_paid(
        ctx: Context,
        bill_id: int,
        paid_amount_paise: int,
        household_id: int | None = None,
        paid_on: date | None = None,
        paid_via_app: str | None = None,
        paid_from_asset_id: int | None = None,
    ) -> dict[str, Any]:
        """Record a payment on a credit card bill.

        ``paid_amount_paise`` is integer paise. When ``paid_from_asset_id`` points to a bank
        or cash asset and ``paid_amount_paise`` increases, a matching withdrawal entry is
        recorded in that asset's cash ledger.
        """
        auth = require_tool_scope(ctx, "mark_credit_card_bill_paid")
        resolved_household = resolve_household_id(auth, household_id)
        async with session_ctx() as session:
            try:
                bill = await credit_cards_service.mark_bill_paid(
                    session,
                    resolved_household,
                    bill_id,
                    paid_amount_paise=paid_amount_paise,
                    paid_on=paid_on,
                    paid_via_app=paid_via_app,
                    paid_from_asset_id=paid_from_asset_id,
                )
            except (DomainError, NotFoundError) as exc:
                raise ToolError(str(exc)) from exc
            return bill.model_dump(mode="json")

    @mcp.tool()
    async def toggle_credit_card_bill_split(
        ctx: Context,
        bill_id: int,
        split_id: int,
        reimbursed: bool,
        household_id: int | None = None,
    ) -> dict[str, Any]:
        """Toggle whether a credit card bill split has been reimbursed."""
        auth = require_tool_scope(ctx, "toggle_credit_card_bill_split")
        resolved_household = resolve_household_id(auth, household_id)
        async with session_ctx() as session:
            try:
                split = await credit_cards_service.toggle_split_reimbursed(
                    session, resolved_household, bill_id, split_id, reimbursed
                )
            except (DomainError, NotFoundError) as exc:
                raise ToolError(str(exc)) from exc
            return split.model_dump(mode="json")

    @mcp.tool()
    async def delete_credit_card_bill(
        ctx: Context,
        bill_id: int,
        household_id: int | None = None,
    ) -> dict[str, Any]:
        """Delete a credit card bill and its splits."""
        auth = require_tool_scope(ctx, "delete_credit_card_bill")
        resolved_household = resolve_household_id(auth, household_id)
        async with session_ctx() as session:
            try:
                await credit_cards_service.delete_bill(
                    session, resolved_household, bill_id
                )
            except (DomainError, NotFoundError) as exc:
                raise ToolError(str(exc)) from exc
            return {"status": "removed", "id": bill_id}

    # --- Goals ---

    @mcp.tool()
    async def list_goals(
        ctx: Context,
        household_id: int | None = None,
        status: str | None = None,
        owner: str | None = None,
        view_id: int | None = None,
    ) -> dict[str, Any]:
        """List financial goals with live progress derived from linked assets.

        Optional filters: ``status`` (active/achieved/paused/archived), and either ``owner``
        or ``view_id`` (not both). All monetary amounts are integer paise.
        """
        auth = require_tool_scope(ctx, "list_goals")
        resolved_household = resolve_household_id(auth, household_id)
        _reject_owner_and_view(owner, view_id)
        if status is not None and status not in _GOAL_STATUSES:
            raise ToolError("status must be one of: active, achieved, paused, archived")
        async with session_ctx() as session:
            try:
                data = await goals_service.list_goals(
                    session,
                    resolved_household,
                    status=status,
                    owner=owner,
                    view_id=view_id,
                )
            except (DomainError, NotFoundError) as exc:
                raise ToolError(str(exc)) from exc
            return GoalListOut.model_validate(data).model_dump(mode="json")

    @mcp.tool()
    async def get_goals_summary(
        ctx: Context,
        household_id: int | None = None,
        owner: str | None = None,
        view_id: int | None = None,
    ) -> dict[str, Any]:
        """Return aggregate rollup metrics across active goals in scope.

        Optional filters: either ``owner`` or ``view_id`` (not both). Each asset counts at
        most once toward ``total_current_paise``. All monetary amounts are integer paise.
        """
        auth = require_tool_scope(ctx, "get_goals_summary")
        resolved_household = resolve_household_id(auth, household_id)
        _reject_owner_and_view(owner, view_id)
        async with session_ctx() as session:
            try:
                data = await goals_service.goals_summary(
                    session,
                    resolved_household,
                    owner=owner,
                    view_id=view_id,
                )
            except (DomainError, NotFoundError) as exc:
                raise ToolError(str(exc)) from exc
            return GoalSummaryOut.model_validate(data).model_dump(mode="json")

    @mcp.tool()
    async def get_goal(
        ctx: Context,
        goal_id: int,
        household_id: int | None = None,
        owner: str | None = None,
        view_id: int | None = None,
    ) -> dict[str, Any]:
        """Return one financial goal with per-link asset contribution breakdown.

        Optional filters: either ``owner`` or ``view_id`` (not both). All monetary amounts
        are integer paise.
        """
        auth = require_tool_scope(ctx, "get_goal")
        resolved_household = resolve_household_id(auth, household_id)
        _reject_owner_and_view(owner, view_id)
        async with session_ctx() as session:
            try:
                data = await goals_service.get_goal(
                    session,
                    resolved_household,
                    goal_id,
                    owner=owner,
                    view_id=view_id,
                )
            except (DomainError, NotFoundError) as exc:
                raise ToolError(str(exc)) from exc
            return GoalDetailOut.model_validate(data).model_dump(mode="json")

    @mcp.tool()
    async def create_goal(
        ctx: Context,
        name: str,
        target_amount_paise: int,
        household_id: int | None = None,
        target_date: date | None = None,
        owner: str | None = None,
        status: str = "active",
        notes: str | None = None,
        sort_order: int = 0,
        links: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Create a financial goal with optional asset/category links.

        ``target_amount_paise`` is positive integer paise. Each link dict accepts
        ``link_type`` (``asset`` or ``category``), matching ``asset_id`` or ``category``,
        and ``allocation_pct`` (1-100, default 100).
        """
        auth = require_tool_scope(ctx, "create_goal")
        resolved_household = resolve_household_id(auth, household_id)
        try:
            link_models = [GoalLinkIn(**item) for item in (links or [])]
            payload = GoalCreate(
                name=name,
                target_amount_paise=target_amount_paise,
                target_date=target_date,
                owner=owner,
                status=status,  # type: ignore[arg-type]
                notes=notes,
                sort_order=sort_order,
                links=link_models,
            )
        except (TypeError, ValidationError) as exc:
            raise ToolError(str(exc)) from exc
        async with session_ctx() as session:
            try:
                data = await goals_service.create_goal(
                    session, resolved_household, payload
                )
            except (ConflictError, DomainError, NotFoundError) as exc:
                raise ToolError(str(exc)) from exc
            return GoalDetailOut.model_validate(data).model_dump(mode="json")

    @mcp.tool()
    async def update_goal(
        ctx: Context,
        goal_id: int,
        household_id: int | None = None,
        name: str | None = None,
        target_amount_paise: int | None = None,
        target_date: date | None = None,
        owner: str | None = None,
        status: str | None = None,
        notes: str | None = None,
        sort_order: int | None = None,
        links: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Update a financial goal and optionally replace its asset/category links.

        Only provided (non-null) fields are updated. All monetary amounts are integer paise.
        Passing ``links`` replaces all existing links for this goal.
        """
        auth = require_tool_scope(ctx, "update_goal")
        resolved_household = resolve_household_id(auth, household_id)
        updates: dict[str, Any] = {}
        for key, value in (
            ("name", name),
            ("target_amount_paise", target_amount_paise),
            ("target_date", target_date),
            ("owner", owner),
            ("status", status),
            ("notes", notes),
            ("sort_order", sort_order),
        ):
            if value is not None:
                updates[key] = value
        try:
            if links is not None:
                updates["links"] = [GoalLinkIn(**item) for item in links]
            payload = GoalUpdate(**updates)
        except (TypeError, ValidationError) as exc:
            raise ToolError(str(exc)) from exc
        async with session_ctx() as session:
            try:
                data = await goals_service.update_goal(
                    session, resolved_household, goal_id, payload
                )
            except (ConflictError, DomainError, NotFoundError) as exc:
                raise ToolError(str(exc)) from exc
            return GoalDetailOut.model_validate(data).model_dump(mode="json")

    @mcp.tool()
    async def delete_goal(
        ctx: Context,
        goal_id: int,
        household_id: int | None = None,
    ) -> dict[str, Any]:
        """Delete a financial goal and its links."""
        auth = require_tool_scope(ctx, "delete_goal")
        resolved_household = resolve_household_id(auth, household_id)
        async with session_ctx() as session:
            try:
                await goals_service.delete_goal(session, resolved_household, goal_id)
            except (DomainError, NotFoundError) as exc:
                raise ToolError(str(exc)) from exc
            return {"status": "removed", "id": goal_id}
