"""Application configuration loaded from the environment."""

import re
from email.utils import parseaddr
from typing import Any, Literal, Self
from urllib.parse import urlparse

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_GOODRETURNS_CITY_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_EMAIL_ADDRESS_RE = re.compile(r"^[^@\s<>]+@[^@\s<>]+\.[^@\s<>]+$")
DEFAULT_EMAIL_FROM = "wealth@example.com"
DEFAULT_EMAIL_API_URL = "https://api.resend.com/emails"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="WT_", env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    app_name: str = "Wealth Tracker"
    environment: str = "development"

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
    auth_max_login_attempts: int = 5
    auth_login_window_seconds: int = 300
    # Comma-separated extra origins allowed for unsafe API requests; development also allows
    # the local Vite dev/preview origins.
    allowed_origins: str = ""
    # Maximum JSON/CSV import request body size in bytes (protects the import endpoints from
    # oversized payloads before validation; default 10 MiB).
    import_max_bytes: int = 10 * 1024 * 1024
    # Active assets with a known valuation_on older than this many days are flagged stale
    # in asset API responses and the UI. Bounded to a sensible 1–3650 day range.
    stale_valuation_days: int = Field(default=45, ge=1, le=3650)

    # MCP interim bearer-token gate until OAuth 2.1 lands. In production MCP requires a token
    # (>= 32 chars) unless WT_MCP_ENABLED=false; in development an empty token allows local use.
    mcp_enabled: bool = True
    mcp_auth_token: str = ""

    @property
    def is_production(self) -> bool:
        return self.environment.strip().lower() in {"production", "prod"}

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
        if self.secret_key in {"", "change-me"} or len(self.secret_key) < 32:
            raise RuntimeError(
                "In production WT_SECRET_KEY must be set to a random value of at least 32 characters"
            )
        if self.auto_create_tables:
            raise RuntimeError(
                "In production set WT_AUTO_CREATE_TABLES=false and apply migrations (just migrate)"
            )
        if self.mcp_enabled and len(self.mcp_auth_token.strip()) < 32:
            raise RuntimeError(
                "In production set WT_MCP_AUTH_TOKEN to a random value of at least 32 characters "
                "(temporary gate until OAuth 2.1) or set WT_MCP_ENABLED=false"
            )

    # Live metal-rate provider: "goodreturns" (Indian retail rates, default) or "spot"
    # (international spot converted with USD/INR; excludes Indian duty/GST/premiums).
    metal_provider: str = "goodreturns"
    # GoodReturns city slug (e.g. chennai, mumbai, new-delhi). Normalised to lowercase with
    # repeated/leading/trailing hyphens collapsed/stripped; gold/silver URLs derive from this
    # city unless explicitly overridden below.
    metal_goodreturns_city: str = "chennai"
    metal_goodreturns_gold_url: str = ""
    metal_goodreturns_silver_url: str = ""
    # Spot provider endpoints (used only when WT_METAL_PROVIDER=spot).
    metal_rate_base_url: str = ""
    metal_rate_api_key: str = ""
    metal_rate_gold_url: str = "https://api.gold-api.com/price/XAU"
    metal_rate_silver_url: str = "https://api.gold-api.com/price/XAG"
    metal_rate_fx_url: str = "https://open.er-api.com/v6/latest/USD"
    metal_rate_refresh_hour: int = 10  # Asia/Kolkata
    metal_scheduler_enabled: bool = True

    # Resend-compatible email delivery (optional). Blank WT_EMAIL_API_KEY disables outbound
    # email; in-app reminder notifications are still recorded by the daily reminders job.
    email_from: str = DEFAULT_EMAIL_FROM
    email_api_url: str = DEFAULT_EMAIL_API_URL
    email_api_key: SecretStr = Field(default=SecretStr(""), repr=False)

    mcp_read_scope: str = "wealth:read"
    mcp_write_scope: str = "wealth:write"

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
        parsed = urlparse(raw)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.netloc
            or any(char.isspace() for char in raw)
        ):
            raise ValueError("WT_EMAIL_API_URL must be a valid http(s) URL")
        return raw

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

    @model_validator(mode="after")
    def _derive_metal_goodreturns_urls(self) -> Self:
        city = self.metal_goodreturns_city
        gold_url = self.metal_goodreturns_gold_url.strip()
        silver_url = self.metal_goodreturns_silver_url.strip()
        self.metal_goodreturns_gold_url = (
            gold_url or f"https://www.goodreturns.in/gold-rates/{city}.html"
        )
        self.metal_goodreturns_silver_url = (
            silver_url or f"https://www.goodreturns.in/silver-rates/{city}.html"
        )
        return self
