"""Unit tests for reset URL construction, email content and payload masking."""

from __future__ import annotations

import json
import logging

import httpx
import pytest

from wealthtracker.config import Settings
from wealthtracker.schemas import PasswordResetConfirm
from wealthtracker.services.password_reset import (
    RESET_PATH,
    build_password_reset_link,
    reset_base_url,
    reset_email_content,
    send_password_reset_email,
)

RAW_TOKEN = "raw-reset-token-value"


def test_reset_base_url_prefers_configured_origin_and_blocks_untrusted_fallbacks():
    configured = Settings(
        _env_file=None, public_base_url="https://wealth.example.test"
    )
    assert reset_base_url(configured, "http://evil.example") == "https://wealth.example.test"
    assert reset_base_url(configured, "https://user:pass@evil.example") == (
        "https://wealth.example.test"
    )

    dev = Settings(_env_file=None)
    assert reset_base_url(dev, "http://localhost:8000/") == "http://localhost:8000"
    assert reset_base_url(dev, "http://127.0.0.1:8000") == "http://127.0.0.1:8000"
    assert reset_base_url(dev, "http://[::1]:8000/") == "http://[::1]:8000"
    assert reset_base_url(dev, None) is None
    for bad in (
        "",
        "http://test",
        "https://evil.example",
        "http://localhost.evil.example",
        "http://localhost:",
        "http://localhost:abc",
        "http://localhost:0",
        "http://localhost:99999",
        "http://localhost:8000:9000",
        "http://localhost:8000/path",
        "http://localhost:8000?x=1",
        "http://localhost:8000/#frag",
        "http://user:pass@localhost:8000",
        "http://localhost:8000\\evil",
        "http://localhost 8000",
        "http://*.localhost",
        "ftp://localhost:8000",
        "ftp://example.test",
        "https://user:pass@example.test",
        "https://example.test/path",
        "https://example.test?x=1",
        "https://example.test/#frag",
        "https://example.test\\evil",
        "https://exa mple.test",
        "https://*.example.test",
        "https://example.test:99999",
    ):
        assert reset_base_url(dev, bad) is None, bad

    prod = Settings(
        _env_file=None,
        environment="production",
        secret_key="s" * 40,
        auto_create_tables=False,
        public_base_url="https://wealth.example.test",
    )
    assert reset_base_url(prod, "http://evil.example") == "https://wealth.example.test"
    prod_missing = Settings(_env_file=None, environment="production")
    assert reset_base_url(prod_missing, "http://localhost:8000") is None


def test_build_reset_link_and_email_content():
    link = build_password_reset_link("https://wealth.example.test/", RAW_TOKEN)
    assert link == f"https://wealth.example.test{RESET_PATH}?token={RAW_TOKEN}"
    subject, text = reset_email_content(link, 30)
    assert subject == "Reset your Wealth Tracker password"
    assert link in text
    assert "30 minutes" in text
    assert "used once" in text
    assert "password will not change" in text


async def test_send_password_reset_email_uses_resend_payload_and_mocked_transport(caplog):
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"id": "email_reset"})

    settings = Settings(
        _env_file=None,
        email_from="Wealth Tracker <reset@example.com>",
        email_api_url="https://mail.example.test/emails",
        email_api_key="re_secret_reset_key",
    )
    link = build_password_reset_link("https://wealth.example.test", RAW_TOKEN)
    caplog.set_level(logging.INFO)
    result = await send_password_reset_email(
        settings,
        to="owner@example.com",
        link=link,
        ttl_minutes=30,
        transport=httpx.MockTransport(handler),
    )
    assert result.status == "sent"
    assert len(requests) == 1
    request = requests[0]
    assert request.headers["Authorization"] == "Bearer re_secret_reset_key"
    payload = json.loads(request.content)
    assert payload["from"] == "Wealth Tracker <reset@example.com>"
    assert payload["to"] == ["owner@example.com"]
    assert payload["subject"] == "Reset your Wealth Tracker password"
    assert link in payload["text"]
    captured = caplog.text
    assert "re_secret_reset_key" not in captured
    assert RAW_TOKEN not in captured
    assert "owner@example.com" not in captured


async def test_send_password_reset_email_skips_when_unconfigured_without_network():
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("HTTP must not be called when email is unconfigured")

    settings = Settings(_env_file=None, email_api_key="")
    link = build_password_reset_link("https://wealth.example.test", RAW_TOKEN)
    result = await send_password_reset_email(
        settings,
        to="owner@example.com",
        link=link,
        ttl_minutes=30,
        transport=httpx.MockTransport(handler),
    )
    assert result.status == "skipped"
    assert result.detail == "not_configured"


def test_password_reset_payload_masks_new_password():
    password = "AnotherStrong#2026"
    payload = PasswordResetConfirm(token=RAW_TOKEN, new_password=password)
    assert password not in repr(payload)
    assert password not in str(payload)
    assert password not in str(payload.model_dump())
    assert password not in payload.model_dump_json()
    assert payload.new_password.get_secret_value() == password
    assert payload.token == RAW_TOKEN


@pytest.mark.parametrize("password", ["Short#2026", "A#1" + "x" * 130])
def test_password_reset_confirm_schema_enforces_length(password):
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        PasswordResetConfirm(token=RAW_TOKEN, new_password=password)
