"""Household backup/export and import routes."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Depends, Response
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.api.deps import get_current_user, get_session
from wealthtracker.models import User
from wealthtracker.schemas import ExportPayload, ImportResult
from wealthtracker.services import export_import as transfer_service
from wealthtracker.services.errors import DomainError

router = APIRouter(prefix="/api/v1", tags=["import-export"])


@router.get("/export", response_model=ExportPayload)
async def export_household(
    response: Response,
    user: User = Depends(get_current_user),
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
    user: User = Depends(get_current_user),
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


@router.post("/import", response_model=ImportResult)
async def import_household(
    payload: ExportPayload,
    mode: Literal["merge", "replace"] = "merge",
    confirm: str | None = None,
    user: User = Depends(get_current_user),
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
