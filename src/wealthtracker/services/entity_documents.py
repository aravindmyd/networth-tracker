"""Private document attachments for assets, loans and insurance policies.

Only PDF, JPEG, PNG, WebP and UTF-8 plain-text content is accepted, validated by magic
bytes/content and matching the declared MIME type. Files are stored under
``WT_UPLOADS_DIR/documents`` with random UUID names; metadata lives in
``entity_documents``. Every query is scoped to the owning household and entity.
"""

from __future__ import annotations

import codecs
import contextlib
import os
import re
import shutil
import tempfile
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import BinaryIO, Literal, overload
from urllib.parse import unquote

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.models import Asset, EntityDocument, InsurancePolicy, Loan
from wealthtracker.services.audit import current_activity_actor, record_activity
from wealthtracker.services.errors import DomainError, NotFoundError

EntityType = Literal["asset", "loan", "insurance_policy"]

DOCUMENTS_SUBDIR = "documents"
ALLOWED_DOCUMENT_CONTENT_TYPES = frozenset(
    {"application/pdf", "image/jpeg", "image/png", "image/webp", "text/plain"}
)
_ALLOWED_MIME = ALLOWED_DOCUMENT_CONTENT_TYPES
_MIME_ALIASES = {"image/jpg": "image/jpeg", "image/pjpeg": "image/jpeg"}
_MIME_EXT = {
    "application/pdf": "pdf",
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
    "text/plain": "txt",
}
_SAFE_FILENAME_RE = re.compile(r"^[0-9a-f]{32}\.(?:pdf|jpg|png|webp|txt)$")
_UNSAFE_DISPLAY_CHARS_RE = re.compile(r'[\x00-\x1f\x7f"\\]')
_ACTIVE_TEXT_PREFIXES = (
    "<!doctype html",
    "<html",
    "<svg",
    "<script",
    "<?xml",
)


class DocumentUploadError(DomainError):
    """Invalid document upload (400)."""

    status_code = 400


class DocumentTooLargeError(DocumentUploadError):
    status_code = 413


class UnsupportedDocumentTypeError(DocumentUploadError):
    status_code = 415


@dataclass(frozen=True)
class StagedDocumentUpload:
    """A streamed upload written to a private staging file before validation."""

    path: Path
    original_name: str | None
    declared_content_type: str | None
    size_bytes: int


def detect_document_type(data: bytes) -> tuple[str, str] | None:
    """Return ``(content_type, extension)`` from binary magic bytes, or None."""
    if data.startswith(b"%PDF-"):
        return "application/pdf", "pdf"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg", "jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png", "png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp", "webp"
    return None


_PLAIN_TEXT_ERROR = (
    "plain-text documents must be non-empty safe UTF-8 text without control "
    "characters or active markup"
)


def _normalise_declared_content_type(value: str | None) -> str:
    declared = (value or "").split(";", 1)[0].strip().lower()
    declared = _MIME_ALIASES.get(declared, declared)
    if declared and declared not in _ALLOWED_MIME:
        raise UnsupportedDocumentTypeError(
            "only PDF, JPEG, PNG, WebP and plain-text documents are supported"
        )
    return declared


def _validate_plain_text_fragment(text: str) -> None:
    for character in text:
        code = ord(character)
        if (
            (code < 32 and character not in "\t\n\r\f")
            or code == 0x7F
            or 0x80 <= code <= 0x9F
        ):
            raise UnsupportedDocumentTypeError(_PLAIN_TEXT_ERROR)


