"""Application settings parsing and validation."""

from __future__ import annotations

import secrets

import pytest
from pydantic import SecretStr, ValidationError

from wealthtracker.config import Settings


@pytest.fixture(autouse=True)
def _clear_stale_setting(monkeypatch):
    for name in (
        "WT_STALE_VALUATION_DAYS",
        "WT_EMAIL_FROM",
        "WT_EMAIL_API_URL",
        "WT_EMAIL_API_KEY",
        "WT_PASSWORD_RESET_TTL_MIN",
        "WT_PASSWORD_RESET_REQUEST_MAX_REQUESTS",
        "WT_PASSWORD_RESET_CONFIRM_MAX_ATTEMPTS",
        "WT_PASSWORD_RESET_RATE_LIMIT_WINDOW_SECONDS",
        "WT_INVITE_TTL_HOURS",
        "WT_INVITE_CREATE_MAX_REQUESTS",
        "WT_INVITE_ACCEPT_MAX_ATTEMPTS",
        "WT_INVITE_RATE_LIMIT_WINDOW_SECONDS",
        "WT_RATE_LIMIT_REDIS_URL",
        "WT_RATE_LIMIT_REDIS_PREFIX",
        "WT_RATE_LIMIT_REDIS_TIMEOUT_SECONDS",
        "WT_API_RATE_LIMIT_MAX_REQUESTS",
        "WT_API_RATE_LIMIT_WINDOW_SECONDS",
    ):
        monkeypatch.delenv(name, raising=False)


def test_stale_valuation_days_default():
    assert Settings(_env_file=None).stale_valuation_days == 45


def test_stale_valuation_days_reads_environment(monkeypatch):
    monkeypatch.setenv("WT_STALE_VALUATION_DAYS", "30")
    assert Settings(_env_file=None).stale_valuation_days == 30


@pytest.mark.parametrize("value", [1, 45, 3650])
def test_stale_valuation_days_accepts_bounds(value):
    assert Settings(_env_file=None, stale_valuation_days=value).stale_valuation_days == value


@pytest.mark.parametrize("value", [0, -1, 3651, "abc", "4.5", "", "   "])
def test_stale_valuation_days_rejects_invalid_or_blank(value):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, stale_valuation_days=value)


def test_email_settings_defaults_and_blank_behavior():
    settings = Settings(_env_file=None)
    assert settings.email_from == "wealth@example.com"
    assert settings.email_api_url == "https://api.resend.com/emails"
    assert isinstance(settings.email_api_key, SecretStr)
    assert settings.email_api_key.get_secret_value() == ""
    assert settings.email_configured is False

    custom = Settings(
        _env_file=None,
        email_from="Wealth Tracker <alerts@example.com>",
        email_api_url="https://mail.example.test/send",
        email_api_key="  re_secret  ",
    )
    assert custom.email_from == "Wealth Tracker <alerts@example.com>"
    assert custom.email_api_url == "https://mail.example.test/send"
    assert isinstance(custom.email_api_key, SecretStr)
    assert custom.email_api_key.get_secret_value() == "re_secret"
    assert custom.email_configured is True
    assert "re_secret" not in repr(custom)
    assert "re_secret" not in str(custom)
    assert "re_secret" not in str(custom.model_dump())
    assert "re_secret" not in custom.model_dump_json()

    blank = Settings(
        _env_file=None,
        email_from="   ",
        email_api_url="",
        email_api_key="   ",
    )
    assert blank.email_from == "wealth@example.com"
    assert blank.email_api_url == "https://api.resend.com/emails"
    assert blank.email_api_key.get_secret_value() == ""
    assert blank.email_configured is False


@pytest.mark.parametrize("value", ["not-an-email", "Name <bad>", "a@b", "a@b.c\nBcc: x@y.z"])
def test_email_from_rejects_invalid_values(value):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, email_from=value)


@pytest.mark.parametrize(
    "value",
    [
        "ftp://mail.example.test/send",
        "file:///etc/passwd",
        "javascript:alert(1)",
        "mail.example.test/send",
        "https://",
        "https://a b",
        "https://user:pass@mail.example.test/send",
        "https://mail.example.test\\evil",
        "https://mail.example.test:99999/send",
    ],
)
def test_email_api_url_rejects_invalid_values(value):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, email_api_url=value)


