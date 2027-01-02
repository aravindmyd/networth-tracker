"""Application configuration loaded from the environment."""

import ipaddress
import re
from decimal import Decimal
from email.utils import parseaddr
from pathlib import Path
from typing import Any, Literal, Self
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_GOODRETURNS_CITY_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_IST_TIME_RE = re.compile(r"^(\d{2}):(\d{2})$")
_SCHEDULE_TIME_RE = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d$")
_EMAIL_ADDRESS_RE = re.compile(r"^[^@\s<>]+@[^@\s<>]+\.[^@\s<>]+$")
_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
DEFAULT_EMAIL_FROM = "wealth@example.com"
DEFAULT_EMAIL_API_URL = "https://api.resend.com/emails"
DEFAULT_UPDATE_CHECK_RELEASES_URL = (
    "https://api.github.com/repos/aravindmyd/networth-tracker/releases/latest"
)
_LOG_FORMATS = frozenset({"text", "json"})
_LOG_LEVELS = frozenset({"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"})
_HOSTNAME_LABEL_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
_METADATA_HOSTNAMES = frozenset(
    {
        "metadata",
        "metadata.google.internal",
        "metadata.azure.com",
        "instance-data",
        "instance-data.ec2.internal",
    }
)
_METADATA_IPS = frozenset(
    {
        ipaddress.ip_address("169.254.169.254"),
        ipaddress.ip_address("169.254.170.2"),
        ipaddress.ip_address("100.100.100.200"),
        ipaddress.ip_address("fd00:ec2::254"),
    }
)


def _coerce_secret_url(value: Any, field_label: str) -> str:
    """Normalise an optional SecretStr URL and reject whitespace/control characters."""
    if value is None:
        return ""
    if isinstance(value, SecretStr):
        raw = value.get_secret_value()
    elif isinstance(value, str):
        raw = value
    else:
        raise ValueError(f"{field_label} must be a URL string")
    if not raw.strip():
        return ""
    if raw != raw.strip() or any(character.isspace() or ord(character) < 32 for character in raw):
        raise ValueError(f"{field_label} must not contain whitespace or control characters")
    if len(raw) > 2048:
        raise ValueError(f"{field_label} must be at most 2048 characters")
    return raw


def _validate_hostname_destination(hostname: str, field_label: str) -> bool:
    """Validate a hostname/IP literal; return True when it is loopback.

    Rejects metadata/link-local/unspecified/multicast/reserved/private-zone IP literals,
    malformed hostnames and known cloud-metadata hostnames. Private LAN hostnames/IPs over
    HTTPS are permitted (operators commonly run self-hosted webhooks on a LAN), while plain
    HTTP is restricted to loopback destinations only.
    """
    if not hostname or len(hostname) > 253:
        raise ValueError(f"{field_label} has an invalid host")
    if "%" in hostname or hostname.endswith("."):
        raise ValueError(f"{field_label} has an invalid host")
    lowered = hostname.lower()
    if lowered in _METADATA_HOSTNAMES:
        raise ValueError(f"{field_label} must not target a cloud metadata host")
    try:
        address = ipaddress.ip_address(lowered)
    except ValueError:
        labels = lowered.split(".")
        if any(not _HOSTNAME_LABEL_RE.fullmatch(label) for label in labels):
            raise ValueError(f"{field_label} has an invalid host") from None
        # Reject legacy/obfuscated numeric IPv4 forms that URL resolvers may interpret as
        # addresses (hex 0xa9fea9fe, octal 0177.0.0.1, integer 2130706433, shortened 127.1,
        # mixed hex/octal labels). Canonical dotted-decimal IPv4 was handled by ipaddress
        # above; any all-numeric-looking remaining host is not a valid DNS hostname.
        if all(
            re.fullmatch(r"(?:0[xX][0-9a-fA-F]+|[0-9]+)", label) is not None
            for label in labels
        ):
            raise ValueError(f"{field_label} has an invalid host") from None
        return lowered == "localhost"
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        raise ValueError(f"{field_label} must not target an IPv4-mapped IPv6 address")
    if (
        address in _METADATA_IPS
        or address.is_unspecified
        or address.is_link_local
        or address.is_multicast
    ):
        raise ValueError(f"{field_label} must not target link-local, unspecified, multicast or reserved addresses")
    if address.is_loopback or lowered == "localhost":
        return True
    if address.is_reserved or getattr(address, "is_site_local", False):
        raise ValueError(f"{field_label} must not target link-local, unspecified, multicast or reserved addresses")
    return False


def _validate_http_url_target(raw: str, field_label: str, *, allow_credentials: bool) -> None:
    if "\\" in raw:
        raise ValueError(f"{field_label} must be a valid http(s) URL")
    try:
        parsed = urlsplit(raw)
    except ValueError as exc:
        raise ValueError(f"{field_label} must be a valid http(s) URL") from exc
    scheme = parsed.scheme.lower()
    if scheme not in {"http", "https"}:
        raise ValueError(f"{field_label} must use http or https")
    if not parsed.hostname:
        raise ValueError(f"{field_label} must include a host")
    if not allow_credentials and ("@" in parsed.netloc or parsed.username is not None):
        raise ValueError(f"{field_label} must not contain credentials")
    if parsed.netloc.endswith(":"):
        raise ValueError(f"{field_label} has an invalid port")
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError(f"{field_label} has an invalid port") from exc
    if port is not None and not (1 <= port <= 65535):
        raise ValueError(f"{field_label} has an invalid port")
    loopback = _validate_hostname_destination(parsed.hostname, field_label)
    if scheme == "http" and not loopback:
        raise ValueError(
            f"{field_label} must use https (http is allowed only for loopback development targets)"
        )


