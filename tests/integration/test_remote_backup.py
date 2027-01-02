"""Unit + integration tests for scheduled S3-compatible / Backblaze B2 remote backups."""

from __future__ import annotations

import hashlib
import re
from datetime import UTC, datetime

import httpx
import pytest
from pydantic import ValidationError

from wealthtracker.config import Settings
from wealthtracker.jobs.scheduler import create_scheduler
from wealthtracker.services import remote_backup as rb


def _b2_settings(tmp_path, **overrides) -> Settings:
    defaults = {
        "backup_s3_enabled": True,
        "backup_s3_endpoint_url": "https://s3.us-west-004.backblazeb2.com",
        "backup_s3_region": "us-west-004",
        "backup_s3_bucket": "my-wt-backups",
        "backup_s3_prefix": "wealth-tracker/backups",
        "backup_s3_access_key_id": "test-key-id-secret-123",
        "backup_s3_secret_access_key": "test-application-key-xyz-999",
        "backup_s3_schedule_time_ist": "02:30",
        "backup_s3_retention_count": 2,
        "backup_s3_include_media": False,
        "uploads_dir": str(tmp_path / "uploads"),
    }
    defaults.update(overrides)
    return Settings(**defaults)


def _list_xml(entries: list[tuple[str, str, int]]) -> bytes:
    parts = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">',
        "<IsTruncated>false</IsTruncated>",
    ]
    for key, last_modified, size in entries:
        parts.append(
            f"<Contents><Key>{key}</Key><LastModified>{last_modified}</LastModified>"
            f"<Size>{size}</Size></Contents>"
        )
    parts.append("</ListBucketResult>")
    return "".join(parts).encode("utf-8")


async def _register(client: httpx.AsyncClient, email: str = "backup@example.com") -> None:
    response = await client.post(
        "/api/v1/auth/register",
        json={
            "name": "Backup Owner",
            "email": email,
            "password": "StrongPassword!123",
        },
    )
    assert response.status_code in (200, 201), response.text


def test_sigv4_headers_and_path_style_url_for_backblaze_b2(tmp_path):
    settings = _b2_settings(tmp_path)
    assert settings.backup_s3_configured is True
    assert settings.backup_s3_provider_hint == "Backblaze B2"

    generic = _b2_settings(tmp_path, backup_s3_endpoint_url="https://s3.amazonaws.com")
    assert generic.backup_s3_provider_hint == "S3-compatible"

    url = rb.build_s3_url(
        "https://s3.us-west-004.backblazeb2.com/",
        "my-wt-backups",
        "wealth-tracker/backups/household-1-20270101-000000Z.json",
    )
    assert url == (
        "https://s3.us-west-004.backblazeb2.com/my-wt-backups/"
        "wealth-tracker/backups/household-1-20270101-000000Z.json"
    )

    body = b'{"hello":"world"}'
    now = datetime(2027, 1, 2, 3, 4, 5, tzinfo=UTC)
    headers = rb.sign_s3_request(
        method="PUT",
        url=url,
        region="us-west-004",
        access_key_id="AKIDTEST",
        secret_access_key="SECRETTEST",
        body=body,
        content_type="application/json",
        now=now,
    )
    assert headers["x-amz-date"] == "20270102T030405Z"
    assert headers["x-amz-content-sha256"] == hashlib.sha256(body).hexdigest()
    assert headers["Content-Type"] == "application/json"
    auth = headers["Authorization"]
    assert auth.startswith("AWS4-HMAC-SHA256 Credential=AKIDTEST/20270102/us-west-004/s3/aws4_request,")
    assert "SignedHeaders=content-type;host;x-amz-content-sha256;x-amz-date" in auth
    assert re.search(r"Signature=[0-9a-f]{64}$", auth)


def test_invalid_schedule_time_raises_validation_error(tmp_path):
    with pytest.raises(ValidationError, match="HH:MM"):
        _b2_settings(tmp_path, backup_s3_schedule_time_ist="25:00")
    with pytest.raises(ValidationError, match="HH:MM"):
        _b2_settings(tmp_path, backup_s3_schedule_time_ist="2:00")
    with pytest.raises(ValidationError, match="HH:MM"):
        _b2_settings(tmp_path, backup_s3_schedule_time_ist="not-a-time")


def test_scheduler_registers_remote_backup_only_when_enabled(tmp_path):
    disabled = _b2_settings(tmp_path, backup_s3_enabled=False, metal_scheduler_enabled=False)
    assert create_scheduler(disabled).get_job("daily_remote_backup") is None

    enabled = _b2_settings(tmp_path, backup_s3_enabled=True, metal_scheduler_enabled=False)
    job = create_scheduler(enabled).get_job("daily_remote_backup")
    assert job is not None


