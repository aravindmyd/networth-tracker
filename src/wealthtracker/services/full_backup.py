"""Portable full household backup archive (ledger JSON + uploaded images/documents).

The archive is a ZIP file containing:

- ``manifest.json`` - format identifier/version, creation timestamp, entry sizes + SHA-256
  checksums and deterministic image/document mappings to ``backup.json`` indices.
- ``backup.json`` - the existing versioned household JSON export (metadata only for media).
- ``uploads/<uuid>.<ext>`` - asset image binaries referenced by this household.
- ``uploads/documents/<uuid>.<ext>`` - entity document binaries referenced by this household.

Creation and validation stream files with bounded chunks and hard archive/uncompressed/file
count/compression-ratio limits. Only the authenticated household's metadata/files are
included; credentials, password hashes, sessions, agent/OAuth tokens and global metal rates
are never part of the archive. Restore validates and stages everything before touching the
live database or uploads tree, installs validated new files before starting the replace DB
transaction and rolls back both on any failure. Request/metadata read transactions are ended
before offloading ZIP/media work to worker threads so no pooled DB connection is held idle in
a transaction during CPU/disk work; a fresh DB transaction is opened only for the later
replace/audit commit.
"""

from __future__ import annotations

import contextlib
import functools
import hashlib
import json
import os
import re
import shutil
import stat
import struct
import tempfile
import uuid
import zipfile
import zlib
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import anyio
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import UploadFile as StarletteUploadFile

from wealthtracker.config import Settings
from wealthtracker.models import (
    Asset,
    AssetImage,
    EntityDocument,
    InsurancePolicy,
    Loan,
)
from wealthtracker.schemas import (
    EXPORT_FORMAT,
    EXPORT_VERSION,
    FULL_BACKUP_FORMAT,
    FULL_BACKUP_VERSION,
    FULL_RESTORE_CONFIRMATION,
    ExportAssetImage,
    ExportDocument,
    ExportPayload,
    FullBackupBackupRef,
    FullBackupDocumentMedia,
    FullBackupEntry,
    FullBackupImageMedia,
    FullBackupManifest,
    FullBackupStatusOut,
    ImportResult,
)
from wealthtracker.services import asset_images as asset_images_service
from wealthtracker.services import entity_documents as entity_documents_service
from wealthtracker.services import export_import as export_import_service
from wealthtracker.services.errors import DomainError
from wealthtracker.services.export_import import MediaRestorePlan, StagedMediaFile

MANIFEST_NAME = "manifest.json"
BACKUP_JSON_NAME = "backup.json"
UPLOADS_DIR_NAME = "uploads"
UPLOADS_DOCUMENTS_NAME = "documents"

_READ_CHUNK = 64 * 1024
_MANIFEST_OVERHEAD_BYTES = 64 * 1024
_MANIFEST_BYTES_PER_FILE = 1024
_MAX_CENTRAL_DIR_ENTRY_BYTES = 2048
_CENTRAL_DIR_OVERHEAD_BYTES = 65536
_MAX_ARCHIVE_PATH_LENGTH = 500
_MAX_JSON_NESTING = 64
_MAX_ZIP_COMMENT = 65535
_ZIP_EOCD_SIG = b"PK\x05\x06"
_ZIP_CENTRAL_HEADER_SIG = b"PK\x01\x02"
_ZIP64_LOCATOR_SIG = b"PK\x06\x07"
_ZIP64_EOCD_SIG = b"PK\x06\x06"
_IMAGE_NAME_RE = re.compile(r"^[0-9a-f]{32}\.(?:jpg|png|webp)$")
_DOCUMENT_NAME_RE = re.compile(r"^[0-9a-f]{32}\.(?:pdf|jpg|png|webp|txt)$")
_IMAGE_CONTENT_TYPES = {"image/jpeg", "image/png", "image/webp"}
_ALLOWED_COMPRESSION = {zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED}


class FullBackupError(DomainError):
    """Invalid or unsupported full backup archive/request (400 by default)."""

    status_code = 400

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        if status_code is not None:
            self.status_code = status_code


class FullBackupLimitError(FullBackupError):
    """Configured full backup size/file/compression limit exceeded (413)."""

    status_code = 413


@dataclass(frozen=True)
class BuiltFullBackup:
    """A spooled temporary full backup ZIP ready to stream to the client."""

    path: Path
    size_bytes: int
    image_count: int
    document_count: int
    orphan_upload_files: int = 0


@dataclass(frozen=True)
class _MediaToPack:
    kind: str
    path: str
    filename: str
    original_name: str
    content_type: str
    size_bytes: int
    entity_type: str
    entity_index: int
    media_index: int


@dataclass(frozen=True)
class _PreparedBackup:
    backup_bytes: bytes
    media: list[_MediaToPack]
    media_entries: list[FullBackupImageMedia | FullBackupDocumentMedia]


def _structure_exceeds_depth(value: Any, max_depth: int = _MAX_JSON_NESTING) -> bool:
    """Iterative dict/list nesting check for in-memory export data before serialization."""
    stack: list[tuple[Any, int]] = [(value, 0)]
    while stack:
        node, depth = stack.pop()
        if isinstance(node, dict):
            next_depth = depth + 1
            if next_depth > max_depth:
                return True
            stack.extend((child, next_depth) for child in node.values())
        elif isinstance(node, (list, tuple)):
            next_depth = depth + 1
            if next_depth > max_depth:
                return True
            stack.extend((child, next_depth) for child in node)
    return False


def _format_limit(limit: int) -> str:
    if limit % (1024 * 1024) == 0:
        return f"{limit // (1024 * 1024)} MiB"
    if limit % 1024 == 0:
        return f"{limit // 1024} KiB"
    return f"{limit} bytes"


def _validation_message(exc: ValidationError) -> str:
    errors = exc.errors()
    if not errors:
        return "invalid structure"
    first = errors[0]
    location = ".".join(str(part) for part in first.get("loc", ()))
    message = str(first.get("msg", "invalid value"))
    return f"{location}: {message}" if location else message


def _safe_path_for_error(name: str) -> str:
    return repr(name[:80])


def _format_path_list(paths: Iterable[str], *, limit: int = 5) -> str:
    ordered = sorted({str(path) for path in paths})
    if not ordered:
        return "(none)"
    shown = ", ".join(_safe_path_for_error(path) for path in ordered[:limit])
    if len(ordered) > limit:
        shown += f" (+{len(ordered) - limit} more)"
    return shown


def manifest_max_bytes(settings: Settings) -> int:
    """Bound manifest memory by the configured file limit and total archive caps."""
    configured = (
        _MANIFEST_OVERHEAD_BYTES + settings.full_backup_max_files * _MANIFEST_BYTES_PER_FILE
    )
    return max(
        1024,
        min(
            configured,
            settings.full_backup_max_uncompressed_bytes,
            settings.full_backup_max_bytes,
        ),
    )


def _zip_info(name: str, compress_type: int) -> zipfile.ZipInfo:
    info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
    info.compress_type = compress_type
    info.create_system = 3
    info.external_attr = (stat.S_IFREG | 0o600) << 16
    return info


def _safe_media_source(
    uploads_dir: str | Path,
    *,
    kind: str,
    filename: str,
    expected_size: int,
    content_type: str,
) -> Path:
    """Resolve a stored household media file safely and check size/metadata integrity."""
    try:
        if kind == "asset_image":
            if content_type not in _IMAGE_CONTENT_TYPES:
                raise FullBackupError("asset image metadata has an unsupported content type")
            if not _IMAGE_NAME_RE.fullmatch(filename):
                raise FullBackupError("asset image metadata has an unsafe stored filename")
            path = asset_images_service._safe_storage_path(uploads_dir, filename)
            label = "asset image"
        else:
            if content_type not in entity_documents_service.ALLOWED_DOCUMENT_CONTENT_TYPES:
                raise FullBackupError("document metadata has an unsupported content type")
            if not _DOCUMENT_NAME_RE.fullmatch(filename):
                raise FullBackupError("document metadata has an unsafe stored filename")
            path = entity_documents_service._safe_document_storage_path(uploads_dir, filename)
            label = "document"
    except FullBackupError:
        raise
    except (ValueError, RuntimeError, OSError) as exc:
        raise FullBackupError(
            f"stored {kind.replace('_', ' ')} path is invalid; cannot create a complete full backup"
        ) from exc
    try:
        if path.is_symlink() or not path.is_file():
            raise FullBackupError(
                f"a stored {label} file is missing; cannot create a complete full backup "
                "(verify WT_UPLOADS_DIR or run cleanup-uploads)"
            )
        actual_size = path.stat().st_size
    except FullBackupError:
        raise
    except OSError as exc:
        raise FullBackupError(f"could not read a stored {label} file") from exc
    if actual_size <= 0 or actual_size != int(expected_size):
        raise FullBackupError(
            f"a stored {label} file does not match its recorded size; "
            "cannot create a complete full backup"
        )
    return path


