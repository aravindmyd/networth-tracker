"""REST error envelope, request IDs, protocol exceptions and safe logging (issue #28)."""

from __future__ import annotations

import logging
import re

from fastapi import HTTPException

from wealthtracker.api.routes import core as core_routes
from wealthtracker.api.routes import oauth as oauth_routes
from wealthtracker.auth.rate_limit import (
    RATE_LIMIT_UNAVAILABLE_DETAIL,
    RateLimitUnavailableError,
    api_rate_limiter,
)
from wealthtracker.errors import (
    error_surface_for_path,
    sanitize_log_path,
)
from wealthtracker.main import app
from wealthtracker.request_context import MAX_REQUEST_ID_LENGTH
from wealthtracker.security import GlobalBodyLimitMiddleware
from wealthtracker.services import accounts as accounts_service
from wealthtracker.services import full_backup as full_backup_service
from wealthtracker.services import metal_rates as metal_rates_service
from wealthtracker.services import networth as networth_service
from wealthtracker.services.errors import DomainError
from wealthtracker.services.full_backup import FullBackupLimitError

PASSWORD = "WealthLedger#2026"
REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")


async def register(client, email: str = "envelope@example.com"):
    response = await client.post(
        "/api/v1/auth/register",
        json={
            "household_name": "Envelope household",
            "name": "Asha",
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


def assert_oauth_error(
    response, status_code: int, error: str, *, description: str | None = None
) -> dict:
    assert response.status_code == status_code, response.text
    assert response.headers["content-type"].startswith("application/json")
    header_id = response.headers.get("x-request-id")
    assert header_id and REQUEST_ID_RE.fullmatch(header_id)
    body = response.json()
    assert set(body) == {"error", "error_description"}, body
    assert body["error"] == error
    assert isinstance(body["error_description"], str) and body["error_description"]
    if description is not None:
        assert body["error_description"] == description
    assert "detail" not in body
    assert response.headers.get("cache-control") == "no-store"
    return body


def assert_legacy_error(response, status_code: int, message: str, *, headers: bool = True) -> dict:
    assert response.status_code == status_code, response.text
    assert response.headers["content-type"].startswith("application/json")
    header_id = response.headers.get("x-request-id")
    assert header_id and REQUEST_ID_RE.fullmatch(header_id)
    body = response.json()
    assert body == {"detail": message}
    if headers:
        assert response.headers.get("cache-control") == "no-store"
    return body


class SecretDomainError(DomainError):
    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code


def assert_safe_log_path_line(line: str) -> None:
    assert "\n" not in line and "\r" not in line
    assert "\u2028" not in line and "\u2029" not in line
    assert line.count(" status=") == 1
    assert "status=999" not in line
    assert "path=/api/v1/" in line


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

    bad_request = await client.get("/api/v1/networth?owner=Asha&view_id=1")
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
    bad_password = "tinyPw!"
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
            "password": "qzx",
        },
    )
    body = assert_rest_error(register_bad, 422, "validation_error")
    assert "qzx" not in register_bad.text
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
        response, 503, "service_unavailable", message="Internal server error"
    )
    assert body["detail"] == "Internal server error"
    assert body["error"]["details"] is None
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