async def test_upload_and_retention_pruning_with_mock_transport(session, tmp_path):
    from wealthtracker.models import Household

    household = Household(name="Test Household")
    session.add(household)
    await session.commit()
    await session.refresh(household)

    settings = _b2_settings(tmp_path, backup_s3_retention_count=2)
    requests: list[tuple[str, str]] = []

    old_key = f"wealth-tracker/backups/household-{household.id}-20261229-020000Z.json"
    mid_key = f"wealth-tracker/backups/household-{household.id}-20261230-020000Z.json"
    new_key = f"wealth-tracker/backups/household-{household.id}-20261231-020000Z.json"

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append((request.method, str(request.url)))
        if request.method == "PUT":
            assert request.headers["authorization"].startswith("AWS4-HMAC-SHA256 ")
            return httpx.Response(200)
        if request.method == "GET":
            assert "list-type=2" in str(request.url)
            xml = _list_xml(
                [
                    (old_key, "2026-12-29T02:00:00Z", 100),
                    (mid_key, "2026-12-30T02:00:00Z", 120),
                    (new_key, "2026-12-31T02:00:00Z", 140),
                ]
            )
            return httpx.Response(200, content=xml, headers={"content-type": "application/xml"})
        if request.method == "DELETE":
            return httpx.Response(204)
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    status_path = tmp_path / "status.json"
    result = await rb.run_household_remote_backup(
        session,
        household.id,
        settings,
        transport=transport,
        status_path=status_path,
        now=datetime(2026, 12, 31, 2, 0, 0, tzinfo=UTC),
    )

    assert result.last_status == "ok"
    assert result.last_error is None
    assert result.pruned_count == 1
    assert result.uploaded_size_bytes > 0
    assert result.uploaded_object_key.endswith(".json")
    assert any(method == "PUT" for method, _ in requests)
    assert any(method == "GET" for method, _ in requests)
    deleted_urls = [url for method, url in requests if method == "DELETE"]
    assert len(deleted_urls) == 1
    assert old_key in deleted_urls[0]


async def test_api_status_never_leaks_secrets_and_run_handles_unconfigured(client, tmp_path, monkeypatch):
    await _register(client)

    status_resp = await client.get("/api/v1/backups/status")
    assert status_resp.status_code == 200
    body = status_resp.json()
    assert body["configured"] is False
    assert body["enabled"] is False
    assert body["last_status"] == "never"

    csrf_headers = {"Origin": "http://test", "X-CSRF-Token": client.cookies["wt_csrf"]}
    unconfigured_run = await client.post("/api/v1/backups/run", headers=csrf_headers)
    assert unconfigured_run.status_code == 400

    secret_key_id = "SUPER-SECRET-KEY-ID-777"
    secret_app_key = "SUPER-SECRET-APP-KEY-888"
    monkeypatch.setenv("WT_BACKUP_S3_ENABLED", "true")
    monkeypatch.setenv("WT_BACKUP_S3_ENDPOINT_URL", "https://s3.us-west-004.backblazeb2.com")
    monkeypatch.setenv("WT_BACKUP_S3_REGION", "us-west-004")
    monkeypatch.setenv("WT_BACKUP_S3_BUCKET", "my-wt-backups")
    monkeypatch.setenv("WT_BACKUP_S3_ACCESS_KEY_ID", secret_key_id)
    monkeypatch.setenv("WT_BACKUP_S3_SECRET_ACCESS_KEY", secret_app_key)
    monkeypatch.setenv("WT_BACKUP_S3_INCLUDE_MEDIA", "false")
    monkeypatch.setenv("WT_UPLOADS_DIR", str(tmp_path / "uploads"))

    # Status never exposes credentials
    configured_status = await client.get("/api/v1/backups/status")
    assert configured_status.status_code == 200
    raw_text = configured_status.text
    assert secret_key_id not in raw_text
    assert secret_app_key not in raw_text
    assert configured_status.json()["configured"] is True
    assert configured_status.json()["provider_hint"] == "Backblaze B2"

    # Error sanitization strips credentials
    settings = Settings()
    sanitized = rb.sanitize_backup_error(
        f"Auth failed for {secret_key_id} with {secret_app_key}",
        settings,
    )
    assert secret_key_id not in sanitized
    assert secret_app_key not in sanitized
    assert "[REDACTED]" in sanitized


