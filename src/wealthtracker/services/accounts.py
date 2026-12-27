"""Account service: household, owners, password, sessions."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.auth.passwords import (
    hash_password,
    validate_password_strength,
    verify_password,
)
from wealthtracker.auth.tokens import generate_token, hash_token
from wealthtracker.config import Settings
from wealthtracker.models import (
    AgentToken,
    Household,
    Owner,
    PasswordResetToken,
    User,
    UserSession,
)
from wealthtracker.oauth import revoke_user_oauth_grants
from wealthtracker.schemas import (
    HouseholdUpdate,
    HouseholdUserUpdate,
    OwnerCreate,
    OwnerUpdate,
)
from wealthtracker.services.agent_tokens import revoke_household_agent_tokens
from wealthtracker.services.audit import record_activity
from wealthtracker.services.errors import DomainError, NotFoundError


async def get_household(session: AsyncSession, household_id: int) -> Household:
    household = await session.get(Household, household_id)
    if household is None:
        raise NotFoundError("household not found")
    return household


async def update_household(
    session: AsyncSession,
    household_id: int,
    payload: HouseholdUpdate,
    *,
    actor: str | None = None,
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
        actor=actor,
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
    actor: str | None = None,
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
            actor=actor,
        )
    if commit:
        await session.commit()
    else:
        await session.flush()
    return owner


async def update_owner(
    session: AsyncSession,
    household_id: int,
    owner_id: int,
    payload: OwnerUpdate,
    *,
    actor: str | None = None,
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
    await record_activity(
        session,
        household_id=household_id,
        action="owner.updated",
        summary=f"Owner {owner.name} updated",
        entity_type="owner",
        entity_id=owner.id,
        actor=actor,
    )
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
    locked_user = await lock_user_for_update(session, user.id)
    if locked_user is not None:
        user = locked_user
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
    reset_tokens = (
        (
            await session.execute(
                select(PasswordResetToken).where(
                    PasswordResetToken.user_id == user.id,
                    PasswordResetToken.used_at.is_(None),
                    PasswordResetToken.revoked_at.is_(None),
                )
            )
        )
        .scalars()
        .all()
    )
    for token in reset_tokens:
        token.revoked_at = now
    await revoke_household_agent_tokens(session, user.household_id)
    await record_activity(
        session,
        household_id=user.household_id,
        action="user.password_changed",
        summary="Password changed",
        after={"password_reset_tokens_revoked": len(reset_tokens)},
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


def issue_user_session(
    session: AsyncSession,
    user: User,
    *,
    settings: Settings,
    ip: str | None = None,
    user_agent: str | None = None,
) -> tuple[str, str, int]:
    """Create a hashed session row and return (opaque token, csrf token, max_age seconds).

    Callers commit the surrounding transaction so session creation is atomic with the
    action that authorises it (login, registration, invite acceptance).
    """
    token = generate_token()
    csrf = generate_token()
    ttl_seconds = settings.session_ttl_days * 24 * 3600
    session.add(
        UserSession(
            user_id=user.id,
            token_hash=hash_token(token),
            csrf_token=csrf,
            expires_at=datetime.now(UTC) + timedelta(seconds=ttl_seconds),
            ip=ip,
            user_agent=(user_agent or "")[:255] or None,
        )
    )
    return token, csrf, ttl_seconds


async def list_household_users(session: AsyncSession, household_id: int) -> list[User]:
    query = select(User).where(User.household_id == household_id).order_by(User.id)
    return list((await session.execute(query)).scalars().all())


def household_lock_statement(household_id: int):
    """PostgreSQL row-lock query serializing owner-set / invite mutations per household."""
    return (
        select(Household)
        .where(Household.id == household_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


def user_lock_statement(user_id: int):
    """PostgreSQL row-lock query serializing credential issuance and revocation per user."""
    return (
        select(User)
        .where(User.id == user_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


def user_email_lock_statement(email: str):
    """PostgreSQL row-lock query used by login before issuing a session."""
    return (
        select(User)
        .where(User.email == email)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


async def lock_household_for_update(
    session: AsyncSession, household_id: int
) -> Household:
    household = await session.scalar(household_lock_statement(household_id))
    if household is None:
        raise NotFoundError("household not found")
    return household


async def lock_user_for_update(
    session: AsyncSession, user_id: int
) -> User | None:
    return await session.scalar(user_lock_statement(user_id))


async def lock_user_by_email_for_update(
    session: AsyncSession, email: str
) -> User | None:
    return await session.scalar(user_email_lock_statement(email))


async def _get_household_user(
    session: AsyncSession, household_id: int, user_id: int
) -> User:
    user = await session.get(User, user_id)
    if user is None or user.household_id != household_id:
        raise NotFoundError("user not found")
    return user


async def _locked_household_user(
    session: AsyncSession, household_id: int, user_id: int
) -> User:
    user = await lock_user_for_update(session, user_id)
    if user is None or user.household_id != household_id:
        raise NotFoundError("user not found")
    return user


async def _revoke_user_credentials(
    session: AsyncSession, user_id: int, now: datetime
) -> tuple[int, int, int, int]:
    """Revoke active sessions, OAuth grants/codes and pending password-reset tokens."""
    sessions = (
        (
            await session.execute(
                select(UserSession).where(
                    UserSession.user_id == user_id,
                    UserSession.revoked_at.is_(None),
                )
            )
        )
        .scalars()
        .all()
    )
    for row in sessions:
        row.revoked_at = now
    oauth_tokens, oauth_codes = await revoke_user_oauth_grants(session, user_id, now)
    reset_tokens = (
        (
            await session.execute(
                select(PasswordResetToken).where(
                    PasswordResetToken.user_id == user_id,
                    PasswordResetToken.used_at.is_(None),
                    PasswordResetToken.revoked_at.is_(None),
                )
            )
        )
        .scalars()
        .all()
    )
    for token in reset_tokens:
        token.revoked_at = now
    return len(sessions), oauth_tokens, oauth_codes, len(reset_tokens)


async def _revoke_created_agent_tokens(
    session: AsyncSession,
    household_id: int,
    user_id: int,
    *,
    reason: str,
    actor: str | None = None,
) -> int:
    """Revoke REST agent tokens created by a user who was deactivated or demoted."""
    tokens = (
        (
            await session.execute(
                select(AgentToken).where(
                    AgentToken.household_id == household_id,
                    AgentToken.created_by_user_id == user_id,
                    AgentToken.revoked.is_(False),
                )
            )
        )
        .scalars()
        .all()
    )
    for token in tokens:
        token.revoked = True
        await record_activity(
            session,
            household_id=household_id,
            action="agent.token_revoked",
            summary="Agent token revoked because its creator lost owner access",
            entity_type="agent_token",
            entity_id=token.id,
            actor=actor,
            after={"reason": reason},
        )
    return len(tokens)


async def update_household_user(
    session: AsyncSession,
    household_id: int,
    user_id: int,
    payload: HouseholdUserUpdate,
    *,
    actor: str | None = None,
    acting_user_id: int | None = None,
) -> User:
    """Owner-only role/active administration with last-active-owner protection.

    The household row is locked first (PostgreSQL ``FOR UPDATE``) so concurrent owner-set
    mutations serialize before counting remaining active owners; the target user row is also
    locked so concurrent login/OAuth issuance serializes with deactivation/role changes.
    """
    await lock_household_for_update(session, household_id)
    target = await _locked_household_user(session, household_id, user_id)
    data = payload.model_dump(exclude_unset=True)
    new_role = data.get("role")
    new_active = data.get("active")
    if new_role is None and new_active is None:
        raise DomainError("no changes supplied")
    if new_role is not None and new_role not in {"owner", "member"}:
        raise DomainError("role must be owner or member")

    old_role = target.role
    old_active = target.active
    resolved_role = new_role if new_role is not None else old_role
    resolved_active = new_active if new_active is not None else old_active
    if old_role == "owner" and old_active and (
        resolved_role != "owner" or not resolved_active
    ):
        other_owners = await session.scalar(
            select(func.count())
            .select_from(User)
            .where(
                User.household_id == household_id,
                User.id != target.id,
                User.role == "owner",
                User.active.is_(True),
            )
        )
        if not other_owners:
            raise DomainError("At least one active owner is required")
    if (
        resolved_active is False
        and old_active
        and acting_user_id is not None
        and target.id == acting_user_id
    ):
        raise DomainError("You cannot deactivate your own account")

    now = datetime.now(UTC)
    if new_role is not None and resolved_role != old_role:
        target.role = resolved_role
        role_after: dict[str, object] = {"role": resolved_role}
        if old_role == "owner" and resolved_role == "member":
            revoked_tokens = await _revoke_created_agent_tokens(
                session,
                household_id,
                target.id,
                reason="demoted",
                actor=actor,
            )
            role_after["agent_tokens_revoked"] = revoked_tokens
        await record_activity(
            session,
            household_id=household_id,
            action="user.role_changed",
            summary="Household member role changed",
            entity_type="user",
            entity_id=target.id,
            actor=actor,
            before={"role": old_role},
            after=role_after,
        )
    if new_active is not None and resolved_active != old_active:
        target.active = resolved_active
        if resolved_active:
            await record_activity(
                session,
                household_id=household_id,
                action="user.reactivated",
                summary="Household member reactivated",
                entity_type="user",
                entity_id=target.id,
                actor=actor,
            )
        else:
            (
                sessions_revoked,
                oauth_tokens,
                oauth_codes,
                reset_tokens,
            ) = await _revoke_user_credentials(session, target.id, now)
            revoked_tokens = await _revoke_created_agent_tokens(
                session,
                household_id,
                target.id,
                reason="deactivated",
                actor=actor,
            )
            await record_activity(
                session,
                household_id=household_id,
                action="user.deactivated",
                summary="Household member deactivated and signed out",
                entity_type="user",
                entity_id=target.id,
                actor=actor,
                after={
                    "sessions_revoked": sessions_revoked,
                    "oauth_tokens_revoked": oauth_tokens,
                    "oauth_codes_invalidated": oauth_codes,
                    "password_reset_tokens_revoked": reset_tokens,
                    "agent_tokens_revoked": revoked_tokens,
                },
            )
    await session.commit()
    return target


async def revoke_user_sessions(
    session: AsyncSession,
    household_id: int,
    user_id: int,
    *,
    actor: str | None = None,
) -> tuple[int, int, int, int]:
    """Revoke a household member's web sessions, OAuth grants and pending reset tokens."""
    target = await _locked_household_user(session, household_id, user_id)
    now = datetime.now(UTC)
    sessions_revoked, oauth_tokens, oauth_codes, reset_tokens = (
        await _revoke_user_credentials(session, target.id, now)
    )
    await record_activity(
        session,
        household_id=household_id,
        action="user.sessions_revoked",
        summary="Household member sessions revoked",
        entity_type="user",
        entity_id=target.id,
        actor=actor,
        after={
            "sessions_revoked": sessions_revoked,
            "oauth_tokens_revoked": oauth_tokens,
            "oauth_codes_invalidated": oauth_codes,
            "password_reset_tokens_revoked": reset_tokens,
        },
    )
    await session.commit()
    return sessions_revoked, oauth_tokens, oauth_codes, reset_tokens
