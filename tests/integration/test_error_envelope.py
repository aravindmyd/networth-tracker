"""REST error envelope, request IDs, protocol exceptions and safe logging (issue #28)."""

from __future__ import annotations

import logging
import re

from wealthtracker.auth.rate_limit import (
    RATE_LIMIT_UNAVAILABLE_DETAIL,
    RateLimitUnavailableError,
    api_rate_limiter,
)
from wealthtracker.main import app
from wealthtracker.request_context import MAX_REQUEST_ID_LENGTH
from wealthtracker.services import full_backup as full_backup_service
from wealthtracker.services import networth as networth_service
from wealthtracker.services.full_backup import FullBackupLimitError

PASSWORD = "WealthLedger#2026"
REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")


async def register(client, email: str = "envelope@example.com"):
    response = await client.post(
        "/api/v1/auth/register",
        json={
            "household_name": "Envelope household",
            "name": "Aravindh",
            "email": email,
            "password": PASSWORD,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def csrf(client) -> dict[str, str]:
    token = client.cookies.get("wt_csrf")
    assert token
    return {"X-CSRF-Token": token}


def assert_rest_error(
    response, status_code: int, code: str, *, message: str | None = None
) -> dict:
    assert response.status_code == status_code, response.text
    assert response.headers["content-type"].startswith("application/json")
    header_id = response.headers.get("x-request-id")
    assert header_id and REQUEST_ID_RE.fullmatch(header_id)
    assert len(header_id) <= MAX_REQUEST_ID_LENGTH
    body = response.json()
    assert set(body) == {"error", "detail"}, body
    error = body["error"]
    assert set(error) == {"code", "message", "details", "request_id"}, error
    assert error["code"] == code
    assert isinstance(error["message"], str) and error["message"]
    assert "details" in error
    assert error["request_id"] == header_id
    assert "detail" in body
    if message is not None:
        assert error["message"] == message
    return body


async def test_401_unauthorized_envelope_and_request_id(client):
    response = await client.get("/api/v1/networth")
    body = assert_rest_error(response, 401, "unauthorized", message="Not authenticated")
    assert body["detail"] == "Not authenticated"
    assert body["error"]["details"] is None


async def test_400_domain_vs_bad_request_and_404_not_found(client):
    await register(client)
    headers = csrf(client)

    domain = await client.post("/api/v1/owners", json={"name": "   "}, headers=headers)
    body = assert_rest_error(domain, 400, "domain_error", message="owner name is required")
    assert body["detail"] == "owner name is required"

    bad_request = await client.get("/api/v1/networth?owner=Aravindh&view_id=1")
    assert_rest_error(bad_request, 400, "bad_request", message="use either owner or view_id, not both")

    missing = await client.get("/api/v1/assets/999999")
    assert_rest_error(missing, 404, "not_found", message="asset not found")


async def test_403_csrf_origin_and_scope_envelopes(client):
    await register(client)
    payload = {"category": "cash", "name": "Wallet"}

    missing_csrf = await client.post("/api/v1/assets", json=payload)
    assert_rest_error(missing_csrf, 403, "forbidden", message="CSRF token missing or invalid")

    evil_origin = await client.post(
        "/api/v1/assets",
        json=payload,
        headers={**csrf(client), "Origin": "https://evil.example"},
    )
    assert_rest_error(evil_origin, 403, "forbidden", message="Origin not allowed")

    token_response = await client.post(
        "/api/v1/agent-tokens",
        json={"name": "Read only", "scopes": ["wealth:read"]},
        headers=csrf(client),
    )
    assert token_response.status_code == 200, token_response.text
    token = token_response.json()["token"]
    forbidden_scope = await client.post(
        "/api/v1/assets",
        json=payload,
        headers={"Authorization": f"Bearer {token}"},
    )
    body = assert_rest_error(forbidden_scope, 403, "forbidden")
    assert "wealth:write" in body["error"]["message"]
    assert 'error="insufficient_scope"' in forbidden_scope.headers["www-authenticate"]


async def test_409_conflict_envelope(client):
    await register(client)
    duplicate = await client.post(
        "/api/v1/auth/register",
        json={
            "household_name": "Second",
            "name": "Someone",
            "email": "second@example.com",
            "password": PASSWORD,
        },
    )
    body = assert_rest_error(duplicate, 409, "conflict", message="Registration is closed")
    assert body["detail"] == "Registration is closed"


async def test_422_validation_envelope_details_never_echo_secrets(client):
    reset_token = "reset-secret-token-value-123"
    bad_password = "tinyPw!1"
    response = await client.post(
        "/api/v1/auth/password-reset/confirm",
        json={"token": reset_token, "new_password": bad_password},
    )
    body = assert_rest_error(response, 422, "validation_error")
    details = body["error"]["details"]
    assert isinstance(details, list) and details
    assert body["detail"] == details
    for issue in details:
        assert set(issue) <= {"type", "loc", "msg"}
        assert "input" not in issue and "ctx" not in issue
    assert any(issue["loc"] == ["body", "new_password"] for issue in details)
    assert reset_token not in response.text
    assert bad_password not in response.text

    register_bad = await client.post(
        "/api/v1/auth/register",
        json={
            "household_name": "Secret house",
            "name": "Name",
            "email": "secret@example.com",
            "password": "shortSecret",
        },
    )
    body = assert_rest_error(register_bad, 422, "validation_error")
    assert "shortSecret" not in register_bad.text
    assert any(issue["loc"] == ["body", "password"] for issue in body["error"]["details"])


async def test_413_body_limit_and_upload_errors_envelope(client, monkeypatch):
    oversized = b'{"pad":"' + b"x" * (65 * 1024) + b'"}'
    body_limit = await client.post(
        "/api/v1/auth/login",
        content=oversized,
        headers={"Content-Type": "application/json"},
    )
    body = assert_rest_error(body_limit, 413, "payload_too_large", message="Request body too large")
    assert body["detail"] == "Request body too large"

    await register(client)
    headers = csrf(client)
    asset = await client.post(
        "/api/v1/assets",
        json={"category": "cash", "name": "Upload asset"},
        headers=headers,
    )
    assert asset.status_code == 200, asset.text
    asset_id = asset.json()["id"]
    # Upload errors inherit DomainError with status_code 413/415 -> mapped codes.
    monkeypatch.setenv("WT_UPLOAD_MAX_IMAGE_BYTES", "1024")
    too_large = await client.post(
        f"/api/v1/assets/{asset_id}/images",
        files={"file": ("too-big.png", b"\x89PNG\r\n\x1a\n" + b"x" * 2048, "image/png")},
        headers=headers,
    )
    assert_rest_error(too_large, 413, "payload_too_large")
    bad_type = await client.post(
        f"/api/v1/assets/{asset_id}/images",
        files={"file": ("nope.svg", b"<svg></svg>", "image/svg+xml")},
        headers=headers,
    )
    assert_rest_error(bad_type, 415, "unsupported_media_type")

    # FullBackupError subclasses DomainError with status_code mapping (413).
    async def fail_preflight(*args, **kwargs):
        raise FullBackupLimitError("too many files")

    original = full_backup_service.preflight_full_backup
    full_backup_service.preflight_full_backup = fail_preflight
    try:
        full_backup = await client.get("/api/v1/backup/full/status")
    finally:
        full_backup_service.preflight_full_backup = original
    assert_rest_error(full_backup, 413, "payload_too_large", message="too many files")


async def test_415_unsupported_media_type_envelope(client):
    await register(client)
    response = await client.post(
        "/api/v1/import/assets.csv?dry_run=true",
        content=b"name\nWallet\n",
        headers={**csrf(client), "Content-Type": "application/json"},
    )
    body = assert_rest_error(response, 415, "unsupported_media_type")
    assert "text/csv" in body["detail"]


async def test_429_rate_limit_envelope_and_retry_after(client):
    await register(client)
    for _ in range(5):
        failed = await client.post(
            "/api/v1/auth/login",
            json={"email": "envelope@example.com", "password": "WrongPassword#1"},
        )
        assert_rest_error(failed, 401, "unauthorized", message="Invalid email or password")
    blocked = await client.post(
        "/api/v1/auth/login",
        json={"email": "envelope@example.com", "password": PASSWORD},
    )
    body = assert_rest_error(blocked, 429, "rate_limited")
    assert body["detail"] == body["error"]["message"]
    assert ("Too many" in body["error"]["message"])
    assert blocked.headers.get("retry-after")


async def test_503_rate_limit_outage_envelope_and_health_shape(client, monkeypatch):
    async def unavailable(*args, **kwargs):
        raise RateLimitUnavailableError(RATE_LIMIT_UNAVAILABLE_DETAIL)

    monkeypatch.setattr(api_rate_limiter, "hit", unavailable)
    response = await client.get("/api/v1/networth")
    body = assert_rest_error(
        response, 503, "service_unavailable", message=RATE_LIMIT_UNAVAILABLE_DETAIL
    )
    assert body["detail"] == RATE_LIMIT_UNAVAILABLE_DETAIL
    assert response.headers["retry-after"] == "1"

    health = await client.get("/health")
    assert health.status_code == 200
    health_body = health.json()
    assert health_body["status"] == "ok"
    assert "error" not in health_body
    assert REQUEST_ID_RE.fullmatch(health.headers["x-request-id"])


async def test_500_unhandled_is_generic_no_secret_leak_and_logged(client, monkeypatch, caplog):
    await register(client)
    secret = "hunter2-db-password"

    async def boom(*args, **kwargs):
        raise RuntimeError(f"internal failure with {secret}")

    monkeypatch.setattr(networth_service, "compute_net_worth", boom)
    caplog.set_level(logging.WARNING)
    response = await client.get("/api/v1/networth?token=query-secret-token")
    body = assert_rest_error(response, 500, "internal_error", message="Internal server error")
    assert body["detail"] == "Internal server error"
    request_id = body["error"]["request_id"]
    assert request_id == response.headers["x-request-id"]
    assert secret not in response.text
    assert "query-secret-token" not in response.text
    assert "Traceback" not in response.text
    assert "RuntimeError" not in response.text
    log_line = next(
        record.getMessage()
        for record in caplog.records
        if "api_error" in record.getMessage()
    )
    assert f"request_id={request_id}" in log_line
    assert "status=500" in log_line
    assert "code=internal_error" in log_line
    assert "path=/api/v1/networth" in log_line
    assert "exception=RuntimeError" in log_line
    assert "query-secret-token" not in caplog.text
    assert secret not in caplog.text
    assert any(
        getattr(record, "request_id", None) == request_id for record in caplog.records
    )


async def test_request_id_generation_propagation_and_sanitization(client):
    await register(client)
    first = await client.get("/api/v1/networth")
    generated = first.headers["x-request-id"]
    assert generated.startswith("req_")
    assert REQUEST_ID_RE.fullmatch(generated)

    incoming = "trace-ABC_123.45:6"
    second = await client.get("/api/v1/networth", headers={"X-Request-ID": incoming})
    assert second.headers["x-request-id"] == incoming

    error = await client.get("/api/v1/assets/999999", headers={"X-Request-ID": incoming})
    body = assert_rest_error(error, 404, "not_found")
    assert body["error"]["request_id"] == incoming
    assert error.headers["x-request-id"] == incoming

    invalid_values: list[str | bytes] = [
        "bad id",
        "bad/id",
        "x" * 129,
        "tökén".encode("latin-1"),
        b"bad\tid",
    ]
    for invalid in invalid_values:
        response = await client.get("/api/v1/networth", headers={"X-Request-ID": invalid})
        invalid_text = invalid.decode("latin-1") if isinstance(invalid, bytes) else invalid
        assert response.status_code == 200
        assert response.headers["x-request-id"] != invalid_text
        assert REQUEST_ID_RE.fullmatch(response.headers["x-request-id"])

    duplicate = await client.get(
        "/api/v1/networth",
        headers=[("X-Request-ID", "dup-one"), ("X-Request-ID", "dup-two")],
    )
    assert duplicate.status_code == 200
    assert duplicate.headers["x-request-id"] not in {"dup-one", "dup-two"}
    assert REQUEST_ID_RE.fullmatch(duplicate.headers["x-request-id"])


async def test_protocol_specific_shapes_not_wrapped_and_request_id_present(client, monkeypatch):
    # Health is unchanged apart from the request ID header.
    health = await client.get("/health")
    assert health.status_code == 200
    assert set(health.json()) == {"status", "app", "environment"}
    assert REQUEST_ID_RE.fullmatch(health.headers["x-request-id"])

    # OAuth errors keep the RFC-style {error, error_description} shape.
    oauth = await client.post(
        "/oauth/register",
        json={"client_name": "Bad", "redirect_uris": ["ftp://bad.example/callback"]},
    )
    assert oauth.status_code == 400
    oauth_body = oauth.json()
    assert set(oauth_body) == {"error", "error_description"}
    assert isinstance(oauth_body["error"], str)
    assert REQUEST_ID_RE.fullmatch(oauth.headers["x-request-id"])

    # OAuth body cap preserves the OAuth shape on the /api/v1 consent flow too.
    consent_413 = await client.post(
        "/api/v1/oauth/consent",
        content=b"x" * (64 * 1024 + 128),
        headers={"Content-Type": "application/json"},
    )
    assert consent_413.status_code == 413
    consent_body = consent_413.json()
    assert consent_body["error"] == "invalid_request"
    assert "too large" in consent_body["error_description"]
    assert REQUEST_ID_RE.fullmatch(consent_413.headers["x-request-id"])

    # MCP auth errors keep the MCP/WWW-Authenticate contract, not the REST envelope.
    import wealthtracker.main as main_module

    monkeypatch.setattr(main_module.settings, "mcp_auth_token", "z" * 40)
    mcp = await client.post("/mcp/", json={})
    assert mcp.status_code == 401
    assert mcp.json() == {"detail": "MCP authentication required"}
    assert 'error="invalid_token"' not in mcp.headers["www-authenticate"]
    assert "resource_metadata=" in mcp.headers["www-authenticate"]
    assert REQUEST_ID_RE.fullmatch(mcp.headers["x-request-id"])

    # CSV export success stays CSV (not JSON) and still carries request ID.
    await register(client)
    export = await client.get("/api/v1/export/assets.csv")
    assert export.status_code == 200, export.text
    assert export.headers["content-type"].startswith("text/csv")
    assert not export.text.lstrip().startswith("{")
    assert REQUEST_ID_RE.fullmatch(export.headers["x-request-id"])

    # HTML docs stay HTML rather than being wrapped in JSON.
    docs = await client.get("/docs")
    assert docs.status_code == 200
    assert "text/html" in docs.headers["content-type"]
    assert REQUEST_ID_RE.fullmatch(docs.headers["x-request-id"])


def test_openapi_includes_error_envelope_schemas():
    schema = app.openapi()
    components = schema["components"]["schemas"]
    info = components["ErrorInfoOut"]
    envelope = components["ErrorEnvelopeOut"]
    assert set(info["required"]) == {"code", "message", "details", "request_id"}
    assert set(info["properties"]) == {"code", "message", "details", "request_id"}
    assert set(envelope["required"]) == {"error", "detail"}
    assert set(envelope["properties"]) == {"error", "detail"}
    assert components["ErrorInfoOut"]["properties"]["request_id"]["type"] == "string"