def test_backup_secret_encryption_is_domain_separated():
    from cryptography.fernet import InvalidToken

    from wealthtracker.auth.secrets import (
        decrypt_backup_secret_key,
        decrypt_imap_password,
        decrypt_slm_api_key,
        encrypt_backup_secret_key,
    )

    secret_key = "test-app-secret-key-for-hkdf"
    plaintext = "b2-super-secret-application-key-98765"
    token = encrypt_backup_secret_key(plaintext, secret_key)
    assert plaintext not in token
    assert decrypt_backup_secret_key(token, secret_key) == plaintext

    with pytest.raises(InvalidToken):
        decrypt_imap_password(token, secret_key)
    with pytest.raises(InvalidToken):
        decrypt_slm_api_key(token, secret_key)


def test_provider_hint_and_endpoint_url_validation():
    assert rb.infer_provider_hint("https://s3.us-west-004.backblazeb2.com") == "Backblaze B2"
    assert rb.infer_provider_hint("https://abc123.r2.cloudflarestorage.com") == "Cloudflare R2"
    assert rb.infer_provider_hint("https://s3.ap-south-1.amazonaws.com") == "AWS S3"
    assert rb.infer_provider_hint("https://minio.example.com") == "S3-compatible"

    assert (
        rb.validate_backup_endpoint_url("https://s3.us-west-004.backblazeb2.com/")
        == "https://s3.us-west-004.backblazeb2.com"
    )
    with pytest.raises(rb.RemoteBackupError):
        rb.validate_backup_endpoint_url("https://user:pass@s3.amazonaws.com")
    with pytest.raises(rb.RemoteBackupError):
        rb.validate_backup_endpoint_url("http://169.254.169.254/latest")
    with pytest.raises(rb.RemoteBackupError):
        rb.validate_backup_endpoint_url("ftp://s3.example.com")


