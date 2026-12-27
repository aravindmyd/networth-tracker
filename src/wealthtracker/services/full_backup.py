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
live database or uploads tree, then installs validated new files with the replace
transaction and rolls back both on any failure.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
import uuid
import zipfile
import zlib
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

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
_MAX_MANIFEST_BYTES = 16 * 1024 * 1024
_MAX_ARCHIVE_PATH_LENGTH = 500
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


@dataclass(frozen=True)
class _MediaToPack:
    kind: str
    path: str
    source_path: Path
    size_bytes: int
    entity_type: str
    entity_index: int
    media_index: int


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
    if path.is_symlink() or not path.is_file():
        raise FullBackupError(
            f"a stored {label} file is missing; cannot create a complete full backup "
            "(verify WT_UPLOADS_DIR or run cleanup-uploads)"
        )
    try:
        actual_size = path.stat().st_size
    except OSError as exc:
        raise FullBackupError(f"could not read a stored {label} file") from exc
    if actual_size <= 0 or actual_size != int(expected_size):
        raise FullBackupError(
            f"a stored {label} file does not match its recorded size; "
            "cannot create a complete full backup"
        )
    return path


async def build_full_backup(
    session: AsyncSession,
    household_id: int,
    *,
    uploads_dir: str | Path,
    settings: Settings,
) -> BuiltFullBackup:
    """Create a streaming-friendly temporary full backup ZIP for one household."""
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
    if len(asset_ids) != len(payload.assets) or len(loan_ids) != len(payload.loans) or len(
        policy_ids
    ) != len(payload.insurance_policies):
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
            source_path = _safe_media_source(
                uploads_dir,
                kind="asset_image",
                filename=image_row.filename,
                expected_size=int(image_row.size_bytes),
                content_type=image_row.content_type,
            )
            archive_path = f"{UPLOADS_DIR_NAME}/{image_row.filename}"
            media.append(
                _MediaToPack(
                    kind="asset_image",
                    path=archive_path,
                    source_path=source_path,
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
        source_path = _safe_media_source(
            uploads_dir,
            kind="entity_document",
            filename=doc_row.filename,
            expected_size=int(doc_row.size_bytes),
            content_type=doc_row.content_type,
        )
        archive_path = f"{UPLOADS_DIR_NAME}/{UPLOADS_DOCUMENTS_NAME}/{doc_row.filename}"
        media.append(
            _MediaToPack(
                kind="entity_document",
                path=archive_path,
                source_path=source_path,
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

    if 2 + len(media) > settings.full_backup_max_files:
        raise FullBackupLimitError(
            "full backup needs more than the configured "
            f"{settings.full_backup_max_files} files; reduce attachments or raise "
            "WT_FULL_BACKUP_MAX_FILES"
        )
    media_total = sum(item.size_bytes for item in media)
    if media_total + 1 > settings.full_backup_max_bytes:
        raise FullBackupLimitError(
            "full backup exceeds the configured archive size limit of "
            f"{_format_limit(settings.full_backup_max_bytes)}"
        )
    if media_total > settings.full_backup_max_uncompressed_bytes:
        raise FullBackupLimitError(
            "full backup exceeds the configured uncompressed size limit of "
            f"{_format_limit(settings.full_backup_max_uncompressed_bytes)}"
        )

    backup_bytes = payload.model_dump_json().encode("utf-8")
    if media_total + len(backup_bytes) > settings.full_backup_max_uncompressed_bytes:
        raise FullBackupLimitError(
            "full backup exceeds the configured uncompressed size limit of "
            f"{_format_limit(settings.full_backup_max_uncompressed_bytes)}"
        )

    fd, temp_name = tempfile.mkstemp(prefix="wt-full-backup-", suffix=".zip")
    os.close(fd)
    temp_path = Path(temp_name)
    try:
        os.chmod(temp_path, 0o600)
        entries: list[FullBackupEntry] = []
        created_at = datetime.now(UTC)
        with zipfile.ZipFile(temp_path, "w", allowZip64=True) as archive:
            archive.writestr(
                _zip_info(BACKUP_JSON_NAME, zipfile.ZIP_DEFLATED), backup_bytes
            )
            entries.append(
                FullBackupEntry(
                    path=BACKUP_JSON_NAME,
                    kind="backup",
                    size_bytes=len(backup_bytes),
                    sha256=hashlib.sha256(backup_bytes).hexdigest(),
                )
            )
            for item in media:
                digest = hashlib.sha256()
                written = 0
                info = _zip_info(item.path, zipfile.ZIP_STORED)
                with item.source_path.open("rb") as source, archive.open(
                    info, "w", force_zip64=item.size_bytes >= (1 << 31)
                ) as target:
                    while True:
                        chunk = source.read(_READ_CHUNK)
                        if not chunk:
                            break
                        written += len(chunk)
                        if written > item.size_bytes:
                            raise FullBackupError(
                                "stored media file changed size while building the backup"
                            )
                        digest.update(chunk)
                        target.write(chunk)
                if written != item.size_bytes:
                    raise FullBackupError(
                        "stored media file changed size while building the backup"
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
                media=media_entries,
            )
            manifest_bytes = manifest.model_dump_json().encode("utf-8")
            if len(manifest_bytes) > _MAX_MANIFEST_BYTES:
                raise FullBackupLimitError("full backup manifest exceeds the size limit")
            if media_total + len(backup_bytes) + len(manifest_bytes) > (
                settings.full_backup_max_uncompressed_bytes
            ):
                raise FullBackupLimitError(
                    "full backup exceeds the configured uncompressed size limit of "
                    f"{_format_limit(settings.full_backup_max_uncompressed_bytes)}"
                )
            archive.writestr(
                _zip_info(MANIFEST_NAME, zipfile.ZIP_DEFLATED), manifest_bytes
            )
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
        )
    except Exception:
        with contextlib.suppress(OSError):
            temp_path.unlink(missing_ok=True)
        raise


def _validate_archive_member_name(name: str) -> None:
    if not name or len(name) > _MAX_ARCHIVE_PATH_LENGTH:
        raise FullBackupError("invalid archive entry path")
    if (
        "\\" in name
        or ":" in name
        or "\x00" in name
        or any(ord(character) < 32 or ord(character) == 127 for character in name)
    ):
        raise FullBackupError("unsafe archive entry path")
    if name.startswith("/") or name.endswith("/"):
        raise FullBackupError("unsafe archive entry path")
    parts = name.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        raise FullBackupError("unsafe archive entry path")
    if any(part.startswith(".") for part in parts):
        raise FullBackupError("reserved archive entry path")
    if name in {MANIFEST_NAME, BACKUP_JSON_NAME}:
        return
    if parts[0] == UPLOADS_DIR_NAME and len(parts) >= 2:
        if len(parts) > 3 or (len(parts) == 3 and parts[1] != UPLOADS_DOCUMENTS_NAME):
            raise FullBackupError("unexpected archive entry path")
        return
    raise FullBackupError("unexpected archive entry")


def _validate_archive_media_path(path: str, kind: str) -> None:
    parts = path.split("/")
    if kind == "asset_image":
        if (
            len(parts) != 2
            or parts[0] != UPLOADS_DIR_NAME
            or not _IMAGE_NAME_RE.fullmatch(parts[1])
        ):
            raise FullBackupError("unsafe or unsupported asset image path in archive")
    else:
        if (
            len(parts) != 3
            or parts[0] != UPLOADS_DIR_NAME
            or parts[1] != UPLOADS_DOCUMENTS_NAME
            or not _DOCUMENT_NAME_RE.fullmatch(parts[2])
        ):
            raise FullBackupError("unsafe or unsupported document path in archive")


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
        raise FullBackupError("archive entry size does not match the full backup manifest")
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
        raise FullBackupError("archive entry size does not match the full backup manifest")
    if digest.hexdigest() != entry.sha256:
        raise FullBackupError("archive entry checksum does not match the full backup manifest")


def _parse_json_bytes(data: bytes, label: str) -> Any:
    def reject_constant(value: str) -> Any:
        raise ValueError(f"invalid JSON constant {value}")

    try:
        return json.loads(data.decode("utf-8"), parse_constant=reject_constant)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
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

    try:
        archive = zipfile.ZipFile(archive_file, "r")
    except (zipfile.BadZipFile, zipfile.LargeZipFile, OSError, ValueError) as exc:
        raise FullBackupError("full backup is not a valid ZIP archive") from exc

    with archive:
        infos = archive.infolist()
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
                raise FullBackupError("full backup contains duplicate archive entries")
            if info.is_dir():
                raise FullBackupError("full backup entries must be regular files")
            mode = info.external_attr >> 16
            file_type = stat.S_IFMT(mode)
            if file_type not in {0, stat.S_IFREG}:
                raise FullBackupError("full backup entries must be regular files")
            if info.flag_bits & 0x1:
                raise FullBackupError("encrypted full backup entries are not supported")
            if info.compress_type not in _ALLOWED_COMPRESSION:
                raise FullBackupError("unsupported compression method in full backup")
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
        manifest_limit = min(
            _MAX_MANIFEST_BYTES,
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
                f"invalid full backup manifest: {_validation_message(exc)}"
            ) from exc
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
                raise FullBackupError("full backup manifest contains duplicate entries")
            if entry.path not in zip_infos:
                raise FullBackupError(
                    f"full backup archive is missing manifest entry {entry.path}"
                )
            info = zip_infos[entry.path]
            if info.file_size != entry.size_bytes:
                raise FullBackupError(
                    f"full backup entry size mismatch for {entry.path}"
                )
            if entry.kind == "backup":
                if entry.path != BACKUP_JSON_NAME:
                    raise FullBackupError("full backup manifest backup entry path is invalid")
            elif entry.kind == "asset_image":
                _validate_archive_media_path(entry.path, "asset_image")
            else:
                _validate_archive_media_path(entry.path, "entity_document")
            entries_by_path[entry.path] = entry
        if set(entries_by_path) != set(zip_infos) - {MANIFEST_NAME}:
            raise FullBackupError(
                "full backup archive files do not match the manifest entry list"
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
        for media in manifest.media:
            if media.path in media_by_path:
                raise FullBackupError("full backup manifest contains duplicate media mappings")
            _validate_archive_media_path(media.path, media.kind)
            media_entry = entries_by_path.get(media.path)
            if media_entry is None or media_entry.kind != media.kind:
                raise FullBackupError(
                    "full backup manifest media mapping does not match its entry list"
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
                raise FullBackupError("full backup manifest contains duplicate media mappings")
            media_keys.add(key)
            media_by_path[media.path] = media
        if set(media_by_path) != set(entries_by_path) - {BACKUP_JSON_NAME}:
            raise FullBackupError(
                "full backup manifest media mappings do not match its entry list"
            )

        backup_limit = settings.full_backup_max_uncompressed_bytes - actual_uncompressed
        backup_bytes = _read_zip_entry_bytes(
            archive,
            zip_infos[BACKUP_JSON_NAME],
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
        export_import_service._validate_import_payload(payload)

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
                raise FullBackupError(
                    "full backup archive is missing media referenced by backup.json"
                )
        for key in media_keys:
            if key not in expected_media:
                raise FullBackupError(
                    "full backup manifest references media that is not present in backup.json"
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
                    image_data = staged_path.read_bytes()
                    content_type, ext, original_name = asset_images_service.validate_image_upload(
                        data=image_data,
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
    except Exception:
        if handle is None:
            with contextlib.suppress(OSError):
                os.close(fd)
        with contextlib.suppress(OSError):
            path.unlink(missing_ok=True)
        raise


async def restore_full_backup(
    session: AsyncSession,
    household_id: int,
    archive_path: str | Path,
    *,
    uploads_dir: str | Path,
    settings: Settings,
    actor: str | None = None,
) -> ImportResult:
    """Validate/stage a full backup ZIP, then atomically replace this household's data."""
    staging_dir = Path(tempfile.mkdtemp(prefix="wt-full-restore-"))
    try:
        os.chmod(staging_dir, 0o700)
        payload, media_plan = _validate_and_stage_archive(
            archive_path,
            staging_dir=staging_dir,
            uploads_dir=uploads_dir,
            settings=settings,
        )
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
        shutil.rmtree(staging_dir, ignore_errors=True)


__all__ = [
    "BACKUP_JSON_NAME",
    "FULL_RESTORE_CONFIRMATION",
    "MANIFEST_NAME",
    "BuiltFullBackup",
    "FullBackupError",
    "FullBackupLimitError",
    "build_full_backup",
    "restore_full_backup",
    "spool_upload_to_temp",
]