def _validate_plain_text_chunks(chunks: Iterable[bytes]) -> None:
    decoder = codecs.getincrementaldecoder("utf-8")("strict")
    at_start = True
    leading = ""
    has_non_whitespace = False

    def process(text: str) -> None:
        nonlocal at_start, leading, has_non_whitespace
        if at_start and text:
            if text.startswith("\ufeff"):
                text = text[1:]
            at_start = False
        if not text:
            return
        _validate_plain_text_fragment(text)
        if text.strip():
            has_non_whitespace = True
        if len(leading) < 32:
            candidate = text.lstrip(" \t\n\r\f") if not leading else text
            if candidate:
                leading = (leading + candidate)[:32]

    try:
        for raw in chunks:
            if not raw:
                continue
            process(decoder.decode(raw, final=False))
        process(decoder.decode(b"", final=True))
    except UnicodeDecodeError as exc:
        raise UnsupportedDocumentTypeError(_PLAIN_TEXT_ERROR) from exc
    if not has_non_whitespace:
        raise UnsupportedDocumentTypeError(_PLAIN_TEXT_ERROR)
    if leading.lower().startswith(_ACTIVE_TEXT_PREFIXES):
        raise UnsupportedDocumentTypeError(_PLAIN_TEXT_ERROR)


def _is_safe_plain_text(data: bytes) -> bool:
    try:
        _validate_plain_text_chunks((data,))
    except UnsupportedDocumentTypeError:
        return False
    return True


def _file_chunks(handle: BinaryIO) -> Iterable[bytes]:
    while True:
        chunk = handle.read(64 * 1024)
        if not chunk:
            break
        yield chunk


def sanitize_original_name(name: str | None, ext: str) -> str:
    # Browsers/HTTP libraries may percent-encode control characters or quotes in multipart
    # filenames; decode once before stripping path components and display-unsafe chars.
    raw = unquote(name or "").replace("\\", "/").rsplit("/", 1)[-1]
    cleaned = _UNSAFE_DISPLAY_CHARS_RE.sub("", raw).strip()
    if not cleaned or cleaned in {".", ".."}:
        cleaned = f"document.{ext}"
    return cleaned[:255]


def validate_document_upload(
    *,
    data: bytes,
    declared_content_type: str | None,
    original_name: str | None,
    max_bytes: int,
) -> tuple[str, str, str]:
    """Validate document bytes and return ``(content_type, extension, safe_original_name)``."""
    if not data:
        raise DocumentUploadError("document file is empty")
    if len(data) > max_bytes:
        limit_mb = max_bytes / (1024 * 1024)
        raise DocumentTooLargeError(f"each document must be at most {limit_mb:g} MB")
    declared = _normalise_declared_content_type(declared_content_type)
    detected = detect_document_type(data)
    if detected is not None:
        detected_mime, ext = detected
        if declared and declared != detected_mime:
            raise DocumentUploadError(
                "document content does not match its declared content type"
            )
        return detected_mime, ext, sanitize_original_name(original_name, ext)
    if declared in {"", "text/plain"}:
        _validate_plain_text_chunks((data,))
        return "text/plain", "txt", sanitize_original_name(original_name, "txt")
    raise UnsupportedDocumentTypeError(
        "only PDF, JPEG, PNG, WebP and plain-text documents are supported"
    )


def validate_document_file(
    path: Path,
    *,
    declared_content_type: str | None,
    original_name: str | None,
    max_bytes: int,
) -> tuple[str, str, str]:
    """Validate a staged document file incrementally without loading it into memory."""
    try:
        size = path.stat().st_size
    except OSError as exc:
        raise DocumentUploadError("could not read document upload") from exc
    if size <= 0:
        raise DocumentUploadError("document file is empty")
    if size > max_bytes:
        limit_mb = max_bytes / (1024 * 1024)
        raise DocumentTooLargeError(f"each document must be at most {limit_mb:g} MB")
    declared = _normalise_declared_content_type(declared_content_type)
    try:
        with path.open("rb") as handle:
            first = handle.read(12)
            detected = detect_document_type(first)
            if detected is not None:
                detected_mime, ext = detected
                if declared and declared != detected_mime:
                    raise DocumentUploadError(
                        "document content does not match its declared content type"
                    )
                return detected_mime, ext, sanitize_original_name(original_name, ext)
            if declared not in {"", "text/plain"}:
                raise UnsupportedDocumentTypeError(
                    "only PDF, JPEG, PNG, WebP and plain-text documents are supported"
                )
            handle.seek(0)
            _validate_plain_text_chunks(_file_chunks(handle))
    except OSError as exc:
        raise DocumentUploadError("could not read document upload") from exc
    return "text/plain", "txt", sanitize_original_name(original_name, "txt")