def test_openapi_rest_operations_reference_typed_error_envelope():
    schema = app.openapi()
    components = schema["components"]["schemas"]
    info = components["ErrorInfoOut"]
    envelope = components["ErrorEnvelopeOut"]
    issue = components["ValidationIssueOut"]
    assert set(info["required"]) == {"code", "message", "details", "request_id"}
    assert set(info["properties"]) == {"code", "message", "details", "request_id"}
    assert set(envelope["required"]) == {"error", "detail"}
    assert set(envelope["properties"]) == {"error", "detail"}
    assert components["ErrorInfoOut"]["properties"]["request_id"]["type"] == "string"
    assert set(issue["required"]) == {"type", "loc", "msg"}
    assert set(issue["properties"]) == {"type", "loc", "msg"}
    loc_schema = issue["properties"]["loc"]
    assert loc_schema["type"] == "array"
    assert {"type": "string"} in loc_schema["items"]["anyOf"]
    assert {"type": "integer"} in loc_schema["items"]["anyOf"]
    details_schema = info["properties"]["details"]
    assert "anyOf" in details_schema, details_schema
    assert any(
        part.get("items", {}).get("$ref") == "#/components/schemas/ValidationIssueOut"
        for part in details_schema["anyOf"]
    ), details_schema
    assert any(part.get("type") == "object" for part in details_schema["anyOf"])
    assert any(part.get("type") == "null" for part in details_schema["anyOf"])

    methods = {"get", "post", "put", "patch", "delete", "head", "options"}
    rest_operations = 0
    non_rest_operations = 0
    for path, item in schema["paths"].items():
        surface = error_surface_for_path(path)
        for method, operation in item.items():
            if method not in methods:
                continue
            default = operation.get("responses", {}).get("default", {})
            schema_ref = (
                default.get("content", {})
                .get("application/json", {})
                .get("schema", {})
                .get("$ref")
            )
            if surface == "rest":
                rest_operations += 1
                assert schema_ref == "#/components/schemas/ErrorEnvelopeOut", (path, method)
            else:
                non_rest_operations += 1
                assert schema_ref != "#/components/schemas/ErrorEnvelopeOut", (path, method)
    assert rest_operations >= 100
    assert non_rest_operations >= 10
    assert (
        schema["paths"]["/api/v1/oauth/tokens"]["get"]["responses"]["default"]["content"][
            "application/json"
        ]["schema"]["$ref"]
        == "#/components/schemas/ErrorEnvelopeOut"
    )


async def test_5xx_http_exception_and_domain_errors_never_echo_secrets(
    client, monkeypatch, caplog
):
    await register(client)
    caplog.set_level(logging.WARNING)
    secret = "super-secret-exception-detail-123"
    for status_code, code in (
        (500, "internal_error"),
        (502, "bad_gateway"),
        (503, "service_unavailable"),
    ):
        def fail(*args, _status=status_code, **kwargs):
            raise HTTPException(status_code=_status, detail=secret)

        monkeypatch.setattr(core_routes, "_reject_owner_and_view", fail)
        caplog.clear()
        response = await client.get("/api/v1/networth?owner=Asha&view_id=1")
        body = assert_rest_error(
            response, status_code, code, message="Internal server error"
        )
        assert body["detail"] == "Internal server error"
        assert body["error"]["details"] is None
        assert secret not in response.text
        assert secret not in caplog.text

    for status_code, code in (
        (500, "internal_error"),
        (502, "bad_gateway"),
        (503, "service_unavailable"),
    ):
        async def fail_domain(*args, _status=status_code, **kwargs):
            raise SecretDomainError(_status, secret)

        monkeypatch.setattr(accounts_service, "list_owners", fail_domain)
        caplog.clear()
        response = await client.get("/api/v1/owners")
        body = assert_rest_error(
            response, status_code, code, message="Internal server error"
        )
        assert body["detail"] == "Internal server error"
        assert body["error"]["details"] is None
        assert secret not in response.text
        assert secret not in caplog.text
        assert any("exception=SecretDomainError" in r.getMessage() for r in caplog.records)


async def test_405_allow_header_preserved_for_rest_and_oauth(client):
    rest = await client.put("/api/v1/networth")
    body = assert_rest_error(rest, 405, "method_not_allowed", message="Method Not Allowed")
    assert body["detail"] == "Method Not Allowed"
    assert body["error"]["details"] is None
    assert "GET" in rest.headers.get("allow", "")

    oauth = await client.put("/oauth/register", json={})
    assert_oauth_error(oauth, 405, "invalid_request", description="Method Not Allowed")
    assert "POST" in oauth.headers.get("allow", "")


