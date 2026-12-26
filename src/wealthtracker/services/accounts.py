"""Account service: household, owners, password, sessions."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import func, select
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
    existing = await session.scalar(
        select(Owner).where(
            Owner.household_id == household_id, func.lower(Owner.name) == name.lower()
        )
    )
    if existing is not None:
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
        duplicate = await session.scalar(
            select(Owner).where(
                Owner.household_id == household_id,
                func.lower(Owner.name) == name.lower(),
                Owner.id != owner.id,
            )
        )
        if duplicate is not None:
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
    existing = await session.scalar(
        select(Owner).where(
            Owner.household_id == household_id, func.lower(Owner.name) == name.lower()
        )
    )
    if existing is None:
        raise DomainError("owner not found")
    return existing.name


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