async def test_backup_config_crud_encryption_env_fallback_and_test_endpoint(
    client, session, tmp_path, monkeypatch
):
    from sqlalchemy import select

    from wealthtracker.models import BackupConfig

    monkeypatch.setenv("WT_UPLOADS_DIR", str(tmp_path / "uploads"))
    monkeypatch.setenv("WT_BACKUP_S3_ENABLED", "true")
    monkeypatch.setenv("WT_BACKUP_S3_ENDPOINT_URL", "https://s3.ap-south-1.amazonaws.com")
    monkeypatch.setenv("WT_BACKUP_S3_REGION", "ap-south-1")
    monkeypatch.setenv("WT_BACKUP_S3_BUCKET", "env-fallback-bucket")
    monkeypatch.setenv("WT_BACKUP_S3_ACCESS_KEY_ID", "ENV-KEY-ID")
    monkeypatch.setenv("WT_BACKUP_S3_SECRET_ACCESS_KEY", "ENV-SECRET-KEY")

    await _register(client, email="owner-cfg@example.com")
    csrf = {"Origin": "http://test", "X-CSRF-Token": client.cookies["wt_csrf"]}

    # Initial GET returns .env fallback with no secret exposed.
    initial = await client.get("/api/v1/backups/config")
    assert initial.status_code == 200
    assert initial.json()["source"] == "env"
    assert initial.json()["bucket"] == "env-fallback-bucket"
    assert initial.json()["has_secret_key"] is True
    assert "ENV-SECRET-KEY" not in initial.text

    # Reject credential-bearing endpoint URL.
    bad_url = await client.put(
        "/api/v1/backups/config",
        headers=csrf,
        json={
            "enabled": True,
            "endpoint_url": "https://user:pass@s3.us-west-004.backblazeb2.com",
            "region": "us-west-004",
            "bucket": "ui-bucket",
            "prefix": "wealth-tracker/backups",
            "access_key_id": "UI-KEY-ID-123",
            "secret_access_key": "UI-SECRET-KEY-999",
            "schedule_time_ist": "03:15",
            "retention_count": 10,
            "include_media": False,
        },
    )
    assert bad_url.status_code == 400

    # Save valid UI config.
    secret = "UI-SUPER-SECRET-VALUE-999"
    saved = await client.put(
        "/api/v1/backups/config",
        headers=csrf,
        json={
            "enabled": True,
            "endpoint_url": "https://s3.us-west-004.backblazeb2.com",
            "region": "us-west-004",
            "bucket": "ui-bucket",
            "prefix": "wealth-tracker/backups",
            "access_key_id": "UI-KEY-ID-123",
            "secret_access_key": secret,
            "schedule_time_ist": "03:15",
            "retention_count": 10,
            "include_media": False,
        },
    )
    assert saved.status_code == 200, saved.text
    assert secret not in saved.text
    data = saved.json()
    assert data["source"] == "ui"
    assert data["bucket"] == "ui-bucket"
    assert data["provider_hint"] == "Backblaze B2"
    assert data["has_secret_key"] is True
    assert data["retention_count"] == 10
    assert data["schedule_time_ist"] == "03:15"

    # Stored encrypted in DB.
    row = await session.scalar(select(BackupConfig))
    assert row is not None
    assert row.secret_access_key_enc is not None
    assert secret not in row.secret_access_key_enc

    # Updating without secret_access_key keeps the saved secret.
    updated = await client.put(
        "/api/v1/backups/config",
        headers=csrf,
        json={
            "enabled": True,
            "endpoint_url": "https://s3.us-west-004.backblazeb2.com",
            "region": "us-west-004",
            "bucket": "ui-bucket-renamed",
            "prefix": "custom/prefix",
            "access_key_id": "UI-KEY-ID-123",
            "secret_access_key": None,
            "schedule_time_ist": "04:00",
            "retention_count": 7,
            "include_media": True,
        },
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["bucket"] == "ui-bucket-renamed"
    assert updated.json()["has_secret_key"] is True
    assert secret not in updated.text

    # Status reflects UI config overriding .env.
    status_resp = await client.get("/api/v1/backups/status")
    assert status_resp.status_code == 200
    assert status_resp.json()["source"] == "ui"
    assert status_resp.json()["provider_hint"] == "Backblaze B2"
    assert status_resp.json()["retention_count"] == 7
    assert secret not in status_resp.text

    # Test connection using mock transport (success + sanitized error).
    settings = Settings()
    resolved = rb.ResolvedBackupConfig(
        source="ui",
        enabled=True,
        endpoint_url="https://s3.us-west-004.backblazeb2.com",
        region="us-west-004",
        bucket="ui-bucket-renamed",
        prefix="custom/prefix",
        access_key_id="UI-KEY-ID-123",
        secret_access_key=secret,
        schedule_time_ist="04:00",
        retention_count=7,
        include_media=False,
    )
    ok_transport = httpx.MockTransport(
        lambda req: httpx.Response(
            200,
            content=_list_xml([("custom/prefix/household-1-20270101.json", "2027-01-01T00:00:00Z", 50)]),
            headers={"content-type": "application/xml"},
        )
    )
    ok_res = await rb.test_backup_connection(resolved, settings, transport=ok_transport)
    assert ok_res.ok is True
    assert ok_res.provider_hint == "Backblaze B2"
    assert ok_res.object_count == 1

    err_transport = httpx.MockTransport(
        lambda req: httpx.Response(403, text=f"Forbidden for {secret} / UI-KEY-ID-123")
    )
    err_res = await rb.test_backup_connection(resolved, settings, transport=err_transport)
    assert err_res.ok is False
    assert err_res.error is not None
    assert secret not in err_res.error
    assert "UI-KEY-ID-123" not in err_res.error
    assert "[REDACTED]" in err_res.error

    # Delete UI config -> falls back to .env.
    deleted = await client.delete("/api/v1/backups/config", headers=csrf)
    assert deleted.status_code == 200
    assert deleted.json()["source"] == "env"
    assert deleted.json()["bucket"] == "env-fallback-bucket"
    assert "ENV-SECRET-KEY" not in deleted.text


async def test_backup_config_requires_owner_role(client, session):
    from wealthtracker.models import User

    await _register(client, email="member-check@example.com")
    # Promote test user to member role directly to verify owner-only RBAC.
    user = await session.scalar(
        __import__("sqlalchemy").select(User).where(User.email == "member-check@example.com")
    )
    assert user is not None
    user.role = "member"
    await session.commit()

    csrf = {"Origin": "http://test", "X-CSRF-Token": client.cookies["wt_csrf"]}
    assert (await client.get("/api/v1/backups/config")).status_code == 403
    assert (await client.put("/api/v1/backups/config", headers=csrf, json={
        "enabled": True,
        "endpoint_url": "https://s3.us-west-004.backblazeb2.com",
        "region": "us-west-004",
        "bucket": "b",
        "prefix": "p",
        "access_key_id": "k",
        "secret_access_key": "s",
    })).status_code == 403
    assert (await client.delete("/api/v1/backups/config", headers=csrf)).status_code == 403
    assert (await client.post("/api/v1/backups/config/test", headers=csrf, json={})).status_code == 403

