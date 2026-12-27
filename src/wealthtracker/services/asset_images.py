"""Asset image uploads: validation, storage, metadata, serving and deletion.

Only JPEG, PNG and WebP bytes are accepted (validated by magic bytes, never by filename or
SVG/HTML). Files are stored under the configured uploads directory with random UUID names;
the database stores only metadata. Every read/write is scoped to the asset's household.
"""

from __future__ import annotations

import contextlib
import os
import re
import uuid
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.models import Asset, AssetImage
from wealthtracker.services.audit import record_activity
from wealthtracker.services.errors import DomainError, NotFoundError

_SAFE_FILENAME_RE = re.compile(r"^[0-9a-f]{32}\.(?:jpg|png|webp)$")
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")
_ALLOWED_MIME = {"image/jpeg", "image/png", "image/webp"}
_MIME_ALIASES = {"image/jpg": "image/jpeg", "image/pjpeg": "image/jpeg"}
_MIME_EXT = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}


class ImageUploadError(DomainError):
    """Invalid image upload (400)."""

    status_code = 400


class ImageTooLargeError(ImageUploadError):
    status_code = 413


class UnsupportedImageTypeError(ImageUploadError):
    status_code = 415


def detect_image_type(data: bytes) -> tuple[str, str] | None:
    """Return ``(content_type, extension)`` from magic bytes, or None if unsupported."""
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg", "jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png", "png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp", "webp"
    return None


def sanitize_original_name(name: str | None, ext: str) -> str:
    raw = (name or "").replace("\\", "/").rsplit("/", 1)[-1]
    cleaned = _CONTROL_CHARS_RE.sub("", raw).strip()
    if not cleaned or cleaned in {".", ".."}:
        cleaned = f"image.{ext}"
    return cleaned[:255]


def validate_image_upload(
    *,
    data: bytes,
    declared_content_type: str | None,
    original_name: str | None,
    max_bytes: int,
) -> tuple[str, str, str]:
    """Validate image bytes and return ``(content_type, extension, safe_original_name)``."""
    if not data:
        raise ImageUploadError("image file is empty")
    if len(data) > max_bytes:
        limit_mb = max_bytes / (1024 * 1024)
        limit_label = f"{limit_mb:g} MB"
        raise ImageTooLargeError(f"each image must be at most {limit_label}")
    detected = detect_image_type(data)
    if detected is None:
        raise UnsupportedImageTypeError("only JPEG, PNG and WebP images are supported")
    detected_mime, ext = detected
    declared = (declared_content_type or "").split(";", 1)[0].strip().lower()
    declared = _MIME_ALIASES.get(declared, declared)
    if declared:
        if declared not in _ALLOWED_MIME:
            raise UnsupportedImageTypeError("only JPEG, PNG and WebP images are supported")
        if declared != detected_mime:
            raise ImageUploadError("image content does not match its declared content type")
    return detected_mime, _MIME_EXT[detected_mime], sanitize_original_name(original_name, ext)


def validate_image_file(
    path: Path,
    *,
    declared_content_type: str | None,
    original_name: str | None,
    max_bytes: int,
) -> tuple[str, str, str]:
    """Validate an image file from disk without loading its full contents into memory."""
    try:
        size = path.stat().st_size
    except OSError as exc:
        raise ImageUploadError("could not read image upload") from exc
    if size <= 0:
        raise ImageUploadError("image file is empty")
    if size > max_bytes:
        limit_mb = max_bytes / (1024 * 1024)
        limit_label = f"{limit_mb:g} MB"
        raise ImageTooLargeError(f"each image must be at most {limit_label}")
    try:
        with path.open("rb") as handle:
            first = handle.read(12)
    except OSError as exc:
        raise ImageUploadError("could not read image upload") from exc
    detected = detect_image_type(first)
    if detected is None:
        raise UnsupportedImageTypeError("only JPEG, PNG and WebP images are supported")
    detected_mime, ext = detected
    declared = (declared_content_type or "").split(";", 1)[0].strip().lower()
    declared = _MIME_ALIASES.get(declared, declared)
    if declared:
        if declared not in _ALLOWED_MIME:
            raise UnsupportedImageTypeError("only JPEG, PNG and WebP images are supported")
        if declared != detected_mime:
            raise ImageUploadError("image content does not match its declared content type")
    return detected_mime, _MIME_EXT[detected_mime], sanitize_original_name(original_name, ext)


