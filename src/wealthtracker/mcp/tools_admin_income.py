"""MCP tools for notifications, household/owners, custom views, snapshots, and itemized income."""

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
from wealthtracker.mcp.auth import MCPAuthContext, require_tool_scope, resolve_household_id
from wealthtracker.schemas import (
    CustomViewCreate,
    CustomViewOut,
    CustomViewUpdate,
    HouseholdOut,
    IncomeEntryOut,
    OwnerCreate,
    OwnerOut,
    OwnerUpdate,
    SnapshotOut,
)
from wealthtracker.services import accounts as accounts_service
from wealthtracker.services import history as history_service
from wealthtracker.services import income as income_service
from wealthtracker.services import reminders as reminders_service
from wealthtracker.services import views as views_service
from wealthtracker.services.errors import DomainError, NotFoundError

SessionProvider = Callable[[], AbstractAsyncContextManager[AsyncSession]]


def _require_notification_user_id(auth: MCPAuthContext) -> int:
    if auth.user_id is None:
        raise ToolError("notification dismissal requires a user-bound OAuth token")
    return auth.user_id


def register_admin_income_tools(mcp: MCPServer, session_provider: SessionProvider) -> None:
    """Register notifications, household/owners, custom views, snapshots, and income entry tools."""

    # --- Notifications ---

    @mcp.tool()
    async def list_notifications(
        ctx: Context,
        household_id: int | None = None,
        limit: int = 50,
        include_dismissed: bool = False,
    ) -> list[dict[str, Any]]:
        """List unresolved persisted reminder notifications for a household, newest first.

        When authenticated with a user-bound OAuth token, dismissed items are excluded
        unless ``include_dismissed`` is true.
        """
        auth = require_tool_scope(ctx, "list_notifications")
        resolved_household = resolve_household_id(auth, household_id)
        async with session_provider() as session:
            items = await reminders_service.list_notifications(
                session,
                resolved_household,
                limit=limit,
                stale_days=Settings().stale_valuation_days,
                user_id=auth.user_id,
                include_dismissed=include_dismissed,
            )
            return [item.model_dump(mode="json") for item in items]

    @mcp.tool()
    async def dismiss_notification(
        ctx: Context,
        key: str,
    ) -> dict[str, Any]:
        """Dismiss a reminder notification for the authenticated user (idempotent)."""
        auth = require_tool_scope(ctx, "dismiss_notification")
        user_id = _require_notification_user_id(auth)
        async with session_provider() as session:
            try:
                result = await reminders_service.dismiss_notification(session, user_id, key)
            except (ValueError, DomainError, NotFoundError) as exc:
                raise ToolError(str(exc)) from exc
            return result.model_dump(mode="json")

    @mcp.tool()
    async def dismiss_all_notifications(
        ctx: Context,
        household_id: int | None = None,
        item_keys: list[str] | None = None,
    ) -> dict[str, Any]:
        """Dismiss supplied notification keys or all active unresolved notifications for the user."""
        auth = require_tool_scope(ctx, "dismiss_all_notifications")
        resolved_household = resolve_household_id(auth, household_id)
        user_id = _require_notification_user_id(auth)
        async with session_provider() as session:
            try:
                result = await reminders_service.dismiss_all_notifications(
                    session,
                    resolved_household,
                    user_id,
                    item_keys=item_keys,
                    stale_days=Settings().stale_valuation_days,
                )
            except (ValueError, DomainError, NotFoundError) as exc:
                raise ToolError(str(exc)) from exc
            return result.model_dump(mode="json")

    @mcp.tool()
    async def restore_notification(
        ctx: Context,
        key: str,
    ) -> dict[str, Any]:
        """Restore (undismiss) a previously dismissed reminder notification (idempotent)."""
        auth = require_tool_scope(ctx, "restore_notification")
        user_id = _require_notification_user_id(auth)
        async with session_provider() as session:
            try:
                result = await reminders_service.restore_notification(session, user_id, key)
            except (ValueError, DomainError, NotFoundError) as exc:
                raise ToolError(str(exc)) from exc
            return result.model_dump(mode="json")

    # --- Household & Owners ---

    @mcp.tool()
    async def get_household(
        ctx: Context,
        household_id: int | None = None,
    ) -> dict[str, Any]:
        """Return household settings (name, timezone, FY start month, card-bill inclusion)."""
        auth = require_tool_scope(ctx, "get_household")
        resolved_household = resolve_household_id(auth, household_id)
        async with session_provider() as session:
            try:
                household = await accounts_service.get_household(session, resolved_household)
            except NotFoundError:
                return {"error": "household not found"}
            return HouseholdOut.model_validate(household).model_dump(mode="json")

    @mcp.tool()
    async def list_owners(
        ctx: Context,
        household_id: int | None = None,
    ) -> list[dict[str, Any]]:
        """List family member owners for a household."""
        auth = require_tool_scope(ctx, "list_owners")
        resolved_household = resolve_household_id(auth, household_id)
        async with session_provider() as session:
            rows = await accounts_service.list_owners(session, resolved_household)
            return [OwnerOut.model_validate(row).model_dump(mode="json") for row in rows]

    @mcp.tool()
    async def create_owner(
        ctx: Context,
        name: str,
        household_id: int | None = None,
    ) -> dict[str, Any]:
        """Add a family member owner to a household."""
        auth = require_tool_scope(ctx, "create_owner")
        resolved_household = resolve_household_id(auth, household_id)
        try:
            payload = OwnerCreate(name=name)
        except ValidationError as exc:
            raise ToolError(str(exc)) from exc
        async with session_provider() as session:
            try:
                owner = await accounts_service.create_owner(
                    session, resolved_household, payload, actor=auth.actor
                )
            except (DomainError, NotFoundError) as exc:
                raise ToolError(str(exc)) from exc
            return OwnerOut.model_validate(owner).model_dump(mode="json")

    @mcp.tool()
    async def update_owner(
        ctx: Context,
        owner_id: int,
        household_id: int | None = None,
        name: str | None = None,
        active: bool | None = None,
    ) -> dict[str, Any]:
        """Update a family member owner (rename or toggle active status)."""
        auth = require_tool_scope(ctx, "update_owner")
        resolved_household = resolve_household_id(auth, household_id)
        updates: dict[str, Any] = {}
        if name is not None:
            updates["name"] = name
        if active is not None:
            updates["active"] = active
        try:
            payload = OwnerUpdate(**updates)
        except ValidationError as exc:
            raise ToolError(str(exc)) from exc
        async with session_provider() as session:
            try:
                owner = await accounts_service.update_owner(
                    session, resolved_household, owner_id, payload, actor=auth.actor
                )
            except (DomainError, NotFoundError) as exc:
                raise ToolError(str(exc)) from exc
            return OwnerOut.model_validate(owner).model_dump(mode="json")

    # --- Custom Views ---

    @mcp.tool()
    async def list_custom_views(
        ctx: Context,
        household_id: int | None = None,
    ) -> list[dict[str, Any]]:
        """List saved custom views (named groups of family members)."""
        auth = require_tool_scope(ctx, "list_custom_views")
        resolved_household = resolve_household_id(auth, household_id)
        async with session_provider() as session:
            rows = await views_service.list_views(session, resolved_household)
            return [CustomViewOut.model_validate(row).model_dump(mode="json") for row in rows]

    @mcp.tool()
    async def create_custom_view(
        ctx: Context,
        name: str,
        members: list[str],
        household_id: int | None = None,
    ) -> dict[str, Any]:
        """Create a saved custom view grouping one or more family members."""
        auth = require_tool_scope(ctx, "create_custom_view")
        resolved_household = resolve_household_id(auth, household_id)
        try:
            payload = CustomViewCreate(name=name, members=members)
        except ValidationError as exc:
            raise ToolError(str(exc)) from exc
        async with session_provider() as session:
            try:
                view = await views_service.create_view(
                    session, resolved_household, payload, actor=auth.actor
                )
            except (DomainError, NotFoundError) as exc:
                raise ToolError(str(exc)) from exc
            return CustomViewOut.model_validate(view).model_dump(mode="json")

    @mcp.tool()
    async def update_custom_view(
        ctx: Context,
        view_id: int,
        household_id: int | None = None,
        name: str | None = None,
        members: list[str] | None = None,
    ) -> dict[str, Any]:
        """Update a saved custom view's name and/or member list."""
        auth = require_tool_scope(ctx, "update_custom_view")
        resolved_household = resolve_household_id(auth, household_id)
        updates: dict[str, Any] = {}
        if name is not None:
            updates["name"] = name
        if members is not None:
            updates["members"] = members
        try:
            payload = CustomViewUpdate(**updates)
        except ValidationError as exc:
            raise ToolError(str(exc)) from exc
        async with session_provider() as session:
            try:
                view = await views_service.update_view(
                    session, view_id, resolved_household, payload, actor=auth.actor
                )
            except (DomainError, NotFoundError) as exc:
                raise ToolError(str(exc)) from exc
            return CustomViewOut.model_validate(view).model_dump(mode="json")

    @mcp.tool()
    async def delete_custom_view(
        ctx: Context,
        view_id: int,
        household_id: int | None = None,
    ) -> dict[str, Any]:
        """Delete a saved custom view by id."""
        auth = require_tool_scope(ctx, "delete_custom_view")
        resolved_household = resolve_household_id(auth, household_id)
        async with session_provider() as session:
            try:
                await views_service.remove_view(
                    session, view_id, resolved_household, actor=auth.actor
                )
            except (DomainError, NotFoundError) as exc:
                raise ToolError(str(exc)) from exc
            return {"status": "removed", "id": view_id}

    # --- Snapshots ---

    @mcp.tool()
    async def create_net_worth_snapshot(
        ctx: Context,
        month: str,
        household_id: int | None = None,
        note: str | None = None,
    ) -> dict[str, Any]:
        """Generate or refresh a manual monthly net-worth snapshot (YYYY-MM).

        Locked snapshots are returned unchanged.
        """
        auth = require_tool_scope(ctx, "create_net_worth_snapshot")
        resolved_household = resolve_household_id(auth, household_id)
        async with session_provider() as session:
            try:
                snapshot = await history_service.generate_snapshot(
                    session,
                    resolved_household,
                    month=month,
                    note=note,
                    source="manual",
                )
            except DomainError as exc:
                raise ToolError(str(exc)) from exc
            return SnapshotOut.model_validate(snapshot).model_dump(mode="json")

    # --- Itemized Income Entries ---

    @mcp.tool()
    async def list_income_entries(
        ctx: Context,
        household_id: int | None = None,
        month: str | None = None,
        owner: str | None = None,
    ) -> list[dict[str, Any]]:
        """List itemized income entries, optionally filtered by month (YYYY-MM) and/or owner.

        Pass ``owner=""`` to filter to unassigned entries. Amounts are integer paise.
        """
        auth = require_tool_scope(ctx, "list_income_entries")
        resolved_household = resolve_household_id(auth, household_id)
        async with session_provider() as session:
            try:
                rows = await income_service.list_income_entries(
                    session, resolved_household, month=month, owner=owner
                )
            except DomainError as exc:
                raise ToolError(str(exc)) from exc
            return [IncomeEntryOut.model_validate(row).model_dump(mode="json") for row in rows]

    @mcp.tool()
    async def create_income_entry(
        ctx: Context,
        month: str,
        label: str,
        category: str,
        amount_paise: int,
        household_id: int | None = None,
        owner: str | None = None,
        received_on: date | None = None,
        note: str | None = None,
    ) -> dict[str, Any]:
        """Create an itemized income entry and sync the monthly take-home total.

        If the ``(month, owner)`` bucket has no itemized entries yet but has a legacy
        ``income_records`` total > 0, that legacy total is preserved as a ``Base income``
        entry before adding the new entry. Amounts are positive integer paise.
        category: salary, freelance, bonus, rental, dividend, interest, gift, or other.
        """
        auth = require_tool_scope(ctx, "create_income_entry")
        resolved_household = resolve_household_id(auth, household_id)
        async with session_provider() as session:
            try:
                entry = await income_service.create_income_entry(
                    session,
                    resolved_household,
                    month=month,
                    label=label,
                    category=category,
                    amount_paise=amount_paise,
                    owner=owner,
                    received_on=received_on,
                    note=note,
                )
            except (DomainError, NotFoundError) as exc:
                raise ToolError(str(exc)) from exc
            return IncomeEntryOut.model_validate(entry).model_dump(mode="json")

    @mcp.tool()
    async def update_income_entry(
        ctx: Context,
        entry_id: int,
        household_id: int | None = None,
        month: str | None = None,
        owner: str | None = None,
        label: str | None = None,
        category: str | None = None,
        amount_paise: int | None = None,
        received_on: date | None = None,
        note: str | None = None,
    ) -> dict[str, Any]:
        """Partially update an itemized income entry and resync monthly take-home totals.

        Only provided (non-null) fields are updated. Pass ``owner=""`` or ``note=""`` to
        clear those fields. Amounts are positive integer paise.
        """
        auth = require_tool_scope(ctx, "update_income_entry")
        resolved_household = resolve_household_id(auth, household_id)
        fields_set: set[str] = set()
        for key, value in (
            ("month", month),
            ("owner", owner),
            ("label", label),
            ("category", category),
            ("amount_paise", amount_paise),
            ("received_on", received_on),
            ("note", note),
        ):
            if value is not None:
                fields_set.add(key)
        async with session_provider() as session:
            try:
                entry = await income_service.update_income_entry(
                    session,
                    resolved_household,
                    entry_id,
                    month=month,
                    owner=owner,
                    label=label,
                    category=category,
                    amount_paise=amount_paise,
                    received_on=received_on,
                    note=note,
                    fields_set=fields_set,
                )
            except (DomainError, NotFoundError) as exc:
                raise ToolError(str(exc)) from exc
            return IncomeEntryOut.model_validate(entry).model_dump(mode="json")

    @mcp.tool()
    async def delete_income_entry(
        ctx: Context,
        entry_id: int,
        household_id: int | None = None,
    ) -> dict[str, Any]:
        """Delete an itemized income entry and resync the monthly take-home total."""
        auth = require_tool_scope(ctx, "delete_income_entry")
        resolved_household = resolve_household_id(auth, household_id)
        async with session_provider() as session:
            try:
                await income_service.delete_income_entry(
                    session, resolved_household, entry_id
                )
            except (DomainError, NotFoundError) as exc:
                raise ToolError(str(exc)) from exc
            return {"status": "removed", "id": entry_id}