async def test_502_bad_gateway_is_generic_and_never_leaks_provider_error(
    client, monkeypatch, caplog
):
    await register(client)
    caplog.set_level(logging.WARNING)
    secret = "provider-api-key-secret"

    async def boom(*args, **kwargs):
        raise RuntimeError(f"upstream failed with {secret}")

    monkeypatch.setattr(metal_rates_service, "refresh_metal_rates", boom)
    response = await client.post("/api/v1/metal-rates/refresh", headers=csrf(client))
    body = assert_rest_error(response, 502, "bad_gateway", message="Internal server error")
    assert body["detail"] == "Internal server error"
    assert body["error"]["details"] is None
    assert secret not in response.text
    assert secret not in caplog.text


async def test_health_503_preserves_health_body_shape(client, monkeypatch):
    import wealthtracker.main as main_module

    async def unavailable(*args, **kwargs):
        raise RateLimitUnavailableError(RATE_LIMIT_UNAVAILABLE_DETAIL)

    monkeypatch.setattr(main_module, "ping_rate_limit_store", unavailable)
    response = await client.get("/health")
    assert response.status_code == 503
    assert response.json() == {
        "status": "unavailable",
        "app": main_module.settings.app_name,
        "environment": main_module.settings.environment,
    }
    assert response.headers["retry-after"] == "1"
    assert response.headers["cache-control"] == "no-store"
    assert REQUEST_ID_RE.fullmatch(response.headers["x-request-id"])


async def test_mcp_pre_auth_429_and_503_keep_mcp_detail_shape(client, monkeypatch):
    import wealthtracker.main as main_module

    monkeypatch.setattr(main_module.settings, "mcp_auth_token", "z" * 40)
    monkeypatch.setattr(main_module.settings, "api_rate_limit_max_requests", 1)
    monkeypatch.setattr(main_module.settings, "api_rate_limit_window_seconds", 60)
    first = await client.post("/mcp/", json={})
    assert first.status_code == 401
    limited = await client.post("/mcp/", json={})
    assert limited.status_code == 429
    assert_legacy_error(limited, 429, "Too many requests. Try again later.")
    assert limited.headers.get("retry-after")

    async def unavailable(*args, **kwargs):
        raise RateLimitUnavailableError(RATE_LIMIT_UNAVAILABLE_DETAIL)

    monkeypatch.setattr(api_rate_limiter, "hit", unavailable)
    down = await client.post("/mcp/", json={})
    assert down.status_code == 503
    assert_legacy_error(down, 503, "Internal server error")
    assert down.headers["retry-after"] == "1"


async def test_oauth_404_and_500_keep_oauth_shape_without_leaks(
    client, monkeypatch, caplog
):
    caplog.set_level(logging.WARNING)
    missing = await client.get("/oauth/does-not-exist")
    assert_oauth_error(missing, 404, "not_found", description="Not Found")

    secret = "oauth-internal-secret-500"

    async def boom(*args, **kwargs):
        raise RuntimeError(f"oauth exploded with {secret}")

    caplog.clear()
    monkeypatch.setattr(oauth_routes, "get_client", boom)
    response = await client.post(
        "/oauth/register",
        json={"client_name": "Client", "redirect_uris": ["https://client.example/cb"]},
    )
    assert_oauth_error(
        response, 500, "server_error", description="Internal server error"
    )
    assert secret not in response.text
    assert secret not in caplog.text
    assert any(
        "status=500" in record.getMessage() and "exception=RuntimeError" in record.getMessage()
        for record in caplog.records
    )


