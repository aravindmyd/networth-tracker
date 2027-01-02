"""Shared test isolation: never inherit real email/provider env during tests."""

from __future__ import annotations

import os

import pytest

_ISOLATED_ENV = (
    "WT_EMAIL_FROM",
    "WT_EMAIL_API_URL",
    "WT_EMAIL_API_KEY",
    "WT_STALE_VALUATION_DAYS",
    "WT_PASSWORD_RESET_TTL_MIN",
    "WT_PASSWORD_RESET_REQUEST_MAX_REQUESTS",
    "WT_PASSWORD_RESET_CONFIRM_MAX_ATTEMPTS",
    "WT_PASSWORD_RESET_RATE_LIMIT_WINDOW_SECONDS",
    "WT_INVITE_TTL_HOURS",
    "WT_INVITE_CREATE_MAX_REQUESTS",
    "WT_INVITE_ACCEPT_MAX_ATTEMPTS",
    "WT_INVITE_RATE_LIMIT_WINDOW_SECONDS",
    "WT_UPLOADS_DIR",
    "WT_UPLOAD_MAX_IMAGES_PER_ASSET",
    "WT_UPLOAD_MAX_IMAGE_BYTES",
    "WT_UPLOAD_MAX_DOCUMENTS_PER_ENTITY",
    "WT_UPLOAD_MAX_DOCUMENT_BYTES",
    "WT_UPLOAD_MAX_DOCUMENT_BATCH_BYTES",
    "WT_FULL_BACKUP_MAX_BYTES",
    "WT_FULL_BACKUP_MAX_UNCOMPRESSED_BYTES",
    "WT_FULL_BACKUP_MAX_FILES",
    "WT_FULL_BACKUP_MAX_COMPRESSION_RATIO",
    "WT_RATE_LIMIT_REDIS_URL",
    "WT_RATE_LIMIT_REDIS_PREFIX",
    "WT_RATE_LIMIT_REDIS_TIMEOUT_SECONDS",
    "WT_API_RATE_LIMIT_MAX_REQUESTS",
    "WT_API_RATE_LIMIT_WINDOW_SECONDS",
    "WT_LOG_FORMAT",
    "WT_LOG_LEVEL",
    "WT_READINESS_TIMEOUT_SECONDS",
    "WT_ERROR_TRACKING_DSN",
    "WT_ERROR_TRACKING_WEBHOOK_URL",
    "WT_ERROR_TRACKING_TIMEOUT_SECONDS",
    "WT_ALERT_WEBHOOK_URL",
    "WT_ALERT_WEBHOOK_TIMEOUT_SECONDS",
    "WT_UPDATE_CHECK_ENABLED",
    "WT_UPDATE_CHECK_RELEASES_URL",
    "WT_UPDATE_CHECK_TIMEOUT_SECONDS",
    "WT_UPDATE_CHECK_CACHE_TTL_SECONDS",
    "WT_BACKUP_S3_ENABLED",
    "WT_BACKUP_S3_ENDPOINT_URL",
    "WT_BACKUP_S3_REGION",
    "WT_BACKUP_S3_BUCKET",
    "WT_BACKUP_S3_PREFIX",
    "WT_BACKUP_S3_ACCESS_KEY_ID",
    "WT_BACKUP_S3_SECRET_ACCESS_KEY",
    "WT_BACKUP_S3_SCHEDULE_TIME_IST",
    "WT_BACKUP_S3_RETENTION_COUNT",
    "WT_BACKUP_S3_INCLUDE_MEDIA",
)

# Root conftest is imported before test modules/subdirectory conftests (including module-level
# Settings() instances), so scrub these immediately as well as per test.
for _name in _ISOLATED_ENV:
    os.environ.pop(_name, None)
# Never hit the real GitHub Releases API during automated tests.
os.environ["WT_UPDATE_CHECK_ENABLED"] = "false"


@pytest.fixture(autouse=True)
def _isolate_external_settings(monkeypatch):
    for name in _ISOLATED_ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("WT_UPDATE_CHECK_ENABLED", "false")
