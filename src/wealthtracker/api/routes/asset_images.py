"""Authenticated household-scoped asset image endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import UploadFile as StarletteUploadFile
from starlette.formparsers import MultiPartException

from wealthtracker.api.deps import get_current_household, get_session
from wealthtracker.config import Settings
from wealthtracker.models import AssetImage
from wealthtracker.schemas import AssetImageOut, UploadConfigOut
from wealthtracker.services import asset_images as image_service
from wealthtracker.services.asset_images import ImageTooLargeError, ImageUploadError

router = APIRouter(prefix="/api/v1", tags=["asset-images"])


def _image_out(image: AssetImage) -> AssetImageOut:
    return AssetImageOut(
        id=image.id,
        asset_id=image.asset_id,
        original_name=image.original_name,
        content_type=image.content_type,
        size_bytes=int(image.size_bytes),
        sort_order=int(image.sort_order),
        created_at=image.created_at,
        url=image_service.image_url(image.asset_id, image.id),
    )


async def _read_limited(upload: StarletteUploadFile, max_bytes: int) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await upload.read(64 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            limit_mb = max_bytes / (1024 * 1024)
            raise ImageTooLargeError(f"each image must be at most {limit_mb:g} MB")
        chunks.append(chunk)
    return b"".join(chunks)


@router.get("/assets/{asset_id}/images", response_model=list[AssetImageOut])
async def list_asset_images(
    asset_id: int,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> list[AssetImageOut]:
    rows = await image_service.list_asset_images(session, asset_id, household_id)
    return [_image_out(row) for row in rows]


@router.get("/uploads/config", response_model=UploadConfigOut)
async def upload_config(
    household_id: int = Depends(get_current_household),
) -> UploadConfigOut:
    settings = Settings()
    return UploadConfigOut(
        upload_max_images_per_asset=settings.upload_max_images_per_asset,
        upload_max_image_bytes=settings.upload_max_image_bytes,
    )


@router.post("/assets/{asset_id}/images", response_model=list[AssetImageOut])
async def upload_asset_images(
    asset_id: int,
    request: Request,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> list[AssetImageOut]:
    settings = Settings()
    uploads: list[StarletteUploadFile] = []
    try:
        try:
            # Ownership + capacity check BEFORE Starlette parses multipart data.
            remaining = await image_service.preflight_image_upload(
                session,
                asset_id,
                household_id,
                max_images=settings.upload_max_images_per_asset,
            )
        except ImageUploadError as exc:
            raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
        try:
            form = await request.form(
                max_files=remaining,
                max_fields=4,
            )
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
            raise HTTPException(status_code=400, detail="choose at least one image to upload")
        if len(uploads) > remaining or len(uploads) > settings.upload_max_images_per_asset:
            raise HTTPException(
                status_code=400,
                detail=f"each asset can have up to {settings.upload_max_images_per_asset} images",
            )
        try:
            payloads: list[tuple[str | None, str | None, bytes]] = []
            for upload in uploads:
                data = await _read_limited(upload, settings.upload_max_image_bytes)
                payloads.append((upload.filename, upload.content_type, data))
            rows = await image_service.upload_asset_images(
                session,
                asset_id,
                household_id,
                payloads,
                uploads_dir=settings.uploads_dir,
                max_images=settings.upload_max_images_per_asset,
                max_bytes=settings.upload_max_image_bytes,
            )
        except ImageUploadError as exc:
            raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    finally:
        for upload in uploads:
            await upload.close()
    return [_image_out(row) for row in rows]


@router.get("/assets/{asset_id}/images/{image_id}/content")
async def get_asset_image_content(
    asset_id: int,
    image_id: int,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> FileResponse:
    settings = Settings()
    image, path = await image_service.get_asset_image_file(
        session,
        asset_id,
        image_id,
        household_id,
        uploads_dir=settings.uploads_dir,
    )
    return FileResponse(
        path,
        media_type=image.content_type,
        headers={
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": "inline",
        },
    )


@router.delete("/assets/{asset_id}/images/{image_id}")
async def delete_asset_image(
    asset_id: int,
    image_id: int,
    household_id: int = Depends(get_current_household),
    session: AsyncSession = Depends(get_session),
) -> dict[str, str]:
    settings = Settings()
    await image_service.delete_asset_image(
        session,
        asset_id,
        image_id,
        household_id,
        uploads_dir=settings.uploads_dir,
    )
    return {"status": "removed"}