def _open_media_source(path: Path):
    """Open helper isolated for clear OSError wrapping in worker threads."""
    return path.open("rb")


def _prepare_media_source(
    item: _MediaToPack, uploads_dir: str | Path, settings: Settings
) -> Path:
    """Path/stat + existing content validators for one stored media file (worker thread)."""
    path = _safe_media_source(
        uploads_dir,
        kind=item.kind,
        filename=item.filename,
        expected_size=item.size_bytes,
        content_type=item.content_type,
    )
    label = "asset image" if item.kind == "asset_image" else "document"
    try:
        if item.kind == "asset_image":
            content_type, _, _ = asset_images_service.validate_image_file(
                path,
                declared_content_type=item.content_type,
                original_name=item.original_name,
                max_bytes=settings.upload_max_image_bytes,
            )
        else:
            content_type, _, _ = entity_documents_service.validate_document_file(
                path,
                declared_content_type=item.content_type,
                original_name=item.original_name,
                max_bytes=settings.upload_max_document_bytes,
            )
    except (asset_images_service.ImageUploadError, entity_documents_service.DocumentUploadError) as exc:
        raise FullBackupError(
            f"invalid stored {label}: {exc}",
            status_code=getattr(exc, "status_code", 400),
        ) from exc
    if content_type != item.content_type:
        raise FullBackupError(f"stored {label} content type does not match its metadata")
    return path


def _count_orphan_upload_files(
    uploads_dir: str | Path,
    referenced_images: set[str],
    referenced_documents: set[str],
) -> int:
    """Count app-named UUID files in storage not referenced by any household metadata."""
    # Resolve the uploads base like upload services so WT_UPLOADS_DIR itself being a symlink
    # still scans the real storage directory; never expose/resolve paths in the returned count.
    base = Path(uploads_dir).expanduser().resolve()
    try:
        if not base.is_dir():
            return 0
        root_entries = list(base.iterdir())
    except OSError:
        return 0
    count = 0
    for entry in root_entries:
        if entry.name == UPLOADS_DOCUMENTS_NAME:
            continue
        try:
            if entry.is_symlink() or not entry.is_file():
                continue
        except OSError:
            continue
        if _IMAGE_NAME_RE.fullmatch(entry.name) and entry.name not in referenced_images:
            count += 1
    docs_dir = base / UPLOADS_DOCUMENTS_NAME
    try:
        if docs_dir.is_symlink() or not docs_dir.is_dir():
            return count
        doc_entries = list(docs_dir.iterdir())
    except OSError:
        return count
    for entry in doc_entries:
        try:
            if entry.is_symlink() or not entry.is_file():
                continue
        except OSError:
            continue
        if _DOCUMENT_NAME_RE.fullmatch(entry.name) and entry.name not in referenced_documents:
            count += 1
    return count


def _manifest_warnings(orphan_count: int) -> list[str]:
    if orphan_count <= 0:
        return []
    return [
        f"{orphan_count} unreferenced upload file(s) were omitted from this full backup; "
        "run cleanup-uploads to remove them"
    ]


def _estimate_manifest_bytes(
    backup_bytes: bytes,
    media: list[_MediaToPack],
    media_entries: list[FullBackupImageMedia | FullBackupDocumentMedia],
    orphan_count: int,
) -> int:
    placeholder = "0" * 64
    entries = [
        FullBackupEntry(
            path=BACKUP_JSON_NAME,
            kind="backup",
            size_bytes=len(backup_bytes),
            sha256=placeholder,
        )
    ]
    entries.extend(
        FullBackupEntry(
            path=item.path,
            kind=item.kind,  # type: ignore[arg-type]
            size_bytes=item.size_bytes,
            sha256=placeholder,
        )
        for item in media
    )
    manifest = FullBackupManifest(
        format=FULL_BACKUP_FORMAT,
        version=FULL_BACKUP_VERSION,
        created_at=datetime.now(UTC),
        backup=FullBackupBackupRef(
            path=BACKUP_JSON_NAME,
            format=EXPORT_FORMAT,
            version=EXPORT_VERSION,
            size_bytes=len(backup_bytes),
            sha256=placeholder,
        ),
        entries=entries,
        media=media_entries,
        warnings=_manifest_warnings(orphan_count),
    )
    return len(manifest.model_dump_json().encode("utf-8"))


def _preflight_backup_inputs(
    prepared: _PreparedBackup,
    *,
    uploads_dir: str | Path,
    settings: Settings,
    orphan_count: int,
) -> list[str]:
    """Validate prepare-time limits/media for the owner-only backup status endpoint."""
    issues: list[str] = []
    media = prepared.media
    backup_bytes = prepared.backup_bytes
    if 2 + len(media) > settings.full_backup_max_files:
        issues.append(
            "full backup needs more files than the configured "
            f"{settings.full_backup_max_files} limit"
        )
    if len(backup_bytes) > settings.import_max_bytes:
        issues.append(
            "household ledger JSON exceeds the JSON import limit of "
            f"{_format_limit(settings.import_max_bytes)}"
        )
    media_total = sum(item.size_bytes for item in media)
    manifest_estimate = _estimate_manifest_bytes(
        backup_bytes, media, prepared.media_entries, orphan_count
    )
    uncompressed_total = media_total + len(backup_bytes) + manifest_estimate
    if uncompressed_total > settings.full_backup_max_uncompressed_bytes:
        issues.append(
            "full backup exceeds the configured uncompressed size limit of "
            f"{_format_limit(settings.full_backup_max_uncompressed_bytes)}"
        )
    if manifest_estimate > manifest_max_bytes(settings):
        issues.append(
            "full backup manifest exceeds the configured manifest limit of "
            f"{_format_limit(manifest_max_bytes(settings))}"
        )
    if media_total + len(backup_bytes) + manifest_estimate > settings.full_backup_max_bytes:
        issues.append(
            "full backup exceeds the configured archive size limit of "
            f"{_format_limit(settings.full_backup_max_bytes)}"
        )
    for item in media:
        try:
            _prepare_media_source(item, uploads_dir, settings)
        except FullBackupError as exc:
            issues.append(str(exc))
    return issues