def _uploads_base(uploads_dir: str | Path) -> Path:
    base = Path(uploads_dir).expanduser().resolve()
    if base.exists() and not base.is_dir():
        raise RuntimeError(f"WT_UPLOADS_DIR must be a directory, not a file: {base}")
    return base


def create_staging_dir(uploads_dir: str | Path) -> Path:
    """Create a private 0700 staging directory under the uploads base for one request."""
    base = _uploads_base(uploads_dir)
    base.mkdir(parents=True, exist_ok=True, mode=0o700)
    with contextlib.suppress(OSError):
        os.chmod(base, 0o700)
    staging = Path(tempfile.mkdtemp(prefix=".upload-stage-", dir=str(base)))
    with contextlib.suppress(OSError):
        os.chmod(staging, 0o700)
    return staging


def _ensure_documents_dir(uploads_dir: str | Path) -> Path:
    base = _uploads_base(uploads_dir)
    base.mkdir(parents=True, exist_ok=True, mode=0o700)
    with contextlib.suppress(OSError):
        os.chmod(base, 0o700)
    docs = base / DOCUMENTS_SUBDIR
    if docs.is_symlink() or (docs.exists() and not docs.is_dir()):
        raise RuntimeError(
            f"WT_UPLOADS_DIR/{DOCUMENTS_SUBDIR} must be a directory, not a file: {docs}"
        )
    docs.mkdir(mode=0o700, exist_ok=True)
    with contextlib.suppress(OSError):
        os.chmod(docs, 0o700)
    resolved = docs.resolve()
    if resolved.parent != base:
        raise RuntimeError("document storage directory escapes WT_UPLOADS_DIR")
    return resolved


def _documents_dir(uploads_dir: str | Path) -> Path:
    base = _uploads_base(uploads_dir)
    docs = (base / DOCUMENTS_SUBDIR).resolve()
    if docs.parent != base:
        raise ValueError("document storage directory escapes uploads directory")
    return docs


def _safe_document_storage_path(uploads_dir: str | Path, filename: str) -> Path:
    if not _SAFE_FILENAME_RE.fullmatch(filename):
        raise ValueError("unsafe document filename")
    docs = _documents_dir(uploads_dir)
    candidate = (docs / filename).resolve()
    if candidate.parent != docs:
        raise ValueError("document path escapes uploads directory")
    return candidate


def _entity_label(entity_type: EntityType) -> str:
    return "policy" if entity_type == "insurance_policy" else entity_type


def _entity_column(entity_type: EntityType):
    if entity_type == "asset":
        return EntityDocument.asset_id
    if entity_type == "loan":
        return EntityDocument.loan_id
    if entity_type == "insurance_policy":
        return EntityDocument.insurance_policy_id
    raise ValueError(f"unknown document entity type: {entity_type}")


def document_url(entity_type: EntityType, entity_id: int, document_id: int) -> str:
    if entity_type == "asset":
        return f"/api/v1/assets/{entity_id}/documents/{document_id}/content"
    if entity_type == "loan":
        return f"/api/v1/loans/{entity_id}/documents/{document_id}/content"
    return f"/api/v1/insurance-policies/{entity_id}/documents/{document_id}/content"


@overload
async def _get_household_entity(
    session: AsyncSession,
    entity_type: Literal["asset"],
    entity_id: int,
    household_id: int,
    *,
    for_update: bool = False,
) -> Asset: ...