def _uploads_base(uploads_dir: str | Path) -> Path:
    base = Path(uploads_dir).expanduser().resolve()
    if base.exists() and not base.is_dir():
        raise RuntimeError(f"WT_UPLOADS_DIR must be a directory, not a file: {base}")
    return base


def _ensure_uploads_base(uploads_dir: str | Path) -> Path:
    base = _uploads_base(uploads_dir)
    base.mkdir(parents=True, exist_ok=True, mode=0o700)
    with contextlib.suppress(OSError):
        os.chmod(base, 0o700)
    return base


def _safe_storage_path(uploads_dir: str | Path, filename: str) -> Path:
    if not _SAFE_FILENAME_RE.fullmatch(filename):
        raise ValueError("unsafe image filename")
    base = _uploads_base(uploads_dir)
    candidate = (base / filename).resolve()
    if candidate.parent != base:
        raise ValueError("image path escapes uploads directory")
    return candidate


def image_url(asset_id: int, image_id: int) -> str:
    return f"/api/v1/assets/{asset_id}/images/{image_id}/content"


async def _get_household_asset(
    session: AsyncSession, asset_id: int, household_id: int, *, for_update: bool = False
) -> Asset:
    query = select(Asset).where(
        Asset.id == asset_id, Asset.household_id == household_id
    )
    if for_update:
        query = query.with_for_update()
    asset = await session.scalar(query)
    if asset is None:
        raise NotFoundError("asset not found")
    return asset


async def _existing_images(
    session: AsyncSession, asset_id: int, household_id: int
) -> list[AssetImage]:
    return list(
        (
            await session.execute(
                select(AssetImage)
                .where(
                    AssetImage.asset_id == asset_id,
                    AssetImage.household_id == household_id,
                )
                .order_by(AssetImage.sort_order, AssetImage.id)
            )
        )
        .scalars()
        .all()
    )


async def preflight_image_upload(
    session: AsyncSession,
    asset_id: int,
    household_id: int,
    *,
    max_images: int,
) -> int:
    """Check ownership and current count before reading the request body.

    Returns the number of additional images allowed for this asset.
    """
    await _get_household_asset(session, asset_id, household_id)
    existing = await _existing_images(session, asset_id, household_id)
    remaining = max_images - len(existing)
    if remaining <= 0:
        raise ImageUploadError(f"each asset can have up to {max_images} images")
    return remaining


async def list_asset_images(
    session: AsyncSession, asset_id: int, household_id: int
) -> list[AssetImage]:
    await _get_household_asset(session, asset_id, household_id)
    return await _existing_images(session, asset_id, household_id)


async def upload_asset_images(
    session: AsyncSession,
    asset_id: int,
    household_id: int,
    uploads: list[tuple[str | None, str | None, bytes]],
    *,
    uploads_dir: str | Path,
    max_images: int,
    max_bytes: int,
    actor: str | None = None,
    source: str = "web",
    commit: bool = True,
) -> list[AssetImage]:
    """Validate and store one or more uploaded images for an asset."""
    # Lock the parent asset row (PostgreSQL) so concurrent uploads serialize and cannot
    # exceed the per-asset limit; SQLite writes are serialized by the database.
    asset = await _get_household_asset(session, asset_id, household_id, for_update=True)
    if not uploads:
        raise ImageUploadError("choose at least one image to upload")
    existing = await _existing_images(session, asset_id, household_id)
    if len(existing) + len(uploads) > max_images:
        raise ImageUploadError(f"each asset can have up to {max_images} images")
    validated = [
        validate_image_upload(
            data=data,
            declared_content_type=content_type,
            original_name=filename,
            max_bytes=max_bytes,
        )
        for filename, content_type, data in uploads
    ]
    base = _ensure_uploads_base(uploads_dir)
    written: list[Path] = []
    rows: list[AssetImage] = []
    next_sort = max((int(row.sort_order or 0) for row in existing), default=0) + 1
    try:
        for index, (content_type, ext, original_name) in enumerate(validated):
            filename = f"{uuid.uuid4().hex}.{ext}"
            path = _safe_storage_path(base, filename)
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            written.append(path)
            handle = None
            try:
                handle = os.fdopen(fd, "wb")
                with handle as out_handle:
                    out_handle.write(uploads[index][2])
            except Exception:
                if handle is None:
                    with contextlib.suppress(OSError):
                        os.close(fd)
                raise
            with contextlib.suppress(OSError):
                os.chmod(path, 0o600)
            row = AssetImage(
                asset_id=asset.id,
                household_id=household_id,
                filename=filename,
                original_name=original_name,
                content_type=content_type,
                size_bytes=len(uploads[index][2]),
                sort_order=next_sort + index,
                created_at=datetime.now(UTC),
            )
            session.add(row)
            rows.append(row)
        await session.flush()
        for _row in rows:
            await record_activity(
                session,
                household_id=household_id,
                action="asset.image_uploaded",
                summary=f"Image uploaded for {asset.name}",
                entity_type="asset",
                entity_id=asset.id,
                actor=actor,
                source=source,
            )
        if commit:
            await session.commit()
        else:
            await session.flush()
    except Exception:
        for path in written:
            with contextlib.suppress(OSError):
                path.unlink(missing_ok=True)
        raise
    return rows