def _write_full_backup_zip(
    temp_path: Path,
    prepared: _PreparedBackup,
    *,
    uploads_dir: str | Path,
    settings: Settings,
    orphan_count: int,
) -> BuiltFullBackup:
    """Synchronous worker-thread ZIP writer/hasher (no database session access)."""
    backup_bytes = prepared.backup_bytes
    media = prepared.media
    entries: list[FullBackupEntry] = []
    created_at = datetime.now(UTC)
    manifest_limit = manifest_max_bytes(settings)
    with zipfile.ZipFile(temp_path, "w", allowZip64=True) as archive:
        # Store metadata uncompressed too: guarantees ratio 1.0 so any archive built here
        # passes restore even when WT_FULL_BACKUP_MAX_COMPRESSION_RATIO=1.
        archive.writestr(_zip_info(BACKUP_JSON_NAME, zipfile.ZIP_STORED), backup_bytes)
        entries.append(
            FullBackupEntry(
                path=BACKUP_JSON_NAME,
                kind="backup",
                size_bytes=len(backup_bytes),
                sha256=hashlib.sha256(backup_bytes).hexdigest(),
            )
        )
        total_uncompressed = len(backup_bytes)
        for item in media:
            source_path = _prepare_media_source(item, uploads_dir, settings)
            digest = hashlib.sha256()
            written = 0
            info = _zip_info(item.path, zipfile.ZIP_STORED)
            try:
                with _open_media_source(source_path) as source, archive.open(
                    info, "w", force_zip64=item.size_bytes >= (1 << 31)
                ) as target:
                    while True:
                        try:
                            chunk = source.read(_READ_CHUNK)
                        except OSError as exc:
                            raise FullBackupError(
                                "could not read a stored media file while building the backup"
                            ) from exc
                        if not chunk:
                            break
                        written += len(chunk)
                        if written > item.size_bytes:
                            raise FullBackupError(
                                "stored media file changed size while building the backup"
                            )
                        digest.update(chunk)
                        target.write(chunk)
            except FullBackupError:
                raise
            except OSError as exc:
                raise FullBackupError(
                    "could not read a stored media file while building the backup"
                ) from exc
            if written != item.size_bytes:
                raise FullBackupError(
                    "stored media file changed size while building the backup"
                )
            total_uncompressed += written
            if total_uncompressed > settings.full_backup_max_uncompressed_bytes:
                raise FullBackupLimitError(
                    "full backup exceeds the configured uncompressed size limit of "
                    f"{_format_limit(settings.full_backup_max_uncompressed_bytes)}"
                )
            entries.append(
                FullBackupEntry(
                    path=item.path,
                    kind=item.kind,  # type: ignore[arg-type]
                    size_bytes=written,
                    sha256=digest.hexdigest(),
                )
            )
        manifest = FullBackupManifest(
            format=FULL_BACKUP_FORMAT,
            version=FULL_BACKUP_VERSION,
            created_at=created_at,
            backup=FullBackupBackupRef(
                path=BACKUP_JSON_NAME,
                format=EXPORT_FORMAT,
                version=EXPORT_VERSION,
                size_bytes=len(backup_bytes),
                sha256=hashlib.sha256(backup_bytes).hexdigest(),
            ),
            entries=entries,
            media=prepared.media_entries,
            warnings=_manifest_warnings(orphan_count),
        )
        manifest_bytes = manifest.model_dump_json().encode("utf-8")
        if len(manifest_bytes) > manifest_limit:
            raise FullBackupLimitError(
                "full backup manifest exceeds the configured manifest limit of "
                f"{_format_limit(manifest_limit)}"
            )
        total_uncompressed += len(manifest_bytes)
        if total_uncompressed > settings.full_backup_max_uncompressed_bytes:
            raise FullBackupLimitError(
                "full backup exceeds the configured uncompressed size limit of "
                f"{_format_limit(settings.full_backup_max_uncompressed_bytes)}"
            )
        archive.writestr(_zip_info(MANIFEST_NAME, zipfile.ZIP_STORED), manifest_bytes)
    final_size = temp_path.stat().st_size
    if final_size > settings.full_backup_max_bytes:
        raise FullBackupLimitError(
            "full backup exceeds the configured archive size limit of "
            f"{_format_limit(settings.full_backup_max_bytes)}"
        )
    image_count = sum(1 for item in media if item.kind == "asset_image")
    return BuiltFullBackup(
        path=temp_path,
        size_bytes=final_size,
        image_count=image_count,
        document_count=len(media) - image_count,
        orphan_upload_files=orphan_count,
    )


async def _referenced_upload_filenames(session: AsyncSession) -> tuple[set[str], set[str]]:
    referenced_images = set(
        (await session.execute(select(AssetImage.filename))).scalars().all()
    )
    referenced_documents = set(
        (await session.execute(select(EntityDocument.filename))).scalars().all()
    )
    return referenced_images, referenced_documents


async def orphan_upload_file_count(
    session: AsyncSession, *, uploads_dir: str | Path
) -> int:
    """Count app-named live upload files not referenced by any household metadata.

    The reference lookup ends its read transaction before scanning the uploads directory in
    a worker thread, so no pooled DB connection is held idle during disk I/O.
    """
    referenced_images, referenced_documents = await _referenced_upload_filenames(session)
    if session.in_transaction():
        await session.rollback()
    return await anyio.to_thread.run_sync(
        functools.partial(
            _count_orphan_upload_files,
            uploads_dir,
            referenced_images,
            referenced_documents,
        ),
        abandon_on_cancel=False,
    )


async def _collect_full_backup_inputs(
    session: AsyncSession, household_id: int
) -> _PreparedBackup:
    payload = await export_import_service.build_export(session, household_id)
    asset_ids = list(
        (
            await session.execute(
                select(Asset.id).where(Asset.household_id == household_id).order_by(Asset.id)
            )
        )
        .scalars()
        .all()
    )
    loan_ids = list(
        (
            await session.execute(
                select(Loan.id).where(Loan.household_id == household_id).order_by(Loan.id)
            )
        )
        .scalars()
        .all()
    )
    policy_ids = list(
        (
            await session.execute(
                select(InsurancePolicy.id)
                .where(InsurancePolicy.household_id == household_id)
                .order_by(InsurancePolicy.id)
            )
        )
        .scalars()
        .all()
    )
    if (
        len(asset_ids) != len(payload.assets)
        or len(loan_ids) != len(payload.loans)
        or len(policy_ids) != len(payload.insurance_policies)
    ):
        raise FullBackupError("household ledger changed while building the backup; try again")

    image_rows = list(
        (
            await session.execute(
                select(AssetImage)
                .join(Asset, AssetImage.asset_id == Asset.id)
                .where(
                    Asset.household_id == household_id,
                    AssetImage.household_id == household_id,
                )
                .order_by(Asset.id, AssetImage.sort_order, AssetImage.id)
            )
        )
        .scalars()
        .all()
    )
    images_by_asset: dict[int, list[AssetImage]] = {}
    for row in image_rows:
        images_by_asset.setdefault(row.asset_id, []).append(row)

    media: list[_MediaToPack] = []
    media_entries: list[FullBackupImageMedia | FullBackupDocumentMedia] = []
    for asset_index, (asset_id, exported_asset) in enumerate(
        zip(asset_ids, payload.assets, strict=True)
    ):
        rows = images_by_asset.get(asset_id, [])
        if len(rows) != len(exported_asset.images):
            raise FullBackupError(
                "asset image metadata is inconsistent; cannot create a complete full backup"
            )
        for image_index, (image_row, image_meta) in enumerate(
            zip(rows, exported_asset.images, strict=True)
        ):
            if (
                image_row.original_name != image_meta.original_name
                or image_row.content_type != image_meta.content_type
                or int(image_row.size_bytes) != int(image_meta.size_bytes)
                or int(image_row.sort_order) != int(image_meta.sort_order)
            ):
                raise FullBackupError(
                    "asset image metadata is inconsistent; cannot create a complete full backup"
                )
            archive_path = f"{UPLOADS_DIR_NAME}/{image_row.filename}"
            media.append(
                _MediaToPack(
                    kind="asset_image",
                    path=archive_path,
                    filename=image_row.filename,
                    original_name=image_row.original_name,
                    content_type=image_row.content_type,
                    size_bytes=int(image_row.size_bytes),
                    entity_type="asset",
                    entity_index=asset_index,
                    media_index=image_index,
                )
            )
            media_entries.append(
                FullBackupImageMedia(
                    kind="asset_image",
                    path=archive_path,
                    asset_index=asset_index,
                    image_index=image_index,
                )
            )

    document_rows = list(
        (
            await session.execute(
                select(EntityDocument)
                .where(EntityDocument.household_id == household_id)
                .order_by(EntityDocument.created_at, EntityDocument.id)
            )
        )
        .scalars()
        .all()
    )
    asset_index_by_id = {asset_id: index for index, asset_id in enumerate(asset_ids)}
    loan_index_by_id = {loan_id: index for index, loan_id in enumerate(loan_ids)}
    policy_index_by_id = {policy_id: index for index, policy_id in enumerate(policy_ids)}
    document_counters: dict[tuple[str, int], int] = {}
    for doc_row in document_rows:
        if doc_row.asset_id is not None:
            entity_type = "asset"
            entity_index = asset_index_by_id.get(doc_row.asset_id)
            exported_docs = (
                payload.assets[entity_index].documents if entity_index is not None else []
            )
        elif doc_row.loan_id is not None:
            entity_type = "loan"
            entity_index = loan_index_by_id.get(doc_row.loan_id)
            exported_docs = (
                payload.loans[entity_index].documents if entity_index is not None else []
            )
        elif doc_row.insurance_policy_id is not None:
            entity_type = "insurance_policy"
            entity_index = policy_index_by_id.get(doc_row.insurance_policy_id)
            exported_docs = (
                payload.insurance_policies[entity_index].documents
                if entity_index is not None
                else []
            )
        else:
            raise FullBackupError(
                "document metadata is invalid; cannot create a complete full backup"
            )
        if entity_index is None:
            raise FullBackupError(
                "document metadata references a missing entity; cannot create a complete full backup"
            )
        key = (entity_type, entity_index)
        doc_index = document_counters.get(key, 0)
        document_counters[key] = doc_index + 1
        if doc_index >= len(exported_docs):
            raise FullBackupError(
                "document metadata is inconsistent; cannot create a complete full backup"
            )
        doc_meta = exported_docs[doc_index]
        if (
            doc_row.original_name != doc_meta.original_name
            or doc_row.content_type != doc_meta.content_type
            or int(doc_row.size_bytes) != int(doc_meta.size_bytes)
            or doc_row.uploaded_by != doc_meta.uploaded_by
        ):
            raise FullBackupError(
                "document metadata is inconsistent; cannot create a complete full backup"
            )
        archive_path = f"{UPLOADS_DIR_NAME}/{UPLOADS_DOCUMENTS_NAME}/{doc_row.filename}"
        media.append(
            _MediaToPack(
                kind="entity_document",
                path=archive_path,
                filename=doc_row.filename,
                original_name=doc_row.original_name,
                content_type=doc_row.content_type,
                size_bytes=int(doc_row.size_bytes),
                entity_type=entity_type,
                entity_index=entity_index,
                media_index=doc_index,
            )
        )
        media_entries.append(
            FullBackupDocumentMedia(
                kind="entity_document",
                path=archive_path,
                entity_type=entity_type,  # type: ignore[arg-type]
                entity_index=entity_index,
                document_index=doc_index,
            )
        )

    expected_document_count = (
        sum(len(asset.documents) for asset in payload.assets)
        + sum(len(loan.documents) for loan in payload.loans)
        + sum(len(policy.documents) for policy in payload.insurance_policies)
    )
    if len(document_rows) != expected_document_count:
        raise FullBackupError(
            "document metadata is inconsistent; cannot create a complete full backup"
        )
    if _structure_exceeds_depth(payload.model_dump(mode="python"), _MAX_JSON_NESTING):
        raise FullBackupError(
            "household ledger JSON is too deeply nested to safely create or restore a full "
            f"backup (maximum JSON nesting depth is {_MAX_JSON_NESTING})"
        )
    try:
        backup_bytes = payload.model_dump_json().encode("utf-8")
    except ValueError as exc:
        raise FullBackupError(
            "household ledger JSON is too deeply nested to safely create or restore a full "
            f"backup (maximum JSON nesting depth is {_MAX_JSON_NESTING})"
        ) from exc
    if _json_exceeds_depth(backup_bytes.decode("utf-8"), _MAX_JSON_NESTING):
        raise FullBackupError(
            "household ledger JSON is too deeply nested to safely create or restore a full "
            f"backup (maximum JSON nesting depth is {_MAX_JSON_NESTING})"
        )
    return _PreparedBackup(
        backup_bytes=backup_bytes, media=media, media_entries=media_entries
    )


