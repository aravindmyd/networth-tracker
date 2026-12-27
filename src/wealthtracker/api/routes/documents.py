"""Authenticated household-scoped document attachment endpoints.

Documents are supported for assets, loans and insurance policies. List/upload/content/
delete routes follow the asset-images pattern and accept cookie+CSRF or scoped REST bearer
tokens via ``get_current_household``.
"""

from __future__ import annotations

import contextlib
import os
import shutil
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import UploadFile as StarletteUploadFile
from starlette.formparsers import MultiPartException

from wealthtracker.api.deps import get_current_household, get_session
from wealthtracker.config import Settings
from wealthtracker.models import EntityDocument
from wealthtracker.schemas import DocumentConfigOut, DocumentOut
from wealthtracker.services import entity_documents as document_service
from wealthtracker.services.entity_documents import (
    DocumentTooLargeError,
    DocumentUploadError,
    EntityType,
    StagedDocumentUpload,
)

router = APIRouter(prefix="/api/v1", tags=["documents"])


def _document_out(
    entity_type: EntityType, entity_id: int, document: EntityDocument
) -> DocumentOut:
    return DocumentOut(
        id=document.id,
        original_name=document.original_name,
        content_type=document.content_type,
        size_bytes=int(document.size_bytes),
        uploaded_by=document.uploaded_by,
        created_at=document.created_at,
        url=document_service.document_url(entity_type, entity_id, document.id),
    )