def _validate_webhook_secret(value: Any, field_label: str) -> SecretStr:
    raw = _coerce_secret_url(value, field_label)
    if not raw:
        return SecretStr("")
    _validate_http_url_target(raw, field_label, allow_credentials=False)
    return SecretStr(raw)


def _validate_sentry_dsn_secret(value: Any) -> SecretStr:
    raw = _coerce_secret_url(value, "WT_ERROR_TRACKING_DSN")
    if not raw:
        return SecretStr("")
    _validate_http_url_target(raw, "WT_ERROR_TRACKING_DSN", allow_credentials=True)
    parsed = urlsplit(raw)
    if not parsed.username:
        raise ValueError("WT_ERROR_TRACKING_DSN must include a Sentry public key")
    if parsed.query or parsed.fragment:
        raise ValueError("WT_ERROR_TRACKING_DSN must not contain query parameters or a fragment")
    if not re.fullmatch(r"/[0-9]{1,20}", parsed.path):
        raise ValueError("WT_ERROR_TRACKING_DSN must include a numeric project id path")
    return SecretStr(raw)


def validate_outbound_url(
    url: str,
    *,
    name: str,
    require_https: bool = False,
) -> str:
    """Validate an outbound HTTP(S) URL for allowed scheme, host and safe characters.

    When ``require_https`` is true, plain ``http://`` is rejected unless targeting a
    loopback host (``localhost``, ``127.0.0.1``, or ``::1``).
    """
    if not isinstance(url, str):
        raise ValueError(f"{name} must be a valid http(s) URL")
    raw = url.strip()
    if not raw:
        raise ValueError(f"{name} must be a valid http(s) URL")
    if any(char.isspace() or ord(char) < 32 or char == "\\" for char in raw):
        raise ValueError(
            f"{name} must not contain whitespace, control characters or backslashes"
        )
    try:
        parsed = urlsplit(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be a valid http(s) URL") from exc
    scheme = parsed.scheme.lower()
    if scheme not in {"http", "https"}:
        raise ValueError(f"{name} must use http or https")
    if not parsed.hostname or parsed.username is not None or parsed.password is not None:
        raise ValueError(f"{name} must have an explicit host without credentials")
    if parsed.netloc.endswith(":"):
        raise ValueError(f"{name} has an invalid port")
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError(f"{name} has an invalid port") from exc
    if port is not None and not (1 <= port <= 65535):
        raise ValueError(f"{name} has an invalid port")
    hostname = parsed.hostname.lower()
    if require_https and scheme == "http" and hostname not in _LOOPBACK_HOSTS:
        raise ValueError(f"{name} must use https unless it targets localhost")
    return raw


def parse_ist_time(value: str) -> tuple[int, int]:
    """Parse an ``HH:MM`` 24-hour IST time string into ``(hour, minute)``."""
    if not isinstance(value, str):
        raise ValueError("IST refresh time must be a string in HH:MM format (00:00 to 23:59)")
    raw = value.strip()
    match = _IST_TIME_RE.fullmatch(raw)
    if not match:
        raise ValueError("IST refresh time must be in HH:MM format (00:00 to 23:59)")
    hour, minute = int(match.group(1)), int(match.group(2))
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError("IST refresh time must be between 00:00 and 23:59")
    return hour, minute


_PLACEHOLDER_SECRET_KEYS = frozenset(
    {
        "change-me",
        "change-me-to-a-long-random-string",
        "change-this-to-a-long-random-string",
        "change-me-in-production",
        "changeme",
        "replace-me-with-a-long-random-string",
        "your-secret-key-here-change-in-production",
    }
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="WT_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
    )

    app_name: str = "Wealth Tracker"
    environment: str = "development"

    # Observability and operations (issue #47).
    # text = structured key=value lines, json = one JSON object per line. Blank resets to text.
    log_format: Literal["text", "json"] = "text"
    # DEBUG | INFO | WARNING | ERROR | CRITICAL (case-insensitive; blank resets to INFO).
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    # Optional unhandled-error tracking hook. A Sentry-compatible DSN
    # (https://public[:secret]@host/project; http allowed only for loopback) or a generic JSON
    # webhook (both may be set; both are attempted under one shared timeout deadline). URLs
    # are SecretStr/masked and never logged; delivery never raises into requests.
    error_tracking_dsn: SecretStr = Field(default=SecretStr(""), repr=False)
    error_tracking_webhook_url: SecretStr = Field(default=SecretStr(""), repr=False)
    error_tracking_timeout_seconds: float = Field(default=2.0, ge=0.1, le=10.0)
    # Optional generic JSON webhook for operational alerts (scheduler job failures and
    # scripts/backup.sh / restore.sh failures). SecretStr/masked; blank disables alerts.
    alert_webhook_url: SecretStr = Field(default=SecretStr(""), repr=False)
    alert_webhook_timeout_seconds: float = Field(default=2.0, ge=0.1, le=10.0)
    # Overall deadline (seconds) for the concurrent /ready DB SELECT 1 + shared-store probes.
    readiness_timeout_seconds: float = Field(default=3.0, ge=0.1, le=10.0)

    # Local dev defaults to a file-based SQLite so `just dev` works with zero setup.
    # Production: set WT_DATABASE_URL=postgresql+asyncpg://user:pass@host:5432/db
    database_url: str = "sqlite+aiosqlite:///./wealthtracker.db"
    auto_create_tables: bool = True  # create tables on startup (dev). Use Alembic in production.
    # Optional path to a built SPA directory (containing index.html). When empty, the packaged
    # wheel's static build and the repo's apps/web/dist are tried automatically.
    static_dir: str = ""

    secret_key: str = "change-me"
    session_cookie_secure: bool = False  # forced True in production (see cookies_secure)
    session_ttl_days: int = 14

    # Transport / browser security. `force_https` defaults to True in production and False in
    # development (override with WT_FORCE_HTTPS=true/false); HTTPS is expected to terminate at
    # the reverse proxy with uvicorn `--proxy-headers` configured.
    force_https: bool | None = None
    session_cookie_samesite: Literal["lax", "strict", "none"] = "lax"

    @field_validator("force_https", mode="before")
    @classmethod
    def _blank_force_https_is_none(cls, value: Any) -> Any:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("log_format", mode="before")
    @classmethod
    def _normalise_log_format(cls, value: Any) -> str:
        if value is None:
            return "text"
        if not isinstance(value, str):
            raise ValueError("WT_LOG_FORMAT must be 'text' or 'json'")
        raw = value.strip().lower()
        if not raw:
            return "text"
        if raw not in _LOG_FORMATS:
            raise ValueError("WT_LOG_FORMAT must be 'text' or 'json'")
        return raw

    @field_validator("log_level", mode="before")
    @classmethod
    def _normalise_log_level(cls, value: Any) -> str:
        if value is None:
            return "INFO"
        if not isinstance(value, str):
            raise ValueError("WT_LOG_LEVEL must be DEBUG, INFO, WARNING, ERROR or CRITICAL")
        raw = value.strip().upper()
        if not raw:
            return "INFO"
        if raw not in _LOG_LEVELS:
            raise ValueError("WT_LOG_LEVEL must be DEBUG, INFO, WARNING, ERROR or CRITICAL")
        return raw

    @field_validator("error_tracking_dsn", mode="before")
    @classmethod
    def _normalise_error_tracking_dsn(cls, value: Any) -> SecretStr:
        return _validate_sentry_dsn_secret(value)

    @field_validator("error_tracking_webhook_url", "alert_webhook_url", mode="before")
    @classmethod
    def _normalise_webhook_url(cls, value: Any, info: Any) -> SecretStr:
        label = (
            "WT_ERROR_TRACKING_WEBHOOK_URL"
            if info.field_name == "error_tracking_webhook_url"
            else "WT_ALERT_WEBHOOK_URL"
        )
        return _validate_webhook_secret(value, label)
    @field_validator("public_base_url", mode="before")
    @classmethod
    def _normalise_public_base_url(cls, value: Any) -> str:
        if value is None:
            return ""
        if not isinstance(value, str):
            raise ValueError("WT_PUBLIC_BASE_URL must be an http(s) origin URL")
        raw_input = value.strip()
        if not raw_input:
            return ""
        if raw_input != value:
            raise ValueError(
                "WT_PUBLIC_BASE_URL must not contain leading or trailing whitespace"
            )
        if any(
            character.isspace() or ord(character) < 32 or character == "\\"
            for character in raw_input
        ):
            raise ValueError(
                "WT_PUBLIC_BASE_URL must not contain whitespace, control characters or backslashes"
            )
        raw = raw_input.rstrip("/")
        parsed = urlsplit(raw)
        if parsed.scheme.lower() not in {"http", "https"}:
            raise ValueError("WT_PUBLIC_BASE_URL must use http or https")
        if not parsed.hostname or "*" in parsed.netloc or "@" in parsed.netloc:
            raise ValueError("WT_PUBLIC_BASE_URL must have an explicit host")
        if parsed.username is not None or parsed.password is not None:
            raise ValueError("WT_PUBLIC_BASE_URL must not contain credentials")
        if parsed.path not in {"", "/"} or parsed.query or parsed.fragment:
            raise ValueError(
                "WT_PUBLIC_BASE_URL must be an origin without path, query or fragment"
            )
        if parsed.netloc.endswith(":"):
            raise ValueError("WT_PUBLIC_BASE_URL has an invalid port")
        try:
            port = parsed.port
        except ValueError as exc:
            raise ValueError("WT_PUBLIC_BASE_URL has an invalid port") from exc
        if port is not None and not (1 <= port <= 65535):
            raise ValueError("WT_PUBLIC_BASE_URL has an invalid port")
        hostname = parsed.hostname.lower()
        scheme = parsed.scheme.lower()
        if scheme == "http" and hostname not in {"localhost", "127.0.0.1", "::1"}:
            raise ValueError("WT_PUBLIC_BASE_URL must use https unless it targets localhost")
        return f"{scheme}://{parsed.netloc}"

    auth_max_login_attempts: int = Field(default=5, ge=1, le=10_000)
    auth_login_window_seconds: int = Field(default=300, ge=1, le=86_400)
    # Self-service password reset (uses the Resend-compatible email settings below). Tokens are
    # stored as SHA-256 hashes only, single-use and short-lived (1–1440 minutes, default 30).
    password_reset_ttl_min: int = Field(default=30, ge=1, le=1440)
    password_reset_request_max_requests: int = Field(default=5, ge=1, le=10000)
    password_reset_confirm_max_attempts: int = Field(default=10, ge=1, le=10000)
    password_reset_rate_limit_window_seconds: int = Field(default=900, ge=1, le=86400)
    # Household invites: hashed single-use tokens, default 7 days (1-720 hours). The accept
    # link is also returned once to the inviting owner so email-less home labs can share it.
    invite_ttl_hours: int = Field(default=168, ge=1, le=720)
    invite_create_max_requests: int = Field(default=30, ge=1, le=10000)
    invite_accept_max_attempts: int = Field(default=10, ge=1, le=10000)
    invite_rate_limit_window_seconds: int = Field(default=900, ge=1, le=86400)
    # Shared rate-limit store. Blank uses the in-process single-worker fallback. Production
    # multi-worker deployments should set WT_RATE_LIMIT_REDIS_URL to a Redis/Redis-compatible
    # server (redis:// or rediss://); URL credentials are stored as a SecretStr. If a shared
    # store is configured but unavailable, rate-limited endpoints fail closed (503).
    rate_limit_redis_url: SecretStr = Field(default=SecretStr(""), repr=False)
    rate_limit_redis_prefix: str = "wealthtracker:ratelimit"
    rate_limit_redis_timeout_seconds: float = Field(default=2.0, ge=0.1, le=30.0)
    # General request limit for /api/v1 and /mcp/: always enforced per client IP pre-auth,
    # plus per verified bearer credential after authentication. 0 disables this general
    # limiter; dedicated login/reset/OAuth limits still apply.
    api_rate_limit_max_requests: int = Field(default=600, ge=0, le=10_000)
    api_rate_limit_window_seconds: int = Field(default=60, ge=1, le=3600)
    # Comma-separated extra origins allowed for unsafe API requests; development also allows
    # the local Vite dev/preview origins.
    allowed_origins: str = ""
    # Maximum JSON/CSV import request body size in bytes (protects the import endpoints from
    # oversized payloads before validation; default 10 MiB).
    import_max_bytes: int = 10 * 1024 * 1024
    # Active assets with a known valuation_on older than this many days are flagged stale
    # in asset API responses and the UI. Bounded to a sensible 1–3650 day range.
    stale_valuation_days: int = Field(default=45, ge=1, le=3650)

    # MCP/OAuth switch. OAuth 2.1 access tokens are the primary authentication; the static
    # WT_MCP_AUTH_TOKEN is an optional legacy fallback accepted only when explicitly set.
    # In production a configured static token must be >= 32 chars; leave it empty for
    # OAuth-only MCP. WT_MCP_ENABLED=false disables all MCP access (including OAuth).
    mcp_enabled: bool = True
    mcp_auth_token: str = ""

    @property
    def is_production(self) -> bool:
        return self.environment.strip().lower() in {"production", "prod"}

    @property
    def error_tracking_configured(self) -> bool:
        return bool(
            self.error_tracking_dsn.get_secret_value().strip()
            or self.error_tracking_webhook_url.get_secret_value().strip()
        )

    @property
    def alert_webhook_configured(self) -> bool:
        return bool(self.alert_webhook_url.get_secret_value().strip())

    @property
    def enforce_https(self) -> bool:
        return self.is_production if self.force_https is None else self.force_https

    @property
    def cookies_secure(self) -> bool:
        return self.session_cookie_secure or self.is_production

    def validate_production_security(self) -> None:
        """Fail closed on insecure production configuration (called at startup)."""
        if not self.is_production:
            return
        secret_key = self.secret_key.strip()
        secret_key_lower = secret_key.lower()
        if (
            not secret_key
            or len(secret_key) < 32
            or secret_key_lower in _PLACEHOLDER_SECRET_KEYS
            or secret_key_lower.startswith("change-me")
        ):
            raise RuntimeError(
                "In production WT_SECRET_KEY must be set to a random value of at least "
                "32 characters (not a placeholder value)"
            )
        if self.auto_create_tables:
            raise RuntimeError(
                "In production set WT_AUTO_CREATE_TABLES=false and apply migrations (just migrate)"
            )
        if not self.public_base_url:
            raise RuntimeError(
                "In production set WT_PUBLIC_BASE_URL to the canonical public https origin "
                "(for example https://wealth.example.com) so OAuth metadata and token audience "
                "cannot be poisoned via the Host header"
            )
        if not self.public_base_url.startswith("https://"):
            raise RuntimeError(
                "In production WT_PUBLIC_BASE_URL must use https (http is only allowed for "
                "loopback development)"
            )
        static_token = self.mcp_auth_token.strip()
        if self.mcp_enabled and static_token and len(static_token) < 32:
            raise RuntimeError(
                "In production WT_MCP_AUTH_TOKEN, when set, must be a random value of at least "
                "32 characters; leave it empty for OAuth-only MCP or set WT_MCP_ENABLED=false"
            )
        for env_name, url in (
            ("WT_EMAIL_API_URL", self.email_api_url),
            ("WT_METAL_GOODRETURNS_GOLD_URL", self.metal_goodreturns_gold_url),
            ("WT_METAL_GOODRETURNS_SILVER_URL", self.metal_goodreturns_silver_url),
            ("WT_METAL_GOODRETURNS_PLATINUM_URL", self.metal_goodreturns_platinum_url),
            ("WT_METAL_RATE_GOLD_URL", self.metal_rate_gold_url),
            ("WT_METAL_RATE_SILVER_URL", self.metal_rate_silver_url),
            ("WT_METAL_RATE_FX_URL", self.metal_rate_fx_url),
        ):
            try:
                validate_outbound_url(url, name=env_name, require_https=True)
            except ValueError as exc:
                raise RuntimeError(f"In production {exc}") from exc
        if self.update_check_enabled and self.update_check_releases_url.strip():
            try:
                validate_outbound_url(
                    self.update_check_releases_url,
                    name="WT_UPDATE_CHECK_RELEASES_URL",
                    require_https=True,
                )
            except ValueError as exc:
                raise RuntimeError(f"In production {exc}") from exc
        if self.backup_s3_enabled and self.backup_s3_endpoint_url:
            try:
                validate_outbound_url(
                    self.backup_s3_endpoint_url,
                    name="WT_BACKUP_S3_ENDPOINT_URL",
                    require_https=True,
                )
            except ValueError as exc:
                raise RuntimeError(f"In production {exc}") from exc

    # Live metal-rate provider: "goodreturns" (Indian retail rates, default) or "spot"
    # (international spot converted with USD/INR; excludes Indian duty/GST/premiums).
    metal_provider: str = "goodreturns"
    # GoodReturns city slug (e.g. chennai, mumbai, new-delhi). Normalised to lowercase with
    # repeated/leading/trailing hyphens collapsed/stripped; gold/silver/platinum URLs derive
    # from this city unless explicitly overridden below.
    metal_goodreturns_city: str = "chennai"
    metal_goodreturns_gold_url: str = ""
    metal_goodreturns_silver_url: str = ""
    metal_goodreturns_platinum_url: str = ""
    # Spot provider endpoints (used only when WT_METAL_PROVIDER=spot).
    metal_rate_base_url: str = ""
    metal_rate_api_key: str = ""
    metal_rate_gold_url: str = "https://api.gold-api.com/price/XAU"
    metal_rate_silver_url: str = "https://api.gold-api.com/price/XAG"
    metal_rate_fx_url: str = "https://open.er-api.com/v6/latest/USD"
    # Optional percentage markup (import duty, GST, retail premium) applied when
    # WT_METAL_PROVIDER=spot. Ignored for GoodReturns (already retail).
    metal_spot_markup_pct: Decimal = Field(
        default=Decimal("0"), ge=Decimal("0"), le=Decimal("200")
    )
    metal_rate_refresh_hour: int = Field(default=10, ge=0, le=23)  # legacy Asia/Kolkata hour
    metal_rates_auto_refresh_enabled: bool = True
    metal_rates_refresh_time_ist: str = "10:00"  # Asia/Kolkata HH:MM
    metal_scheduler_enabled: bool = True

    # Asset image uploads. Files are stored under WT_UPLOADS_DIR with random UUID names and
    # metadata is kept in the asset_images table. Defaults: up to 5 JPEG/PNG/WebP images per
    # asset, max 5 MiB each. The uploads directory is not part of JSON backups; back it up as
    # well (see scripts/backup.sh and docs/IMPORT_EXPORT.md).
    uploads_dir: str = "data/uploads"
    upload_max_images_per_asset: int = Field(default=5, ge=1, le=50)
    upload_max_image_bytes: int = Field(default=5 * 1024 * 1024, ge=1024, le=50 * 1024 * 1024)
    # Document attachments for assets, loans and insurance policies share WT_UPLOADS_DIR
    # (stored under its private documents/ subdirectory with UUID names). Defaults: up to 10
    # PDF/JPEG/PNG/WebP/UTF-8 text documents per entity, max 10 MiB each.
    upload_max_documents_per_entity: int = Field(default=10, ge=1, le=100)
    upload_max_document_bytes: int = Field(
        default=10 * 1024 * 1024, ge=1024, le=100 * 1024 * 1024
    )
    # Aggregate raw-file byte cap for one document upload batch (default 100 MiB, max 256 MiB).
    # Effective cap is min(max_documents * max_document_bytes, this); the request-body cap is
    # effective batch + 1 MiB multipart overhead.
    upload_max_document_batch_bytes: int = Field(
        default=100 * 1024 * 1024, ge=1024, le=256 * 1024 * 1024
    )
    # Portable per-household ZIP backups including ledger JSON plus uploaded images/documents.
    # Hard limits apply to both download creation and upload restore (plus zip-bomb guards):
    # archive bytes (default 512 MiB, 1 KiB-4 GiB), total uncompressed bytes (default 1 GiB,
    # 1 KiB-8 GiB), archive entries/files (default 10,000, 2-100,000) and maximum allowed
    # uncompressed:compressed ratio per entry (default 100:1, 1-1000). The restore request
    # body cap adds 1 MiB multipart overhead; the uploaded ZIP itself must not exceed max_bytes.
    full_backup_max_bytes: int = Field(
        default=512 * 1024 * 1024, ge=1024, le=4 * 1024 * 1024 * 1024
    )
    full_backup_max_uncompressed_bytes: int = Field(
        default=1024 * 1024 * 1024, ge=1024, le=8 * 1024 * 1024 * 1024
    )
    full_backup_max_files: int = Field(default=10_000, ge=2, le=100_000)
    full_backup_max_compression_ratio: float = Field(default=100.0, ge=1.0, le=1000.0)

    # Resend-compatible email delivery (optional). Blank WT_EMAIL_API_KEY disables outbound
    # email; in-app reminder notifications are still recorded by the daily reminders job.
    email_from: str = DEFAULT_EMAIL_FROM
    email_api_url: str = DEFAULT_EMAIL_API_URL
    email_api_key: SecretStr = Field(default=SecretStr(""), repr=False)

    # Latest-release update check for Settings -> App updates.
    # Fetches the configured GitHub Releases API endpoint server-side with a short timeout
    # and in-memory TTL cache. Set WT_UPDATE_CHECK_ENABLED=false or blank the URL to disable.
    update_check_enabled: bool = True
    update_check_releases_url: str = DEFAULT_UPDATE_CHECK_RELEASES_URL
    update_check_timeout_seconds: float = Field(default=5.0, ge=0.5, le=15.0)
    update_check_cache_ttl_seconds: int = Field(default=1800, ge=60, le=86400)

    # Scheduled S3-compatible / Backblaze B2 remote backups (issue #470).
    # Disabled by default; credentials are SecretStr/masked and never logged or returned.
    backup_s3_enabled: bool = False
    backup_s3_endpoint_url: str | None = None
    backup_s3_region: str = "us-east-1"
    backup_s3_bucket: str | None = None
    backup_s3_prefix: str = "wealth-tracker/backups"
    backup_s3_access_key_id: SecretStr | None = Field(default=None, repr=False)
    backup_s3_secret_access_key: SecretStr | None = Field(default=None, repr=False)
    backup_s3_schedule_time_ist: str = "02:00"
    backup_s3_retention_count: int = Field(default=14, ge=1)
    backup_s3_include_media: bool = True

    @field_validator("backup_s3_endpoint_url", mode="before")
    @classmethod
    def _normalise_backup_s3_endpoint_url(cls, value: Any) -> str | None:
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("WT_BACKUP_S3_ENDPOINT_URL must be an http(s) URL")
        raw = value.strip()
        if not raw:
            return None
        return validate_outbound_url(raw, name="WT_BACKUP_S3_ENDPOINT_URL").rstrip("/")

    @field_validator("backup_s3_bucket", mode="before")
    @classmethod
    def _normalise_backup_s3_bucket(cls, value: Any) -> str | None:
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("WT_BACKUP_S3_BUCKET must be a bucket name string")
        raw = value.strip()
        return raw or None

    @field_validator("backup_s3_region", mode="before")
    @classmethod
    def _normalise_backup_s3_region(cls, value: Any) -> str:
        if value is None:
            return "us-east-1"
        if not isinstance(value, str):
            raise ValueError("WT_BACKUP_S3_REGION must be a string")
        return value.strip() or "us-east-1"

    @field_validator("backup_s3_prefix", mode="before")
    @classmethod
    def _normalise_backup_s3_prefix(cls, value: Any) -> str:
        if value is None:
            return "wealth-tracker/backups"
        if not isinstance(value, str):
            raise ValueError("WT_BACKUP_S3_PREFIX must be a string")
        cleaned = value.strip().strip("/")
        return cleaned

    @field_validator("backup_s3_access_key_id", "backup_s3_secret_access_key", mode="before")
    @classmethod
    def _normalise_backup_s3_secret(cls, value: Any) -> SecretStr | None:
        if value is None:
            return None
        if isinstance(value, SecretStr):
            raw = value.get_secret_value().strip()
        elif isinstance(value, str):
            raw = value.strip()
        else:
            raise ValueError("S3 backup credential must be a string")
        return SecretStr(raw) if raw else None

    @field_validator("backup_s3_schedule_time_ist", mode="before")
    @classmethod
    def _validate_backup_s3_schedule_time_ist(cls, value: Any) -> str:
        if value is None:
            return "02:00"
        if not isinstance(value, str):
            raise ValueError("WT_BACKUP_S3_SCHEDULE_TIME_IST must be in HH:MM 24-hour format")
        raw = value.strip()
        if not _SCHEDULE_TIME_RE.fullmatch(raw):
            raise ValueError("WT_BACKUP_S3_SCHEDULE_TIME_IST must be in HH:MM 24-hour format (00:00-23:59)")
        return raw

    @property
    def backup_s3_configured(self) -> bool:
        return bool(
            self.backup_s3_endpoint_url
            and self.backup_s3_bucket
            and self.backup_s3_access_key_id is not None
            and self.backup_s3_access_key_id.get_secret_value()
            and self.backup_s3_secret_access_key is not None
            and self.backup_s3_secret_access_key.get_secret_value()
        )

    @property
    def backup_s3_provider_hint(self) -> str:
        endpoint = (self.backup_s3_endpoint_url or "").lower()
        if "backblazeb2.com" in endpoint:
            return "Backblaze B2"
        return "S3-compatible"

    # Read-only IMAP email ingest poller (issue #494).
    # Disabled by default; credentials are never logged or returned by any API endpoint.
    imap_enabled: bool = False
    imap_host: str | None = None
    imap_port: int = Field(default=993, ge=1, le=65535)
    imap_username: str | None = Field(default=None, repr=False)
    imap_password: SecretStr | None = Field(default=None, repr=False)
    imap_folder: str = "INBOX"
    imap_poll_interval_minutes: int = Field(default=15, ge=5, le=1440)
    imap_lookback_days: int = Field(default=7, ge=1, le=30)
    imap_sender_allowlist: str | None = None

    @field_validator("imap_host", "imap_username", "imap_sender_allowlist", mode="before")
    @classmethod
    def _normalise_imap_optional_str(cls, value: Any) -> str | None:
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("IMAP setting must be a string")
        raw = value.strip()
        return raw or None

    @field_validator("imap_folder", mode="before")
    @classmethod
    def _normalise_imap_folder(cls, value: Any) -> str:
        if value is None:
            return "INBOX"
        if not isinstance(value, str):
            raise ValueError("WT_IMAP_FOLDER must be a string")
        raw = value.strip()
        return raw or "INBOX"

    @field_validator("imap_password", mode="before")
    @classmethod
    def _normalise_imap_password(cls, value: Any) -> SecretStr | None:
        if value is None:
            return None
        if isinstance(value, SecretStr):
            raw = value.get_secret_value().strip()
        elif isinstance(value, str):
            raw = value.strip()
        else:
            raise ValueError("WT_IMAP_PASSWORD must be a string")
        return SecretStr(raw) if raw else None

    @property
    def imap_configured(self) -> bool:
        return bool(
            self.imap_host
            and self.imap_username
            and self.imap_password is not None
            and self.imap_password.get_secret_value()
        )

    @property
    def imap_sender_allowlist_entries(self) -> tuple[str, ...]:
        if not self.imap_sender_allowlist:
            return ()
        return tuple(
            entry.strip().lower()
            for entry in self.imap_sender_allowlist.split(",")
            if entry.strip()
        )

    # Optional local SLM sidecar fallback for bank alert parsing (issue #496).
    # Disabled by default; API keys are SecretStr/masked and never logged or returned.
    slm_enabled: bool = False
    slm_base_url: str | None = None
    slm_model: str = "qwen2.5:1.5b"
    slm_api_key: SecretStr | None = Field(default=None, repr=False)
    slm_timeout_seconds: float = Field(default=15.0, ge=2.0, le=60.0)

    @field_validator("slm_base_url", mode="before")
    @classmethod
    def _normalise_slm_base_url(cls, value: Any) -> str | None:
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("WT_SLM_BASE_URL must be an http(s) URL")
        raw = value.strip()
        if not raw:
            return None
        return validate_outbound_url(raw, name="WT_SLM_BASE_URL").rstrip("/")

    @field_validator("slm_model", mode="before")
    @classmethod
    def _normalise_slm_model(cls, value: Any) -> str:
        if value is None:
            return "qwen2.5:1.5b"
        if not isinstance(value, str):
            raise ValueError("WT_SLM_MODEL must be a string")
        raw = value.strip()
        return raw or "qwen2.5:1.5b"

    @field_validator("slm_api_key", mode="before")
    @classmethod
    def _normalise_slm_api_key(cls, value: Any) -> SecretStr | None:
        if value is None:
            return None
        if isinstance(value, SecretStr):
            raw = value.get_secret_value().strip()
        elif isinstance(value, str):
            raw = value.strip()
        else:
            raise ValueError("WT_SLM_API_KEY must be a string")
        return SecretStr(raw) if raw else None

    @property
    def slm_configured(self) -> bool:
        return bool(self.slm_base_url and self.slm_model)

    mcp_read_scope: str = "wealth:read"
    mcp_write_scope: str = "wealth:write"

    # OAuth 2.1 authorization/resource server. When ``public_base_url`` is blank the
    # canonical issuer/resource URLs are derived from each request (development only);
    # production requires an explicit https origin to prevent Host-header poisoning.
    public_base_url: str = ""
    access_token_ttl_min: int = Field(default=30, ge=1, le=1440)
    refresh_token_ttl_days: int = Field(default=30, ge=1, le=3650)
    agent_token_ttl_days: int = Field(default=90, ge=1, le=3650)
    oauth_max_body_bytes: int = Field(default=64 * 1024, ge=256, le=1024 * 1024)
    oauth_rate_limit_window_seconds: int = Field(default=60, ge=1, le=3600)
    oauth_register_max_requests: int = Field(default=60, ge=1, le=10000)
    oauth_token_max_requests: int = Field(default=300, ge=1, le=100000)
    oauth_consent_max_requests: int = Field(default=60, ge=1, le=10000)

    @field_validator("metal_goodreturns_city", mode="before")
    @classmethod
    def _normalise_metal_goodreturns_city(cls, value: Any) -> str:
        if value is None:
            return "chennai"
        if not isinstance(value, str):
            raise ValueError("WT_METAL_GOODRETURNS_CITY must be a string city slug")
        raw = value.strip().lower()
        if not raw:
            return "chennai"
        slug = re.sub(r"[\s_]+", "-", raw)
        slug = re.sub(r"-+", "-", slug).strip("-")
        if len(slug) > 64 or not _GOODRETURNS_CITY_RE.fullmatch(slug):
            raise ValueError(
                "WT_METAL_GOODRETURNS_CITY must be a simple GoodReturns city slug "
                "(letters, digits and single hyphens, e.g. chennai or new-delhi)"
            )
        return slug

    @field_validator("uploads_dir", mode="before")
    @classmethod
    def _normalise_uploads_dir(cls, value: Any) -> str:
        if value is None:
            return "data/uploads"
        if not isinstance(value, str):
            raise ValueError("WT_UPLOADS_DIR must be a filesystem path")
        raw = value.strip()
        return raw or "data/uploads"

    def validate_uploads_dir(self) -> Path:
        """Fail startup if WT_UPLOADS_DIR points at a file instead of a directory."""
        path = Path(self.uploads_dir).expanduser()
        if path.exists() and not path.is_dir():
            raise RuntimeError(
                f"WT_UPLOADS_DIR must be a directory path, not a file: {path}"
            )
        return path

    @field_validator("email_from", mode="before")
    @classmethod
    def _normalise_email_from(cls, value: Any) -> str:
        if value is None:
            return DEFAULT_EMAIL_FROM
        if not isinstance(value, str):
            raise ValueError("WT_EMAIL_FROM must be a sender email address")
        raw = value.strip()
        if not raw:
            return DEFAULT_EMAIL_FROM
        if "\n" in raw or "\r" in raw:
            raise ValueError("WT_EMAIL_FROM must be a single-line sender address")
        _, address = parseaddr(raw)
        if not address or not _EMAIL_ADDRESS_RE.fullmatch(address):
            raise ValueError("WT_EMAIL_FROM must be a valid email address (e.g. wealth@example.com)")
        return raw

    @field_validator("email_api_url", mode="before")
    @classmethod
    def _normalise_email_api_url(cls, value: Any) -> str:
        if value is None:
            return DEFAULT_EMAIL_API_URL
        if not isinstance(value, str):
            raise ValueError("WT_EMAIL_API_URL must be an http(s) URL")
        raw = value.strip()
        if not raw:
            return DEFAULT_EMAIL_API_URL
        return validate_outbound_url(raw, name="WT_EMAIL_API_URL")

    @field_validator("update_check_releases_url", mode="before")
    @classmethod
    def _normalise_update_check_releases_url(cls, value: Any) -> str:
        if value is None:
            return ""
        if not isinstance(value, str):
            raise ValueError("WT_UPDATE_CHECK_RELEASES_URL must be an http(s) URL")
        raw = value.strip()
        if not raw:
            return ""
        return validate_outbound_url(raw, name="WT_UPDATE_CHECK_RELEASES_URL")

    @field_validator(
        "metal_rate_gold_url",
        "metal_rate_silver_url",
        "metal_rate_fx_url",
        mode="before",
    )
    @classmethod
    def _validate_metal_spot_url(cls, value: Any, info: Any) -> str:
        env_name = f"WT_{info.field_name.upper()}" if getattr(info, "field_name", None) else "URL"
        return validate_outbound_url(value, name=env_name)

    @field_validator("email_api_key", mode="before")
    @classmethod
    def _normalise_email_api_key(cls, value: Any) -> str:
        if value is None:
            return ""
        if isinstance(value, SecretStr):
            return value.get_secret_value().strip()
        if not isinstance(value, str):
            raise ValueError("WT_EMAIL_API_KEY must be a string")
        return value.strip()

    @property
    def email_configured(self) -> bool:
        """True only when the API key is present; blank key deliberately disables email."""
        return bool(
            self.email_api_key.get_secret_value() and self.email_from and self.email_api_url
        )

    @field_validator("rate_limit_redis_url", mode="after")
    @classmethod
    def _validate_rate_limit_redis_url(cls, value: SecretStr) -> SecretStr:
        raw_value = value.get_secret_value()
        if not raw_value.strip():
            return SecretStr("")
        raw = raw_value
        if raw != raw.strip() or any(
            character.isspace() or ord(character) < 32 for character in raw
        ):
            raise ValueError(
                "WT_RATE_LIMIT_REDIS_URL must not contain whitespace or control characters"
            )
        try:
            parsed = urlsplit(raw)
        except ValueError as exc:
            raise ValueError(
                "WT_RATE_LIMIT_REDIS_URL must be a valid redis:// or rediss:// URL"
            ) from exc
        if parsed.scheme.lower() not in {"redis", "rediss"}:
            raise ValueError("WT_RATE_LIMIT_REDIS_URL must use redis:// or rediss://")
        if not parsed.hostname:
            raise ValueError("WT_RATE_LIMIT_REDIS_URL must include a host")
        if parsed.query:
            raise ValueError("WT_RATE_LIMIT_REDIS_URL must not contain query parameters")
        if parsed.fragment:
            raise ValueError("WT_RATE_LIMIT_REDIS_URL must not contain a fragment")
        if parsed.path not in {"", "/"} and (
            not re.fullmatch(r"/[0-9]{1,5}", parsed.path)
            or int(parsed.path[1:]) > 65535
        ):
            raise ValueError(
                "WT_RATE_LIMIT_REDIS_URL must use an optional numeric database path (0-65535)"
            )
        try:
            port = parsed.port
        except ValueError as exc:
            raise ValueError("WT_RATE_LIMIT_REDIS_URL has an invalid port") from exc
        if port is not None and not (1 <= port <= 65535):
            raise ValueError("WT_RATE_LIMIT_REDIS_URL has an invalid port")
        return SecretStr(raw)

    @field_validator("rate_limit_redis_prefix", mode="before")
    @classmethod
    def _normalise_rate_limit_redis_prefix(cls, value: Any) -> str:
        if value is None:
            return "wealthtracker:ratelimit"
        if not isinstance(value, str):
            raise ValueError("WT_RATE_LIMIT_REDIS_PREFIX must be a string")
        raw = value.strip()
        if not raw:
            return "wealthtracker:ratelimit"
        prefix = raw.rstrip(":")
        if not prefix or len(prefix) > 100 or not re.fullmatch(r"[A-Za-z0-9._:-]+", prefix):
            raise ValueError(
                "WT_RATE_LIMIT_REDIS_PREFIX must be 1-100 characters of letters, digits, "
                "'.', '_', ':', '-'"
            )
        return prefix

    @property
    def rate_limit_redis_configured(self) -> bool:
        return bool(self.rate_limit_redis_url.get_secret_value().strip())

    @field_validator("metal_rates_refresh_time_ist", mode="before")
    @classmethod
    def _normalise_metal_rates_refresh_time_ist(cls, value: Any) -> str:
        if value is None:
            return "10:00"
        if not isinstance(value, str):
            raise ValueError(
                "WT_METAL_RATES_REFRESH_TIME_IST must be a string in HH:MM format (00:00 to 23:59)"
            )
        raw = value.strip()
        if not raw:
            return "10:00"
        try:
            hour, minute = parse_ist_time(raw)
        except ValueError as exc:
            raise ValueError(f"WT_METAL_RATES_REFRESH_TIME_IST: {exc}") from exc
        return f"{hour:02d}:{minute:02d}"

    @model_validator(mode="after")
    def _resolve_metal_refresh_time(self) -> Self:
        # Preserve legacy WT_METAL_RATE_REFRESH_HOUR when WT_METAL_RATES_REFRESH_TIME_IST
        # is not explicitly provided.
        if (
            "metal_rate_refresh_hour" in self.model_fields_set
            and "metal_rates_refresh_time_ist" not in self.model_fields_set
        ):
            self.metal_rates_refresh_time_ist = f"{self.metal_rate_refresh_hour:02d}:00"
        return self

    @model_validator(mode="after")
    def _derive_metal_goodreturns_urls(self) -> Self:
        city = self.metal_goodreturns_city
        gold_url = self.metal_goodreturns_gold_url.strip()
        silver_url = self.metal_goodreturns_silver_url.strip()
        platinum_url = self.metal_goodreturns_platinum_url.strip()
        self.metal_goodreturns_gold_url = (
            validate_outbound_url(gold_url, name="WT_METAL_GOODRETURNS_GOLD_URL")
            if gold_url
            else f"https://www.goodreturns.in/gold-rates/{city}.html"
        )
        self.metal_goodreturns_silver_url = (
            validate_outbound_url(silver_url, name="WT_METAL_GOODRETURNS_SILVER_URL")
            if silver_url
            else f"https://www.goodreturns.in/silver-rates/{city}.html"
        )
        self.metal_goodreturns_platinum_url = (
            validate_outbound_url(platinum_url, name="WT_METAL_GOODRETURNS_PLATINUM_URL")
            if platinum_url
            else f"https://www.goodreturns.in/platinum-rate-in-{city}.html"
        )
        return self