def _check_backup_limits_before_write(
    prepared: _PreparedBackup, settings: Settings
) -> None:
    if len(prepared.backup_bytes) > settings.import_max_bytes:
        raise FullBackupLimitError(
            "household ledger JSON exceeds the configured JSON import limit of "
            f"{_format_limit(settings.import_max_bytes)}; raise WT_IMPORT_MAX_BYTES"
        )
    if 2 + len(prepared.media) > settings.full_backup_max_files:
        raise FullBackupLimitError(
            "full backup needs more than the configured "
            f"{settings.full_backup_max_files} files; reduce attachments or raise "
            "WT_FULL_BACKUP_MAX_FILES"
        )
    media_total = sum(item.size_bytes for item in prepared.media)
    if media_total + len(prepared.backup_bytes) > settings.full_backup_max_bytes:
        raise FullBackupLimitError(
            "full backup exceeds the configured archive size limit of "
            f"{_format_limit(settings.full_backup_max_bytes)}"
        )
    if media_total + len(prepared.backup_bytes) > settings.full_backup_max_uncompressed_bytes:
        raise FullBackupLimitError(
            "full backup exceeds the configured uncompressed size limit of "
            f"{_format_limit(settings.full_backup_max_uncompressed_bytes)}"
        )


async def build_full_backup(
    session: AsyncSession,
    household_id: int,
    *,
    uploads_dir: str | Path,
    settings: Settings,
) -> BuiltFullBackup:
    """Create a streaming-friendly temporary full backup ZIP for one household.

    Async metadata/reference reads happen on the event loop and their read transaction is
    ended before offloading path checks, media content validation, hashing and ZIP writing to
    a worker thread. No DB connection is checked out idle-in-transaction during that work,
    and worker functions never receive or touch the AsyncSession.
    """
    prepared = await _collect_full_backup_inputs(session, household_id)
    _check_backup_limits_before_write(prepared, settings)
    orphan_count = await orphan_upload_file_count(session, uploads_dir=uploads_dir)
    if session.in_transaction():
        await session.rollback()
    fd, temp_name = tempfile.mkstemp(prefix="wt-full-backup-", suffix=".zip")
    os.close(fd)
    temp_path = Path(temp_name)
    try:
        os.chmod(temp_path, 0o600)
        worker = functools.partial(
            _write_full_backup_zip,
            temp_path,
            prepared,
            uploads_dir=uploads_dir,
            settings=settings,
            orphan_count=orphan_count,
        )
        return await anyio.to_thread.run_sync(worker, abandon_on_cancel=False)
    except BaseException:
        with contextlib.suppress(OSError):
            temp_path.unlink(missing_ok=True)
        raise


async def preflight_full_backup(
    session: AsyncSession,
    household_id: int,
    *,
    uploads_dir: str | Path,
    settings: Settings,
) -> FullBackupStatusOut:
    """Owner-only preflight status used before direct browser downloads."""
    orphan_count = await orphan_upload_file_count(session, uploads_dir=uploads_dir)
    try:
        prepared = await _collect_full_backup_inputs(session, household_id)
    except FullBackupError as exc:
        return FullBackupStatusOut(
            ready=False, issues=[str(exc)], orphan_upload_files=orphan_count
        )
    if session.in_transaction():
        await session.rollback()
    worker = functools.partial(
        _preflight_backup_inputs,
        prepared,
        uploads_dir=uploads_dir,
        settings=settings,
        orphan_count=orphan_count,
    )
    issues = await anyio.to_thread.run_sync(worker, abandon_on_cancel=False)
    return FullBackupStatusOut(
        ready=not issues, issues=issues, orphan_upload_files=orphan_count
    )


def _validate_archive_member_name(name: str) -> None:
    safe_name = _safe_path_for_error(name)
    if not name or len(name) > _MAX_ARCHIVE_PATH_LENGTH:
        raise FullBackupError(f"invalid archive entry path (max {_MAX_ARCHIVE_PATH_LENGTH} chars)")
    if (
        "\\" in name
        or ":" in name
        or "\x00" in name
        or any(ord(character) < 32 or ord(character) == 127 for character in name)
    ):
        raise FullBackupError(f"unsafe archive entry path: {safe_name}")
    if name.startswith("/") or name.endswith("/"):
        raise FullBackupError(f"unsafe archive entry path: {safe_name}")
    parts = name.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        raise FullBackupError(f"unsafe archive entry path: {safe_name}")
    if any(part.startswith(".") for part in parts):
        raise FullBackupError(f"reserved archive entry path: {safe_name}")
    if name in {MANIFEST_NAME, BACKUP_JSON_NAME}:
        return
    if parts[0] == UPLOADS_DIR_NAME and len(parts) >= 2:
        if len(parts) > 3 or (len(parts) == 3 and parts[1] != UPLOADS_DOCUMENTS_NAME):
            raise FullBackupError(f"unexpected archive entry path: {safe_name}")
        return
    raise FullBackupError(f"unexpected archive entry: {safe_name}")


def _validate_archive_media_path(path: str, kind: str) -> None:
    parts = path.split("/")
    if kind == "asset_image":
        if (
            len(parts) != 2
            or parts[0] != UPLOADS_DIR_NAME
            or not _IMAGE_NAME_RE.fullmatch(parts[1])
        ):
            raise FullBackupError(
                "unsafe or unsupported asset image path in archive: "
                f"{_safe_path_for_error(path)}"
            )
    else:
        if (
            len(parts) != 3
            or parts[0] != UPLOADS_DIR_NAME
            or parts[1] != UPLOADS_DOCUMENTS_NAME
            or not _DOCUMENT_NAME_RE.fullmatch(parts[2])
        ):
            raise FullBackupError(
                "unsafe or unsupported document path in archive: "
                f"{_safe_path_for_error(path)}"
            )


def _read_at(handle: Any, offset: int, length: int) -> bytes:
    handle.seek(offset)
    data = handle.read(length)
    if len(data) != length:
        raise FullBackupError("full backup ZIP metadata is truncated")
    return data


