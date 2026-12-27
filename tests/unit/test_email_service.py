"""Resend-compatible email client tests using mocked HTTP transports only."""

from __future__ import annotations

import json
import logging

import httpx

from wealthtracker.config import Settings
from wealthtracker.services.email import send_email


def _settings(**overrides) -> Settings:
    values = {
        "email_from": "Wealth Tracker <reminders@example.com>",
        "email_api_url": "https://mail.example.test/emails",
        "email_api_key": "re_secret_test_key",
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


async def test_unconfigured_email_skips_without_http_call():
    settings = _settings(email_api_key="")

    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("HTTP must not be called when email is unconfigured")

    result = await send_email(
        settings,
        to="owner@example.com",
        subject="Secret subject",
        text="Secret body text",
        transport=httpx.MockTransport(handler),
    )
    assert result.status == "skipped"
    assert result.detail == "not_configured"


async def test_successful_send_posts_resend_payload_and_hides_secrets_from_logs(caplog):
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"id": "email_123"})

    caplog.set_level(logging.INFO)
    settings = _settings()
    result = await send_email(
        settings,
        to=["owner@example.com", " spouse@example.com "],
        subject="Reminders for 2026-01-15",
        text="Body with private reminder details",
        transport=httpx.MockTransport(handler),
    )

    assert result.status == "sent"
    assert len(requests) == 1
    request = requests[0]
    assert request.method == "POST"
    assert str(request.url) == "https://mail.example.test/emails"
    assert request.headers["Authorization"] == "Bearer re_secret_test_key"
    assert request.headers["Content-Type"] == "application/json"
    payload = json.loads(request.content)
    assert payload == {
        "from": "Wealth Tracker <reminders@example.com>",
        "to": ["owner@example.com", "spouse@example.com"],
        "subject": "Reminders for 2026-01-15",
        "text": "Body with private reminder details",
    }
    captured = caplog.text
    assert "re_secret_test_key" not in captured
    assert "private reminder details" not in captured
    assert "owner@example.com" not in captured


async def test_provider_error_returns_failed_without_logging_body_or_key(caplog):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(422, json={"message": "provider secret response body"})

    caplog.set_level(logging.INFO)
    result = await send_email(
        _settings(),
        to="owner@example.com",
        subject="Subject",
        text="Private body",
        transport=httpx.MockTransport(handler),
    )
    assert result.status == "failed"
    assert result.detail == "http_422"
    captured = caplog.text
    assert "HTTP 422" in captured
    assert "re_secret_test_key" not in captured
    assert "provider secret response body" not in captured
    assert "Private body" not in captured


async def test_network_and_timeout_errors_are_graceful(caplog):
    def connect_error(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    def timeout(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    caplog.set_level(logging.INFO)
    settings = _settings()
    failed = await send_email(
        settings,
        to="owner@example.com",
        subject="Subject",
        text="Private body",
        transport=httpx.MockTransport(connect_error),
    )
    assert failed.status == "failed"
    assert failed.detail == "ConnectError"

    timed_out = await send_email(
        settings,
        to="owner@example.com",
        subject="Subject",
        text="Private body",
        transport=httpx.MockTransport(timeout),
    )
    assert timed_out.status == "failed"
    assert timed_out.detail == "timeout"
    assert "re_secret_test_key" not in caplog.text
    assert "Private body" not in caplog.text


async def test_configured_without_recipients_skips_without_http_call():
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("HTTP must not be called without recipients")

    result = await send_email(
        _settings(),
        to=[" ", ""],
        subject="Subject",
        text="Body",
        transport=httpx.MockTransport(handler),
    )
    assert result.status == "skipped"
    assert result.detail == "no_recipients"


async def test_redirect_is_not_followed():
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if str(request.url) == "https://mail.example.test/emails":
            return httpx.Response(
                302, headers={"Location": "https://attacker.example.test/steal"}
            )
        raise AssertionError(f"Unexpected redirect followed to {request.url}")

    result = await send_email(
        _settings(),
        to="owner@example.com",
        subject="Subject",
        text="Body",
        transport=httpx.MockTransport(handler),
    )
    assert result.status == "failed"
    assert result.detail == "http_302"
    assert len(requests) == 1


async def test_invalid_or_insecure_url_fails_without_http_call():
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("HTTP must not be called for invalid or insecure URLs")

    bad_scheme = _settings()
    bad_scheme.email_api_url = "file:///etc/passwd"
    result = await send_email(
        bad_scheme,
        to="owner@example.com",
        subject="Subject",
        text="Body",
        transport=httpx.MockTransport(handler),
    )
    assert result.status == "failed"
    assert result.detail == "invalid_url"

    prod_http = _settings(environment="production")
    prod_http.email_api_url = "http://mail.example.test/emails"
    result = await send_email(
        prod_http,
        to="owner@example.com",
        subject="Subject",
        text="Body",
        transport=httpx.MockTransport(handler),
    )
    assert result.status == "failed"
    assert result.detail == "invalid_url"