@pytest.mark.parametrize(
    "field",
    [
        "metal_goodreturns_gold_url",
        "metal_goodreturns_silver_url",
        "metal_goodreturns_platinum_url",
        "metal_rate_gold_url",
        "metal_rate_silver_url",
        "metal_rate_fx_url",
    ],
)
@pytest.mark.parametrize(
    "value",
    [
        "file:///etc/passwd",
        "ftp://rates.example.test/gold",
        "https://user:pass@rates.example.test/gold",
        "https://",
        "rates.example.test/gold",
    ],
)
def test_metal_rate_urls_reject_invalid_values(field, value):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **{field: value})


@pytest.mark.parametrize(
    "field,env_name",
    [
        ("email_api_url", "WT_EMAIL_API_URL"),
        ("metal_goodreturns_gold_url", "WT_METAL_GOODRETURNS_GOLD_URL"),
        ("metal_goodreturns_silver_url", "WT_METAL_GOODRETURNS_SILVER_URL"),
        ("metal_goodreturns_platinum_url", "WT_METAL_GOODRETURNS_PLATINUM_URL"),
        ("metal_rate_gold_url", "WT_METAL_RATE_GOLD_URL"),
        ("metal_rate_silver_url", "WT_METAL_RATE_SILVER_URL"),
        ("metal_rate_fx_url", "WT_METAL_RATE_FX_URL"),
    ],
)
def test_production_rejects_plain_http_outbound_urls(field, env_name):
    with pytest.raises(RuntimeError, match=env_name):
        Settings(
            _env_file=None,
            environment="production",
            secret_key=secrets.token_urlsafe(32),
            auto_create_tables=False,
            public_base_url="https://wealth.example.com",
            **{field: "http://external.example.test/endpoint"},
        ).validate_production_security()


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:8080/emails",
        "http://localhost:8080/emails",
    ],
)
def test_production_allows_loopback_http_outbound_urls(url):
    Settings(
        _env_file=None,
        environment="production",
        secret_key=secrets.token_urlsafe(32),
        auto_create_tables=False,
        public_base_url="https://wealth.example.com",
        email_api_url=url,
        metal_goodreturns_gold_url=url,
    ).validate_production_security()


def test_email_settings_read_environment(monkeypatch):
    monkeypatch.setenv("WT_EMAIL_FROM", "env@example.com")
    monkeypatch.setenv("WT_EMAIL_API_URL", "https://env.example.test/emails")
    monkeypatch.setenv("WT_EMAIL_API_KEY", " re_env_key ")
    settings = Settings(_env_file=None)
    assert settings.email_from == "env@example.com"
    assert settings.email_api_url == "https://env.example.test/emails"
    assert settings.email_api_key.get_secret_value() == "re_env_key"
    assert settings.email_configured is True
    assert "re_env_key" not in repr(settings)
    assert "re_env_key" not in settings.model_dump_json()

@pytest.mark.parametrize(
    "value,expected",
    [
        ("", ""),
        ("   ", ""),
        ("https://wealth.example.com/", "https://wealth.example.com"),
        ("http://localhost:8000/", "http://localhost:8000"),
    ],
)
def test_public_base_url_normalisation(value, expected):
    assert Settings(_env_file=None, public_base_url=value).public_base_url == expected


@pytest.mark.parametrize(
    "value",
    [
        "wealth.example.com",
        "ftp://wealth.example.com",
        "http://wealth.example.com",
        "http://localhost.evil.example",
        "https://user:pass@wealth.example.com",
        "https://wealth.example.com/path",
        "https://wealth.example.com?x=1",
        "https://wealth.example.com/#fragment",
        "https://exa mple.com",
        "https://example.com\t",
        " https://wealth.example.com",
        "https://wealth.example.com:99999",
        "https://wealth.example.com:0",
        "https://wealth.example.com:abc",
        "https://wealth.example.com:",
        "https://*.example.com",
        "https://wealth.example.com\\evil",
    ],
)
def test_public_base_url_rejects_non_origins(value):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, public_base_url=value)