async def get_asset_image_file(
    session: AsyncSession,
    asset_id: int,
    image_id: int,
    household_id: int,
    *,
    uploads_dir: str | Path,
) -> tuple[AssetImage, Path]:
    await _get_household_asset(session, asset_id, household_id)
    image = await session.scalar(
        select(AssetImage).where(
            AssetImage.id == image_id,
            AssetImage.asset_id == asset_id,
            AssetImage.household_id == household_id,
        )
    )
    if image is None:
        raise NotFoundError("image not found")
    try:
        path = _safe_storage_path(uploads_dir, image.filename)
    except ValueError as exc:
        raise NotFoundError("image file not found") from exc
    if not path.is_file():
        raise NotFoundError("image file not found")
    return image, path


async def delete_asset_image(
    session: AsyncSession,
    asset_id: int,
    image_id: int,
    household_id: int,
    *,
    uploads_dir: str | Path,
    actor: str | None = None,
    source: str = "web",
) -> None:
    asset = await _get_household_asset(session, asset_id, household_id)
    image = await session.scalar(
        select(AssetImage).where(
            AssetImage.id == image_id,
            AssetImage.asset_id == asset_id,
            AssetImage.household_id == household_id,
        )
    )
    if image is None:
        raise NotFoundError("image not found")
    try:
        path: Path | None = _safe_storage_path(uploads_dir, image.filename)
    except ValueError:
        path = None
    await session.delete(image)
    await record_activity(
        session,
        household_id=household_id,
        action="asset.image_removed",
        summary=f"Image removed from {asset.name}",
        entity_type="asset",
        entity_id=asset.id,
        actor=actor,
        source=source,
    )
    await session.commit()
    if path is not None:
        with contextlib.suppress(OSError):
            path.unlink(missing_ok=True)


async def collect_asset_image_files(
    session: AsyncSession, asset_ids: list[int], *, uploads_dir: str | Path
) -> list[Path]:
    """Return stored file paths for images belonging to the given assets (before deletion)."""
    if not asset_ids:
        return []
    rows = (
        (
            await session.execute(
                select(AssetImage.filename).where(AssetImage.asset_id.in_(asset_ids))
            )
        )
        .scalars()
        .all()
    )
    paths: list[Path] = []
    for filename in rows:
        try:
            paths.append(_safe_storage_path(uploads_dir, filename))
        except ValueError:
            continue
    return paths


def remove_files(paths: list[Path]) -> None:
    for path in paths:
        with contextlib.suppress(OSError):
            path.unlink(missing_ok=True)


async def cleanup_orphan_files(
    session: AsyncSession, *, uploads_dir: str | Path
) -> int:
    """Delete stored image files that have no metadata row (e.g. after a failed restore).

    Only files matching this app's UUID image naming convention are considered; anything
    else in the directory is left untouched.
    """
    base = _uploads_base(uploads_dir)
    if not base.is_dir():
        return 0
    known = set(
        (await session.execute(select(AssetImage.filename))).scalars().all()
    )
    removed = 0
    for entry in base.iterdir():
        if not entry.is_file() or not _SAFE_FILENAME_RE.fullmatch(entry.name):
            continue
        if entry.name in known:
            continue
        try:
            entry.unlink()
            removed += 1
        except OSError:
            continue
    return removed


async def delete_images_for_assets(
    session: AsyncSession, asset_ids: list[int]
) -> None:
    """Delete metadata rows for the given assets (used by destructive import replace)."""
    if asset_ids:
        await session.execute(delete(AssetImage).where(AssetImage.asset_id.in_(asset_ids)))
