"""Application settings parsing and validation."""

from __future__ import annotations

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
    "value", ["ftp://mail.example.test/send", "mail.example.test/send", "https://", "https://a b"]
)
def test_email_api_url_rejects_invalid_values(value):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, email_api_url=value)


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
