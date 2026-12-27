"""Household backup/export and import routes."""

from __future__ import annotations

import contextlib
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.background import BackgroundTask
from starlette.datastructures import UploadFile as StarletteUploadFile
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.formparsers import MultiPartException

from wealthtracker.api.deps import (
    get_current_owner,
    get_current_session,
    get_current_user,
    get_session,
)
from wealthtracker.auth.passwords import verify_password
from wealthtracker.auth.rate_limit import full_restore_rate_limiter, normalize_client_ip
from wealthtracker.config import Settings
from wealthtracker.db import session_factory
from wealthtracker.models import User, UserSession
from wealthtracker.schemas import (
    FULL_RESTORE_CONFIRMATION,
    CsvImportResult,
    ExportPayload,
    FullBackupConfigOut,
    FullBackupStatusOut,
    ImportResult,
)
from wealthtracker.services import audit as audit_service
from wealthtracker.services import csv_import as csv_import_service
from wealthtracker.services import export_import as transfer_service
from wealthtracker.services import full_backup as full_backup_service
from wealthtracker.services.errors import (
    DomainError,
    NotFoundError,
    RestoreOutcomeUnconfirmedError,
)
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

_FULL_RESTORE_REQUEST_BODY = {
    "requestBody": {
        "required": True,
        "content": {
            "multipart/form-data": {
                "schema": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["file", "confirmation", "password"],
                    "properties": {
                        "file": {
                            "type": "string",
                            "format": "binary",
                            "description": "Portable full household backup ZIP archive.",
                        },
                        "confirmation": {
                            "type": "string",
                            "enum": [FULL_RESTORE_CONFIRMATION],
                            "description": (
                                "Exact uppercase confirmation text "
                                f"{FULL_RESTORE_CONFIRMATION}."
                            ),
                        },
                        "password": {
                            "type": "string",
                            "format": "password",
                            "minLength": 1,
                            "maxLength": 128,
                            "description": "Current account password for re-verification.",
                        },
                    },
                }
            }
        },
    }
}

_FULL_RESTORE_RESPONSES: dict[int | str, dict[str, Any]] = {
    400: {
        "description": (
            "Invalid restore request/form/archive, wrong confirmation or password, "
            "unsafe/corrupt archive, unconfirmed commit outcome, or other validation error"
        )
    },
    401: {"description": "Cookie session required; Authorization headers are rejected"},
    403: {"description": "Owner role and CSRF/Origin check required"},
    413: {
        "description": (
            "Configured full backup archive, uncompressed, file-count, metadata, or "
            "compression-ratio limit exceeded"
        )
    },
    415: {"description": "Unsupported stored/archived media content type"},
    422: {
        "description": (
            "Semantic form field error (missing/duplicate/unknown field or wrong field type) "
            "or invalid manifest/backup JSON schema"
        )
    },
    429: {"description": "Too many full restore attempts (Retry-After)"},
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


_FULL_RESTORE_FAILED_SUMMARY = "Full household backup restore failed; no changes were saved"
_FULL_RESTORE_UNCONFIRMED_SUMMARY = (
    "Full household backup restore outcome unconfirmed; manual verification is needed "
    "before retrying"
)


async def _record_full_restore_failed(
    session: AsyncSession,
    household_id: int,
    actor: str | None,
    *,
    summary: str = _FULL_RESTORE_FAILED_SUMMARY,
) -> None:
    """Best-effort failed-restore audit after rollback; never stores raw error details.

    Uses a fresh session so a failed/ambiguous request transaction cannot be committed by
    the audit write and a rollback failure on the request session cannot mask the audit.
    """
    try:
        await session.rollback()
    except Exception:  # noqa: BLE001
        with contextlib.suppress(Exception):
            await session.close()
    try:
        async with session_factory()() as audit_session:
            await audit_service.record_activity(
                audit_session,
                household_id=household_id,
                action="household.full_restore_failed",
                summary=summary,
                actor=actor,
                source="web",
            )
            await audit_session.commit()
    except Exception:  # noqa: BLE001
        return


async def _end_read_transaction(session: AsyncSession) -> None:
    """Release the pooled connection/transaction opened by auth/metadata reads.

    Offloaded ZIP/media work and request-body spooling must never hold a pooled DB
    connection idle-in-transaction. Callers capture every needed User/actor primitive before
    this rollback so no ORM attribute is lazily accessed afterwards.
    """
    if session.in_transaction():
        await session.rollback()


def _parse_full_restore_fields(
    items: Sequence[tuple[str, object]],
) -> tuple[StarletteUploadFile, str, str]:
    """Validate manual multipart fields without echoing passwords/tokens."""
    file_upload: StarletteUploadFile | None = None
    values: dict[str, str] = {}
    for key, value in items:
        if key == "file":
            if not isinstance(value, StarletteUploadFile):
                raise FullBackupError("file must be an uploaded ZIP file", status_code=422)
            if file_upload is not None:
                raise FullBackupError("file must be provided once", status_code=422)
            file_upload = value
            continue
        if key not in {"confirmation", "password"}:
            raise FullBackupError(f"unexpected restore form field: {key[:60]!r}", status_code=422)
        if isinstance(value, StarletteUploadFile) or key in values or not isinstance(value, str):
            raise FullBackupError(f"{key} must be provided once as text", status_code=422)
        if key == "confirmation" and len(value) > 32:
            raise FullBackupError("confirmation is too long", status_code=422)
        if key == "password" and (len(value) < 1 or len(value) > 128):
            raise FullBackupError("password must be 1-128 characters", status_code=422)
        values[key] = value
    missing = [
        name
        for name, present in (
            ("file", file_upload is not None),
            ("confirmation", "confirmation" in values),
            ("password", "password" in values),
        )
        if not present
    ]
    if missing:
        raise FullBackupError(
            f"missing required restore field(s): {', '.join(missing)}", status_code=422
        )
    assert file_upload is not None
    return file_upload, values["confirmation"], values["password"]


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
    session: AsyncSession = Depends(get_session),
) -> FullBackupConfigOut:
    """Return configured full backup limits and orphan count (owner cookie session)."""
    user, _ = pair
    _require_owner(user)
    settings = Settings()
    await _end_read_transaction(session)
    orphan_count = await full_backup_service.orphan_upload_file_count(
        session, uploads_dir=settings.uploads_dir
    )
    return FullBackupConfigOut(
        full_backup_max_bytes=settings.full_backup_max_bytes,
        full_backup_max_uncompressed_bytes=settings.full_backup_max_uncompressed_bytes,
        full_backup_max_files=settings.full_backup_max_files,
        full_backup_max_compression_ratio=settings.full_backup_max_compression_ratio,
        orphan_upload_files=orphan_count,
    )


