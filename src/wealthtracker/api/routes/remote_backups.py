"""Scheduled S3-compatible / Backblaze B2 remote backup routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.api.deps import get_current_owner, get_current_user, get_session
from wealthtracker.config import Settings
from wealthtracker.models import User
from wealthtracker.schemas import RemoteBackupRunOut, RemoteBackupStatusOut
from wealthtracker.services import remote_backup as remote_backup_service

router = APIRouter(prefix="/api/v1", tags=["backups"])


@router.get("/backups/status", response_model=RemoteBackupStatusOut)
async def get_remote_backup_status(
    user: User = Depends(get_current_user),
) -> RemoteBackupStatusOut:
    """Return non-secret configuration, schedule, and last-run status for S3/B2 backups."""
    del user
    settings = Settings()
    return remote_backup_service.get_remote_backup_status(settings)


@router.post("/backups/run", response_model=RemoteBackupRunOut)
async def run_remote_backup_now(
    user: User = Depends(get_current_owner),
    session: AsyncSession = Depends(get_session),
) -> RemoteBackupRunOut:
    """Trigger an immediate backup upload for the current household."""
    settings = Settings()
    household_id = user.household_id
    if session.in_transaction():
        await session.rollback()
    return await remote_backup_service.run_household_remote_backup(
        session,
        household_id,
        settings,
    )