@overload
async def _get_household_entity(
    session: AsyncSession,
    entity_type: Literal["loan"],
    entity_id: int,
    household_id: int,
    *,
    for_update: bool = False,
) -> Loan: ...


@overload
async def _get_household_entity(
    session: AsyncSession,
    entity_type: Literal["insurance_policy"],
    entity_id: int,
    household_id: int,
    *,
    for_update: bool = False,
) -> InsurancePolicy: ...


async def _get_household_entity(
    session: AsyncSession,
    entity_type: EntityType,
    entity_id: int,
    household_id: int,
    *,
    for_update: bool = False,
) -> Asset | Loan | InsurancePolicy:
    entity: Asset | Loan | InsurancePolicy | None = None
    if entity_type == "asset":
        asset_query = select(Asset).where(
            Asset.id == entity_id, Asset.household_id == household_id
        )
        if for_update:
            asset_query = asset_query.with_for_update()
        entity = await session.scalar(asset_query)
    elif entity_type == "loan":
        loan_query = select(Loan).where(
            Loan.id == entity_id, Loan.household_id == household_id
        )
        if for_update:
            loan_query = loan_query.with_for_update()
        entity = await session.scalar(loan_query)
    elif entity_type == "insurance_policy":
        policy_query = select(InsurancePolicy).where(
            InsurancePolicy.id == entity_id,
            InsurancePolicy.household_id == household_id,
        )
        if for_update:
            policy_query = policy_query.with_for_update()
        entity = await session.scalar(policy_query)
    else:
        raise ValueError(f"unknown document entity type: {entity_type}")
    if entity is None:
        raise NotFoundError(f"{_entity_label(entity_type)} not found")
    return entity


async def _existing_documents(
    session: AsyncSession,
    entity_type: EntityType,
    entity_id: int,
    household_id: int,
) -> list[EntityDocument]:
    column = _entity_column(entity_type)
    query = (
        select(EntityDocument)
        .where(
            column == entity_id,
            EntityDocument.household_id == household_id,
        )
        .order_by(EntityDocument.created_at, EntityDocument.id)
    )
    return list((await session.execute(query)).scalars().all())


async def preflight_document_upload(
    session: AsyncSession,
    entity_type: EntityType,
    entity_id: int,
    household_id: int,
    *,
    max_documents: int,
) -> int:
    """Check ownership and remaining document slots before reading the request body."""
    await _get_household_entity(session, entity_type, entity_id, household_id)
    existing = await _existing_documents(session, entity_type, entity_id, household_id)
    remaining = max_documents - len(existing)
    if remaining <= 0:
        raise DocumentUploadError(
            f"each {_entity_label(entity_type)} can have up to {max_documents} documents"
        )
    return remaining


async def list_entity_documents(
    session: AsyncSession,
    entity_type: EntityType,
    entity_id: int,
    household_id: int,
) -> list[EntityDocument]:
    await _get_household_entity(session, entity_type, entity_id, household_id)
    return await _existing_documents(session, entity_type, entity_id, household_id)


def _ensure_batch_size(total_bytes: int, max_batch_bytes: int) -> None:
    if total_bytes > max_batch_bytes:
        limit_mb = max_batch_bytes / (1024 * 1024)
        raise DocumentTooLargeError(
            f"documents in one upload must total at most {limit_mb:g} MB"
        )


async def _record_uploaded_documents(
    session: AsyncSession,
    *,
    rows: list[EntityDocument],
    entity_type: EntityType,
    entity: Asset | Loan | InsurancePolicy,
    actor: str | None,
    source: str,
) -> None:
    for row in rows:
        await record_activity(
            session,
            household_id=row.household_id,
            action="document.uploaded",
            summary=f"Document {row.original_name} uploaded for {entity.name}",
            entity_type=entity_type,
            entity_id=entity.id,
            actor=actor,
            source=source,
            after={
                "document_id": row.id,
                "original_name": row.original_name,
                "content_type": row.content_type,
                "size_bytes": int(row.size_bytes),
            },
        )