async def _stage_upload(
    upload: StarletteUploadFile,
    staging_dir: Path,
    index: int,
    *,
    max_bytes: int,
    max_batch_bytes: int,
    aggregate_remaining: int,
) -> StagedDocumentUpload:
    path = staging_dir / f"upload-{index}.part"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    total = 0
    handle = None
    try:
        handle = os.fdopen(fd, "wb")
        with handle as out_handle:
            while True:
                chunk = await upload.read(64 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    limit_mb = max_bytes / (1024 * 1024)
                    raise DocumentTooLargeError(
                        f"each document must be at most {limit_mb:g} MB"
                    )
                if total > aggregate_remaining:
                    limit_mb = max_batch_bytes / (1024 * 1024)
                    raise DocumentTooLargeError(
                        f"documents in one upload must total at most {limit_mb:g} MB"
                    )
                out_handle.write(chunk)
    except Exception:
        if handle is None:
            with contextlib.suppress(OSError):
                os.close(fd)
        with contextlib.suppress(OSError):
            path.unlink(missing_ok=True)
        raise
    return StagedDocumentUpload(
        path=path,
        original_name=upload.filename,
        declared_content_type=upload.content_type,
        size_bytes=total,
    )


async def _upload_documents(
    entity_type: EntityType,
    entity_id: int,
    request: Request,
    household_id: int,
    session: AsyncSession,
) -> list[DocumentOut]:
    settings = Settings()
    uploads: list[StarletteUploadFile] = []
    staging_dir: Path | None = None
    rows: list[EntityDocument] = []
    try:
        try:
            # Ownership + capacity check BEFORE Starlette parses multipart data.
            remaining = await document_service.preflight_document_upload(
                session,
                entity_type,
                entity_id,
                household_id,
                max_documents=settings.upload_max_documents_per_entity,
            )
        except DocumentUploadError as exc:
            raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
        try:
            form = await request.form(max_files=remaining, max_fields=4)
        except MultiPartException as exc:
            raise HTTPException(
                status_code=400,
                detail="invalid multipart upload (too many files or fields)",
            ) from exc
        for field_name in ("files", "file"):
            for value in form.getlist(field_name):
                if isinstance(value, StarletteUploadFile):
                    uploads.append(value)
        if not uploads:
            raise HTTPException(
                status_code=400, detail="choose at least one document to upload"
            )
        if (
            len(uploads) > remaining
            or len(uploads) > settings.upload_max_documents_per_entity
        ):
            label = "policy" if entity_type == "insurance_policy" else entity_type
            raise HTTPException(
                status_code=400,
                detail=(
                    f"each {label} can have up to "
                    f"{settings.upload_max_documents_per_entity} documents"
                ),
            )
        aggregate_limit = min(
            settings.upload_max_documents_per_entity
            * settings.upload_max_document_bytes,
            settings.upload_max_document_batch_bytes,
        )
        try:
            staging_dir = document_service.create_staging_dir(settings.uploads_dir)
            staged: list[StagedDocumentUpload] = []
            staged_total = 0
            for index, upload in enumerate(uploads):
                if staged_total >= aggregate_limit:
                    limit_mb = aggregate_limit / (1024 * 1024)
                    raise DocumentTooLargeError(
                        f"documents in one upload must total at most {limit_mb:g} MB"
                    )
                item = await _stage_upload(
                    upload,
                    staging_dir,
                    index,
                    max_bytes=settings.upload_max_document_bytes,
                    max_batch_bytes=aggregate_limit,
                    aggregate_remaining=aggregate_limit - staged_total,
                )
                staged_total += item.size_bytes
                staged.append(item)
            rows = await document_service.upload_entity_documents_staged(
                session,
                entity_type,
                entity_id,
                household_id,
                staged,
                uploads_dir=settings.uploads_dir,
                max_documents=settings.upload_max_documents_per_entity,
                max_bytes=settings.upload_max_document_bytes,
                max_batch_bytes=aggregate_limit,
            )
        except DocumentUploadError as exc:
            raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    finally:
        for upload in uploads:
            await upload.close()
        if staging_dir is not None:
            shutil.rmtree(staging_dir, ignore_errors=True)
    return [_document_out(entity_type, entity_id, row) for row in rows]


@router.get("/documents/config", response_model=DocumentConfigOut)
async def document_config(
    household_id: int = Depends(get_current_household),
) -> DocumentConfigOut:
    del household_id
    settings = Settings()
    return DocumentConfigOut(
        upload_max_documents_per_entity=settings.upload_max_documents_per_entity,
        upload_max_document_bytes=settings.upload_max_document_bytes,
        upload_max_document_batch_bytes=settings.upload_max_document_batch_bytes,
    )


@router.get("/assets/{asset_id}/documents", response_model=list[DocumentOut])
async def list_asset_documents(
    asset_id: int,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> list[DocumentOut]:
    rows = await document_service.list_entity_documents(
        session, "asset", asset_id, household_id
    )
    return [_document_out("asset", asset_id, row) for row in rows]


@router.post("/assets/{asset_id}/documents", response_model=list[DocumentOut])
async def upload_asset_documents(
    asset_id: int,
    request: Request,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> list[DocumentOut]:
    return await _upload_documents("asset", asset_id, request, household_id, session)


@router.get("/assets/{asset_id}/documents/{document_id}/content")
async def get_asset_document_content(
    asset_id: int,
    document_id: int,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> FileResponse:
    settings = Settings()
    document, path = await document_service.get_entity_document_file(
        session,
        "asset",
        asset_id,
        document_id,
        household_id,
        uploads_dir=settings.uploads_dir,
    )
    return _document_response(document, path)


@router.delete("/assets/{asset_id}/documents/{document_id}")
async def delete_asset_document(
    asset_id: int,
    document_id: int,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> dict[str, str]:
    settings = Settings()
    await document_service.delete_entity_document(
        session,
        "asset",
        asset_id,
        document_id,
        household_id,
        uploads_dir=settings.uploads_dir,
    )
    return {"status": "removed"}


@router.get("/loans/{loan_id}/documents", response_model=list[DocumentOut])
async def list_loan_documents(
    loan_id: int,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> list[DocumentOut]:
    rows = await document_service.list_entity_documents(
        session, "loan", loan_id, household_id
    )
    return [_document_out("loan", loan_id, row) for row in rows]


@router.post("/loans/{loan_id}/documents", response_model=list[DocumentOut])
async def upload_loan_documents(
    loan_id: int,
    request: Request,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> list[DocumentOut]:
    return await _upload_documents("loan", loan_id, request, household_id, session)


@router.get("/loans/{loan_id}/documents/{document_id}/content")
async def get_loan_document_content(
    loan_id: int,
    document_id: int,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> FileResponse:
    settings = Settings()
    document, path = await document_service.get_entity_document_file(
        session,
        "loan",
        loan_id,
        document_id,
        household_id,
        uploads_dir=settings.uploads_dir,
    )
    return _document_response(document, path)


@router.delete("/loans/{loan_id}/documents/{document_id}")
async def delete_loan_document(
    loan_id: int,
    document_id: int,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> dict[str, str]:
    settings = Settings()
    await document_service.delete_entity_document(
        session,
        "loan",
        loan_id,
        document_id,
        household_id,
        uploads_dir=settings.uploads_dir,
    )
    return {"status": "removed"}


@router.get(
    "/insurance-policies/{policy_id}/documents", response_model=list[DocumentOut]
)
async def list_policy_documents(
    policy_id: int,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> list[DocumentOut]:
    rows = await document_service.list_entity_documents(
        session, "insurance_policy", policy_id, household_id
    )
    return [_document_out("insurance_policy", policy_id, row) for row in rows]


@router.post(
    "/insurance-policies/{policy_id}/documents", response_model=list[DocumentOut]
)
async def upload_policy_documents(
    policy_id: int,
    request: Request,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> list[DocumentOut]:
    return await _upload_documents(
        "insurance_policy", policy_id, request, household_id, session
    )


@router.get(
    "/insurance-policies/{policy_id}/documents/{document_id}/content"
)
async def get_policy_document_content(
    policy_id: int,
    document_id: int,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> FileResponse:
    settings = Settings()
    document, path = await document_service.get_entity_document_file(
        session,
        "insurance_policy",
        policy_id,
        document_id,
        household_id,
        uploads_dir=settings.uploads_dir,
    )
    return _document_response(document, path)


@router.delete(
    "/insurance-policies/{policy_id}/documents/{document_id}"
)
async def delete_policy_document(
    policy_id: int,
    document_id: int,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> dict[str, str]:
    settings = Settings()
    await document_service.delete_entity_document(
        session,
        "insurance_policy",
        policy_id,
        document_id,
        household_id,
        uploads_dir=settings.uploads_dir,
    )
    return {"status": "removed"}


def _document_response(document: EntityDocument, path) -> FileResponse:
    return FileResponse(
        path,
        media_type=document.content_type,
        filename=document.original_name,
        content_disposition_type="attachment",
        headers={
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )
