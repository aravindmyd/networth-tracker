"""Scheduled S3-compatible (including Backblaze B2) remote backups with pure SigV4 signing.

Uses stdlib ``hmac``/``hashlib`` for AWS Signature Version 4 and ``httpx`` for HTTP
requests, avoiding any heavy optional SDK dependency. Path-style URLs are used so Backblaze
B2, Cloudflare R2, MinIO, Wasabi, and AWS S3 work identically.
"""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import json
import logging
import os
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote, urlsplit

import httpx
from cryptography.fernet import InvalidToken
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from wealthtracker.auth.secrets import decrypt_backup_secret_key
from wealthtracker.config import Settings, _validate_hostname_destination, validate_outbound_url
from wealthtracker.models import BackupConfig, Household
from wealthtracker.schemas import (
    BackupConfigOut,
    BackupConfigSource,
    BackupTestOut,
    RemoteBackupRunOut,
    RemoteBackupStatusOut,
)
from wealthtracker.services import export_import as export_import_service
from wealthtracker.services import full_backup as full_backup_service
from wealthtracker.services.errors import DomainError

logger = logging.getLogger(__name__)

_STATUS_FILENAME = "remote_backup_status.json"
_EMPTY_PAYLOAD_SHA256 = hashlib.sha256(b"").hexdigest()
_MAX_ERROR_LENGTH = 400
_DEFAULT_TIMEOUT = httpx.Timeout(connect=10.0, read=120.0, write=120.0, pool=10.0)