async def upload_entity_documents(
    session: AsyncSession,
    entity_type: EntityType,
    entity_id: int,
    household_id: int,
    uploads: list[tuple[str | None, str | None, bytes]],
    *,
    uploads_dir: str | Path,
    max_documents: int,
    max_bytes: int,
    max_batch_bytes: int | None = None,
    actor: str | None = None,
    source: str = "web",
    commit: bool = True,
) -> list[EntityDocument]:
    """Validate and store in-memory document payloads (direct service/API test helper)."""
    entity = await _get_household_entity(
        session, entity_type, entity_id, household_id, for_update=True
    )
    if not uploads:
        raise DocumentUploadError("choose at least one document to upload")
    existing = await _existing_documents(session, entity_type, entity_id, household_id)
    if len(existing) + len(uploads) > max_documents:
        raise DocumentUploadError(
            f"each {_entity_label(entity_type)} can have up to {max_documents} documents"
        )
    batch_limit = (
        max_batch_bytes
        if max_batch_bytes is not None
        else max_documents * max_bytes
    )
    _ensure_batch_size(sum(len(data) for _, _, data in uploads), batch_limit)
    validated = [
        validate_document_upload(
            data=data,
            declared_content_type=content_type,
            original_name=filename,
            max_bytes=max_bytes,
        )
        for filename, content_type, data in uploads
    ]
    docs_dir = _ensure_documents_dir(uploads_dir)
    uploaded_by = actor or current_activity_actor()
    written: list[Path] = []
    rows: list[EntityDocument] = []
    try:
        for index, (content_type, ext, original_name) in enumerate(validated):
            filename = f"{uuid.uuid4().hex}.{ext}"
            path = _safe_document_storage_path(uploads_dir, filename)
            if path.parent != docs_dir:
                raise RuntimeError("document storage directory mismatch")
            data = uploads[index][2]
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            written.append(path)
            handle = None
            try:
                handle = os.fdopen(fd, "wb")
                with handle as out_handle:
                    out_handle.write(data)
            except Exception:
                if handle is None:
                    with contextlib.suppress(OSError):
                        os.close(fd)
                raise
            with contextlib.suppress(OSError):
                os.chmod(path, 0o600)
            row = EntityDocument(
                household_id=household_id,
                asset_id=entity.id if entity_type == "asset" else None,
                loan_id=entity.id if entity_type == "loan" else None,
                insurance_policy_id=(
                    entity.id if entity_type == "insurance_policy" else None
                ),
                filename=filename,
                original_name=original_name,
                content_type=content_type,
                size_bytes=len(data),
                uploaded_by=uploaded_by,
                created_at=datetime.now(UTC),
            )
            session.add(row)
            rows.append(row)
        await session.flush()
        await _record_uploaded_documents(
            session,
            rows=rows,
            entity_type=entity_type,
            entity=entity,
            actor=actor,
            source=source,
        )
        if commit:
            await session.commit()
        else:
            await session.flush()
    except Exception:
        if commit:
            with contextlib.suppress(Exception):
                await session.rollback()
        for path in written:
            with contextlib.suppress(OSError):
                path.unlink(missing_ok=True)
        raise
    return rows


