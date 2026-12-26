"""Account service: household, owners, password, sessions."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.auth.passwords import (
    hash_password,
    validate_password_strength,
    verify_password,
)
from wealthtracker.models import Household, Owner, User, UserSession
from wealthtracker.oauth import revoke_user_oauth_grants
from wealthtracker.schemas import HouseholdUpdate, OwnerCreate, OwnerUpdate
from wealthtracker.services.audit import record_activity
from wealthtracker.services.errors import DomainError, NotFoundError


async def get_household(session: AsyncSession, household_id: int) -> Household:
    household = await session.get(Household, household_id)
    if household is None:
        raise NotFoundError("household not found")
    return household


async def update_household(
    session: AsyncSession, household_id: int, payload: HouseholdUpdate
) -> Household:
    household = await get_household(session, household_id)
    for key, value in payload.model_dump(exclude_unset=True).items():
        if value is not None:
            setattr(household, key, value)
    await record_activity(
        session,
        household_id=household_id,
        action="household.updated",
        summary="Household settings updated",
    )
    await session.commit()
    return household


async def list_owners(session: AsyncSession, household_id: int) -> list[Owner]:
    query = select(Owner).where(Owner.household_id == household_id).order_by(Owner.id)
    return list((await session.execute(query)).scalars().all())


def _owner_key(name: str) -> str:
    """Unicode-aware case-insensitive key (Python casefold, not SQLite ASCII lower())."""
    return name.strip().casefold()


async def _household_owners(session: AsyncSession, household_id: int) -> list[Owner]:
    query = select(Owner).where(Owner.household_id == household_id).order_by(Owner.id)
    return list((await session.execute(query)).scalars().all())


async def _matching_owners(
    session: AsyncSession,
    household_id: int,
    name: str,
    *,
    exclude_id: int | None = None,
) -> list[Owner]:
    key = _owner_key(name)
    return [
        owner
        for owner in await _household_owners(session, household_id)
        if owner.id != exclude_id and _owner_key(owner.name) == key
    ]


async def create_owner(
    session: AsyncSession,
    household_id: int,
    payload: OwnerCreate,
    *,
    active: bool = True,
    commit: bool = True,
    audit: bool = True,
) -> Owner:
    name = payload.name.strip()
    if not name:
        raise DomainError("owner name is required")
    if await _matching_owners(session, household_id, name):
        raise DomainError("an owner with this name already exists")
    owner = Owner(household_id=household_id, name=name, active=active)
    session.add(owner)
    await session.flush()
    if audit:
        await record_activity(
            session,
            household_id=household_id,
            action="owner.created",
            summary=f"Owner {owner.name} added",
            entity_type="owner",
            entity_id=owner.id,
        )
    if commit:
        await session.commit()
    else:
        await session.flush()
    return owner


async def update_owner(
    session: AsyncSession, household_id: int, owner_id: int, payload: OwnerUpdate
) -> Owner:
    owner = await session.get(Owner, owner_id)
    if owner is None or owner.household_id != household_id:
        raise NotFoundError("owner not found")
    data = payload.model_dump(exclude_unset=True)
    if data.get("name") is not None:
        name = str(data["name"]).strip()
        if not name:
            raise DomainError("owner name is required")
        if await _matching_owners(session, household_id, name, exclude_id=owner.id):
            raise DomainError("an owner with this name already exists")
        data["name"] = name
    for key, value in data.items():
        if value is not None:
            setattr(owner, key, value)
    await session.commit()
    return owner


async def resolve_owner_name(
    session: AsyncSession, household_id: int, owner: str | None
) -> str | None:
    """Validate a family-member name against the household's owners; return canonical name."""
    if owner is None:
        return None
    name = owner.strip()
    if not name:
        return None
    matches = await _matching_owners(session, household_id, name)
    if not matches:
        raise DomainError("owner not found")
    if len(matches) > 1:
        raise DomainError(f"owner name is ambiguous in this household: {name}")
    return matches[0].name


MAX_OWNER_ALLOCATIONS = 100
MAX_OWNER_NAME_LENGTH = 80


