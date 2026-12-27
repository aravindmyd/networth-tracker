"""Observability unit tests: request ids, structured logs, error tracking and alert hooks."""

from __future__ import annotations

import io
import json
import logging

import httpx
import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from wealthtracker.config import Settings
from wealthtracker.observability import (
    AccessLogRedactionFilter,
    JsonLogFormatter,
    KeyValueFormatter,
    RequestIdLogFilter,
    RequestObservabilityMiddleware,
    build_alert_payload,
    build_error_report,
    configure_logging,
    get_request_id,
    redact_sensitive_query_params,
    report_unhandled_error,
    request_id_context,
    reset_request_id,
    resolve_request_id,
    send_alert,
    send_error_report,
    set_request_id,
    validate_request_id,
)


@pytest.mark.parametrize(
    "value",
    ["abc-123", "a" * 128, "req:1.2_3", "  trimmed-id  ", "A_b-c.d:9"],
)
def test_validate_request_id_accepts_safe_values(value: str) -> None:
    expected = value.strip()
    assert validate_request_id(value) == expected


@pytest.mark.parametrize(
    "value",
    [
        None,
        "",
        "   ",
        "a" * 129,
        "bad id",
        "line\nbreak",
        "semi;colon",
        "comma,value",
        "slash/value",
        "quote\"value",
        "unicode-\u00e9",
    ],
)
def test_validate_request_id_rejects_unsafe_values(value: object) -> None:
    assert validate_request_id(value) is None  # type: ignore[arg-type]


def test_resolve_request_id_keeps_valid_or_generates_shared_format() -> None:
    assert resolve_request_id("req-123") == "req-123"
    generated = resolve_request_id("bad id")
    assert generated.startswith("req_")
    assert generated != "bad id"
    assert validate_request_id(generated) == generated
    assert resolve_request_id(None) != resolve_request_id(None)


def test_request_id_contextvar_and_log_filter() -> None:
    assert get_request_id() is None
    token = set_request_id("ctx-request")
    try:
        assert get_request_id() == "ctx-request"
        record = logging.LogRecord("test", logging.INFO, __file__, 1, "hello", (), None)
        assert RequestIdLogFilter().filter(record) is True
        assert record.request_id == "ctx-request"
    finally:
        reset_request_id(token)
    assert get_request_id() is None
    outside = logging.LogRecord("test", logging.INFO, __file__, 1, "hello", (), None)
    RequestIdLogFilter().filter(outside)
    assert outside.request_id == "-"


async def test_request_id_context_manager() -> None:
    async with request_id_context("async-req"):
        assert get_request_id() == "async-req"
    assert get_request_id() is None


def test_query_redaction_still_handles_encoded_and_duplicate_keys() -> None:
    assert (
        redact_sensitive_query_params("/reset-password?token=secret&page=2")
        == "/reset-password?token=[REDACTED]&page=2"
    )
    assert (
        redact_sensitive_query_params("/oauth/authorize?%74oken=secret&state=s")
        == "/oauth/authorize?%74oken=[REDACTED]&state=[REDACTED]"
    )
    record = logging.LogRecord(
        "test", logging.INFO, __file__, 1, "GET /reset?token=%s", ("secret-token",), None
    )
    assert AccessLogRedactionFilter().filter(record) is True
    assert "secret-token" not in record.getMessage()
    assert "[REDACTED]" in record.getMessage()


