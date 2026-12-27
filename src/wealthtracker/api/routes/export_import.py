"""Household backup/export and import routes."""

from __future__ import annotations

import contextlib
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.background import BackgroundTask

from wealthtracker.api.deps import (
    get_current_owner,
    get_current_session,
    get_current_user,
    get_session,
)
from wealthtracker.auth.passwords import verify_password
from wealthtracker.auth.rate_limit import full_restore_rate_limiter, normalize_client_ip
from wealthtracker.config import Settings
from wealthtracker.models import User, UserSession
from wealthtracker.schemas import (
    FULL_RESTORE_CONFIRMATION,
    CsvImportResult,
    ExportPayload,
    FullBackupConfigOut,
    ImportResult,
)
from wealthtracker.services import audit as audit_service
from wealthtracker.services import csv_import as csv_import_service
from wealthtracker.services import export_import as transfer_service
from wealthtracker.services import full_backup as full_backup_service
from wealthtracker.services.errors import DomainError, NotFoundError
from wealthtracker.services.full_backup import FullBackupError

router = APIRouter(prefix="/api/v1", tags=["import-export"])

_CSV_IMPORT_REQUEST_BODY = {
    "requestBody": {
        "required": True,
        "content": {
            "text/csv": {
                "schema": {
                    "type": "string",
                    "description": "Raw UTF-8 CSV file matching the module template.",
                },
                "example": "category,name\ncash,Wallet\n",
            }
        },
    }
}


@router.get("/export", response_model=ExportPayload)
async def export_household(
    response: Response,
    user: User = Depends(get_current_owner),
    session: AsyncSession = Depends(get_session),
) -> ExportPayload:
    """Download a full, versioned JSON backup of the current household."""
    payload = await transfer_service.build_export(session, user.household_id)
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    response.headers["Content-Disposition"] = (
        f'attachment; filename="wealth-tracker-backup-{stamp}.json"'
    )
    return payload


@router.get("/export/{module}.csv")
async def export_module(
    module: str,
    user: User = Depends(get_current_owner),
    session: AsyncSession = Depends(get_session),
) -> Response:
    """Download one module as a UTF-8 CSV (amounts are integer paise)."""
    content = await transfer_service.export_module_csv(session, user.household_id, module)
    return Response(
        content=content,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="wealth-tracker-{module}.csv"'
        },
    )


@router.get("/import/{module}/template.csv")
async def import_template(
    module: str,
    user: User = Depends(get_current_user),
) -> Response:
    """Download a headers-only CSV import template for one supported module."""
    del user
    content = csv_import_service.template_csv(module)
    return Response(
        content=content,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="wealth-tracker-{module}-template.csv"'
        },
    )


@router.post(
    "/import/{module}.csv",
    response_model=CsvImportResult,
    openapi_extra=_CSV_IMPORT_REQUEST_BODY,
)
async def import_module_csv(
    module: str,
    request: Request,
    dry_run: bool = True,
    user: User = Depends(get_current_owner),
    session: AsyncSession = Depends(get_session),
) -> CsvImportResult:
    """Validate (dry-run, default) or atomically import one module CSV.

    The request body is the raw UTF-8 CSV text with `Content-Type: text/csv`.
    """
    if module not in csv_import_service.CSV_IMPORT_MODULES:
        raise NotFoundError("unknown import module")
    content_type = request.headers.get("content-type", "")
    media_type = content_type.split(";", 1)[0].strip().lower()
    if media_type != "text/csv":
        raise HTTPException(status_code=415, detail="Content-Type must be text/csv")
    body = await request.body()
    return await csv_import_service.import_module_csv(
        session,
        user.household_id,
        module,
        body,
        dry_run=dry_run,
        actor=user.name or user.email,
    )


@router.post("/import", response_model=ImportResult)
async def import_household(
    payload: ExportPayload,
    mode: Literal["merge", "replace"] = "merge",
    confirm: str | None = None,
    user: User = Depends(get_current_owner),
    session: AsyncSession = Depends(get_session),
) -> ImportResult:
    """Import a previously exported JSON backup (metadata-only attachments).

    `mode=merge` (default) is additive/safe; `mode=replace` is destructive and requires
    `confirm=replace` as an explicit confirmation. Uploaded images/documents are skipped;
    use the full backup restore endpoint to restore binaries.
    """
    if mode == "replace" and confirm != "replace":
        raise DomainError("replace mode requires confirm=replace")
    return await transfer_service.import_payload(
        session,
        user.household_id,
        payload,
        mode=mode,
        actor=user.name or user.email,
    )


def _require_owner(user: User) -> None:
    if user.role != "owner":
        raise HTTPException(
            status_code=403,
            detail="Only the household owner can download or restore full backups",
        )


async def _record_full_restore_failed(
    session: AsyncSession, household_id: int, actor: str | None
) -> None:
    """Best-effort failed-restore audit after rollback; never stores raw error details."""
    try:
        with contextlib.suppress(Exception):
            await session.rollback()
        await audit_service.record_activity(
            session,
            household_id=household_id,
            action="household.full_restore_failed",
            summary="Full household backup restore failed; no changes were saved",
            actor=actor,
            source="web",
        )
        await session.commit()
    except Exception:  # noqa: BLE001
        with contextlib.suppress(Exception):
            await session.rollback()