@router.get("/backup/full/status", response_model=FullBackupStatusOut)
async def full_backup_status(
    pair: tuple[User, UserSession] = Depends(get_current_session),
    session: AsyncSession = Depends(get_session),
) -> FullBackupStatusOut:
    """Owner-only preflight status for the direct full-backup download link."""
    user, _ = pair
    _require_owner(user)
    household_id = user.household_id
    settings = Settings()
    await _end_read_transaction(session)
    try:
        return await full_backup_service.preflight_full_backup(
            session,
            household_id,
            uploads_dir=settings.uploads_dir,
            settings=settings,
        )
    except FullBackupError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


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
    household_id = user.household_id
    actor = user.name or user.email
    settings = Settings()
    await _end_read_transaction(session)
    try:
        archive = await full_backup_service.build_full_backup(
            session,
            household_id,
            uploads_dir=settings.uploads_dir,
            settings=settings,
        )
    except FullBackupError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    try:
        await audit_service.record_activity(
            session,
            household_id=household_id,
            action="household.full_backup_downloaded",
            summary="Full household backup downloaded",
            actor=actor,
            source="web",
        )
        await session.commit()
    except BaseException:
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
            "X-WealthTracker-Omitted-Orphan-Files": str(archive.orphan_upload_files),
        },
        background=BackgroundTask(_unlink_quietly, archive.path),
    )


@router.post(
    "/restore/full",
    response_model=ImportResult,
    openapi_extra=_FULL_RESTORE_REQUEST_BODY,
    responses=_FULL_RESTORE_RESPONSES,
)
async def restore_full_backup(
    request: Request,
    pair: tuple[User, UserSession] = Depends(get_current_session),
    session: AsyncSession = Depends(get_session),
) -> ImportResult:
    """Atomically restore a full household backup ZIP (destructive replace).

    Cookie session + CSRF only; owner role required. Auth/owner/rate-limit checks run before
    the multipart body is read; fields are parsed manually with hard file/field caps and all
    uploads are closed in ``finally``. Requires the exact typed confirmation REPLACE and the
    current account password. Entire archive validation/staging precedes any mutation.
    """
    user, _ = pair
    _require_owner(user)
    household_id = user.household_id
    settings = Settings()
    actor = user.name or user.email
    user_email = user.email.strip().lower()
    password_hash = user.password_hash
    # Capture primitives then end the auth read transaction before rate-limiter I/O, body
    # parsing/spooling and worker-thread validation/install; never touch User afterwards.
    await _end_read_transaction(session)
    limiter_key = (
        f"{normalize_client_ip(request.client.host if request.client else None)}"
        f"|{user_email}"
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
    uploads: list[StarletteUploadFile] = []
    archive_path: Path | None = None
    try:
        content_type = request.headers.get("content-type", "")
        if not content_type.lower().startswith("multipart/form-data"):
            await _record_full_restore_failed(session, household_id, actor)
            raise HTTPException(
                status_code=400,
                detail="multipart/form-data with file, confirmation and password is required",
            )
        try:
            form = await request.form(max_files=1, max_fields=3)
        except (MultiPartException, StarletteHTTPException, ValueError) as exc:
            await _record_full_restore_failed(session, household_id, actor)
            raise HTTPException(
                status_code=400,
                detail="invalid full restore multipart form (one ZIP file and two text fields allowed)",
            ) from exc
        items = list(form.multi_items())
        uploads = [
            value for _, value in items if isinstance(value, StarletteUploadFile)
        ]
        try:
            file_upload, confirmation, password = _parse_full_restore_fields(items)
            if confirmation != FULL_RESTORE_CONFIRMATION:
                raise FullBackupError(
                    f"Type {FULL_RESTORE_CONFIRMATION} exactly to confirm restoring the full backup"
                )
            if not verify_password(password, password_hash):
                raise FullBackupError("Current password is incorrect")
        except FullBackupError as exc:
            await _record_full_restore_failed(session, household_id, actor)
            raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
        try:
            archive_path = await full_backup_service.spool_upload_to_temp(
                file_upload, max_bytes=settings.full_backup_max_bytes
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
        except RestoreOutcomeUnconfirmedError:
            await _record_full_restore_failed(
                session,
                household_id,
                actor,
                summary=_FULL_RESTORE_UNCONFIRMED_SUMMARY,
            )
            raise
        except DomainError:
            await _record_full_restore_failed(session, household_id, actor)
            raise
        except Exception:
            await _record_full_restore_failed(session, household_id, actor)
            raise
    finally:
        if archive_path is not None:
            _unlink_quietly(archive_path)
        for upload in uploads:
            with contextlib.suppress(Exception):
                await upload.close()
    await full_restore_rate_limiter.reset_best_effort(limiter_key)
    return result
