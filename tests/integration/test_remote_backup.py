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
