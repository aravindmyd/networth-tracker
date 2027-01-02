"""Scheduled S3-compatible / Backblaze B2 remote backup routes."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.api.deps import get_current_owner, get_current_user, get_session
from wealthtracker.auth.secrets import encrypt_backup_secret_key
from wealthtracker.config import Settings
from wealthtracker.models import BackupConfig, User
from wealthtracker.schemas import (
    BackupConfigIn,
    BackupConfigOut,
    BackupTestIn,
    BackupTestOut,
    RemoteBackupRunOut,
    RemoteBackupStatusOut,
)
from wealthtracker.services import remote_backup as remote_backup_service
from wealthtracker.services.errors import DomainError

router = APIRouter(prefix="/api/v1", tags=["backups"])


@router.get("/backups/status", response_model=RemoteBackupStatusOut)
async def get_remote_backup_status(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> RemoteBackupStatusOut:
    """Return non-secret configuration, schedule, and last-run status for S3/B2 backups."""
    settings = Settings()
    resolved = await remote_backup_service.resolve_backup_settings(
        session, user.household_id, settings
    )
    return remote_backup_service.get_remote_backup_status(settings, resolved=resolved)


@router.get("/backups/config", response_model=BackupConfigOut)
async def get_backup_config(
    user: User = Depends(get_current_owner),
    session: AsyncSession = Depends(get_session),
) -> BackupConfigOut:
    """Return effective S3/B2 backup configuration (owner-only, secret key never returned)."""
    settings = Settings()
    resolved = await remote_backup_service.resolve_backup_settings(
        session, user.household_id, settings
    )
    return resolved.to_public_out()


@router.put("/backups/config", response_model=BackupConfigOut)
async def save_backup_config(
    payload: BackupConfigIn,
    user: User = Depends(get_current_owner),
    session: AsyncSession = Depends(get_session),
) -> BackupConfigOut:
    """Create or update household S3/B2 backup configuration with encrypted secret key."""
    settings = Settings()
    endpoint_url = remote_backup_service.validate_backup_endpoint_url(payload.endpoint_url)
    region = payload.region.strip() or "us-east-1"
    bucket = payload.bucket.strip()
    prefix = payload.prefix.strip().strip("/")
    access_key_id = payload.access_key_id.strip()
    if not bucket or not access_key_id:
        raise DomainError("Bucket and access key ID are required")

    row = await session.scalar(
        select(BackupConfig).where(BackupConfig.household_id == user.household_id)
    )
    submitted_secret = (
        payload.secret_access_key.strip() if payload.secret_access_key is not None else ""
    )
    if row is None:
        if not submitted_secret:
            raise DomainError("Secret access key is required when configuring cloud backups")
        row = BackupConfig(
            household_id=user.household_id,
            enabled=payload.enabled,
            endpoint_url=endpoint_url,
            region=region,
            bucket=bucket,
            prefix=prefix,
            access_key_id=access_key_id,
            secret_access_key_enc=encrypt_backup_secret_key(
                submitted_secret, settings.secret_key
            ),
            schedule_time_ist=payload.schedule_time_ist,
            retention_count=payload.retention_count,
            include_media=payload.include_media,
            updated_at=datetime.now(UTC),
        )
        session.add(row)
    else:
        row.enabled = payload.enabled
        row.endpoint_url = endpoint_url
        row.region = region
        row.bucket = bucket
        row.prefix = prefix
        row.access_key_id = access_key_id
        if submitted_secret:
            row.secret_access_key_enc = encrypt_backup_secret_key(
                submitted_secret, settings.secret_key
            )
        elif not row.secret_access_key_enc:
            raise DomainError("Secret access key is required when configuring cloud backups")
        row.schedule_time_ist = payload.schedule_time_ist
        row.retention_count = payload.retention_count
        row.include_media = payload.include_media
        row.updated_at = datetime.now(UTC)

    await session.commit()
    resolved = await remote_backup_service.resolve_backup_settings(
        session, user.household_id, settings
    )
    return resolved.to_public_out()


@router.delete("/backups/config", response_model=BackupConfigOut)
async def delete_backup_config(
    user: User = Depends(get_current_owner),
    session: AsyncSession = Depends(get_session),
) -> BackupConfigOut:
    """Remove saved UI backup configuration (falls back to .env if configured)."""
    settings = Settings()
    row = await session.scalar(
        select(BackupConfig).where(BackupConfig.household_id == user.household_id)
    )
    if row is not None:
        await session.delete(row)
        await session.commit()
    resolved = await remote_backup_service.resolve_backup_settings(
        session, user.household_id, settings
    )
    return resolved.to_public_out()


@router.post("/backups/config/test", response_model=BackupTestOut)
async def test_backup_config(
    payload: BackupTestIn | None = None,
    user: User = Depends(get_current_owner),
    session: AsyncSession = Depends(get_session),
) -> BackupTestOut:
    """Test supplied S3/B2 credentials or saved configuration with a lightweight list call."""
    settings = Settings()
    saved = await remote_backup_service.resolve_backup_settings(
        session, user.household_id, settings
    )
    body = payload or BackupTestIn()
    endpoint_url = (
        body.endpoint_url.strip()
        if body.endpoint_url and body.endpoint_url.strip()
        else saved.endpoint_url
    )
    region = body.region.strip() if body.region and body.region.strip() else saved.region
    bucket = body.bucket.strip() if body.bucket and body.bucket.strip() else saved.bucket
    prefix = body.prefix.strip().strip("/") if body.prefix is not None else saved.prefix
    access_key_id = (
        body.access_key_id.strip()
        if body.access_key_id and body.access_key_id.strip()
        else saved.access_key_id
    )
    secret_access_key = (
        body.secret_access_key.strip()
        if body.secret_access_key and body.secret_access_key.strip()
        else saved.secret_access_key
    )
    candidate = remote_backup_service.ResolvedBackupConfig(
        source=saved.source,
        enabled=saved.enabled,
        endpoint_url=endpoint_url,
        region=region or "us-east-1",
        bucket=bucket,
        prefix=prefix,
        access_key_id=access_key_id,
        secret_access_key=secret_access_key,
        schedule_time_ist=saved.schedule_time_ist,
        retention_count=saved.retention_count,
        include_media=saved.include_media,
    )
    return await remote_backup_service.test_backup_connection(candidate, settings)


@router.post("/backups/run", response_model=RemoteBackupRunOut)
async def run_remote_backup_now(
    user: User = Depends(get_current_owner),
    session: AsyncSession = Depends(get_session),
) -> RemoteBackupRunOut:
    """Trigger an immediate backup upload for the current household."""
    settings = Settings()
    household_id = user.household_id
    resolved = await remote_backup_service.resolve_backup_settings(
        session, household_id, settings
    )
    if session.in_transaction():
        await session.rollback()
    return await remote_backup_service.run_household_remote_backup(
        session,
        household_id,
        settings,
        resolved=resolved,
    )
