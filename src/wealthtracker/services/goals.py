"""Financial goals service: CRUD, progress math, overlap guard, and summary rollups.

Progress is derived live from active assets. Owner/view scope scales each asset's value by the
selected members' ``owner_allocations`` share before applying the link's allocation percentage.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.domain.business import owner_key
from wealthtracker.domain.dates import today_in
from wealthtracker.domain.money import round_paise
from wealthtracker.models import Asset, Goal, GoalLink, Household
from wealthtracker.schemas import GoalCreate, GoalLinkIn, GoalUpdate
from wealthtracker.services.accounts import resolve_owner_name
from wealthtracker.services.assets import effective_asset_values
from wealthtracker.services.audit import record_activity
from wealthtracker.services.errors import ConflictError, DomainError, NotFoundError
from wealthtracker.services.views import view_members

_PCT_ONE = Decimal("0.1")


@dataclass(frozen=True)
class _CleanLink:
    link_type: str
    asset_id: int | None
    category: str | None
    allocation_pct: int


@dataclass(frozen=True)
class _Contribution:
    link: GoalLink
    asset: Asset
    scoped_value_paise: int
    contributed_paise: int


@dataclass
class _Board:
    """Household goals with per-goal attributions for one scope and reference date."""

    goals: list[Goal]
    links: dict[int, list[GoalLink]]
    contributions: dict[int, list[_Contribution]]
    assets: dict[int, Asset]
    selected: set[str] | None
    today: date

    def in_scope(self, goal: Goal) -> bool:
        if self.selected is None:
            return True
        return goal.owner is not None and owner_key(goal.owner) in self.selected

    def current_paise(self, goal: Goal) -> int:
        return sum(item.contributed_paise for item in self.contributions.get(goal.id, []))

    def overlapping_asset_ids(self) -> list[int]:
        totals: dict[int, int] = {}
        for goal in self.goals:
            if goal.status != "active":
                continue
            for item in self.contributions.get(goal.id, []):
                asset_id = item.asset.id
                totals[asset_id] = totals.get(asset_id, 0) + item.link.allocation_pct
        return sorted(asset_id for asset_id, pct in totals.items() if pct > 100)


def _months_left(target_date: date, today: date) -> int:
    if target_date <= today:
        return 0
    months = (
        (target_date.year - today.year) * 12
        + (target_date.month - today.month)
        + (1 if target_date.day > today.day else 0)
    )
    return max(1, months)


def _progress_pct(current: int, target: int) -> float:
    value = (Decimal(current) * 100 / Decimal(target)).quantize(_PCT_ONE, ROUND_HALF_UP)
    return float(value)


def _pct_scale(value: int, pct: int) -> int:
    return int(round_paise(Decimal(value) * pct / Decimal(100)))


def _clean_name(raw: str) -> str:
    cleaned = raw.strip()
    if not cleaned:
        raise DomainError("Goal name is required")
    if len(cleaned) > 120:
        raise DomainError("Goal name must be at most 120 characters")
    return cleaned


def _clean_notes(raw: str | None) -> str | None:
    if raw is None:
        return None
    cleaned = raw.strip()
    if not cleaned:
        return None
    if len(cleaned) > 500:
        raise DomainError("notes must be at most 500 characters")
    return cleaned


def _validate_target(amount_paise: int) -> int:
    if amount_paise <= 0:
        raise DomainError("target_amount_paise must be greater than zero")
    return amount_paise


def _validate_status(status: str) -> str:
    if status not in ("active", "achieved", "paused", "archived"):
        raise DomainError(f"Invalid status '{status}'")
    return status


async def scope_keys(
    session: AsyncSession,
    household_id: int,
    *,
    owner: str | None = None,
    view_id: int | None = None,
) -> set[str] | None:
    """Return lower-cased member keys for an owner or saved-view scope (None = household)."""
    if view_id is not None:
        names = await view_members(session, view_id, household_id)
    elif owner and owner.strip():
        names = [owner.strip()]
    else:
        return None
    return {key for key in (owner_key(name) for name in names) if key}


async def _load_board(
    session: AsyncSession,
    household_id: int,
    *,
    selected: set[str] | None,
) -> _Board:
    timezone_name = await session.scalar(
        select(Household.timezone).where(Household.id == household_id)
    )
    today = today_in(timezone_name)
    goals = list(
        (
            await session.execute(
                select(Goal)
                .where(Goal.household_id == household_id)
                .order_by(Goal.sort_order, func.lower(Goal.name), Goal.id)
            )
        )
        .scalars()
        .all()
    )
    link_rows = (
        (
            await session.execute(
                select(GoalLink)
                .where(GoalLink.household_id == household_id)
                .order_by(GoalLink.id)
            )
        )
        .scalars()
        .all()
    )
    assets = list(
        (
            await session.execute(
                select(Asset).where(Asset.household_id == household_id).order_by(Asset.id)
            )
        )
        .scalars()
        .all()
    )
    assets_by_id = {asset.id: asset for asset in assets}
    active_by_category: dict[str, list[Asset]] = {}
    scoped_values: dict[int, int] = {}
    for asset in assets:
        if asset.status != "active":
            continue
        active_by_category.setdefault(asset.category, []).append(asset)
        value, _ = effective_asset_values(asset, today=today)
        if selected is None:
            scoped_values[asset.id] = value
        else:
            share = Decimal(0)
            for key, raw in (asset.owner_allocations or {}).items():
                if owner_key(str(key)) in selected and raw not in (None, ""):
                    share += Decimal(str(raw))
            scoped_values[asset.id] = int(round_paise(Decimal(value) * share / Decimal(100)))

    links: dict[int, list[GoalLink]] = {}
    for link in link_rows:
        links.setdefault(link.goal_id, []).append(link)

    contributions: dict[int, list[_Contribution]] = {}
    for goal in goals:
        goal_links = links.get(goal.id, [])
        direct_ids = {link.asset_id for link in goal_links if link.link_type == "asset"}
        items: list[_Contribution] = []
        for link in goal_links:
            if link.link_type == "asset":
                linked = assets_by_id.get(link.asset_id or 0)
                candidates = [linked] if linked is not None and linked.status == "active" else []
            else:
                candidates = [
                    asset
                    for asset in active_by_category.get(link.category or "", [])
                    if asset.id not in direct_ids
                ]
            for asset in candidates:
                scoped = scoped_values[asset.id]
                items.append(
                    _Contribution(
                        link=link,
                        asset=asset,
                        scoped_value_paise=scoped,
                        contributed_paise=_pct_scale(scoped, link.allocation_pct),
                    )
                )
        contributions[goal.id] = sorted(items, key=lambda item: (item.asset.id, item.link.id))

    return _Board(
        goals=goals,
        links=links,
        contributions=contributions,
        assets=assets_by_id,
        selected=selected,
        today=today,
    )


def _goal_payload(board: _Board, goal: Goal) -> dict[str, Any]:
    current = board.current_paise(goal)
    target = int(goal.target_amount_paise)
    remaining = max(0, target - current)
    months_left: int | None = None
    required: int | None = None
    past_due = False
    if goal.target_date is not None:
        months_left = _months_left(goal.target_date, board.today)
        if remaining == 0:
            required = 0
        elif months_left == 0:
            past_due = True
        else:
            required = -(-remaining // months_left)
    return {
        "id": goal.id,
        "household_id": goal.household_id,
        "name": goal.name,
        "target_amount_paise": target,
        "target_date": goal.target_date,
        "owner": goal.owner,
        "status": goal.status,
        "notes": goal.notes,
        "sort_order": goal.sort_order,
        "links": board.links.get(goal.id, []),
        "current_paise": current,
        "remaining_paise": remaining,
        "progress_pct": _progress_pct(current, target),
        "months_left": months_left,
        "required_monthly_paise": required,
        "past_due": past_due,
        "created_at": goal.created_at,
        "updated_at": goal.updated_at,
    }


def _goal_detail_payload(board: _Board, goal: Goal) -> dict[str, Any]:
    payload = _goal_payload(board, goal)
    breakdown: list[dict[str, Any]] = []
    for link in board.links.get(goal.id, []):
        items = [item for item in board.contributions.get(goal.id, []) if item.link.id == link.id]
        asset_name = None
        if link.link_type == "asset" and link.asset_id in board.assets:
            asset_name = board.assets[link.asset_id].name
        breakdown.append(
            {
                "link_id": link.id,
                "link_type": link.link_type,
                "asset_id": link.asset_id,
                "asset_name": asset_name,
                "category": link.category,
                "allocation_pct": link.allocation_pct,
                "asset_count": len(items),
                "scoped_value_paise": sum(item.scoped_value_paise for item in items),
                "contributed_paise": sum(item.contributed_paise for item in items),
            }
        )
    payload["breakdown"] = breakdown
    return payload


async def list_goals(
    session: AsyncSession,
    household_id: int,
    *,
    status: str | None = None,
    owner: str | None = None,
    view_id: int | None = None,
) -> dict[str, Any]:
    selected = await scope_keys(session, household_id, owner=owner, view_id=view_id)
    board = await _load_board(session, household_id, selected=selected)
    items = [
        _goal_payload(board, goal)
        for goal in board.goals
        if (status is None or goal.status == status) and board.in_scope(goal)
    ]
    return {"items": items, "overlapping_asset_ids": board.overlapping_asset_ids()}


async def get_goal(
    session: AsyncSession,
    household_id: int,
    goal_id: int,
    *,
    owner: str | None = None,
    view_id: int | None = None,
) -> dict[str, Any]:
    selected = await scope_keys(session, household_id, owner=owner, view_id=view_id)
    board = await _load_board(session, household_id, selected=selected)
    goal = next((row for row in board.goals if row.id == goal_id), None)
    if goal is None:
        raise NotFoundError("Goal not found")
    return _goal_detail_payload(board, goal)


async def goals_summary(
    session: AsyncSession,
    household_id: int,
    *,
    owner: str | None = None,
    view_id: int | None = None,
) -> dict[str, Any]:
    """Rollup over active goals in scope; each asset counts at most once per rollup."""
    selected = await scope_keys(session, household_id, owner=owner, view_id=view_id)
    board = await _load_board(session, household_id, selected=selected)
    active = [goal for goal in board.goals if goal.status == "active" and board.in_scope(goal)]

    total_target = 0
    total_remaining = 0
    total_required = 0
    attributed: dict[int, tuple[int, int]] = {}
    for goal in active:
        payload = _goal_payload(board, goal)
        total_target += payload["target_amount_paise"]
        total_remaining += payload["remaining_paise"]
        if payload["required_monthly_paise"] is not None:
            total_required += payload["required_monthly_paise"]
        for item in board.contributions.get(goal.id, []):
            scoped, summed = attributed.get(item.asset.id, (item.scoped_value_paise, 0))
            attributed[item.asset.id] = (scoped, summed + item.contributed_paise)
    total_current = sum(min(scoped, summed) for scoped, summed in attributed.values())

    return {
        "active_goal_count": len(active),
        "total_target_paise": total_target,
        "total_current_paise": total_current,
        "total_remaining_paise": total_remaining,
        "total_required_monthly_paise": total_required,
        "funded_pct": _progress_pct(total_current, total_target) if total_target > 0 else None,
    }


async def _clean_links(
    session: AsyncSession,
    household_id: int,
    links: Sequence[GoalLinkIn],
) -> list[_CleanLink]:
    cleaned: list[_CleanLink] = []
    seen_assets: set[int] = set()
    seen_categories: set[str] = set()
    for link in links:
        if link.link_type == "asset":
            if link.asset_id is None or link.category is not None:
                raise DomainError("asset links require asset_id and no category")
            if link.asset_id in seen_assets:
                raise DomainError("an asset can be linked to a goal only once")
            seen_assets.add(link.asset_id)
            cleaned.append(_CleanLink("asset", link.asset_id, None, link.allocation_pct))
        else:
            if link.category is None or link.asset_id is not None:
                raise DomainError("category links require category and no asset_id")
            category = str(link.category)
            if category in seen_categories:
                raise DomainError("a category can be linked to a goal only once")
            seen_categories.add(category)
            cleaned.append(_CleanLink("category", None, category, link.allocation_pct))

    if seen_assets:
        found = set(
            (
                await session.execute(
                    select(Asset.id).where(
                        Asset.household_id == household_id, Asset.id.in_(sorted(seen_assets))
                    )
                )
            )
            .scalars()
            .all()
        )
        if found != seen_assets:
            raise NotFoundError("Asset not found")
    return cleaned


async def _check_overlap(
    session: AsyncSession,
    household_id: int,
    *,
    goal_id: int | None,
    status: str,
    links: Sequence[_CleanLink],
) -> None:
    """Reject explicit asset allocations that push one asset past 100% across active goals."""
    if status != "active":
        return
    wanted: dict[int, int] = {
        link.asset_id: link.allocation_pct
        for link in links
        if link.link_type == "asset" and link.asset_id is not None
    }
    if not wanted:
        return
    query = (
        select(GoalLink.asset_id, GoalLink.allocation_pct, Goal.name)
        .join(Goal, GoalLink.goal_id == Goal.id)
        .where(
            GoalLink.household_id == household_id,
            Goal.household_id == household_id,
            GoalLink.link_type == "asset",
            GoalLink.asset_id.in_(sorted(wanted)),
            Goal.status == "active",
        )
    )
    if goal_id is not None:
        query = query.where(Goal.id != goal_id)
    existing: dict[int, list[tuple[str, int]]] = {}
    for asset_id, pct, name in (await session.execute(query)).all():
        if asset_id is None:
            continue
        existing.setdefault(asset_id, []).append((name, pct))
    for asset_id, pct in wanted.items():
        others = existing.get(asset_id, [])
        total = pct + sum(other_pct for _, other_pct in others)
        if total > 100:
            names = ", ".join(sorted(name for name, _ in others))
            raise ConflictError(
                f"Asset {asset_id} would be allocated {total}% across active goals "
                f"(also linked to: {names})"
            )


async def _replace_links(
    session: AsyncSession,
    household_id: int,
    goal_id: int,
    links: Sequence[_CleanLink],
) -> None:
    await session.execute(
        delete(GoalLink).where(GoalLink.goal_id == goal_id, GoalLink.household_id == household_id)
    )
    for link in links:
        session.add(
            GoalLink(
                household_id=household_id,
                goal_id=goal_id,
                link_type=link.link_type,
                asset_id=link.asset_id,
                category=link.category,
                allocation_pct=link.allocation_pct,
            )
        )


async def _goal_row(session: AsyncSession, household_id: int, goal_id: int) -> Goal:
    row = await session.scalar(
        select(Goal).where(Goal.id == goal_id, Goal.household_id == household_id)
    )
    if row is None:
        raise NotFoundError("Goal not found")
    return row


async def create_goal(
    session: AsyncSession,
    household_id: int,
    payload: GoalCreate,
    *,
    commit: bool = True,
    audit: bool = True,
) -> dict[str, Any]:
    name = _clean_name(payload.name)
    target = _validate_target(payload.target_amount_paise)
    status = _validate_status(payload.status)
    owner_name = await resolve_owner_name(session, household_id, payload.owner)
    links = await _clean_links(session, household_id, payload.links)
    await _check_overlap(session, household_id, goal_id=None, status=status, links=links)

    row = Goal(
        household_id=household_id,
        name=name,
        target_amount_paise=target,
        target_date=payload.target_date,
        owner=owner_name,
        status=status,
        notes=_clean_notes(payload.notes),
        sort_order=payload.sort_order,
    )
    session.add(row)
    await session.flush()
    await _replace_links(session, household_id, row.id, links)
    if audit:
        await record_activity(
            session,
            household_id=household_id,
            entity_type="goal",
            entity_id=row.id,
            action="goal.created",
            summary=f"Created goal '{row.name}' (target {row.target_amount_paise} paise)",
            after={
                "name": row.name,
                "target_amount_paise": row.target_amount_paise,
                "status": row.status,
                "owner": row.owner,
            },
        )
    if commit:
        await session.commit()
    else:
        await session.flush()
    return await get_goal(session, household_id, row.id)


async def update_goal(
    session: AsyncSession,
    household_id: int,
    goal_id: int,
    payload: GoalUpdate,
    *,
    commit: bool = True,
    audit: bool = True,
) -> dict[str, Any]:
    row = await _goal_row(session, household_id, goal_id)
    fields = payload.model_fields_set
    before = {
        "name": row.name,
        "target_amount_paise": row.target_amount_paise,
        "target_date": row.target_date.isoformat() if row.target_date else None,
        "owner": row.owner,
        "status": row.status,
    }

    if "name" in fields:
        if payload.name is None:
            raise DomainError("Goal name is required")
        row.name = _clean_name(payload.name)
    if "target_amount_paise" in fields:
        if payload.target_amount_paise is None:
            raise DomainError("target_amount_paise is required")
        row.target_amount_paise = _validate_target(payload.target_amount_paise)
    if "target_date" in fields:
        row.target_date = payload.target_date
    if "owner" in fields:
        row.owner = await resolve_owner_name(session, household_id, payload.owner)
    if "status" in fields:
        if payload.status is None:
            raise DomainError("status is required")
        row.status = _validate_status(payload.status)
    if "notes" in fields:
        row.notes = _clean_notes(payload.notes)
    if "sort_order" in fields:
        if payload.sort_order is None:
            raise DomainError("sort_order cannot be null")
        row.sort_order = payload.sort_order

    if payload.links is not None:
        links = await _clean_links(session, household_id, payload.links)
    else:
        current_links = (
            (await session.execute(select(GoalLink).where(GoalLink.goal_id == row.id)))
            .scalars()
            .all()
        )
        links = [
            _CleanLink(link.link_type, link.asset_id, link.category, link.allocation_pct)
            for link in current_links
        ]
    await _check_overlap(
        session, household_id, goal_id=row.id, status=row.status, links=links
    )

    if payload.links is not None:
        await _replace_links(session, household_id, row.id, links)
    after = {
        "name": row.name,
        "target_amount_paise": row.target_amount_paise,
        "target_date": row.target_date.isoformat() if row.target_date else None,
        "owner": row.owner,
        "status": row.status,
    }
    if audit:
        await record_activity(
            session,
            household_id=household_id,
            entity_type="goal",
            entity_id=row.id,
            action="goal.updated",
            summary=f"Updated goal '{row.name}'",
            before=before,
            after=after,
        )
    if commit:
        await session.commit()
    else:
        await session.flush()
    return await get_goal(session, household_id, row.id)


async def delete_goal(session: AsyncSession, household_id: int, goal_id: int) -> None:
    row = await _goal_row(session, household_id, goal_id)
    name = row.name
    await record_activity(
        session,
        household_id=household_id,
        entity_type="goal",
        entity_id=row.id,
        action="goal.removed",
        summary=f"Removed goal '{name}'",
        before={"name": name, "target_amount_paise": row.target_amount_paise},
    )
    await session.execute(
        delete(GoalLink).where(GoalLink.goal_id == row.id, GoalLink.household_id == household_id)
    )
    await session.delete(row)
    await session.commit()