def test_password_reset_settings_defaults_and_bounds(monkeypatch):
    settings = Settings(_env_file=None)
    assert settings.password_reset_ttl_min == 30
    assert settings.password_reset_request_max_requests == 5
    assert settings.password_reset_confirm_max_attempts == 10
    assert settings.password_reset_rate_limit_window_seconds == 900

    monkeypatch.setenv("WT_PASSWORD_RESET_TTL_MIN", "60")
    monkeypatch.setenv("WT_PASSWORD_RESET_REQUEST_MAX_REQUESTS", "7")
    monkeypatch.setenv("WT_PASSWORD_RESET_CONFIRM_MAX_ATTEMPTS", "12")
    monkeypatch.setenv("WT_PASSWORD_RESET_RATE_LIMIT_WINDOW_SECONDS", "600")
    env_settings = Settings(_env_file=None)
    assert env_settings.password_reset_ttl_min == 60
    assert env_settings.password_reset_request_max_requests == 7
    assert env_settings.password_reset_confirm_max_attempts == 12
    assert env_settings.password_reset_rate_limit_window_seconds == 600

    for value in (0, -1, 1441, "abc", ""):
        with pytest.raises(ValidationError):
            Settings(_env_file=None, password_reset_ttl_min=value)
    for field in (
        "password_reset_request_max_requests",
        "password_reset_confirm_max_attempts",
    ):
        for value in (0, -1, 10001):
            with pytest.raises(ValidationError):
                Settings(_env_file=None, **{field: value})
    for value in (0, -1, 86401):
        with pytest.raises(ValidationError):
            Settings(_env_file=None, password_reset_rate_limit_window_seconds=value)


def test_oauth_token_ttls_are_bounded():
    settings = Settings(_env_file=None)
    assert settings.access_token_ttl_min == 30
    assert settings.refresh_token_ttl_days == 30
    for value in (0, -1, 1441):
        with pytest.raises(ValidationError):
            Settings(_env_file=None, access_token_ttl_min=value)
    for value in (0, -1, 3651):
        with pytest.raises(ValidationError):
            Settings(_env_file=None, refresh_token_ttl_days=value)


def test_rate_limit_settings_defaults_masking_and_env(monkeypatch):
    settings = Settings(_env_file=None)
    assert isinstance(settings.rate_limit_redis_url, SecretStr)
    assert settings.rate_limit_redis_url.get_secret_value() == ""
    assert settings.rate_limit_redis_configured is False
    assert settings.rate_limit_redis_prefix == "wealthtracker:ratelimit"
    assert settings.rate_limit_redis_timeout_seconds == 2.0
    assert settings.api_rate_limit_max_requests == 600
    assert settings.api_rate_limit_window_seconds == 60

    secret = "redis-super-secret"
    monkeypatch.setenv("WT_RATE_LIMIT_REDIS_URL", f"redis://:{secret}@redis.example:6380/2")
    monkeypatch.setenv("WT_RATE_LIMIT_REDIS_PREFIX", " my:app: ")
    monkeypatch.setenv("WT_RATE_LIMIT_REDIS_TIMEOUT_SECONDS", "1.5")
    monkeypatch.setenv("WT_API_RATE_LIMIT_MAX_REQUESTS", "0")
    monkeypatch.setenv("WT_API_RATE_LIMIT_WINDOW_SECONDS", "30")
    env_settings = Settings(_env_file=None)
    assert env_settings.rate_limit_redis_configured is True
    assert (
        env_settings.rate_limit_redis_url.get_secret_value()
        == f"redis://:{secret}@redis.example:6380/2"
    )
    assert env_settings.rate_limit_redis_prefix == "my:app"
    assert env_settings.rate_limit_redis_timeout_seconds == 1.5
    assert env_settings.api_rate_limit_max_requests == 0
    assert env_settings.api_rate_limit_window_seconds == 30
    assert secret not in repr(env_settings)
    assert secret not in str(env_settings)
    assert secret not in str(env_settings.model_dump())
    assert secret not in env_settings.model_dump_json()

    blank = Settings(
        _env_file=None,
        rate_limit_redis_url="   ",
        rate_limit_redis_prefix="",
    )
    assert blank.rate_limit_redis_url.get_secret_value() == ""
    assert blank.rate_limit_redis_prefix == "wealthtracker:ratelimit"

    for url in (
        "redis://localhost:6379",
        "redis://localhost:6379/",
        "redis://localhost:6379/0",
        "rediss://user:pass@redis.example:6380/15",
    ):
        assert Settings(_env_file=None, rate_limit_redis_url=url).rate_limit_redis_configured