def _unlink_quietly(path: Path) -> None:
    with contextlib.suppress(OSError):
        path.unlink(missing_ok=True)


def _stream_and_remove(path: Path) -> Iterator[bytes]:
    try:
        with path.open("rb") as handle:
            while True:
                chunk = handle.read(64 * 1024)
                if not chunk:
                    break
                yield chunk
    finally:
        _unlink_quietly(path)


@router.get("/backup/full/config", response_model=FullBackupConfigOut)
async def full_backup_config(
    pair: tuple[User, UserSession] = Depends(get_current_session),
) -> FullBackupConfigOut:
    """Return configured full backup limits for the Settings UI (owner-only cookie session)."""
    user, _ = pair
    _require_owner(user)
    settings = Settings()
    return FullBackupConfigOut(
        full_backup_max_bytes=settings.full_backup_max_bytes,
        full_backup_max_uncompressed_bytes=settings.full_backup_max_uncompressed_bytes,
        full_backup_max_files=settings.full_backup_max_files,
        full_backup_max_compression_ratio=settings.full_backup_max_compression_ratio,
    )


@router.get(
    "/backup/full",
    responses={
        200: {
            "description": "Portable full household backup ZIP (ledger JSON + uploads).",
            "content": {
                "application/zip": {"schema": {"type": "string", "format": "binary"}}
            },
        },
        403: {"description": "Owner role required"},
        413: {"description": "Configured full backup limits exceeded"},
    },
)
async def download_full_backup(
    pair: tuple[User, UserSession] = Depends(get_current_session),
    session: AsyncSession = Depends(get_session),
) -> StreamingResponse:
    """Download a full household backup ZIP including uploaded images and documents."""
    user, _ = pair
    _require_owner(user)
    settings = Settings()
    try:
        archive = await full_backup_service.build_full_backup(
            session,
            user.household_id,
            uploads_dir=settings.uploads_dir,
            settings=settings,
        )
    except FullBackupError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    try:
        await audit_service.record_activity(
            session,
            household_id=user.household_id,
            action="household.full_backup_downloaded",
            summary="Full household backup downloaded",
            actor=user.name or user.email,
            source="web",
        )
        await session.commit()
    except Exception:
        _unlink_quietly(archive.path)
        with contextlib.suppress(Exception):
            await session.rollback()
        raise
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    filename = f"wealth-tracker-full-backup-{stamp}.zip"
    return StreamingResponse(
        _stream_and_remove(archive.path),
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Content-Length": str(archive.size_bytes),
        },
        background=BackgroundTask(_unlink_quietly, archive.path),
    )


@router.post("/restore/full", response_model=ImportResult)
async def restore_full_backup(
    request: Request,
    file: UploadFile = File(..., description="Full backup ZIP downloaded from this app."),
    confirmation: str = Form(
        ...,
        max_length=32,
        description="Type REPLACE exactly to confirm replacing this household's ledger and uploads.",
    ),
    password: SecretStr = Form(..., description="Current account password for re-verification."),
    pair: tuple[User, UserSession] = Depends(get_current_session),
    session: AsyncSession = Depends(get_session),
) -> ImportResult:
    """Atomically restore a full household backup ZIP (destructive replace).

    Cookie session + CSRF only; owner role required. The entire archive (manifest, ledger
    JSON, media sizes/checksums/content) is validated and staged before any DB/uploads
    mutation. Requires the exact typed confirmation REPLACE and the current account
    password; failed password/confirmation attempts are rate limited.
    """
    user, _ = pair
    _require_owner(user)
    household_id = user.household_id
    settings = Settings()
    actor = user.name or user.email
    limiter_key = (
        f"{normalize_client_ip(request.client.host if request.client else None)}"
        f"|{user.email.strip().lower()}"
    )
    decision = await full_restore_rate_limiter.hit(
        limiter_key,
        max_requests=settings.auth_max_login_attempts,
        window_seconds=settings.auth_login_window_seconds,
    )
    if not decision.allowed:
        raise HTTPException(
            status_code=429,
            detail="Too many full restore attempts. Try again later.",
            headers={"Retry-After": str(decision.retry_after or 1)},
        )
    if confirmation != FULL_RESTORE_CONFIRMATION:
        await _record_full_restore_failed(session, household_id, actor)
        raise HTTPException(
            status_code=400,
            detail=(
                f"Type {FULL_RESTORE_CONFIRMATION} exactly to confirm restoring the full backup"
            ),
        )
    if not verify_password(password.get_secret_value(), user.password_hash):
        await _record_full_restore_failed(session, household_id, actor)
        raise HTTPException(status_code=400, detail="Current password is incorrect")

    archive_path: Path | None = None
    try:
        archive_path = await full_backup_service.spool_upload_to_temp(
            file, max_bytes=settings.full_backup_max_bytes
        )
        result = await full_backup_service.restore_full_backup(
            session,
            household_id,
            archive_path,
            uploads_dir=settings.uploads_dir,
            settings=settings,
            actor=actor,
        )
    except FullBackupError as exc:
        await _record_full_restore_failed(session, household_id, actor)
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    except DomainError:
        await _record_full_restore_failed(session, household_id, actor)
        raise
    except Exception:
        await _record_full_restore_failed(session, household_id, actor)
        raise
    finally:
        if archive_path is not None:
            _unlink_quietly(archive_path)
    await full_restore_rate_limiter.reset_best_effort(limiter_key)
    return result
