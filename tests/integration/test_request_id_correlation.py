"""Cross-module request-ID correlation: #28 error envelope, header and #47 access logs."""

from __future__ import annotations

import logging
import re

import pytest

from wealthtracker import main as main_module
from wealthtracker.api.routes import oauth as oauth_routes
from wealthtracker.auth.rate_limit import api_rate_limiter
from wealthtracker.request_context import MAX_REQUEST_ID_LENGTH
from wealthtracker.services import networth as networth_service

PASSWORD = "WealthLedger#2026"
REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")


async def register(client, email: str = "correlation@example.com"):
    response = await client.post(
        "/api/v1/auth/register",
        json={
            "household_name": "Correlation household",
            "name": "Asha",
            "email": email,
            "password": PASSWORD,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def csrf_headers(client) -> dict[str, str]:
    token = client.cookies.get("wt_csrf")
    assert token
    return {"X-CSRF-Token": token}


def access_records(caplog) -> list[logging.LogRecord]:
    return [record for record in caplog.records if record.name == "wealthtracker.access"]


def assert_single_request_id_header(response, expected: str | None = None) -> str:
    values = response.headers.get_list("x-request-id")
    assert len(values) == 1, values
    request_id = values[0]
    assert REQUEST_ID_RE.fullmatch(request_id)
    assert len(request_id) <= MAX_REQUEST_ID_LENGTH
    if expected is not None:
        assert request_id == expected
    return request_id


def assert_rest_correlation(response, status_code: int, caplog) -> tuple[dict, str]:
    assert response.status_code == status_code, response.text
    body = response.json()
    assert set(body) == {"error", "detail"}
    request_id = assert_single_request_id_header(response)
    assert body["error"]["request_id"] == request_id
    records = access_records(caplog)
    assert records
    assert records[-1].request_id == request_id
    assert records[-1].event == "http_request"
    return body, request_id


@pytest.mark.parametrize(
    "incoming",
    ["trace-ABC_123.45:6", "client-req.1:2_3-4"],
)
async def test_rest_error_valid_incoming_id_correlates_envelope_header_and_access_log(
    client, caplog, incoming
):
    caplog.set_level(logging.INFO, logger="wealthtracker.access")
    response = await client.get(
        "/api/v1/networth?token=query-secret", headers={"X-Request-ID": incoming}
    )
    body, request_id = assert_rest_correlation(response, 401, caplog)
    assert request_id == incoming
    assert body["error"]["code"] == "unauthorized"
    latest = access_records(caplog)[-1]
    assert latest.method == "GET"
    assert latest.path == "/api/v1/networth"
    assert latest.status == 401
    assert "query-secret" not in caplog.text
    assert "token=" not in caplog.text


async def test_rest_error_generated_id_correlates_envelope_header_and_access_log(
    client, caplog
):
    caplog.set_level(logging.INFO, logger="wealthtracker.access")
    response = await client.get("/api/v1/networth")
    body, request_id = assert_rest_correlation(response, 401, caplog)
    assert request_id.startswith("req_")
    assert body["error"]["request_id"] == request_id
    assert access_records(caplog)[-1].request_id == request_id


@pytest.mark.parametrize(
    "invalid",
    ["bad id", "bad/id", "x" * 129, "bad\tid"],
)
async def test_rest_error_invalid_incoming_id_replaced_consistently(
    client, caplog, invalid
):
    caplog.set_level(logging.INFO, logger="wealthtracker.access")
    response = await client.get(
        "/api/v1/networth", headers={"X-Request-ID": invalid}
    )
    body, request_id = assert_rest_correlation(response, 401, caplog)
    assert request_id != invalid
    assert request_id.startswith("req_")
    assert body["error"]["request_id"] == request_id
    assert access_records(caplog)[-1].request_id == request_id


async def test_rest_error_duplicate_incoming_id_replaced_consistently(client, caplog):
    caplog.set_level(logging.INFO, logger="wealthtracker.access")
    response = await client.get(
        "/api/v1/networth",
        headers=[("X-Request-ID", "dup-one"), ("X-Request-ID", "dup-two")],
    )
    _, request_id = assert_rest_correlation(response, 401, caplog)
    assert request_id not in {"dup-one", "dup-two"}
    assert access_records(caplog)[-1].request_id == request_id


async def test_csrf_rate_limit_and_body_limit_errors_correlate_and_redact(client, caplog, monkeypatch):
    caplog.set_level(logging.INFO, logger="wealthtracker.access")
    await register(client)

    # CSRF error: envelope ID == header == access-log ID; query secret never logged.
    caplog.clear()
    csrf = await client.post(
        "/api/v1/assets?token=csrf-query-secret",
        json={"category": "cash", "name": "Wallet"},
        headers={"X-Request-ID": "csrf-req-1"},
    )
    csrf_body, csrf_id = assert_rest_correlation(csrf, 403, caplog)
    assert csrf_id == "csrf-req-1"
    assert csrf_body["error"]["code"] == "forbidden"
    assert access_records(caplog)[-1].path == "/api/v1/assets"
    assert "csrf-query-secret" not in caplog.text

    # Rate-limit middleware error (429) shares one ID across envelope/header/access/error log.
    caplog.clear()
    api_rate_limiter.clear_all()
    monkeypatch.setattr(main_module.settings, "api_rate_limit_max_requests", 1)
    monkeypatch.setattr(main_module.settings, "api_rate_limit_window_seconds", 60)
    first = await client.get("/api/v1/networth", headers={"X-Request-ID": "limit-first"})
    assert first.status_code == 200
    limited = await client.get(
        "/api/v1/networth?token=rate-limit-secret",
        headers={"X-Request-ID": "rate-limit-req-1"},
    )
    limited_body, limited_id = assert_rest_correlation(limited, 429, caplog)
    assert limited_id == "rate-limit-req-1"
    assert limited_body["error"]["code"] == "rate_limited"
    assert access_records(caplog)[-1].status == 429
    assert access_records(caplog)[-1].path == "/api/v1/networth"
    error_records = [
        record
        for record in caplog.records
        if "api_error" in record.getMessage()
        and "request_id=rate-limit-req-1" in record.getMessage()
    ]
    assert error_records
    assert all(record.request_id == limited_id for record in error_records)
    assert "rate-limit-secret" not in caplog.text

    # Body-limit middleware error (413) with crafted path: no newline/log injection or query
    # secret, and same request ID in envelope/header/access/error records.
    caplog.clear()
    api_rate_limiter.clear_all()
    monkeypatch.setattr(main_module.settings, "api_rate_limit_max_requests", 1000)
    oversized = b'{"pad":"' + b"x" * (65 * 1024) + b'"}'
    body_limit = await client.post(
        "/api/v1/auth/%0Astatus%3D999?token=body-limit-secret",
        content=oversized,
        headers={
            **csrf_headers(client),
            "Content-Type": "application/json",
            "X-Request-ID": "body-limit-req-1",
        },
    )
    body_limit_body, body_limit_id = assert_rest_correlation(body_limit, 413, caplog)
    assert body_limit_id == "body-limit-req-1"
    assert body_limit_body["error"]["code"] == "payload_too_large"
    latest = access_records(caplog)[-1]
    assert latest.status == 413
    assert "\n" not in latest.path and "\r" not in latest.path
    assert "body-limit-secret" not in latest.path
    assert "body-limit-secret" not in caplog.text
    assert all(
        "\n" not in record.getMessage()
        for record in caplog.records
        if record.name != "wealthtracker.access"
    )
    error_records = [
        record
        for record in caplog.records
        if "api_error" in record.getMessage()
        and "request_id=body-limit-req-1" in record.getMessage()
    ]
    assert error_records
    assert all(record.request_id == body_limit_id for record in error_records)


async def test_unhandled_500_correlates_envelope_header_access_log_and_error_hook(
    client, caplog, monkeypatch
):
    caplog.set_level(logging.INFO)
    await register(client)
    captured_hook: list[dict[str, object]] = []

    async def fake_report(
        settings, exc, *, request_id=None, method=None, path=None, status=500, transport=None
    ):
        captured_hook.append(
            {
                "error_type": type(exc).__name__,
                "request_id": request_id,
                "method": method,
                "path": path,
                "status": status,
            }
        )
        return True

    async def boom(*args, **kwargs):
        raise RuntimeError("boom with secret-db-password")

    monkeypatch.setattr("wealthtracker.security.report_unhandled_error", fake_report)
    monkeypatch.setattr(networth_service, "compute_net_worth", boom)

    response = await client.get(
        "/api/v1/networth?token=unhandled-query-secret",
        headers={"X-Request-ID": "unhandled-req-1"},
    )
    body, request_id = assert_rest_correlation(response, 500, caplog)
    assert request_id == "unhandled-req-1"
    assert body["error"]["code"] == "internal_error"
    assert body["error"]["message"] == "Internal server error"
    latest = access_records(caplog)[-1]
    assert latest.status == 500
    assert latest.path == "/api/v1/networth"
    assert captured_hook == [
        {
            "error_type": "RuntimeError",
            "request_id": "unhandled-req-1",
            "method": "GET",
            "path": "/api/v1/networth",
            "status": 500,
        }
    ]
    error_records = [
        record
        for record in caplog.records
        if "api_error" in record.getMessage()
        and "request_id=unhandled-req-1" in record.getMessage()
    ]
    assert error_records
    assert all(record.request_id == request_id for record in error_records)
    for secret in ("secret-db-password", "unhandled-query-secret"):
        assert secret not in response.text
        assert secret not in caplog.text


async def test_oauth_mcp_and_health_paths_share_header_and_access_log_id(
    client, caplog, monkeypatch
):
    caplog.set_level(logging.INFO, logger="wealthtracker.access")

    # OAuth shape preserved; header and access log share the incoming ID.
    oauth = await client.post(
        "/oauth/register",
        json={"client_name": "Bad", "redirect_uris": ["ftp://bad.example/callback"]},
        headers={"X-Request-ID": "oauth-req-1"},
    )
    assert oauth.status_code == 400
    assert set(oauth.json()) == {"error", "error_description"}
    assert assert_single_request_id_header(oauth, "oauth-req-1") == "oauth-req-1"
    assert access_records(caplog)[-1].request_id == "oauth-req-1"
    assert access_records(caplog)[-1].path == "/oauth/register"

    # OAuth consent pre-auth rate limit keeps OAuth shape and correlation.
    caplog.clear()
    monkeypatch.setattr(oauth_routes.oauth_consent_limiter, "hit", lambda *a, **k: None)
    consent = await client.get(
        "/api/v1/oauth/consent?client_id=wtc_missing&token=consent-secret",
        headers={"X-Request-ID": "consent-req-1"},
    )
    assert consent.status_code == 401
    assert set(consent.json()) == {"error", "error_description"}
    assert assert_single_request_id_header(consent, "consent-req-1") == "consent-req-1"
    assert access_records(caplog)[-1].request_id == "consent-req-1"
    assert access_records(caplog)[-1].path == "/api/v1/oauth/consent"
    assert "consent-secret" not in caplog.text

    # MCP pre-auth error keeps legacy detail shape and correlated header/access log.
    caplog.clear()
    monkeypatch.setattr(main_module.settings, "mcp_auth_token", "z" * 40)
    mcp = await client.post(
        "/mcp/", json={}, headers={"X-Request-ID": "mcp-req-1"}
    )
    assert mcp.status_code == 401
    assert mcp.json() == {"detail": "MCP authentication required"}
    assert assert_single_request_id_header(mcp, "mcp-req-1") == "mcp-req-1"
    assert access_records(caplog)[-1].request_id == "mcp-req-1"
    assert access_records(caplog)[-1].path == "/mcp/"

    # Health path with invalid incoming ID gets one generated valid ID everywhere.
    caplog.clear()
    health = await client.get("/health", headers={"X-Request-ID": "bad id"})
    assert health.status_code == 200
    health_id = assert_single_request_id_header(health)
    assert health_id != "bad id"
    assert health_id.startswith("req_")
    assert access_records(caplog)[-1].request_id == health_id
    assert access_records(caplog)[-1].path == "/health"
    assert access_records(caplog)[-1].status == 200


async def test_success_response_single_header_and_access_log(client, caplog):
    caplog.set_level(logging.INFO, logger="wealthtracker.access")
    response = await client.get("/health", headers={"X-Request-ID": "ok-req-1"})
    assert response.status_code == 200
    assert assert_single_request_id_header(response, "ok-req-1") == "ok-req-1"
    records = access_records(caplog)
    assert len(records) == 1
    assert records[0].request_id == "ok-req-1"
    assert records[0].status == 200