class RemoteBackupError(DomainError):
    """Error raised when S3/B2 backup upload, listing, pruning, or config fails."""

    status_code = 400

    def __init__(self, message: str, *, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass(frozen=True)
class S3ObjectInfo:
    key: str
    last_modified: str
    size: int


def infer_provider_hint(endpoint_url: str | None) -> str:
    """Infer a friendly provider label from an S3-compatible endpoint URL."""
    if not endpoint_url:
        return "S3-compatible"
    lowered = endpoint_url.lower()
    if "backblazeb2" in lowered:
        return "Backblaze B2"
    if "r2.cloudflarestorage.com" in lowered:
        return "Cloudflare R2"
    if "amazonaws.com" in lowered:
        return "AWS S3"
    return "S3-compatible"


def validate_backup_endpoint_url(url: str) -> str:
    """Validate and normalize an S3-compatible endpoint URL."""
    raw = url.strip()
    if not raw:
        raise RemoteBackupError("Endpoint URL is required", status_code=400)
    try:
        cleaned = validate_outbound_url(raw, name="Backup S3 endpoint URL").rstrip("/")
        parsed = urlsplit(cleaned)
        if parsed.hostname:
            _validate_hostname_destination(parsed.hostname, "Backup S3 endpoint URL")
        return cleaned
    except ValueError as exc:
        raise RemoteBackupError(str(exc), status_code=400) from exc


@dataclass(frozen=True)
class ResolvedBackupConfig:
    source: BackupConfigSource
    enabled: bool
    endpoint_url: str | None
    region: str
    bucket: str | None
    prefix: str
    access_key_id: str | None
    secret_access_key: str | None
    schedule_time_ist: str
    retention_count: int
    include_media: bool
    updated_at: datetime | None = None

    @property
    def configured(self) -> bool:
        return bool(
            self.endpoint_url
            and self.bucket
            and self.access_key_id
            and self.secret_access_key
        )

    @property
    def provider_hint(self) -> str:
        return infer_provider_hint(self.endpoint_url)

    def to_public_out(self) -> BackupConfigOut:
        return BackupConfigOut(
            source=self.source,
            enabled=self.enabled,
            endpoint_url=self.endpoint_url,
            region=self.region,
            bucket=self.bucket,
            prefix=self.prefix,
            access_key_id=self.access_key_id,
            has_secret_key=bool(self.secret_access_key),
            provider_hint=self.provider_hint,
            schedule_time_ist=self.schedule_time_ist,
            retention_count=self.retention_count,
            include_media=self.include_media,
            updated_at=self.updated_at,
        )


def _config_from_settings(settings: Settings) -> ResolvedBackupConfig:
    key_id = (
        settings.backup_s3_access_key_id.get_secret_value()
        if settings.backup_s3_access_key_id
        else None
    )
    secret_key = (
        settings.backup_s3_secret_access_key.get_secret_value()
        if settings.backup_s3_secret_access_key
        else None
    )
    source: BackupConfigSource = "env" if settings.backup_s3_configured else "none"
    return ResolvedBackupConfig(
        source=source,
        enabled=settings.backup_s3_enabled,
        endpoint_url=settings.backup_s3_endpoint_url,
        region=settings.backup_s3_region,
        bucket=settings.backup_s3_bucket,
        prefix=settings.backup_s3_prefix,
        access_key_id=key_id or None,
        secret_access_key=secret_key or None,
        schedule_time_ist=settings.backup_s3_schedule_time_ist,
        retention_count=settings.backup_s3_retention_count,
        include_media=settings.backup_s3_include_media,
        updated_at=None,
    )


async def resolve_backup_settings(
    session: AsyncSession,
    household_id: int,
    settings: Settings,
) -> ResolvedBackupConfig:
    """Resolve effective remote backup settings: UI DB config first, then .env fallback."""
    row = await session.scalar(
        select(BackupConfig).where(BackupConfig.household_id == household_id)
    )
    if row is not None and row.endpoint_url and row.bucket and row.access_key_id and row.secret_access_key_enc:
        decrypted: str | None = None
        try:
            decrypted = decrypt_backup_secret_key(
                row.secret_access_key_enc, settings.secret_key
            )
        except (InvalidToken, ValueError):
            logger.warning(
                "Saved backup secret key could not be decrypted for household %s",
                household_id,
            )
            decrypted = None
        return ResolvedBackupConfig(
            source="ui",
            enabled=row.enabled,
            endpoint_url=row.endpoint_url,
            region=row.region or "us-east-1",
            bucket=row.bucket,
            prefix=row.prefix or "",
            access_key_id=row.access_key_id,
            secret_access_key=decrypted,
            schedule_time_ist=row.schedule_time_ist or "02:00",
            retention_count=row.retention_count,
            include_media=row.include_media,
            updated_at=row.updated_at,
        )
    return _config_from_settings(settings)


def _hmac_sha256(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def _signing_key(secret_key: str, date_stamp: str, region: str, service: str = "s3") -> bytes:
    k_date = _hmac_sha256(f"AWS4{secret_key}".encode(), date_stamp)
    k_region = _hmac_sha256(k_date, region)
    k_service = _hmac_sha256(k_region, service)
    return _hmac_sha256(k_service, "aws4_request")


def _encode_s3_path(path: str) -> str:
    """Percent-encode each path segment per AWS SigV4 rules, preserving slashes."""
    return "/".join(quote(segment, safe="-_.~") for segment in path.split("/"))


def _canonical_query_string(params: dict[str, str] | None) -> str:
    if not params:
        return ""
    pairs = [
        (quote(str(k), safe="-_.~"), quote(str(v), safe="-_.~"))
        for k, v in params.items()
    ]
    pairs.sort()
    return "&".join(f"{k}={v}" for k, v in pairs)


def build_s3_path(bucket: str, key: str | None = None) -> str:
    """Build a path-style S3 path (/{bucket} or /{bucket}/{key})."""
    clean_bucket = bucket.strip("/")
    if key is None or key == "":
        return f"/{clean_bucket}"
    clean_key = key.lstrip("/")
    return f"/{clean_bucket}/{clean_key}"


def build_s3_url(
    endpoint_url: str,
    bucket: str,
    key: str | None = None,
    params: dict[str, str] | None = None,
) -> str:
    """Build a path-style S3 URL compatible with Backblaze B2, R2, MinIO, Wasabi, and AWS."""
    base = endpoint_url.rstrip("/")
    encoded_path = _encode_s3_path(build_s3_path(bucket, key))
    query = _canonical_query_string(params)
    if query:
        return f"{base}{encoded_path}?{query}"
    return f"{base}{encoded_path}"


def sign_s3_request(
    *,
    method: str,
    url: str,
    region: str,
    access_key_id: str,
    secret_access_key: str,
    body: bytes = b"",
    content_type: str | None = None,
    now: datetime | None = None,
    params: dict[str, str] | None = None,
) -> dict[str, str]:
    """Return AWS SigV4 headers for an S3-compatible HTTP request."""
    timestamp = (now or datetime.now(UTC)).astimezone(UTC)
    amz_date = timestamp.strftime("%Y%m%dT%H%M%SZ")
    date_stamp = timestamp.strftime("%Y%m%d")

    parsed = urlsplit(url)
    host = parsed.netloc
    canonical_uri = parsed.path or "/"
    if params is not None:
        canonical_query = _canonical_query_string(params)
    elif parsed.query:
        raw_params: dict[str, str] = {}
        for part in parsed.query.split("&"):
            if "=" in part:
                k, v = part.split("=", 1)
                raw_params[k] = v
            elif part:
                raw_params[part] = ""
        canonical_query = "&".join(f"{k}={v}" for k, v in sorted(raw_params.items()))
    else:
        canonical_query = ""

    payload_hash = hashlib.sha256(body).hexdigest() if body else _EMPTY_PAYLOAD_SHA256

    headers_to_sign: dict[str, str] = {
        "host": host,
        "x-amz-content-sha256": payload_hash,
        "x-amz-date": amz_date,
    }
    if content_type:
        headers_to_sign["content-type"] = content_type

    sorted_header_names = sorted(headers_to_sign.keys())
    canonical_headers = "".join(f"{name}:{headers_to_sign[name]}\n" for name in sorted_header_names)
    signed_headers = ";".join(sorted_header_names)

    canonical_request = "\n".join(
        [
            method.upper(),
            canonical_uri,
            canonical_query,
            canonical_headers,
            signed_headers,
            payload_hash,
        ]
    )

    credential_scope = f"{date_stamp}/{region}/s3/aws4_request"
    string_to_sign = "\n".join(
        [
            "AWS4-HMAC-SHA256",
            amz_date,
            credential_scope,
            hashlib.sha256(canonical_request.encode("utf-8")).hexdigest(),
        ]
    )

    key = _signing_key(secret_access_key, date_stamp, region, "s3")
    signature = hmac.new(key, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()

    authorization = (
        f"AWS4-HMAC-SHA256 Credential={access_key_id}/{credential_scope}, "
        f"SignedHeaders={signed_headers}, Signature={signature}"
    )

    request_headers = {
        "Authorization": authorization,
        "x-amz-content-sha256": payload_hash,
        "x-amz-date": amz_date,
    }
    if content_type:
        request_headers["Content-Type"] = content_type
    return request_headers


def _strip_ns(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def parse_list_objects_xml(xml_bytes: bytes) -> tuple[list[S3ObjectInfo], str | None]:
    """Parse an S3 ListObjectsV2 XML response into objects and optional NextContinuationToken."""
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError as exc:
        raise RemoteBackupError(f"Invalid S3 list response XML: {type(exc).__name__}", status_code=502) from exc

    objects: list[S3ObjectInfo] = []
    next_token: str | None = None
    is_truncated = False

    for child in root:
        tag = _strip_ns(child.tag)
        if tag == "Contents":
            key = ""
            last_modified = ""
            size = 0
            for field in child:
                ftag = _strip_ns(field.tag)
                text = (field.text or "").strip()
                if ftag == "Key":
                    key = text
                elif ftag == "LastModified":
                    last_modified = text
                elif ftag == "Size":
                    with contextlib.suppress(ValueError):
                        size = int(text)
            if key:
                objects.append(S3ObjectInfo(key=key, last_modified=last_modified, size=size))
        elif tag == "IsTruncated":
            is_truncated = (child.text or "").strip().lower() == "true"
        elif tag == "NextContinuationToken":
            token = (child.text or "").strip()
            next_token = token or None

    return objects, (next_token if is_truncated else None)


def sanitize_backup_error(
    error: BaseException | str,
    settings: Settings,
    *,
    resolved: ResolvedBackupConfig | None = None,
) -> str:
    """Sanitize error messages so S3/B2 credentials can never leak into status files or APIs."""
    message = str(error).strip() or type(error).__name__
    secrets: list[str] = []
    for secret in (settings.backup_s3_access_key_id, settings.backup_s3_secret_access_key):
        if secret is not None:
            raw = secret.get_secret_value()
            if raw:
                secrets.append(raw)
    if resolved is not None:
        if resolved.access_key_id:
            secrets.append(resolved.access_key_id)
        if resolved.secret_access_key:
            secrets.append(resolved.secret_access_key)
    for raw in secrets:
        message = message.replace(raw, "[REDACTED]")
    if len(message) > _MAX_ERROR_LENGTH:
        message = message[: _MAX_ERROR_LENGTH - 3] + "..."
    return message


def status_file_path(settings: Settings) -> Path:
    """Return the JSON status file path stored alongside the uploads directory."""
    uploads = Path(settings.uploads_dir).expanduser()
    base_dir = uploads.parent if uploads.parent != Path("") else Path(".")
    return base_dir / _STATUS_FILENAME


def _default_persisted_status() -> dict[str, Any]:
    return {
        "last_run_at": None,
        "last_status": "never",
        "last_error": None,
        "last_object_key": None,
        "last_size_bytes": None,
    }


def load_backup_status(settings: Settings, *, path: Path | None = None) -> dict[str, Any]:
    target = path or status_file_path(settings)
    if not target.is_file():
        return _default_persisted_status()
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return _default_persisted_status()
    except (OSError, json.JSONDecodeError):
        return _default_persisted_status()

    raw_status = data.get("last_status")
    status: Literal["ok", "error", "never"] = (
        raw_status if raw_status in {"ok", "error", "never"} else "never"
    )

    raw_size = data.get("last_size_bytes")
    size_bytes = int(raw_size) if isinstance(raw_size, int) and raw_size >= 0 else None

    return {
        "last_run_at": data.get("last_run_at") if isinstance(data.get("last_run_at"), str) else None,
        "last_status": status,
        "last_error": data.get("last_error") if isinstance(data.get("last_error"), str) else None,
        "last_object_key": (
            data.get("last_object_key") if isinstance(data.get("last_object_key"), str) else None
        ),
        "last_size_bytes": size_bytes,
    }


def save_backup_status(
    settings: Settings,
    payload: dict[str, Any],
    *,
    path: Path | None = None,
) -> None:
    target = path or status_file_path(settings)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".remote-backup-status-", suffix=".json", dir=target.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, sort_keys=True)
        os.chmod(tmp_name, 0o600)
        os.replace(tmp_name, target)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp_name)
        raise


def get_remote_backup_status(
    settings: Settings,
    *,
    path: Path | None = None,
    resolved: ResolvedBackupConfig | None = None,
) -> RemoteBackupStatusOut:
    active = resolved or _config_from_settings(settings)
    persisted = load_backup_status(settings, path=path)
    return RemoteBackupStatusOut(
        configured=active.configured,
        enabled=active.enabled,
        source=active.source,
        provider_hint=active.provider_hint,
        schedule_time_ist=active.schedule_time_ist,
        retention_count=active.retention_count,
        include_media=active.include_media,
        last_run_at=persisted["last_run_at"],
        last_status=persisted["last_status"],
        last_error=persisted["last_error"],
        last_object_key=persisted["last_object_key"],
        last_size_bytes=persisted["last_size_bytes"],
    )


def _require_credentials(
    settings: Settings,
    *,
    resolved: ResolvedBackupConfig | None = None,
) -> tuple[str, str, str, str, str]:
    active = resolved or _config_from_settings(settings)
    if not active.configured:
        raise RemoteBackupError(
            "S3/B2 backup is not configured. Configure it in Settings or set "
            "WT_BACKUP_S3_ENDPOINT_URL, WT_BACKUP_S3_BUCKET, "
            "WT_BACKUP_S3_ACCESS_KEY_ID, and WT_BACKUP_S3_SECRET_ACCESS_KEY.",
            status_code=400,
        )
    assert active.endpoint_url is not None
    assert active.bucket is not None
    assert active.access_key_id is not None
    assert active.secret_access_key is not None
    return (
        active.endpoint_url,
        active.region,
        active.bucket,
        active.access_key_id,
        active.secret_access_key,
    )


async def test_backup_connection(
    config: ResolvedBackupConfig,
    settings: Settings,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    now: datetime | None = None,
) -> BackupTestOut:
    """Validate endpoint URL and verify S3/B2 credentials with a lightweight list call."""
    if not config.endpoint_url:
        return BackupTestOut(ok=False, error="Endpoint URL is required")
    if not config.bucket:
        return BackupTestOut(ok=False, error="Bucket name is required")
    if not config.access_key_id or not config.secret_access_key:
        return BackupTestOut(
            ok=False,
            error="Access key ID and secret access key are required",
        )
    try:
        endpoint_url = validate_backup_endpoint_url(config.endpoint_url)
    except RemoteBackupError as exc:
        return BackupTestOut(ok=False, error=sanitize_backup_error(exc, settings, resolved=config))

    clean_prefix = config.prefix.strip().strip("/")
    params: dict[str, str] = {"list-type": "2", "max-keys": "1"}
    if clean_prefix:
        params["prefix"] = clean_prefix
    url = build_s3_url(endpoint_url, config.bucket, params=params)
    headers = sign_s3_request(
        method="GET",
        url=url,
        region=config.region or "us-east-1",
        access_key_id=config.access_key_id,
        secret_access_key=config.secret_access_key,
        params=params,
        now=now,
    )
    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(connect=10.0, read=15.0, write=15.0, pool=10.0),
            transport=transport,
        ) as client:
            response = await client.get(url, headers=headers)
    except httpx.HTTPError as exc:
        return BackupTestOut(
            ok=False,
            provider_hint=infer_provider_hint(endpoint_url),
            error=sanitize_backup_error(exc, settings, resolved=config),
        )

    if response.status_code >= 400:
        detail = sanitize_backup_error(response.text, settings, resolved=config)
        return BackupTestOut(
            ok=False,
            provider_hint=infer_provider_hint(endpoint_url),
            error=f"S3/B2 returned HTTP {response.status_code}: {detail}",
        )
    try:
        objects, _ = parse_list_objects_xml(response.content)
    except RemoteBackupError as exc:
        return BackupTestOut(
            ok=False,
            provider_hint=infer_provider_hint(endpoint_url),
            error=sanitize_backup_error(exc, settings, resolved=config),
        )
    return BackupTestOut(
        ok=True,
        provider_hint=infer_provider_hint(endpoint_url),
        object_count=len(objects),
    )


def build_object_key(prefix: str, household_id: int, ext: str, now: datetime | None = None) -> str:
    timestamp = (now or datetime.now(UTC)).astimezone(UTC).strftime("%Y%m%d-%H%M%SZ")
    filename = f"household-{household_id}-{timestamp}.{ext.lstrip('.')}"
    clean_prefix = prefix.strip().strip("/")
    return f"{clean_prefix}/{filename}" if clean_prefix else filename


async def upload_bytes_to_s3(
    settings: Settings,
    *,
    key: str,
    data: bytes,
    content_type: str,
    client: httpx.AsyncClient | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    now: datetime | None = None,
    resolved: ResolvedBackupConfig | None = None,
) -> None:
    endpoint_url, region, bucket, access_key, secret_key = _require_credentials(
        settings, resolved=resolved
    )
    url = build_s3_url(endpoint_url, bucket, key)
    headers = sign_s3_request(
        method="PUT",
        url=url,
        region=region,
        access_key_id=access_key,
        secret_access_key=secret_key,
        body=data,
        content_type=content_type,
        now=now,
    )

    async def _send(active_client: httpx.AsyncClient) -> httpx.Response:
        return await active_client.put(url, content=data, headers=headers)

    if client is not None:
        response = await _send(client)
    else:
        async with httpx.AsyncClient(timeout=_DEFAULT_TIMEOUT, transport=transport) as owned:
            response = await _send(owned)

    if response.status_code >= 400:
        detail = sanitize_backup_error(response.text, settings, resolved=resolved)
        raise RemoteBackupError(
            f"S3/B2 upload failed with HTTP {response.status_code}: {detail}",
            status_code=502,
        )


async def list_s3_objects(
    settings: Settings,
    *,
    prefix: str,
    client: httpx.AsyncClient | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    now: datetime | None = None,
    resolved: ResolvedBackupConfig | None = None,
) -> list[S3ObjectInfo]:
    endpoint_url, region, bucket, access_key, secret_key = _require_credentials(
        settings, resolved=resolved
    )
    results: list[S3ObjectInfo] = []
    continuation_token: str | None = None

    async def _list_all(active_client: httpx.AsyncClient) -> list[S3ObjectInfo]:
        nonlocal continuation_token
        while True:
            params: dict[str, str] = {"list-type": "2", "prefix": prefix}
            if continuation_token:
                params["continuation-token"] = continuation_token
            url = build_s3_url(endpoint_url, bucket, params=params)
            headers = sign_s3_request(
                method="GET",
                url=url,
                region=region,
                access_key_id=access_key,
                secret_access_key=secret_key,
                params=params,
                now=now,
            )
            response = await active_client.get(url, headers=headers)
            if response.status_code >= 400:
                detail = sanitize_backup_error(response.text, settings, resolved=resolved)
                raise RemoteBackupError(
                    f"S3/B2 list failed with HTTP {response.status_code}: {detail}",
                    status_code=502,
                )
            page, next_token = parse_list_objects_xml(response.content)
            results.extend(page)
            if not next_token:
                break
            continuation_token = next_token
        return results

    if client is not None:
        return await _list_all(client)
    async with httpx.AsyncClient(timeout=_DEFAULT_TIMEOUT, transport=transport) as owned:
        return await _list_all(owned)


async def delete_s3_object(
    settings: Settings,
    *,
    key: str,
    client: httpx.AsyncClient | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    now: datetime | None = None,
    resolved: ResolvedBackupConfig | None = None,
) -> None:
    endpoint_url, region, bucket, access_key, secret_key = _require_credentials(
        settings, resolved=resolved
    )
    url = build_s3_url(endpoint_url, bucket, key)
    headers = sign_s3_request(
        method="DELETE",
        url=url,
        region=region,
        access_key_id=access_key,
        secret_access_key=secret_key,
        now=now,
    )

    async def _send(active_client: httpx.AsyncClient) -> httpx.Response:
        return await active_client.delete(url, headers=headers)

    if client is not None:
        response = await _send(client)
    else:
        async with httpx.AsyncClient(timeout=_DEFAULT_TIMEOUT, transport=transport) as owned:
            response = await _send(owned)

    if response.status_code >= 400 and response.status_code != 404:
        detail = sanitize_backup_error(response.text, settings, resolved=resolved)
        raise RemoteBackupError(
            f"S3/B2 delete failed with HTTP {response.status_code}: {detail}",
            status_code=502,
        )


async def prune_s3_backups(
    settings: Settings,
    *,
    prefix: str,
    keep_count: int,
    client: httpx.AsyncClient | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    now: datetime | None = None,
    resolved: ResolvedBackupConfig | None = None,
) -> int:
    """Keep the newest ``keep_count`` objects under ``prefix`` and delete older ones."""
    if keep_count < 1:
        return 0
    objects = await list_s3_objects(
        settings,
        prefix=prefix,
        client=client,
        transport=transport,
        now=now,
        resolved=resolved,
    )
    if len(objects) <= keep_count:
        return 0
    # Sort newest first by ISO LastModified timestamp, falling back to key.
    ordered = sorted(objects, key=lambda obj: (obj.last_modified, obj.key), reverse=True)
    to_delete = ordered[keep_count:]
    pruned = 0
    for obj in to_delete:
        await delete_s3_object(
            settings,
            key=obj.key,
            client=client,
            transport=transport,
            now=now,
            resolved=resolved,
        )
        pruned += 1
    return pruned


async def _build_household_archive(
    session: AsyncSession,
    household_id: int,
    settings: Settings,
    *,
    include_media: bool | None = None,
) -> tuple[bytes, str, str]:
    """Return ``(payload_bytes, extension, content_type)`` for one household."""
    use_media = settings.backup_s3_include_media if include_media is None else include_media
    if use_media:
        built = await full_backup_service.build_full_backup(
            session,
            household_id,
            uploads_dir=settings.uploads_dir,
            settings=settings,
        )
        try:
            data = built.path.read_bytes()
        finally:
            with contextlib.suppress(OSError):
                built.path.unlink(missing_ok=True)
        return data, "zip", "application/zip"

    export_payload = await export_import_service.build_export(session, household_id)
    data = json.dumps(export_payload.model_dump(mode="json"), indent=2).encode("utf-8")
    return data, "json", "application/json"


async def run_household_remote_backup(
    session: AsyncSession,
    household_id: int,
    settings: Settings,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    status_path: Path | None = None,
    now: datetime | None = None,
    resolved: ResolvedBackupConfig | None = None,
) -> RemoteBackupRunOut:
    """Build, upload, prune, and record status for one household backup."""
    active = resolved or _config_from_settings(settings)
    _require_credentials(settings, resolved=active)
    run_time = (now or datetime.now(UTC)).astimezone(UTC)
    run_iso = run_time.isoformat()

    try:
        data, ext, content_type = await _build_household_archive(
            session,
            household_id,
            settings,
            include_media=active.include_media,
        )
        key = build_object_key(active.prefix, household_id, ext, now=run_time)
        clean_prefix = active.prefix.strip().strip("/")
        household_prefix = (
            f"{clean_prefix}/household-{household_id}-"
            if clean_prefix
            else f"household-{household_id}-"
        )

        async with httpx.AsyncClient(timeout=_DEFAULT_TIMEOUT, transport=transport) as client:
            await upload_bytes_to_s3(
                settings,
                key=key,
                data=data,
                content_type=content_type,
                client=client,
                now=run_time,
                resolved=active,
            )
            pruned_count = await prune_s3_backups(
                settings,
                prefix=household_prefix,
                keep_count=active.retention_count,
                client=client,
                now=run_time,
                resolved=active,
            )
    except Exception as exc:
        safe_error = sanitize_backup_error(exc, settings, resolved=active)
        previous = load_backup_status(settings, path=status_path)
        save_backup_status(
            settings,
            {
                "last_run_at": run_iso,
                "last_status": "error",
                "last_error": safe_error,
                "last_object_key": previous["last_object_key"],
                "last_size_bytes": previous["last_size_bytes"],
            },
            path=status_path,
        )
        if isinstance(exc, RemoteBackupError):
            raise RemoteBackupError(safe_error, status_code=exc.status_code) from exc
        raise RemoteBackupError(safe_error, status_code=500) from exc

    save_backup_status(
        settings,
        {
            "last_run_at": run_iso,
            "last_status": "ok",
            "last_error": None,
            "last_object_key": key,
            "last_size_bytes": len(data),
        },
        path=status_path,
    )
    status = get_remote_backup_status(settings, path=status_path, resolved=active)
    return RemoteBackupRunOut(
        **status.model_dump(),
        uploaded_object_key=key,
        uploaded_size_bytes=len(data),
        pruned_count=pruned_count,
    )


async def run_scheduled_remote_backups(
    session: AsyncSession,
    settings: Settings,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    status_path: Path | None = None,
    now: datetime | None = None,
) -> list[RemoteBackupRunOut]:
    """Back up every household sequentially during a scheduled run."""
    household_ids = list((await session.execute(select(Household.id).order_by(Household.id))).scalars())
    if session.in_transaction():
        await session.rollback()
    results: list[RemoteBackupRunOut] = []
    for household_id in household_ids:
        active = await resolve_backup_settings(session, household_id, settings)
        if not (active.enabled and active.configured):
            continue
        if session.in_transaction():
            await session.rollback()
        result = await run_household_remote_backup(
            session,
            household_id,
            settings,
            transport=transport,
            status_path=status_path,
            now=now,
            resolved=active,
        )
        results.append(result)
    return results