async def normalize_owner_allocations(
    session: AsyncSession,
    household_id: int,
    allocations: Mapping[str, object] | None,
) -> dict[str, int]:
    """Validate and canonicalize asset ownership percentages for the household.

    An empty mapping means the asset is intentionally Unassigned and is valid. Any non-empty
    split must name existing household owners (active or inactive; canonicalized using Python
    Unicode casefold, matching ledger/import resolution; legacy ambiguous case-duplicate names
    are rejected), without duplicate names, with whole-number share percentages greater than 0
    and at most 100 that total exactly 100.
    """
    if allocations is None:
        return {}
    if not isinstance(allocations, Mapping):
        raise DomainError("owner_allocations must be an object mapping owner names to percentages")
    if len(allocations) > MAX_OWNER_ALLOCATIONS:
        raise DomainError(f"too many owner allocations (max {MAX_OWNER_ALLOCATIONS})")
    if not allocations:
        return {}

    owners = await _household_owners(session, household_id)
    owners_by_key: dict[str, Owner] = {}
    ambiguous_keys: set[str] = set()
    for owner in owners:
        key = _owner_key(owner.name)
        if key in owners_by_key:
            ambiguous_keys.add(key)
        else:
            owners_by_key[key] = owner
    normalized: dict[str, int] = {}
    seen: set[str] = set()
    total = 0
    for raw_name, raw_share in allocations.items():
        if not isinstance(raw_name, str):
            raise DomainError("owner names must be strings")
        name = raw_name.strip()
        if not name:
            raise DomainError("owner names must be non-empty")
        if len(name) > MAX_OWNER_NAME_LENGTH:
            raise DomainError(f"owner name is too long (max {MAX_OWNER_NAME_LENGTH})")
        key = _owner_key(name)
        if key in ambiguous_keys:
            raise DomainError(f"owner name is ambiguous in this household: {name}")
        matched_owner = owners_by_key.get(key)
        if matched_owner is None:
            raise DomainError(f"owner not found: {name}")
        canonical = matched_owner.name
        if key in seen:
            raise DomainError(f"duplicate owner allocation for {canonical}")
        seen.add(key)
        if isinstance(raw_share, bool) or not isinstance(raw_share, int):
            raise DomainError("owner share must be an integer percentage")
        if raw_share < 0:
            raise DomainError("owner share cannot be negative")
        if raw_share == 0:
            raise DomainError("owner share must be greater than 0")
        if raw_share > 100:
            raise DomainError("owner share must be at most 100")
        normalized[canonical] = raw_share
        total += raw_share
    if total != 100:
        raise DomainError(f"owner shares must total 100% (got {total}%)")
    return normalized


async def change_password(
    session: AsyncSession,
    user: User,
    current_password: str,
    new_password: str,
    keep_session_id: int,
) -> None:
    if not verify_password(current_password, user.password_hash):
        raise DomainError("current password is incorrect")
    if new_password == current_password:
        raise DomainError("new password must be different from the current password")
    try:
        validate_password_strength(new_password, email=user.email, name=user.name)
    except ValueError as exc:
        raise DomainError(str(exc)) from exc
    user.password_hash = hash_password(new_password)
    now = datetime.now(UTC)
    others = (
        await session.execute(
            select(UserSession).where(
                UserSession.user_id == user.id,
                UserSession.revoked_at.is_(None),
                UserSession.id != keep_session_id,
            )
        )
    ).scalars()
    for row in others:
        row.revoked_at = now
    await revoke_user_oauth_grants(session, user.id, now)
    await record_activity(
        session,
        household_id=user.household_id,
        action="user.password_changed",
        summary="Password changed",
    )
    await session.commit()


async def list_sessions(session: AsyncSession, user_id: int) -> list[UserSession]:
    query = (
        select(UserSession)
        .where(UserSession.user_id == user_id)
        .order_by(UserSession.id.desc())
    )
    return list((await session.execute(query)).scalars().all())


async def revoke_session(session: AsyncSession, user_id: int, session_id: int) -> None:
    row = await session.get(UserSession, session_id)
    if row is None or row.user_id != user_id:
        raise NotFoundError("session not found")
    row.revoked_at = datetime.now(UTC)
    await session.commit()