def _scan_zip_central_directory(
    archive_file: Path,
    *,
    cd_offset: int,
    cd_size: int,
    declared_entries: int,
    max_files: int,
) -> int:
    """Stream-parse central-directory headers without constructing ZipInfo objects.

    Validates every header signature/length/record bound, counts actual records, and rejects
    archives that declare a smaller EOCD entry count than the central directory actually
    contains (which would otherwise make ``ZipFile.infolist()`` materialize extra entries).
    """
    position_end = cd_offset + cd_size
    actual = 0
    try:
        with archive_file.open("rb") as handle:
            handle.seek(cd_offset)
            remaining = cd_size
            while remaining > 0:
                if actual >= declared_entries:
                    raise FullBackupError(
                        "full backup central directory contains more entries than "
                        f"declared in EOCD ({declared_entries})"
                    )
                if remaining < 46:
                    raise FullBackupError(
                        "full backup central directory is truncated or malformed"
                    )
                fixed = handle.read(46)
                if len(fixed) != 46 or fixed[:4] != _ZIP_CENTRAL_HEADER_SIG:
                    raise FullBackupError("full backup central directory entry is malformed")
                name_len, extra_len, comment_len = struct.unpack_from("<HHH", fixed, 28)
                disk_start = struct.unpack_from("<H", fixed, 34)[0]
                if name_len == 0:
                    raise FullBackupError(
                        "full backup central directory entry has an empty filename"
                    )
                if disk_start not in {0, 0xFFFF}:
                    raise FullBackupError("full backup central directory is multi-disk")
                record_len = 46 + name_len + extra_len + comment_len
                if record_len > remaining:
                    raise FullBackupError(
                        "full backup central directory entry exceeds declared directory size"
                    )
                skip = record_len - 46
                while skip > 0:
                    chunk = handle.read(min(skip, _READ_CHUNK))
                    if not chunk:
                        raise FullBackupError(
                            "full backup central directory is truncated or malformed"
                        )
                    skip -= len(chunk)
                remaining -= record_len
                actual += 1
                if actual > max_files:
                    raise FullBackupLimitError(
                        f"full backup central directory contains more than the configured "
                        f"{max_files} file limit"
                    )
            if handle.tell() != position_end:  # pragma: no cover - defensive bounds guard
                raise FullBackupError("full backup central directory length is inconsistent")
    except FullBackupError:
        raise
    except (OSError, struct.error) as exc:
        raise FullBackupError("full backup ZIP metadata is invalid or unreadable") from exc
    if actual != declared_entries:
        raise FullBackupError(
            f"full backup central directory contains {actual} entries but EOCD declares "
            f"{declared_entries}"
        )
    return actual


def _prescan_zip_central_directory(archive_file: Path, settings: Settings) -> int:
    """Parse EOCD/Zip64 metadata before Starlette/zipfile materializes infolist.

    Rejects archives declaring too many entries or oversized central-directory metadata
    without constructing ZipInfo objects for them.
    """
    try:
        file_size = archive_file.stat().st_size
    except OSError as exc:
        raise FullBackupError("full backup archive could not be read") from exc
    if file_size < 22:
        raise FullBackupError("full backup is not a valid ZIP archive")
    try:
        with archive_file.open("rb") as handle:
            tail_size = min(file_size, 22 + _MAX_ZIP_COMMENT)
            handle.seek(file_size - tail_size)
            tail = handle.read(tail_size)
            eocd_index = -1
            search_end = len(tail)
            while True:
                idx = tail.rfind(_ZIP_EOCD_SIG, 0, search_end)
                if idx < 0:
                    break
                if idx + 22 <= len(tail):
                    comment_len = struct.unpack_from("<H", tail, idx + 20)[0]
                    if idx + 22 + comment_len == len(tail):
                        eocd_index = idx
                        break
                search_end = idx
            if eocd_index < 0:
                raise FullBackupError("full backup is not a valid ZIP archive")
            eocd_offset = file_size - len(tail) + eocd_index
            disk_no, cd_disk, entries_disk, entries_total, cd_size, cd_offset, _ = (
                struct.unpack_from("<HHHHIIH", tail, eocd_index + 4)
            )
            if disk_no != 0 or cd_disk != 0 or entries_disk != entries_total:
                raise FullBackupError("multi-disk ZIP archives are not supported")
            locator_offset = eocd_offset - 20
            has_locator = False
            if locator_offset >= 0:
                locator = _read_at(handle, locator_offset, 20)
                if locator[:4] == _ZIP64_LOCATOR_SIG:
                    has_locator = True
            # EOCD 0xFFFF/0xFFFFFFFF values can be literal legacy values without a Zip64
            # locator (e.g. Python zipfile writes 65,535 entries using EOCD 0xFFFF and no
            # Zip64 record). Accept literal 0xFFFF entry counts when no locator exists, then
            # enforce configured file-count/central-directory bounds below. Only 64-bit
            # size/offset sentinels require Zip64.
            if not has_locator and (
                cd_size == 0xFFFFFFFF or cd_offset == 0xFFFFFFFF
            ):
                raise FullBackupError("invalid Zip64 end-of-central-directory metadata")
            cd_end_limit = eocd_offset
            if has_locator:
                locator = _read_at(handle, locator_offset, 20)
                _, zip64_disk, zip64_eocd_offset, total_disks = struct.unpack(
                    "<4sIQI", locator
                )
                if zip64_disk != 0 or total_disks not in {0, 1}:
                    raise FullBackupError("multi-disk Zip64 archives are not supported")
                if zip64_eocd_offset + 56 > locator_offset:
                    raise FullBackupError("invalid Zip64 end-of-central-directory location")
                zip64_header = _read_at(handle, zip64_eocd_offset, 56)
                if zip64_header[:4] != _ZIP64_EOCD_SIG:
                    raise FullBackupError("invalid Zip64 end-of-central-directory record")
                size_of_record = struct.unpack_from("<Q", zip64_header, 4)[0]
                if size_of_record < 44 or zip64_eocd_offset + 12 + size_of_record > locator_offset:
                    raise FullBackupError("invalid Zip64 end-of-central-directory record size")
                (
                    _,
                    _,
                    zip64_disk_no,
                    zip64_cd_disk,
                    zip64_entries_disk,
                    zip64_entries_total,
                    cd_size,
                    cd_offset,
                ) = struct.unpack_from("<HHIIQQQQ", zip64_header, 12)
                if (
                    zip64_disk_no != 0
                    or zip64_cd_disk != 0
                    or zip64_entries_disk != zip64_entries_total
                ):
                    raise FullBackupError("multi-disk Zip64 archives are not supported")
                entries_total = zip64_entries_total
                cd_end_limit = zip64_eocd_offset
    except FullBackupError:
        raise
    except (OSError, struct.error) as exc:
        raise FullBackupError("full backup ZIP metadata is invalid or unreadable") from exc
    if entries_total > settings.full_backup_max_files:
        raise FullBackupLimitError(
            f"full backup declares {entries_total} entries, exceeding the configured "
            f"{settings.full_backup_max_files} file limit"
        )
    if cd_size < 0 or cd_offset < 0 or cd_offset > file_size:
        raise FullBackupError("invalid ZIP central directory bounds")
    if cd_offset + cd_size > cd_end_limit or cd_size > file_size:
        raise FullBackupError("invalid ZIP central directory bounds")
    if entries_total > 0:
        if cd_size == 0 or cd_size < entries_total * 46:
            raise FullBackupError("invalid ZIP central directory entry count/size")
    elif cd_size != 0:
        raise FullBackupError("invalid ZIP central directory for empty archive")
    allowed_cd = entries_total * _MAX_CENTRAL_DIR_ENTRY_BYTES + _CENTRAL_DIR_OVERHEAD_BYTES
    if cd_size > allowed_cd:
        raise FullBackupLimitError(
            "full backup central directory size exceeds the configured entry-bound limit"
        )
    _scan_zip_central_directory(
        archive_file,
        cd_offset=cd_offset,
        cd_size=cd_size,
        declared_entries=entries_total,
        max_files=settings.full_backup_max_files,
    )
    return entries_total


def _zip_read_error(exc: BaseException) -> FullBackupError:
    return FullBackupError(f"full backup archive is corrupt or unreadable ({type(exc).__name__})")


def _read_zip_entry_bytes(
    archive: zipfile.ZipFile,
    info: zipfile.ZipInfo,
    *,
    max_bytes: int,
    label: str,
) -> bytes:
    if info.file_size > max_bytes:
        raise FullBackupLimitError(
            f"full backup {label} exceeds the configured size limit of {_format_limit(max_bytes)}"
        )
    out = bytearray()
    try:
        with archive.open(info, "r") as handle:
            while True:
                chunk = handle.read(_READ_CHUNK)
                if not chunk:
                    break
                if len(out) + len(chunk) > max_bytes:
                    raise FullBackupLimitError(
                        f"full backup {label} exceeds the configured size limit of "
                        f"{_format_limit(max_bytes)}"
                    )
                out.extend(chunk)
    except FullBackupError:
        raise
    except (
        zipfile.BadZipFile,
        zipfile.LargeZipFile,
        zlib.error,
        RuntimeError,
        EOFError,
        OSError,
        ValueError,
        NotImplementedError,
    ) as exc:
        raise _zip_read_error(exc) from exc
    if len(out) != info.file_size:
        raise FullBackupError(f"full backup {label} size does not match the archive header")
    return bytes(out)


