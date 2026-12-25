"""Application configuration loaded from the environment."""

from pydantic_settings import BaseSettings, SettingsConfigDict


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

    secret_key: str = "change-me"
    session_cookie_secure: bool = False
    session_ttl_days: int = 14

    # Live metal-rate provider: "goodreturns" (Indian retail rates, default) or "spot"
    # (international spot converted with USD/INR; excludes Indian duty/GST/premiums).
    metal_provider: str = "goodreturns"
    metal_goodreturns_gold_url: str = "https://www.goodreturns.in/gold-rates/chennai.html"
    metal_goodreturns_silver_url: str = "https://www.goodreturns.in/silver-rates/chennai.html"
    # Spot provider endpoints (used only when WT_METAL_PROVIDER=spot).
    metal_rate_base_url: str = ""
    metal_rate_api_key: str = ""
    metal_rate_gold_url: str = "https://api.gold-api.com/price/XAU"
    metal_rate_silver_url: str = "https://api.gold-api.com/price/XAG"
    metal_rate_fx_url: str = "https://open.er-api.com/v6/latest/USD"
    metal_rate_refresh_hour: int = 10  # Asia/Kolkata
    metal_scheduler_enabled: bool = True

    email_from: str = "wealth@example.com"
    email_api_url: str = "https://api.resend.com/emails"
    email_api_key: str = ""

    mcp_read_scope: str = "wealth:read"
    mcp_write_scope: str = "wealth:write"