def test_json_and_key_value_formatters_include_safe_structured_fields() -> None:
    record = logging.LogRecord(
        "wealthtracker.access", logging.INFO, __file__, 1, "HTTP request completed", (), None
    )
    record.request_id = "req-1"
    record.event = "http_request"
    record.method = "GET"
    record.path = "/ready"
    record.status = 200
    record.duration_ms = 1.25
    record.authorization = "Bearer should-not-be-logged"

    payload = json.loads(JsonLogFormatter().format(record))
    assert payload["level"] == "INFO"
    assert payload["logger"] == "wealthtracker.access"
    assert payload["message"] == "HTTP request completed"
    assert payload["request_id"] == "req-1"
    assert payload["event"] == "http_request"
    assert payload["method"] == "GET"
    assert payload["path"] == "/ready"
    assert payload["status"] == 200
    assert payload["duration_ms"] == 1.25
    assert "authorization" not in payload
    assert "should-not-be-logged" not in json.dumps(payload)

    line = KeyValueFormatter().format(record)
    assert "level=INFO" in line
    assert "request_id=req-1" in line
    assert "event=http_request" in line
    assert "path=/ready" in line
    assert 'msg="HTTP request completed"' in line
    assert "should-not-be-logged" not in line


def test_configure_logging_is_idempotent_and_switches_format(capsys) -> None:
    root = logging.getLogger()
    old_handlers = list(root.handlers)
    old_level = root.level
    tracked_loggers = [
        logging.getLogger(name)
        for name in ("uvicorn", "uvicorn.error", "uvicorn.access", "httpx", "httpx2")
    ]
    old_states = [
        (logger, logger.level, logger.propagate, logger.disabled, list(logger.handlers))
        for logger in tracked_loggers
    ]
    try:
        configure_logging(Settings(_env_file=None, log_format="json", log_level="debug"))
        configure_logging(Settings(_env_file=None, log_format="json", log_level="DEBUG"))
        tagged = [h for h in root.handlers if getattr(h, "_wealthtracker_observability", False)]
        assert len(tagged) == 1
        assert isinstance(tagged[0].formatter, JsonLogFormatter)
        assert root.level == logging.DEBUG
        assert logging.getLogger("uvicorn.access").disabled is True
        assert logging.getLogger("httpx").level == logging.WARNING
        assert logging.getLogger("httpx2").level == logging.WARNING
        stream = io.StringIO()
        tagged[0].setStream(stream)
        logging.getLogger("wealthtracker.unit.obs").info(
            "json event", extra={"event": "unit", "status": 7}
        )
        parsed = json.loads(stream.getvalue().strip().splitlines()[-1])
        assert parsed["message"] == "json event"
        assert parsed["event"] == "unit"
        assert parsed["status"] == 7
        assert parsed["request_id"] == "-"

        configure_logging(Settings(_env_file=None, log_format="text", log_level="INFO"))
        tagged = [h for h in root.handlers if getattr(h, "_wealthtracker_observability", False)]
        assert len(tagged) == 1
        assert isinstance(tagged[0].formatter, KeyValueFormatter)
        assert root.level == logging.INFO
        stream = io.StringIO()
        tagged[0].setStream(stream)
        logging.getLogger("wealthtracker.unit.obs").info("text event")
        out = stream.getvalue().strip().splitlines()[-1]
        assert "msg=\"text event\"" in out
        assert "level=INFO" in out
    finally:
        for handler in list(root.handlers):
            root.removeHandler(handler)
        for handler in old_handlers:
            root.addHandler(handler)
        root.setLevel(old_level)
        for logger, level, propagate, disabled, handlers in old_states:
            logger.setLevel(level)
            logger.propagate = propagate
            logger.disabled = disabled
            for handler in list(logger.handlers):
                logger.removeHandler(handler)
            for handler in handlers:
                logger.addHandler(handler)


