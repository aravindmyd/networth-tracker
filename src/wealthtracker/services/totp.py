"""Service layer for TOTP 2FA setup, verification, recovery codes, and disablement."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.auth.totp import (
    generate_recovery_codes,
    generate_totp_secret,
    hash_recovery_code,
    provisioning_uri,
    verify_and_consume_recovery_code,
    verify_totp_code,
)
from wealthtracker.models import User, UserTotp
from wealthtracker.services.audit import record_activity
from wealthtracker.services.errors import DomainError


async def _get_row(session: AsyncSession, user_id: int) -> UserTotp | None:
    return await session.scalar(select(UserTotp).where(UserTotp.user_id == user_id))


async def get_status(session: AsyncSession, user_id: int) -> dict[str, object]:
    row = await _get_row(session, user_id)
    if row is None or not row.enabled:
        return {"enabled": False, "enabled_at": None, "recovery_codes_remaining": 0}
    return {
        "enabled": True,
        "enabled_at": row.enabled_at.isoformat() if row.enabled_at else None,
        "recovery_codes_remaining": len(row.recovery_codes_json or []),
    }


async def is_enabled(session: AsyncSession, user_id: int) -> bool:
    row = await _get_row(session, user_id)
    return bool(row is not None and row.enabled)


async def begin_setup(session: AsyncSession, user: User) -> tuple[str, str]:
    existing = await _get_row(session, user.id)
    if existing is not None and existing.enabled:
        raise DomainError("2FA is already enabled for this account")
    secret = generate_totp_secret()
    if existing is None:
        session.add(
            UserTotp(
                user_id=user.id,
                secret=secret,
                enabled=False,
                last_used_step=None,
                recovery_codes_json=[],
            )
        )
    else:
        existing.secret = secret
        existing.last_used_step = None
        existing.recovery_codes_json = []
    await session.commit()
    return secret, provisioning_uri(secret, user.email)


async def confirm_setup(session: AsyncSession, user: User, code: str) -> list[str]:
    row = await _get_row(session, user.id)
    if row is None:
        raise DomainError("2FA setup has not been started")
    if row.enabled:
        raise DomainError("2FA is already enabled for this account")
    step = verify_totp_code(row.secret, code, last_used_step=row.last_used_step)
    if step is None:
        raise DomainError("Invalid verification code")
    codes = generate_recovery_codes()
    row.enabled = True
    row.enabled_at = datetime.now(UTC)
    row.last_used_step = step
    row.recovery_codes_json = [hash_recovery_code(c) for c in codes]
    await record_activity(
        session,
        household_id=user.household_id,
        action="auth.totp_enabled",
        summary=f"2FA enabled for {user.email}",
        entity_type="user",
        entity_id=user.id,
        actor=user.email,
    )
    await session.commit()
    return codes


async def verify_login_code(
    session: AsyncSession, user_id: int, code: str
) -> tuple[bool, str]:
    row = await _get_row(session, user_id)
    if row is None or not row.enabled:
        return True, ""
    step = verify_totp_code(row.secret, code, last_used_step=row.last_used_step)
    if step is not None:
        row.last_used_step = step
        await session.commit()
        return True, "totp"
    remaining = verify_and_consume_recovery_code(code, list(row.recovery_codes_json or []))
    if remaining is not None:
        row.recovery_codes_json = remaining
        await session.commit()
        return True, "recovery"
    return False, ""


async def regenerate_recovery_codes(
    session: AsyncSession, user: User, code: str
) -> list[str]:
    row = await _get_row(session, user.id)
    if row is None or not row.enabled:
        raise DomainError("2FA is not enabled for this account")
    step = verify_totp_code(row.secret, code, last_used_step=row.last_used_step)
    if step is None:
        raise DomainError("Invalid verification code")
    codes = generate_recovery_codes()
    row.last_used_step = step
    row.recovery_codes_json = [hash_recovery_code(c) for c in codes]
    await record_activity(
        session,
        household_id=user.household_id,
        action="auth.totp_recovery_regenerated",
        summary=f"2FA recovery codes regenerated for {user.email}",
        entity_type="user",
        entity_id=user.id,
        actor=user.email,
    )
    await session.commit()
    return codes


async def disable_totp(session: AsyncSession, user: User, code: str) -> None:
    row = await _get_row(session, user.id)
    if row is None or not row.enabled:
        raise DomainError("2FA is not enabled for this account")
    ok, _ = await verify_login_code(session, user.id, code)
    if not ok:
        raise DomainError("Invalid verification or recovery code")
    await session.delete(row)
    await record_activity(
        session,
        household_id=user.household_id,
        action="auth.totp_disabled",
        summary=f"2FA disabled for {user.email}",
        entity_type="user",
        entity_id=user.id,
        actor=user.email,
    )
    await session.commit()