async def upload_entity_documents_staged(
    session: AsyncSession,
    entity_type: EntityType,
    entity_id: int,
    household_id: int,
    uploads: list[StagedDocumentUpload],
    *,
    uploads_dir: str | Path,
    max_documents: int,
    max_bytes: int,
    max_batch_bytes: int,
    actor: str | None = None,
    source: str = "web",
    commit: bool = True,
) -> list[EntityDocument]:
    """Validate streamed staging files, then copy all into documents/ atomically."""
    entity = await _get_household_entity(
        session, entity_type, entity_id, household_id, for_update=True
    )
    if not uploads:
        raise DocumentUploadError("choose at least one document to upload")
    existing = await _existing_documents(session, entity_type, entity_id, household_id)
    if len(existing) + len(uploads) > max_documents:
        raise DocumentUploadError(
            f"each {_entity_label(entity_type)} can have up to {max_documents} documents"
        )
    validated: list[tuple[str, str, str, int, Path]] = []
    total_bytes = 0
    for item in uploads:
        content_type, ext, original_name = validate_document_file(
            item.path,
            declared_content_type=item.declared_content_type,
            original_name=item.original_name,
            max_bytes=max_bytes,
        )
        try:
            actual_size = item.path.stat().st_size
        except OSError as exc:
            raise DocumentUploadError("could not read document upload") from exc
        total_bytes += actual_size
        _ensure_batch_size(total_bytes, max_batch_bytes)
        validated.append((content_type, ext, original_name, actual_size, item.path))
    docs_dir = _ensure_documents_dir(uploads_dir)
    uploaded_by = actor or current_activity_actor()
    written: list[Path] = []
    rows: list[EntityDocument] = []
    try:
        for content_type, ext, original_name, size_bytes, source_path in validated:
            filename = f"{uuid.uuid4().hex}.{ext}"
            path = _safe_document_storage_path(uploads_dir, filename)
            if path.parent != docs_dir:
                raise RuntimeError("document storage directory mismatch")
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            written.append(path)
            out_handle = None
            try:
                out_handle = os.fdopen(fd, "wb")
                with out_handle as target, source_path.open("rb") as src_handle:
                    shutil.copyfileobj(src_handle, target, length=64 * 1024)
            except Exception:
                if out_handle is None:
                    with contextlib.suppress(OSError):
                        os.close(fd)
                raise
            with contextlib.suppress(OSError):
                os.chmod(path, 0o600)
            row = EntityDocument(
                household_id=household_id,
                asset_id=entity.id if entity_type == "asset" else None,
                loan_id=entity.id if entity_type == "loan" else None,
                insurance_policy_id=(
                    entity.id if entity_type == "insurance_policy" else None
                ),
                filename=filename,
                original_name=original_name,
                content_type=content_type,
                size_bytes=size_bytes,
                uploaded_by=uploaded_by,
                created_at=datetime.now(UTC),
            )
            session.add(row)
            rows.append(row)
        await session.flush()
        await _record_uploaded_documents(
            session,
            rows=rows,
            entity_type=entity_type,
            entity=entity,
            actor=actor,
            source=source,
        )
        if commit:
            await session.commit()
        else:
            await session.flush()
    except Exception:
        if commit:
            with contextlib.suppress(Exception):
                await session.rollback()
        for path in written:
            with contextlib.suppress(OSError):
                path.unlink(missing_ok=True)
        raise
    return rows


async def get_entity_document_file(
    session: AsyncSession,
    entity_type: EntityType,
    entity_id: int,
    document_id: int,
    household_id: int,
    *,
    uploads_dir: str | Path,
) -> tuple[EntityDocument, Path]:
    await _get_household_entity(session, entity_type, entity_id, household_id)
    column = _entity_column(entity_type)
    document = await session.scalar(
        select(EntityDocument).where(
            EntityDocument.id == document_id,
            column == entity_id,
            EntityDocument.household_id == household_id,
        )
    )
    if document is None:
        raise NotFoundError("document not found")
    if (
        document.content_type not in ALLOWED_DOCUMENT_CONTENT_TYPES
        or int(document.size_bytes) <= 0
    ):
        raise NotFoundError("document file not found")
    try:
        path = _safe_document_storage_path(uploads_dir, document.filename)
    except ValueError as exc:
        raise NotFoundError("document file not found") from exc
    if not path.is_file():
        raise NotFoundError("document file not found")
    return document, path