def _extract_zip_entry(
    archive: zipfile.ZipFile,
    info: zipfile.ZipInfo,
    entry: FullBackupEntry,
    destination: Path,
    *,
    max_remaining_uncompressed: int,
) -> None:
    if info.file_size != entry.size_bytes:
        raise FullBackupError(
            f"archive entry size does not match the full backup manifest: "
            f"{_safe_path_for_error(entry.path)}"
        )
    if entry.size_bytes > max_remaining_uncompressed:
        raise FullBackupLimitError(
            "full backup archive exceeds the configured uncompressed size limit of "
            f"{_format_limit(max_remaining_uncompressed)}"
        )
    digest = hashlib.sha256()
    total = 0
    fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as out_handle, archive.open(info, "r") as source:
            while True:
                chunk = source.read(_READ_CHUNK)
                if not chunk:
                    break
                total += len(chunk)
                if total > entry.size_bytes:
                    raise FullBackupError(
                        "archive entry is larger than the full backup manifest size"
                    )
                if total > max_remaining_uncompressed:
                    raise FullBackupLimitError(
                        "full backup archive exceeds the configured uncompressed size limit"
                    )
                digest.update(chunk)
                out_handle.write(chunk)
    except FullBackupError:
        raise
    except (
        zipfile.BadZipFile,
        zipfile.LargeZipFile,
        zlib.error,
        RuntimeError,
        EOFError,
        OSError,
        ValueError,
        NotImplementedError,
    ) as exc:
        raise _zip_read_error(exc) from exc
    if total != entry.size_bytes:
        raise FullBackupError(
            f"archive entry size does not match the full backup manifest: "
            f"{_safe_path_for_error(entry.path)}"
        )
    if digest.hexdigest() != entry.sha256:
        raise FullBackupError(
            f"archive entry checksum does not match the full backup manifest: "
            f"{_safe_path_for_error(entry.path)}"
        )


def _json_exceeds_depth(text: str, max_depth: int = _MAX_JSON_NESTING) -> bool:
    """Iterative nesting pre-scan so deeply nested JSON never reaches the C parser stack."""
    depth = 0
    in_string = False
    escaped = False
    for character in text:
        if in_string:
            if escaped:
                escaped = False
            elif character == "\\":
                escaped = True
            elif character == '"':
                in_string = False
            continue
        if character == '"':
            in_string = True
        elif character in "{[":
            depth += 1
            if depth > max_depth:
                return True
        elif character in "}]" and depth > 0:
            depth -= 1
    return False


def _parse_json_bytes(data: bytes, label: str) -> Any:
    def reject_constant(value: str) -> Any:
        raise ValueError(f"invalid JSON constant {value}")

    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise FullBackupError(f"{label} is not valid JSON") from exc
    if _json_exceeds_depth(text):
        raise FullBackupError(f"{label} is too deeply nested to parse safely")
    try:
        return json.loads(text, parse_constant=reject_constant)
    except RecursionError as exc:
        raise FullBackupError(f"{label} is too deeply nested to parse safely") from exc
    except (json.JSONDecodeError, ValueError) as exc:
        raise FullBackupError(f"{label} is not valid JSON") from exc


def _new_media_filename(ext: str, used: set[str]) -> str:
    while True:
        candidate = f"{uuid.uuid4().hex}.{ext}"
        if candidate not in used:
            used.add(candidate)
            return candidate


