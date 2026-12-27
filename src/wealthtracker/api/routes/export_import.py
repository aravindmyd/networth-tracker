"""Household backup/export and import routes."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.api.deps import get_current_owner, get_current_user, get_session
from wealthtracker.models import User
from wealthtracker.schemas import CsvImportResult, ExportPayload, ImportResult
from wealthtracker.services import csv_import as csv_import_service
from wealthtracker.services import export_import as transfer_service
from wealthtracker.services.errors import DomainError, NotFoundError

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
    """Import a previously exported JSON backup.

    `mode=merge` (default) is additive/safe; `mode=replace` is destructive and requires
    `confirm=replace` as an explicit confirmation.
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