async def delete_entity_document(
    session: AsyncSession,
    entity_type: EntityType,
    entity_id: int,
    document_id: int,
    household_id: int,
    *,
    uploads_dir: str | Path,
    actor: str | None = None,
    source: str = "web",
) -> None:
    entity = await _get_household_entity(
        session, entity_type, entity_id, household_id
    )
    column = _entity_column(entity_type)
    document = await session.scalar(
        select(EntityDocument).where(
            EntityDocument.id == document_id,
            column == entity_id,
            EntityDocument.household_id == household_id,
        )
    )
    if document is None:
        raise NotFoundError("document not found")
    try:
        path: Path | None = _safe_document_storage_path(uploads_dir, document.filename)
    except ValueError:
        path = None
    await session.delete(document)
    await record_activity(
        session,
        household_id=household_id,
        action="document.removed",
        summary=f"Document {document.original_name} removed from {entity.name}",
        entity_type=entity_type,
        entity_id=entity.id,
        actor=actor,
        source=source,
    )
    await session.commit()
    if path is not None:
        with contextlib.suppress(OSError):
            path.unlink(missing_ok=True)


async def collect_entity_document_files(
    session: AsyncSession,
    entity_type: EntityType,
    entity_id: int,
    *,
    uploads_dir: str | Path,
) -> list[Path]:
    """Return stored file paths for an entity's documents (before row deletion)."""
    column = _entity_column(entity_type)
    filenames = (
        (
            await session.execute(
                select(EntityDocument.filename).where(column == entity_id)
            )
        )
        .scalars()
        .all()
    )
    paths: list[Path] = []
    for filename in filenames:
        try:
            paths.append(_safe_document_storage_path(uploads_dir, filename))
        except ValueError:
            continue
    return paths


async def collect_household_document_files(
    session: AsyncSession,
    household_id: int,
    *,
    uploads_dir: str | Path,
) -> list[Path]:
    filenames = (
        (
            await session.execute(
                select(EntityDocument.filename).where(
                    EntityDocument.household_id == household_id
                )
            )
        )
        .scalars()
        .all()
    )
    paths: list[Path] = []
    for filename in filenames:
        try:
            paths.append(_safe_document_storage_path(uploads_dir, filename))
        except ValueError:
            continue
    return paths


async def stage_delete_entity_documents(
    session: AsyncSession,
    entity_type: EntityType,
    entity_id: int,
    household_id: int,
    *,
    uploads_dir: str | Path,
) -> list[Path]:
    """Delete an entity's document rows in the current transaction and return file paths.

    The caller must unlink returned files only after the transaction commits.
    """
    column = _entity_column(entity_type)
    paths = await collect_entity_document_files(
        session, entity_type, entity_id, uploads_dir=uploads_dir
    )
    await session.execute(
        delete(EntityDocument).where(
            EntityDocument.household_id == household_id,
            column == entity_id,
        )
    )
    return paths


def remove_files(paths: list[Path]) -> None:
    for path in paths:
        with contextlib.suppress(OSError):
            path.unlink(missing_ok=True)


async def cleanup_orphan_document_files(
    session: AsyncSession, *, uploads_dir: str | Path
) -> int:
    """Delete stored document files that have no metadata row.

    Only files matching this app's UUID document naming convention inside the documents/
    subdirectory are considered; anything else (including image files) is left untouched.
    """
    base = _uploads_base(uploads_dir)
    docs = base / DOCUMENTS_SUBDIR
    if docs.is_symlink() or not docs.is_dir():
        return 0
    resolved = docs.resolve()
    if resolved.parent != base:
        return 0
    known = set(
        (await session.execute(select(EntityDocument.filename))).scalars().all()
    )
    removed = 0
    for entry in docs.iterdir():
        if entry.is_symlink() or not entry.is_file():
            continue
        if not _SAFE_FILENAME_RE.fullmatch(entry.name):
            continue
        if entry.name in known:
            continue
        try:
            entry.unlink()
            removed += 1
        except OSError:
            continue
    return removed