def test_request_observability_middleware_propagates_and_logs_safely(caplog) -> None:
    application = FastAPI()
    application.add_middleware(RequestObservabilityMiddleware)

    @application.get("/ping")
    async def ping(request: Request) -> dict[str, object]:
        return {"request_id": get_request_id(), "state": request.state.request_id}

    caplog.set_level(logging.INFO, logger="wealthtracker.access")
    with TestClient(application) as client:
        first = client.get("/ping", headers={"X-Request-ID": "client-req-1"})
        assert first.status_code == 200
        assert first.headers["x-request-id"] == "client-req-1"
        assert first.json() == {"request_id": "client-req-1", "state": "client-req-1"}

        generated = client.get("/ping?token=query-secret")
        assert generated.status_code == 200
        generated_id = generated.headers["x-request-id"]
        assert generated_id.startswith("req_")
        assert generated.json()["request_id"] == generated_id

        invalid = client.get("/ping", headers={"X-Request-ID": "bad id"})
        assert invalid.headers["x-request-id"] not in {"bad id", ""}
        assert validate_request_id(invalid.headers["x-request-id"]) is not None

    assert get_request_id() is None
    access_records = [r for r in caplog.records if r.name == "wealthtracker.access"]
    assert len(access_records) == 3
    record = access_records[0]
    assert record.event == "http_request"
    assert record.method == "GET"
    assert record.path == "/ping"
    assert record.status == 200
    assert record.duration_ms >= 0
    assert record.request_id == "client-req-1"
    assert "query-secret" not in caplog.text
    assert "token=" not in caplog.text


def test_build_error_report_is_safe_and_masks_queries() -> None:
    settings = Settings(_env_file=None, app_name="Ops App", environment="production")
    report = build_error_report(
        settings,
        error_type="ValueError",
        request_id="req-9",
        method="POST",
        path="/api/v1/auth/login?token=secret",
        status=500,
    )
    assert report["event"] == "unhandled_error"
    assert report["request_id"] == "req-9"
    assert report["method"] == "POST"
    assert report["path"] == "/api/v1/auth/login"
    assert report["error_type"] == "ValueError"
    assert "secret" not in json.dumps(report)


async def test_error_tracking_unconfigured_makes_no_http_call() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("HTTP must not be called when error tracking is unconfigured")

    settings = Settings(_env_file=None)
    assert settings.error_tracking_configured is False
    assert (
        await send_error_report(
            settings, error_type="RuntimeError", transport=httpx.MockTransport(handler)
        )
        is False
    )


async def test_error_tracking_webhook_payload_and_timeout_no_secrets() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(202, json={"ok": True})

    settings = Settings(
        _env_file=None,
        error_tracking_webhook_url="https://hooks.example.test/secret-hook-token",
        error_tracking_timeout_seconds=0.5,
    )
    exc = RuntimeError("password=hunter2 body secret")
    ok = await report_unhandled_error(
        settings,
        exc,
        request_id="req-hook",
        method="POST",
        path="/api/v1/auth/login?token=query-secret",
        status=500,
        transport=httpx.MockTransport(handler),
    )
    assert ok is True
    assert len(requests) == 1
    request = requests[0]
    assert request.method == "POST"
    assert str(request.url) == "https://hooks.example.test/secret-hook-token"
    payload = json.loads(request.content)
    assert payload["event"] == "unhandled_error"
    assert payload["request_id"] == "req-hook"
    assert payload["method"] == "POST"
    assert payload["path"] == "/api/v1/auth/login"
    assert payload["error_type"] == "RuntimeError"
    body = request.content.decode()
    for secret in ("hunter2", "query-secret", "secret-hook-token", "password"):
        assert secret not in body
    assert "hunter2" not in repr(settings)
    assert "secret-hook-token" not in repr(settings)
    assert "secret-hook-token" not in str(settings.model_dump())


