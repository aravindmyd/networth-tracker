"""Custom views: saved groups of family members for combined net-worth/list views."""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.models import CustomView
from wealthtracker.schemas import CustomViewCreate, CustomViewUpdate
from wealthtracker.services.accounts import resolve_owner_name
from wealthtracker.services.audit import record_activity
from wealthtracker.services.errors import DomainError, NotFoundError


async def list_views(session: AsyncSession, household_id: int) -> list[CustomView]:
    query = (
        select(CustomView)
        .where(CustomView.household_id == household_id)
        .order_by(func.lower(CustomView.name), CustomView.id)
    )
    return list((await session.execute(query)).scalars().all())


async def get_view(session: AsyncSession, view_id: int, household_id: int) -> CustomView:
    view = await session.get(CustomView, view_id)
    if view is None or view.household_id != household_id:
        raise NotFoundError("view not found")
    return view


async def _validated_name(
    session: AsyncSession, household_id: int, raw: str | None, exclude_id: int | None = None
) -> str:
    name = (raw or "").strip()
    if not name:
        raise DomainError("view name is required")
    if len(name) > 80:
        raise DomainError("view name is too long (max 80 characters)")
    query = select(CustomView).where(
        CustomView.household_id == household_id, func.lower(CustomView.name) == name.lower()
    )
    if exclude_id is not None:
        query = query.where(CustomView.id != exclude_id)
    if await session.scalar(query) is not None:
        raise DomainError("a view with this name already exists")
    return name


async def _validated_members(
    session: AsyncSession, household_id: int, raw_members: Sequence[str] | None
) -> list[str]:
    members: list[str] = []
    for raw in raw_members or []:
        resolved = await resolve_owner_name(session, household_id, raw)
        if resolved is None:
            continue
        if resolved not in members:
            members.append(resolved)
    if not members:
        raise DomainError("choose at least one family member")
    return members


async def create_view(
    session: AsyncSession,
    household_id: int,
    payload: CustomViewCreate,
    *,
    actor: str | None = None,
    commit: bool = True,
    audit: bool = True,
) -> CustomView:
    name = await _validated_name(session, household_id, payload.name)
    members = await _validated_members(session, household_id, payload.members)
    view = CustomView(household_id=household_id, name=name, members=members)
    session.add(view)
    await session.flush()
    if audit:
        await record_activity(
            session,
            household_id=household_id,
            action="view.created",
            summary=f"Custom view {view.name} added ({', '.join(members)})",
            entity_type="custom_view",
            entity_id=view.id,
            actor=actor,
        )
    if commit:
        await session.commit()
    else:
        await session.flush()
    return view


async def update_view(
    session: AsyncSession,
    view_id: int,
    household_id: int,
    payload: CustomViewUpdate,
    *,
    actor: str | None = None,
) -> CustomView:
    view = await get_view(session, view_id, household_id)
    data = payload.model_dump(exclude_unset=True)
    if "name" in data:
        view.name = await _validated_name(session, household_id, data["name"], exclude_id=view.id)
    if "members" in data:
        view.members = await _validated_members(session, household_id, data["members"])
    await session.flush()
    await record_activity(
        session,
        household_id=household_id,
        action="view.updated",
        summary=f"Custom view {view.name} updated",
        entity_type="custom_view",
        entity_id=view.id,
        actor=actor,
    )
    await session.commit()
    return view


async def remove_view(
    session: AsyncSession,
    view_id: int,
    household_id: int,
    *,
    actor: str | None = None,
) -> None:
    view = await get_view(session, view_id, household_id)
    name = view.name
    await session.delete(view)
    await record_activity(
        session,
        household_id=household_id,
        action="view.removed",
        summary=f"Custom view {name} removed",
        entity_type="custom_view",
        entity_id=view_id,
        actor=actor,
    )
    await session.commit()


async def view_members(session: AsyncSession, view_id: int, household_id: int) -> list[str]:
    """Resolve a custom view to its member names (canonical, non-empty)."""
    view = await get_view(session, view_id, household_id)
    members = [str(name) for name in (view.members or []) if str(name).strip()]
    if not members:
        raise DomainError("view has no family members")
    return members