def _validate_and_stage_archive(
    archive_path: str | Path,
    *,
    staging_dir: Path,
    uploads_dir: str | Path,
    settings: Settings,
) -> tuple[ExportPayload, MediaRestorePlan]:
    archive_file = Path(archive_path)
    try:
        archive_size = archive_file.stat().st_size
    except OSError as exc:
        raise FullBackupError("full backup archive could not be read") from exc
    if archive_size <= 0:
        raise FullBackupError("full backup archive is empty")
    if archive_size > settings.full_backup_max_bytes:
        raise FullBackupLimitError(
            "full backup archive exceeds the configured size limit of "
            f"{_format_limit(settings.full_backup_max_bytes)}"
        )
    declared_entries = _prescan_zip_central_directory(archive_file, settings)

    try:
        archive = zipfile.ZipFile(archive_file, "r")
    except (zipfile.BadZipFile, zipfile.LargeZipFile, OSError, ValueError) as exc:
        raise FullBackupError("full backup is not a valid ZIP archive") from exc

    with archive:
        infos = archive.infolist()
        if len(infos) != declared_entries:
            raise FullBackupError(
                "full backup central directory entry count does not match ZIP metadata"
            )
        if len(infos) > settings.full_backup_max_files:
            raise FullBackupLimitError(
                "full backup contains more than the configured "
                f"{settings.full_backup_max_files} files"
            )
        zip_infos: dict[str, zipfile.ZipInfo] = {}
        header_uncompressed = 0
        for info in infos:
            _validate_archive_member_name(info.filename)
            if info.filename in zip_infos:
                raise FullBackupError(
                    f"full backup contains duplicate archive entry "
                    f"{_safe_path_for_error(info.filename)}"
                )
            if info.is_dir():
                raise FullBackupError(
                    f"full backup entry must be a regular file: "
                    f"{_safe_path_for_error(info.filename)}"
                )
            mode = info.external_attr >> 16
            file_type = stat.S_IFMT(mode)
            if file_type not in {0, stat.S_IFREG}:
                raise FullBackupError(
                    f"full backup entry must be a regular file: "
                    f"{_safe_path_for_error(info.filename)}"
                )
            if info.flag_bits & 0x1:
                raise FullBackupError(
                    f"encrypted full backup entry is not supported: "
                    f"{_safe_path_for_error(info.filename)}"
                )
            if info.compress_type not in _ALLOWED_COMPRESSION:
                raise FullBackupError(
                    f"unsupported compression method in full backup: "
                    f"{_safe_path_for_error(info.filename)}"
                )
            if info.file_size < 0 or info.compress_size < 0:
                raise FullBackupError("invalid entry size in full backup")
            header_uncompressed += info.file_size
            if header_uncompressed > settings.full_backup_max_uncompressed_bytes:
                raise FullBackupLimitError(
                    "full backup exceeds the configured uncompressed size limit of "
                    f"{_format_limit(settings.full_backup_max_uncompressed_bytes)}"
                )
            if info.file_size > 0:
                if info.compress_size <= 0:
                    raise FullBackupLimitError(
                        "full backup entry exceeds the configured compression ratio limit"
                    )
                ratio = info.file_size / info.compress_size
                if ratio > settings.full_backup_max_compression_ratio:
                    raise FullBackupLimitError(
                        "full backup entry exceeds the configured compression ratio limit"
                    )
            zip_infos[info.filename] = info
        if archive_size > 0 and header_uncompressed / archive_size > (
            settings.full_backup_max_compression_ratio
        ):
            raise FullBackupLimitError(
                "full backup exceeds the configured compression ratio limit"
            )
        if MANIFEST_NAME not in zip_infos or BACKUP_JSON_NAME not in zip_infos:
            raise FullBackupError("full backup must contain manifest.json and backup.json")

        actual_uncompressed = 0
        manifest_info = zip_infos[MANIFEST_NAME]
        manifest_cap = manifest_max_bytes(settings)
        if manifest_info.file_size > manifest_cap:
            raise FullBackupLimitError(
                "full backup manifest.json exceeds the configured manifest limit of "
                f"{_format_limit(manifest_cap)}"
            )
        manifest_limit = min(
            manifest_cap,
            settings.full_backup_max_uncompressed_bytes - actual_uncompressed,
        )
        manifest_bytes = _read_zip_entry_bytes(
            archive, manifest_info, max_bytes=manifest_limit, label="manifest.json"
        )
        actual_uncompressed += len(manifest_bytes)
        manifest_json = _parse_json_bytes(manifest_bytes, "manifest.json")
        if not isinstance(manifest_json, dict):
            raise FullBackupError("full backup manifest must be a JSON object")
        try:
            manifest = FullBackupManifest.model_validate(manifest_json)
        except ValidationError as exc:
            raise FullBackupError(
                f"invalid full backup manifest: {_validation_message(exc)}",
                status_code=422,
            ) from exc
        if len(manifest.warnings) > 20 or any(
            not isinstance(warning, str) or len(warning) > 500
            for warning in manifest.warnings
        ):
            raise FullBackupError(
                "invalid full backup manifest warnings", status_code=422
            )
        if manifest.format != FULL_BACKUP_FORMAT:
            raise FullBackupError(
                f"unsupported full backup format: expected {FULL_BACKUP_FORMAT}"
            )
        if manifest.version != FULL_BACKUP_VERSION:
            raise FullBackupError(
                f"unsupported full backup version: {manifest.version}"
            )
        if 2 + len(manifest.media) > settings.full_backup_max_files:
            raise FullBackupLimitError(
                "full backup manifest references more than the configured "
                f"{settings.full_backup_max_files} files"
            )
        if manifest.backup.path != BACKUP_JSON_NAME:
            raise FullBackupError("full backup manifest backup path must be backup.json")
        if manifest.backup.format != EXPORT_FORMAT:
            raise FullBackupError(
                f"unsupported export format in full backup: expected {EXPORT_FORMAT}"
            )
        if manifest.backup.version != EXPORT_VERSION:
            raise FullBackupError(
                f"unsupported export version in full backup: {manifest.backup.version}"
            )

        entries_by_path: dict[str, FullBackupEntry] = {}
        for entry in manifest.entries:
            _validate_archive_member_name(entry.path)
            if entry.path in entries_by_path:
                raise FullBackupError(
                    f"full backup manifest contains duplicate entry "
                    f"{_safe_path_for_error(entry.path)}"
                )
            if entry.path not in zip_infos:
                raise FullBackupError(
                    f"full backup archive is missing manifest entry "
                    f"{_safe_path_for_error(entry.path)}"
                )
            info = zip_infos[entry.path]
            if info.file_size != entry.size_bytes:
                raise FullBackupError(
                    f"full backup entry size mismatch for {_safe_path_for_error(entry.path)}"
                )
            if entry.kind == "backup":
                if entry.path != BACKUP_JSON_NAME:
                    raise FullBackupError("full backup manifest backup entry path is invalid")
            elif entry.kind == "asset_image":
                _validate_archive_media_path(entry.path, "asset_image")
            else:
                _validate_archive_media_path(entry.path, "entity_document")
            entries_by_path[entry.path] = entry
        archive_paths = set(zip_infos) - {MANIFEST_NAME}
        manifest_paths = set(entries_by_path)
        if manifest_paths != archive_paths:
            missing = manifest_paths - archive_paths
            unexpected = archive_paths - manifest_paths
            details: list[str] = []
            if unexpected:
                details.append(f"unexpected archive entries: {_format_path_list(unexpected)}")
            if missing:
                details.append(f"missing archive entries: {_format_path_list(missing)}")
            raise FullBackupError(
                "full backup archive files do not match the manifest entry list ("
                + "; ".join(details)
                + ")"
            )
        backup_entry = entries_by_path.get(BACKUP_JSON_NAME)
        if backup_entry is None or backup_entry.kind != "backup":
            raise FullBackupError("full backup manifest is missing the backup.json entry")
        if (
            backup_entry.size_bytes != manifest.backup.size_bytes
            or backup_entry.sha256 != manifest.backup.sha256
        ):
            raise FullBackupError(
                "full backup manifest backup metadata does not match its entry"
            )

        media_by_path: dict[str, FullBackupImageMedia | FullBackupDocumentMedia] = {}
        media_keys: set[tuple[Any, ...]] = set()
        media_path_by_key: dict[tuple[Any, ...], str] = {}
        for media in manifest.media:
            if media.path in media_by_path:
                raise FullBackupError(
                    f"full backup manifest contains duplicate media mapping for "
                    f"{_safe_path_for_error(media.path)}"
                )
            _validate_archive_media_path(media.path, media.kind)
            media_entry = entries_by_path.get(media.path)
            if media_entry is None or media_entry.kind != media.kind:
                raise FullBackupError(
                    f"full backup manifest media mapping for "
                    f"{_safe_path_for_error(media.path)} does not match its entry list"
                )
            if isinstance(media, FullBackupImageMedia):
                key: tuple[Any, ...] = (
                    "asset_image",
                    media.asset_index,
                    media.image_index,
                )
            else:
                key = (
                    "entity_document",
                    media.entity_type,
                    media.entity_index,
                    media.document_index,
                )
            if key in media_keys:
                raise FullBackupError(
                    f"full backup manifest contains duplicate media mapping for "
                    f"{_safe_path_for_error(media.path)}"
                )
            media_keys.add(key)
            media_path_by_key[key] = media.path
            media_by_path[media.path] = media
        if set(media_by_path) != set(entries_by_path) - {BACKUP_JSON_NAME}:
            raise FullBackupError(
                "full backup manifest media mappings do not match its entry list"
            )

        backup_info = zip_infos[BACKUP_JSON_NAME]
        if backup_info.file_size > settings.import_max_bytes:
            raise FullBackupLimitError(
                "full backup backup.json exceeds the configured JSON import limit of "
                f"{_format_limit(settings.import_max_bytes)}"
            )
        backup_limit = min(
            settings.full_backup_max_uncompressed_bytes - actual_uncompressed,
            settings.import_max_bytes,
        )
        backup_bytes = _read_zip_entry_bytes(
            archive,
            backup_info,
            max_bytes=backup_limit,
            label="backup.json",
        )
        actual_uncompressed += len(backup_bytes)
        if len(backup_bytes) != backup_entry.size_bytes:
            raise FullBackupError("backup.json size does not match the full backup manifest")
        if hashlib.sha256(backup_bytes).hexdigest() != backup_entry.sha256:
            raise FullBackupError("backup.json checksum does not match the full backup manifest")
        backup_json = _parse_json_bytes(backup_bytes, "backup.json")
        if not isinstance(backup_json, dict):
            raise FullBackupError("backup.json must be a JSON object")
        try:
            payload = ExportPayload.model_validate(backup_json)
        except ValidationError as exc:
            raise FullBackupError(
                f"backup.json is not a valid Wealth Tracker export: "
                f"{_validation_message(exc)}",
                status_code=422,
            ) from exc
        if payload.format != EXPORT_FORMAT:
            raise FullBackupError(
                f"unsupported export format: expected {EXPORT_FORMAT}"
            )
        if payload.version != EXPORT_VERSION:
            raise FullBackupError(f"unsupported export version: {payload.version}")
        # Older application builds could persist an explicit split marker alongside
        # payment components that no longer add up to the payment amount. The marker is
        # only a promise that the stored split is safe to preserve during later replay;
        # it is not financial data. Keep the archived amounts intact, but clear a stale
        # marker so a full restore can recover the rest of the household backup.
        for loan in payload.loans:
            if loan.type == "gold":
                continue
            for payment in loan.payments:
                if (
                    payment.split_explicit
                    and not payment.is_prepayment
                    and payment.principal_paise + payment.interest_paise
                    != payment.amount_paise
                ):
                    payment.split_explicit = False
        try:
            export_import_service._validate_import_payload(payload)
        except RecursionError as exc:
            raise FullBackupError("backup.json is too deeply nested to validate") from exc

        expected_media: dict[tuple[Any, ...], tuple[str, Any]] = {}
        for asset_index, asset in enumerate(payload.assets):
            for image_index, image_item in enumerate(asset.images):
                expected_media[("asset_image", asset_index, image_index)] = (
                    "asset_image",
                    image_item,
                )
            for document_index, document_item in enumerate(asset.documents):
                expected_media[
                    ("entity_document", "asset", asset_index, document_index)
                ] = ("entity_document", document_item)
        for loan_index, loan in enumerate(payload.loans):
            for document_index, document_item in enumerate(loan.documents):
                expected_media[
                    ("entity_document", "loan", loan_index, document_index)
                ] = ("entity_document", document_item)
        for policy_index, policy in enumerate(payload.insurance_policies):
            for document_index, document_item in enumerate(policy.documents):
                expected_media[
                    ("entity_document", "insurance_policy", policy_index, document_index)
                ] = ("entity_document", document_item)
        for key in sorted(expected_media):
            if key not in media_keys:
                key_label = "/".join(str(part) for part in key)
                raise FullBackupError(
                    "full backup archive is missing media referenced by backup.json "
                    f"({key_label})"
                )
        for key in media_keys:
            if key not in expected_media:
                raise FullBackupError(
                    "full backup manifest references media not present in backup.json: "
                    f"{_safe_path_for_error(media_path_by_key.get(key, ''))}"
                )

        used_filenames: set[str] = set()
        staged_files: list[StagedMediaFile] = []
        for index, media in enumerate(manifest.media):
            entry = entries_by_path[media.path]
            staged_path = staging_dir / f"media-{index}.bin"
            remaining_uncompressed = (
                settings.full_backup_max_uncompressed_bytes - actual_uncompressed
            )
            _extract_zip_entry(
                archive,
                zip_infos[entry.path],
                entry,
                staged_path,
                max_remaining_uncompressed=remaining_uncompressed,
            )
            actual_uncompressed += entry.size_bytes
            if isinstance(media, FullBackupImageMedia):
                image_meta: ExportAssetImage = payload.assets[media.asset_index].images[
                    media.image_index
                ]
                if entry.size_bytes <= 0:
                    raise FullBackupError("asset image file in full backup is empty")
                if entry.size_bytes != int(image_meta.size_bytes):
                    raise FullBackupError(
                        "asset image size does not match backup.json metadata"
                    )
                if entry.size_bytes > settings.upload_max_image_bytes:
                    limit_mb = settings.upload_max_image_bytes / (1024 * 1024)
                    raise FullBackupError(
                        f"invalid asset image in full backup: each image must be at most "
                        f"{limit_mb:g} MB",
                        status_code=413,
                    )
                try:
                    content_type, ext, original_name = asset_images_service.validate_image_file(
                        staged_path,
                        declared_content_type=image_meta.content_type,
                        original_name=image_meta.original_name,
                        max_bytes=settings.upload_max_image_bytes,
                    )
                except asset_images_service.ImageUploadError as exc:
                    raise FullBackupError(
                        f"invalid asset image in full backup: {exc}",
                        status_code=exc.status_code,
                    ) from exc
                except OSError as exc:
                    raise FullBackupError("could not read asset image from full backup") from exc
                if content_type != image_meta.content_type:
                    raise FullBackupError(
                        "asset image content type does not match backup.json metadata"
                    )
                staged_files.append(
                    StagedMediaFile(
                        kind="asset_image",
                        entity_type="asset",
                        entity_index=media.asset_index,
                        media_index=media.image_index,
                        source_path=staged_path,
                        filename=_new_media_filename(ext, used_filenames),
                        original_name=original_name,
                        content_type=content_type,
                        size_bytes=entry.size_bytes,
                        sort_order=int(image_meta.sort_order),
                        created_at=image_meta.created_at,
                    )
                )
            else:
                document_meta: ExportDocument
                if media.entity_type == "asset":
                    document_meta = payload.assets[media.entity_index].documents[
                        media.document_index
                    ]
                elif media.entity_type == "loan":
                    document_meta = payload.loans[media.entity_index].documents[
                        media.document_index
                    ]
                else:
                    document_meta = payload.insurance_policies[media.entity_index].documents[
                        media.document_index
                    ]
                if entry.size_bytes <= 0:
                    raise FullBackupError("document file in full backup is empty")
                if entry.size_bytes != int(document_meta.size_bytes):
                    raise FullBackupError(
                        "document size does not match backup.json metadata"
                    )
                try:
                    content_type, ext, original_name = (
                        entity_documents_service.validate_document_file(
                            staged_path,
                            declared_content_type=document_meta.content_type,
                            original_name=document_meta.original_name,
                            max_bytes=settings.upload_max_document_bytes,
                        )
                    )
                except entity_documents_service.DocumentUploadError as exc:
                    raise FullBackupError(
                        f"invalid document in full backup: {exc}",
                        status_code=exc.status_code,
                    ) from exc
                if content_type != document_meta.content_type:
                    raise FullBackupError(
                        "document content type does not match backup.json metadata"
                    )
                staged_files.append(
                    StagedMediaFile(
                        kind="entity_document",
                        entity_type=media.entity_type,
                        entity_index=media.entity_index,
                        media_index=media.document_index,
                        source_path=staged_path,
                        filename=_new_media_filename(ext, used_filenames),
                        original_name=original_name,
                        content_type=content_type,
                        size_bytes=entry.size_bytes,
                        uploaded_by=document_meta.uploaded_by,
                        created_at=document_meta.created_at,
                    )
                )

    return payload, MediaRestorePlan(uploads_dir, staged_files)