async def test_error_tracking_sentry_dsn_target_and_failure_is_swallowed(caplog) -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"id": "event"})

    dsn = "https://public-key:private-key@sentry.example.test:8443/42"
    settings = Settings(_env_file=None, error_tracking_dsn=dsn)
    assert settings.error_tracking_configured is True
    assert "public-key" not in repr(settings)
    assert "private-key" not in repr(settings)
    assert "public-key" not in str(settings.model_dump())
    ok = await report_unhandled_error(
        settings,
        ValueError("secret exception message"),
        request_id="req-sentry",
        method="GET",
        path="/api/v1/networth?access_token=query-secret",
        transport=httpx.MockTransport(handler),
    )
    assert ok is True
    assert len(requests) == 1
    request = requests[0]
    assert str(request.url) == "https://sentry.example.test:8443/api/42/store/"
    auth = request.headers["x-sentry-auth"]
    assert auth.startswith("Sentry ")
    assert "sentry_key=public-key" in auth
    assert "sentry_secret=private-key" in auth
    event = json.loads(request.content)
    assert len(event["event_id"]) == 32
    assert event["tags"]["request_id"] == "req-sentry"
    assert event["exception"]["values"][0]["type"] == "ValueError"
    assert event["request"]["url"] == "/api/v1/networth"
    body = request.content.decode()
    assert "secret exception message" not in body
    assert "query-secret" not in body

    def failing(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("cannot reach sentry secret-host", request=request)

    caplog.set_level(logging.WARNING)
    failed = await send_error_report(
        settings,
        error_type="RuntimeError",
        request_id="req-fail",
        path="/boom",
        transport=httpx.MockTransport(failing),
    )
    assert failed is False
    assert "Error tracking delivery failed (ConnectError)" in caplog.text
    for secret in ("public-key", "private-key", "sentry.example.test", "secret-host"):
        assert secret not in caplog.text


async def test_error_tracking_both_targets_and_rejection_returns_false() -> None:
    urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        urls.append(str(request.url))
        return httpx.Response(500 if "sentry" in str(request.url) else 204)

    settings = Settings(
        _env_file=None,
        error_tracking_dsn="https://key@sentry.example.test/7",
        error_tracking_webhook_url="https://hooks.example.test/errors",
    )
    ok = await send_error_report(
        settings, error_type="KeyError", request_id="r1", transport=httpx.MockTransport(handler)
    )
    assert ok is True
    assert urls == [
        "https://sentry.example.test/api/7/store/",
        "https://hooks.example.test/errors",
    ]


def test_build_alert_payload_allows_only_safe_details() -> None:
    settings = Settings(_env_file=None, app_name="Ops App")
    payload = build_alert_payload(
        settings,
        source="scheduler",
        event="job_failed",
        summary="Scheduled job send_reminders failed",
        details={"job": "send_reminders", "error_type": "RuntimeError", "password": "secret"},
    )
    assert payload["event"] == "wealthtracker.alert"
    assert payload["source"] == "scheduler"
    assert payload["alert"] == "job_failed"
    assert payload["details"] == {"job": "send_reminders", "error_type": "RuntimeError"}
    assert "secret" not in json.dumps(payload)


async def test_send_alert_unconfigured_and_delivery_safety(caplog) -> None:
    def never_called(request: httpx.Request) -> httpx.Response:
        raise AssertionError("HTTP must not be called when alerts are unconfigured")

    unconfigured = Settings(_env_file=None)
    assert unconfigured.alert_webhook_configured is False
    assert await send_alert(
        unconfigured,
        source="scheduler",
        event="job_failed",
        summary="x",
        transport=httpx.MockTransport(never_called),
    ) is False

    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(200, json={"ok": True})

    settings = Settings(
        _env_file=None,
        alert_webhook_url="https://hooks.example.test/alert-secret-token",
        alert_webhook_timeout_seconds=0.5,
    )
    ok = await send_alert(
        settings,
        source="scheduler",
        event="job_failed",
        summary="Scheduled job daily_metal_rate_refresh failed",
        details={"job": "daily_metal_rate_refresh", "error_type": "ConnectionError"},
        transport=httpx.MockTransport(handler),
    )
    assert ok is True
    assert len(captured) == 1
    payload = json.loads(captured[0].content)
    assert payload["details"] == {
        "job": "daily_metal_rate_refresh",
        "error_type": "ConnectionError",
    }
    assert "alert-secret-token" not in captured[0].content.decode()
    assert "alert-secret-token" not in repr(settings)
    assert "alert-secret-token" not in str(settings.model_dump())

    def failing(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timeout to secret-url", request=request)

    caplog.set_level(logging.WARNING)
    failed = await send_alert(
        settings,
        source="scheduler",
        event="job_failed",
        summary="x",
        transport=httpx.MockTransport(failing),
    )
    assert failed is False
    assert "Alert webhook delivery failed (ReadTimeout)" in caplog.text
    assert "alert-secret-token" not in caplog.text
    assert "secret-url" not in caplog.text


def test_access_log_filter_redacts_all_tuple_and_mapping_args_and_preformatted_messages():
    # Non-uvicorn tuple args: every string element is redacted and args are cleared after
    # rendering/redacting the full message (no early return for len >= 3).
    record = logging.LogRecord(
        "test",
        logging.INFO,
        __file__,
        1,
        "req %s %s %s",
        ("GET", "/reset-password?token=tuple-secret&page=2", "other"),
        None,
    )
    assert AccessLogRedactionFilter().filter(record) is True
    assert record.args == ()
    message = record.getMessage()
    assert "tuple-secret" not in message
    assert "/reset-password?token=[REDACTED]&page=2" in message

    # Mapping args (including nested tuple/list values) are redacted and safely rendered.
    mapping = {
        "method": "GET",
        "path": "/reset-password?token=mapping-secret",
        "nested": ("/oauth/authorize?code=code-secret&client_id=cid",),
        "ok": "plain",
    }
    record = logging.LogRecord(
        "test", logging.INFO, __file__, 1, "%(method)s %(path)s", mapping, None
    )
    assert AccessLogRedactionFilter().filter(record) is True
    assert record.args == ()
    rendered = record.getMessage()
    assert "mapping-secret" not in rendered
    assert "/reset-password?token=[REDACTED]" in rendered
    assert mapping["nested"][0].endswith("code=code-secret&client_id=cid")  # input not mutated

    # Preformatted message + >=3 positional args (including 5-arg uvicorn-shaped tuple with
    # a preformatted msg) must not leak or raise, and args are cleared.
    for args in (
        ("a", "b", "/x?token=preformatted-secret"),
        ("a", "b", "c", "d", "e"),
        ("a", "b", "c", "d", 200),
    ):
        record = logging.LogRecord(
            "test",
            logging.INFO,
            __file__,
            1,
            "GET /reset-password?token=msg-secret&page=2",
            args,
            None,
        )
        assert AccessLogRedactionFilter().filter(record) is True
        assert record.args == ()
        text = record.getMessage()
        assert "msg-secret" not in text
        assert "preformatted-secret" not in text
        assert "[REDACTED]" in text

    # Dict args with a preformatted msg containing a query also renders/redacts safely.
    record = logging.LogRecord(
        "test",
        logging.INFO,
        __file__,
        1,
        "GET /reset?token=dict-msg-secret",
        {"path": "/x?token=dict-arg-secret", "other": "value"},
        None,
    )
    assert AccessLogRedactionFilter().filter(record) is True
    assert record.args == ()
    assert "dict-arg-secret" not in record.getMessage()
    assert "dict-msg-secret" not in record.getMessage()

    # Full JSON log pipeline: filter + JSON formatter emits no secret.
    record = logging.LogRecord(
        "test",
        logging.INFO,
        __file__,
        1,
        "GET %s %s",
        ("/reset?token=pipeline-secret", "extra"),
        None,
    )
    record.request_id = "req-json"
    assert AccessLogRedactionFilter().filter(record) is True
    payload = json.loads(JsonLogFormatter().format(record))
    assert "pipeline-secret" not in json.dumps(payload)
    assert "[REDACTED]" in payload["message"]
    assert payload["request_id"] == "req-json"


def test_observability_and_request_context_share_one_middleware_and_contextvar() -> None:
    from wealthtracker import request_context
    from wealthtracker.observability import RequestObservabilityMiddleware

    assert RequestObservabilityMiddleware.__call__ is request_context.RequestContextMiddleware.__call__
    assert issubclass(RequestObservabilityMiddleware, request_context.RequestContextMiddleware)
    token = set_request_id("shared-req-1")
    try:
        assert request_context.get_request_id() == "shared-req-1"
        assert get_request_id() == "shared-req-1"
        assert request_context.resolve_request_id() == "shared-req-1"
    finally:
        reset_request_id(token)
    assert request_context.get_request_id() is None
    assert get_request_id() is None


async def test_request_observability_middleware_handles_non_dict_state() -> None:
    seen: dict[str, object] = {}

    async def application(scope, receive, send) -> None:
        seen["state"] = scope.get("state")
        seen["request_id"] = get_request_id()
        await send({"type": "http.response.start", "status": 204, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    async def receive() -> dict[str, object]:
        return {"type": "http.request", "body": b"", "more_body": False}

    middleware = RequestObservabilityMiddleware(application)
    sent: list[dict[str, object]] = []

    async def send(message: dict[str, object]) -> None:
        sent.append(message)

    opaque_state = object()
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/state",
        "headers": [(b"x-request-id", b"state-req-1")],
        "state": opaque_state,
    }
    await middleware(scope, receive, send)
    assert seen["state"] is opaque_state  # non-dict state left untouched safely
    assert seen["request_id"] == "state-req-1"
    assert scope["state"] is opaque_state
    assert get_request_id() is None
    response_headers = dict(sent[0]["headers"])  # type: ignore[arg-type]
    assert response_headers[b"x-request-id"] == b"state-req-1"

    # Missing/None state becomes a dict with request_id, as Starlette Request.state expects.
    seen.clear()
    sent.clear()
    _token = set_request_id("outer")
    try:
        await middleware(
            {
                "type": "http",
                "method": "GET",
                "path": "/state-none",
                "headers": [],
                "state": None,
            },
            receive,
            send,
        )
        assert get_request_id() == "outer"  # context restored after inner request
    finally:
        reset_request_id(_token)
    assert isinstance(seen["state"], dict)
    assert seen["state"]["request_id"] == seen["request_id"]
    assert get_request_id() is None


async def test_error_tracking_uses_one_overall_deadline_across_targets(caplog):
    import asyncio
    import time

    started: list[str] = []

    class SlowTransport(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            started.append(str(request.url))
            await asyncio.sleep(5)
            return httpx.Response(200, request=request)

    settings = Settings(
        _env_file=None,
        error_tracking_dsn="https://key@sentry.example.test/7",
        error_tracking_webhook_url="https://hooks.example.test/errors",
        error_tracking_timeout_seconds=0.15,
    )
    caplog.set_level(logging.WARNING)
    start = time.monotonic()
    ok = await send_error_report(
        settings,
        error_type="RuntimeError",
        request_id="deadline-req",
        transport=SlowTransport(),
    )
    elapsed = time.monotonic() - start
    assert ok is False
    assert len(started) == 1  # second target never starts after the shared deadline
    assert elapsed < 0.6  # buffered bound: one overall deadline, not 2x per-target
    assert "Error tracking delivery timed out" in caplog.text


async def test_sentry_dsn_ipv6_loopback_endpoint_construction():
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(200, json={"id": "ok"})

    settings = Settings(
        _env_file=None,
        error_tracking_dsn="http://public:secret@[::1]:9000/42",
    )
    ok = await send_error_report(
        settings,
        error_type="ValueError",
        request_id="req-ipv6",
        transport=httpx.MockTransport(handler),
    )
    assert ok is True
    assert len(captured) == 1
    assert str(captured[0].url) == "http://[::1]:9000/api/42/store/"
    assert "sentry_key=public" in captured[0].headers["x-sentry-auth"]