@pytest.mark.parametrize(
    "value",
    [
        "http://:supersecret@redis.example:6379/0",
        "redis://:supersecret@/0",
        "redis://:supersecret@redis.example:99999/0",
        "redis://:supersecret@redis.example:notaport/0",
        "redis://:supersecret@redis.example:6379/0#fragment",
        "redis://:supersecret@redis.example:6379/0?socket_timeout=abc",
        "redis://:supersecret@redis.example:6379/abc",
        "redis://:supersecret@redis.example:6379/65536",
        "redis://:supersecret@redis.example:6379/0/",
        "redis://:supersecret@redis.example:6379/0 with space",
        "redis://:supersecret@redis.example:6379/0\n",
    ],
)
def test_rate_limit_redis_url_rejects_invalid_values_without_leaking_secret(value):
    with pytest.raises(ValidationError) as exc:
        Settings(_env_file=None, rate_limit_redis_url=value)
    assert "supersecret" not in str(exc.value)
    assert "supersecret" not in repr(exc.value)


@pytest.mark.parametrize("value", ["bad prefix", "x" * 101, "*glob", "a/b"])
def test_rate_limit_redis_prefix_rejects_unsafe_values(value):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, rate_limit_redis_prefix=value)


@pytest.mark.parametrize(
    "field,values",
    [
        ("rate_limit_redis_timeout_seconds", (0, -1, 30.1, "abc", "")),
        ("api_rate_limit_max_requests", (-1, 10001, "abc", "")),
        ("api_rate_limit_window_seconds", (0, -1, 3601, "abc", "")),
        ("auth_max_login_attempts", (0, -1, 10001, "abc", "")),
        ("auth_login_window_seconds", (0, -1, 86401, "abc", "")),
    ],
)
def test_rate_limit_numeric_bounds(field, values):
    for value in values:
        with pytest.raises(ValidationError):
            Settings(_env_file=None, **{field: value})


def test_invite_settings_defaults_bounds_and_environment(monkeypatch):
    settings = Settings(_env_file=None)
    assert settings.invite_ttl_hours == 168
    assert settings.invite_create_max_requests == 30
    assert settings.invite_accept_max_attempts == 10
    assert settings.invite_rate_limit_window_seconds == 900

    monkeypatch.setenv("WT_INVITE_TTL_HOURS", "48")
    monkeypatch.setenv("WT_INVITE_CREATE_MAX_REQUESTS", "12")
    monkeypatch.setenv("WT_INVITE_ACCEPT_MAX_ATTEMPTS", "7")
    monkeypatch.setenv("WT_INVITE_RATE_LIMIT_WINDOW_SECONDS", "600")
    from_env = Settings(_env_file=None)
    assert from_env.invite_ttl_hours == 48
    assert from_env.invite_create_max_requests == 12
    assert from_env.invite_accept_max_attempts == 7
    assert from_env.invite_rate_limit_window_seconds == 600

    for value in (1, 720):
        assert Settings(_env_file=None, invite_ttl_hours=value).invite_ttl_hours == value
    for value in (0, -1, 721, "abc", ""):
        with pytest.raises(ValidationError):
            Settings(_env_file=None, invite_ttl_hours=value)
    for field in (
        "invite_create_max_requests",
        "invite_accept_max_attempts",
        "invite_rate_limit_window_seconds",
    ):
        with pytest.raises(ValidationError):
            Settings(_env_file=None, **{field: 0})


@pytest.mark.parametrize(
    "secret_key",
    [
        "",
        " " * 40,
        "change-me",
        "change-me-to-a-long-random-string",
        "CHANGE-ME-TO-A-LONG-RANDOM-STRING",
        "  change-me-to-a-long-random-string  ",
        "change-me-to-anything-really-long-123456",
        "change-this-to-a-long-random-string",
        "replace-me-with-a-long-random-string",
        "your-secret-key-here-change-in-production",
        "a" * 31,
        "  " + "a" * 30,
    ],
)
def test_production_rejects_placeholder_and_weak_secret_keys(secret_key):
    with pytest.raises(RuntimeError, match="WT_SECRET_KEY"):
        Settings(
            _env_file=None,
            environment="production",
            secret_key=secret_key,
            auto_create_tables=False,
            public_base_url="https://wealth.example.com",
        ).validate_production_security()


def test_production_accepts_random_secret_key():
    Settings(
        _env_file=None,
        environment="production",
        secret_key=secrets.token_urlsafe(32),
        auto_create_tables=False,
        public_base_url="https://wealth.example.com",
    ).validate_production_security()