async def test_oauth_consent_is_consistently_oauth_shaped(client):
    unauth_get = await client.get("/api/v1/oauth/consent?client_id=wtc_missing")
    assert_oauth_error(
        unauth_get, 401, "unauthorized", description="Not authenticated"
    )

    consent_payload = {
        "response_type": "code",
        "client_id": "wtc_missing",
        "redirect_uri": "https://client.example/cb",
        "scope": "wealth:read",
        "code_challenge": "a" * 43,
        "code_challenge_method": "S256",
        "decision": "approve",
    }
    unauth_post = await client.post("/api/v1/oauth/consent", json=consent_payload)
    assert_oauth_error(
        unauth_post, 401, "unauthorized", description="Not authenticated"
    )
    too_big = await client.post(
        "/api/v1/oauth/consent",
        content=b"x" * (64 * 1024 + 128),
        headers={"Content-Type": "application/json"},
    )
    assert_oauth_error(too_big, 413, "invalid_request")
    assert "too large" in too_big.json()["error_description"]

    await register(client)
    headers = csrf(client)
    no_csrf = await client.post("/api/v1/oauth/consent", json=consent_payload)
    assert_oauth_error(
        no_csrf, 403, "invalid_request", description="CSRF token missing or invalid"
    )
    evil_origin = await client.post(
        "/api/v1/oauth/consent",
        json=consent_payload,
        headers={**headers, "Origin": "https://evil.example"},
    )
    assert_oauth_error(
        evil_origin, 403, "invalid_request", description="Origin not allowed"
    )

    secret = "consent-validation-secret-value"
    bad_payload = await client.post(
        "/api/v1/oauth/consent",
        json={"client_id": 123, "decision": secret},
        headers=headers,
    )
    assert_oauth_error(
        bad_payload,
        422,
        "invalid_request",
        description="Request validation failed",
    )
    assert secret not in bad_payload.text

    unknown_post = await client.post(
        "/api/v1/oauth/consent", json=consent_payload, headers=headers
    )
    assert_oauth_error(
        unknown_post, 400, "invalid_request", description="Unknown OAuth client"
    )
    unknown_get = await client.get(
        "/api/v1/oauth/consent",
        params={
            "response_type": "code",
            "client_id": "wtc_missing",
            "redirect_uri": "https://client.example/cb",
            "scope": "wealth:read",
            "code_challenge": "a" * 43,
            "code_challenge_method": "S256",
        },
    )
    assert_oauth_error(
        unknown_get, 400, "invalid_request", description="Unknown OAuth client"
    )

    async def boom(*args, **kwargs):
        raise RuntimeError(f"consent internal error {secret}")

    original = oauth_routes.validate_authorization_request
    oauth_routes.validate_authorization_request = boom
    try:
        failed = await client.get(
            "/api/v1/oauth/consent",
            params={"client_id": "x", "redirect_uri": "https://client.example/cb"},
        )
    finally:
        oauth_routes.validate_authorization_request = original
    assert_oauth_error(
        failed, 500, "server_error", description="Internal server error"
    )
    assert secret not in failed.text


async def test_oauth_consent_pre_auth_rate_limit_and_outage_shapes(client, monkeypatch):
    import wealthtracker.main as main_module

    monkeypatch.setattr(main_module.settings, "api_rate_limit_max_requests", 1)
    monkeypatch.setattr(main_module.settings, "api_rate_limit_window_seconds", 60)
    first = await client.get("/api/v1/networth")
    assert first.status_code == 401
    limited = await client.post("/api/v1/oauth/consent", json={})
    assert_oauth_error(
        limited,
        429,
        "temporarily_unavailable",
        description="Too many requests. Try again later.",
    )
    assert limited.headers.get("retry-after")

    async def unavailable(*args, **kwargs):
        raise RateLimitUnavailableError(RATE_LIMIT_UNAVAILABLE_DETAIL)

    monkeypatch.setattr(api_rate_limiter, "hit", unavailable)
    down = await client.post("/api/v1/oauth/consent", json={})
    assert_oauth_error(
        down, 503, "temporarily_unavailable", description="Internal server error"
    )
    assert down.headers["retry-after"] == "1"