async def spool_upload_to_temp(
    upload: StarletteUploadFile, *, max_bytes: int
) -> Path:
    """Copy an uploaded ZIP to a private 0600 temp file with a hard byte cap."""
    fd, temp_name = tempfile.mkstemp(prefix="wt-full-restore-upload-", suffix=".zip")
    path = Path(temp_name)
    total = 0
    handle = None
    try:
        os.chmod(path, 0o600)
        handle = os.fdopen(fd, "wb")
        with handle as out_handle:
            while True:
                chunk = await upload.read(_READ_CHUNK)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    raise FullBackupLimitError(
                        "full backup file exceeds the configured size limit of "
                        f"{_format_limit(max_bytes)}"
                    )
                out_handle.write(chunk)
        if total <= 0:
            raise FullBackupError("full backup file is empty")
        return path
    except BaseException:
        if handle is None:
            with contextlib.suppress(OSError):
                os.close(fd)
        with contextlib.suppress(OSError):
            path.unlink(missing_ok=True)
        raise


def _remove_tree(path: Path) -> None:
    shutil.rmtree(path, ignore_errors=True)


async def _cleanup_media_plan_async(media_plan: MediaRestorePlan) -> None:
    with anyio.CancelScope(shield=True):
        try:
            await anyio.to_thread.run_sync(
                media_plan.cleanup_installed, abandon_on_cancel=False
            )
        except Exception:
            with contextlib.suppress(Exception):
                media_plan.cleanup_installed()


async def restore_full_backup(
    session: AsyncSession,
    household_id: int,
    archive_path: str | Path,
    *,
    uploads_dir: str | Path,
    settings: Settings,
    actor: str | None = None,
) -> ImportResult:
    """Validate/stage a full backup ZIP, then atomically replace this household's data.

    Any pending request/auth read transaction is ended first. Filesystem/ZIP validation,
    extraction, media validation, hashing and installation run in worker threads; no
    AsyncSession is ever touched from those threads and no pooled connection is checked out
    idle-in-transaction during that work. Validated files are installed before a fresh DB
    transaction starts for the replace/audit commit, then rolled back/cleaned on any failure
    or cancellation (preserving files only when commit outcome is ambiguous/unconfirmed).
    """
    if session.in_transaction():
        await session.rollback()
    staging_dir = Path(tempfile.mkdtemp(prefix="wt-full-restore-"))
    try:
        os.chmod(staging_dir, 0o700)
        validate_worker = functools.partial(
            _validate_and_stage_archive,
            archive_path,
            staging_dir=staging_dir,
            uploads_dir=uploads_dir,
            settings=settings,
        )
        payload, media_plan = await anyio.to_thread.run_sync(
            validate_worker, abandon_on_cancel=False
        )
        try:
            await anyio.to_thread.run_sync(media_plan.install, abandon_on_cancel=False)
        except OSError as exc:
            await _cleanup_media_plan_async(media_plan)
            raise DomainError(
                "could not store restored upload files; no changes were saved"
            ) from exc
        except BaseException:
            await _cleanup_media_plan_async(media_plan)
            raise
        try:
            result = await export_import_service.import_payload(
                session,
                household_id,
                payload,
                mode="replace",
                actor=actor,
                uploads_dir=uploads_dir,
                media_plan=media_plan,
                full_restore_audit=True,
                _skip_payload_validation=True,
            )
        except BaseException:
            await _cleanup_media_plan_async(media_plan)
            raise
        return ImportResult(
            mode="replace",
            household_updated=result.household_updated,
            imported=result.imported,
            skipped=result.skipped,
            message=(
                "Full backup restored: "
                f"{result.imported.get('assets', 0)} assets, "
                f"{result.imported.get('loans', 0)} loans, "
                f"{result.imported.get('insurance_policies', 0)} policies, "
                f"{result.imported.get('asset_images', 0)} images, "
                f"{result.imported.get('entity_documents', 0)} documents."
            ),
        )
    finally:
        with anyio.CancelScope(shield=True):
            with contextlib.suppress(Exception):
                await anyio.to_thread.run_sync(
                    _remove_tree, staging_dir, abandon_on_cancel=False
                )


__all__ = [
    "BACKUP_JSON_NAME",
    "FULL_RESTORE_CONFIRMATION",
    "MANIFEST_NAME",
    "BuiltFullBackup",
    "FullBackupError",
    "FullBackupLimitError",
    "build_full_backup",
    "manifest_max_bytes",
    "orphan_upload_file_count",
    "preflight_full_backup",
    "restore_full_backup",
    "spool_upload_to_temp",
]