async def test_oauth_consent_route_rate_limiter_shapes(client, monkeypatch):
    await register(client)
    headers = csrf(client)
    payload = {
        "response_type": "code",
        "client_id": "wtc_missing",
        "redirect_uri": "https://client.example/cb",
        "scope": "wealth:read",
        "code_challenge": "a" * 43,
        "code_challenge_method": "S256",
        "decision": "approve",
    }
    monkeypatch.setattr(oauth_routes.settings, "oauth_consent_max_requests", 1)
    first = await client.post("/api/v1/oauth/consent", json=payload, headers=headers)
    assert_oauth_error(
        first, 400, "invalid_request", description="Unknown OAuth client"
    )
    limited = await client.post("/api/v1/oauth/consent", json=payload, headers=headers)
    assert_oauth_error(
        limited,
        429,
        "temporarily_unavailable",
        description="Too many requests. Try again later.",
    )
    assert limited.headers.get("retry-after")

    async def unavailable(*args, **kwargs):
        raise RateLimitUnavailableError(RATE_LIMIT_UNAVAILABLE_DETAIL)

    monkeypatch.setattr(oauth_routes.oauth_consent_limiter, "hit", unavailable)
    down = await client.post("/api/v1/oauth/consent", json=payload, headers=headers)
    assert_oauth_error(
        down, 503, "temporarily_unavailable", description="Internal server error"
    )
    assert down.headers["retry-after"] == "1"


async def test_handler_and_csrf_logs_sanitize_injected_paths(client, caplog):
    caplog.set_level(logging.WARNING)
    crafted = "/api/v1/%0Astatus%3D999%20fake%E2%80%A8evil"
    missing = await client.get(crafted)
    assert missing.status_code == 404
    logs = [record.getMessage() for record in caplog.records if "api_error" in record.getMessage()]
    line = next(message for message in logs if "status=404" in message)
    assert_safe_log_path_line(line)

    await register(client)
    caplog.clear()
    blocked = await client.post(crafted, content=b"{}", headers={"Content-Type": "application/json"})
    assert blocked.status_code == 403
    logs = [record.getMessage() for record in caplog.records if "api_error" in record.getMessage()]
    line = next(message for message in logs if "status=403" in message)
    assert_safe_log_path_line(line)


async def test_rate_limit_and_body_limit_logs_sanitize_injected_paths(
    client, monkeypatch, caplog
):
    import wealthtracker.main as main_module

    caplog.set_level(logging.WARNING)
    crafted_decoded = "/api/v1/\nstatus=999 fake\u2028evil"
    assert len(sanitize_log_path("/api/v1/" + "a" * 1000)) <= 256
    assert sanitize_log_path(crafted_decoded).endswith("evil")
    assert "%0A" in sanitize_log_path(crafted_decoded)
    assert "%E2%80%A8" in sanitize_log_path(crafted_decoded)

    api_rate_limiter.clear_all()
    monkeypatch.setattr(main_module.settings, "api_rate_limit_max_requests", 1)
    monkeypatch.setattr(main_module.settings, "api_rate_limit_window_seconds", 60)
    first = await client.get("/api/v1/networth")
    assert first.status_code == 401
    caplog.clear()
    limited = await client.get("/api/v1/%0Astatus%3D999%20fake%E2%80%A8evil")
    assert limited.status_code == 429
    logs = [record.getMessage() for record in caplog.records if "api_error" in record.getMessage()]
    line = next(message for message in logs if "status=429" in message)
    assert_safe_log_path_line(line)

    async def downstream(scope, receive, send):
        raise AssertionError("oversized body should be rejected before downstream")

    middleware = GlobalBodyLimitMiddleware(downstream, max_bytes=10)
    sent = []

    async def receive():
        raise AssertionError("declared oversized body must not be read")

    async def send(message):
        sent.append(message)

    caplog.clear()
    await middleware(
        {
            "type": "http",
            "method": "POST",
            "path": crafted_decoded,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", b"100"),
            ],
        },
        receive,
        send,
    )
    assert sent[0]["status"] == 413
    body = sent[1]["body"]
    assert b'"payload_too_large"' in body
    logs = [record.getMessage() for record in caplog.records if "api_error" in record.getMessage()]
    line = next(message for message in logs if "status=413" in message)
    assert_safe_log_path_line(line)
