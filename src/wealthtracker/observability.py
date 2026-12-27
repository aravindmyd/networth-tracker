"""Operational observability: structured logs, health probes, error tracking and alerts.

Request-ID generation, validation, context propagation and ``X-Request-ID`` header injection
are owned exclusively by :mod:`wealthtracker.request_context` (issue #28). This module
re-exports/delegates those helpers so existing callers keep working while there is one
ContextVar, one resolver and one response-header injector:

- ``RequestContextMiddleware`` accepts at most one valid incoming request ID, otherwise
  generates a fresh ``req_<hex>`` ID, stores it in the shared ContextVar and scope state and
  echoes it on every HTTP response.
- ``RequestObservabilityMiddleware`` is a thin subclass that opts into one structured access
  log line while the same request ID is bound; it never injects headers or owns a ContextVar.
- ``configure_logging`` installs structured key=value/JSON formatters, shared request-ID
  propagation and redaction filters without logging headers, cookies, bodies or query strings.
- ``check_database`` is the DB probe used by ``GET /ready`` (``/health`` remains liveness).
- ``report_unhandled_error`` is a fail-safe optional Sentry-compatible DSN or generic webhook
  hook; payloads contain only safe request metadata and error class, never request bodies,
  headers, query strings or exception messages.
- ``send_alert`` posts optional operational alerts (scheduler job / backup / restore failures)
  to ``WT_ALERT_WEBHOOK_URL`` using the same fail-safe, secret-free payload policy.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import uuid
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any
from urllib.parse import unquote, unquote_plus, urlsplit

import httpx

from wealthtracker.config import Settings
from wealthtracker.request_context import (
    MAX_REQUEST_ID_LENGTH,
    REQUEST_ID_HEADER,
    REQUEST_ID_HEADER_LOWER,
    RequestContextLogFilter,
    RequestContextMiddleware,
    generate_request_id,
    install_request_context_logging,
    request_id_context,
    reset_request_id,
    sanitize_request_id,
    set_request_id,
)
from wealthtracker.request_context import get_request_id as _get_context_request_id
from wealthtracker.request_context import resolve_request_id as _resolve_context_request_id

logger = logging.getLogger(__name__)

# Backwards-compatible aliases for the #47 API; values are owned by request_context.
REQUEST_ID_MAX_LENGTH = MAX_REQUEST_ID_LENGTH
_MAX_LOGGED_PATH_LENGTH = 2048

# Query parameter redaction (kept here so observability owns logging safety while
# wealthtracker.security re-exports the public helpers for compatibility).
_SENSITIVE_QUERY_PARAMS = frozenset(
    {
        "token",
        "reset_token",
        "code",
        "code_verifier",
        "access_token",
        "refresh_token",
        "id_token",
        "client_secret",
        "password",
        "secret",
        "api_key",
        "state",
    }
)
_REDACTED = "[REDACTED]"
_QUERY_PARAM_RE = re.compile(r"([?&;])([^=?&#;]+)=([^?&#;]*)")
_URL_QUERY_RE = re.compile(r"\?[^\"'\s#)]+")

def get_request_id(default: str | None = None) -> str | None:
    """Return the active request id, or ``default`` outside a request context."""
    value = _get_context_request_id()
    return value if value is not None else default


def validate_request_id(value: str | None) -> str | None:
    """Compatibility alias for :func:`request_context.sanitize_request_id`."""
    return sanitize_request_id(value)


def resolve_request_id(incoming: Any | None = None) -> str:
    """Compatibility wrapper delegating to the #28 resolver/validator/generator.

    A string is treated as an incoming client request ID (validated, or replaced with a
    fresh server ID); anything else is passed through to ``request_context.resolve_request_id``.
    """
    if isinstance(incoming, str):
        validated = sanitize_request_id(incoming)
        return validated if validated is not None else generate_request_id()
    return _resolve_context_request_id(incoming)


def _normalize_query_key(name: str) -> str:
    decoded = name
    for _ in range(3):
        next_decoded = unquote_plus(decoded)
        if next_decoded == decoded:
            break
        decoded = next_decoded
    return decoded.strip().lower()


def redact_sensitive_query_params(target: str) -> str:
    """Replace sensitive query-parameter values in a request target with ``[REDACTED]``.

    Preserves the path, parameter names, ordering, and non-sensitive query parameters so
    logs stay useful without recording plaintext secrets such as password-reset tokens or
    OAuth authorization codes.
    """
    if "?" not in target:
        return target
    path, sep, remainder = target.partition("?")
    query, hash_sep, fragment = remainder.partition("#")

    def _replace(match: re.Match[str]) -> str:
        delimiter, name, _value = match.groups()
        if _normalize_query_key(name) in _SENSITIVE_QUERY_PARAMS:
            return f"{delimiter}{name}={_REDACTED}"
        return match.group(0)

    redacted_query = _QUERY_PARAM_RE.sub(_replace, f"?{query}")[1:]
    return f"{path}{sep}{redacted_query}{hash_sep}{fragment}"


def _redact_arg_value(value: Any) -> Any:
    """Recursively redact sensitive query strings in log args (tuple/list/mapping values)."""
    if isinstance(value, str):
        return redact_sensitive_query_params(value) if "?" in value else value
    if isinstance(value, tuple):
        return tuple(_redact_arg_value(item) for item in value)
    if isinstance(value, list):
        return [_redact_arg_value(item) for item in value]
    if isinstance(value, Mapping):
        return {key: _redact_arg_value(item) for key, item in value.items()}
    return value


def _redact_log_text(text: str) -> str:
    if "?" not in text:
        return text
    return _URL_QUERY_RE.sub(
        lambda match: redact_sensitive_query_params(match.group(0)), text
    )


def _is_uvicorn_access_args(args: object) -> bool:
    """True for uvicorn's 5-tuple access args required by ``AccessFormatter``.

    The filter keeps redacted arguments for this shape so uvicorn's AccessFormatter can
    still destructure ``(client_addr, method, full_path, http_version, status_code)``; all
    string elements are redacted first and the rendered message is still redacted/checked.
    """
    return (
        isinstance(args, tuple)
        and len(args) == 5
        and all(isinstance(args[index], str) for index in range(4))
        and isinstance(args[4], (int, str))
    )


class AccessLogRedactionFilter(logging.Filter):
    """Redact sensitive query parameters from log args and rendered messages.

    Every string element of tuple/list/mapping args is redacted, and the rendered message
    (including preformatted messages with positional args) is always rendered and redacted
    before args are safely cleared. Uvicorn's 5-tuple access args retain their redacted
    shape so ``uvicorn.logging.AccessFormatter`` remains compatible.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        uvicorn_access_shape = (
            _is_uvicorn_access_args(args)
            and isinstance(record.msg, str)
            and "%" in record.msg
        )
        if isinstance(args, tuple):
            redacted_args = tuple(_redact_arg_value(item) for item in args)
            if redacted_args != args:
                record.args = redacted_args
        elif isinstance(args, Mapping):
            redacted_mapping = {
                key: _redact_arg_value(value) for key, value in args.items()
            }
            if redacted_mapping != args:
                record.args = redacted_mapping

        try:
            rendered = record.getMessage()
        except (TypeError, ValueError):
            rendered = record.msg if isinstance(record.msg, str) else str(record.msg)
        redacted_message = _redact_log_text(rendered)
        if uvicorn_access_shape:
            # AccessFormatter requires the 5-tuple args (already redacted above). Keep the
            # original format message/args compatible; the rendered message is already safe.
            if redacted_message != rendered:
                record.msg = redacted_message
            return True
        record.msg = redacted_message
        record.args = ()
        return True


def install_access_log_redaction_filter(logger_name: str = "uvicorn.access") -> None:
    """Attach :class:`AccessLogRedactionFilter` idempotently to ``logger_name``."""
    target = logging.getLogger(logger_name)
    if not any(isinstance(existing, AccessLogRedactionFilter) for existing in target.filters):
        target.addFilter(AccessLogRedactionFilter())


# Compatibility name for #47 callers; the implementation is the #28 filter.
RequestIdLogFilter = RequestContextLogFilter


_STRUCTURED_FIELDS = (
    "event",
    "method",
    "path",
    "status",
    "duration_ms",
    "job",
    "source",
    "alert",
    "outcome",
    "error_type",
    "environment",
)


def _utc_timestamp(record: logging.LogRecord | None = None) -> str:
    moment = (
        datetime.fromtimestamp(record.created, UTC)
        if record is not None
        else datetime.now(UTC)
    )
    return moment.isoformat().replace("+00:00", "Z")


def _record_request_id(record: logging.LogRecord) -> str:
    value = getattr(record, "request_id", None)
    if value:
        return str(value)
    return get_request_id("-") or "-"


class JsonLogFormatter(logging.Formatter):
    """One JSON object per line with safe, allowlisted structured fields."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": _utc_timestamp(record),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": _record_request_id(record),
        }
        for key in _STRUCTURED_FIELDS:
            if hasattr(record, key):
                payload[key] = getattr(record, key)
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False, default=str)


def _kv_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    text = str(value)
    if re.fullmatch(r"[A-Za-z0-9._:/@+-]+", text):
        return text
    return json.dumps(text, ensure_ascii=False)


class KeyValueFormatter(logging.Formatter):
    """Human-readable key=value structured log line."""

    def format(self, record: logging.LogRecord) -> str:
        parts = [
            f"ts={_utc_timestamp(record)}",
            f"level={record.levelname}",
            f"logger={_kv_value(record.name)}",
            f"request_id={_kv_value(_record_request_id(record))}",
            f"msg={json.dumps(record.getMessage(), ensure_ascii=False)}",
        ]
        for key in _STRUCTURED_FIELDS:
            if hasattr(record, key):
                parts.append(f"{key}={_kv_value(getattr(record, key))}")
        if record.exc_info:
            formatted_exception = self.formatException(record.exc_info)
            parts.append(f"exception={json.dumps(formatted_exception, ensure_ascii=False)}")
        return " ".join(parts)


class _ObservabilityStreamHandler(logging.StreamHandler):
    _wealthtracker_observability = True


def configure_logging(settings: Settings | None = None) -> None:
    """Configure root/app/uvicorn logging once with the configured format and level.

    Idempotent: updates the tagged StreamHandler installed by this module. Uvicorn's own
    loggers propagate to root so startup/error lines use the same formatter. The
    ``uvicorn.access`` logger is disabled because ``RequestObservabilityMiddleware`` emits the
    single structured access line (with request_id/status/duration and path only).
    """
    resolved = settings or Settings()
    level_name = resolved.log_level
    level = getattr(logging, level_name)
    formatter: logging.Formatter = (
        JsonLogFormatter() if resolved.log_format == "json" else KeyValueFormatter()
    )

    root = logging.getLogger()
    handler = next(
        (
            existing
            for existing in root.handlers
            if getattr(existing, "_wealthtracker_observability", False)
        ),
        None,
    )
    if handler is None:
        handler = _ObservabilityStreamHandler()
        root.addHandler(handler)
    handler.setFormatter(formatter)
    handler.setLevel(level)
    handler.filters.clear()
    handler.addFilter(RequestIdLogFilter())
    handler.addFilter(AccessLogRedactionFilter())
    for existing in list(root.handlers):
        if existing is not handler:
            root.removeHandler(existing)
    root.setLevel(level)

    # HTTP client INFO logs include full request URLs (which can carry tokens); keep only
    # warnings/errors from them so secrets never reach operational logs.
    for noisy in ("httpx", "httpx2", "httpcore", "httpcore2", "urllib3"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    for name in ("uvicorn", "uvicorn.error"):
        target = logging.getLogger(name)
        for existing in list(target.handlers):
            target.removeHandler(existing)
        target.propagate = True
        target.setLevel(level)

    install_request_context_logging()
    install_access_log_redaction_filter("uvicorn.access")
    access = logging.getLogger("uvicorn.access")
    for existing in list(access.handlers):
        access.removeHandler(existing)
    access.propagate = False
    access.disabled = True


def _safe_path(path: str | None) -> str | None:
    """Strip query/fragment and control characters from a request path for logs/payloads."""
    if not path:
        return None
    clean = path.split("?", 1)[0].split("#", 1)[0]
    clean = "".join(ch if ord(ch) >= 32 else "?" for ch in clean)
    return clean[:_MAX_LOGGED_PATH_LENGTH]


class RequestObservabilityMiddleware(RequestContextMiddleware):
    """#47 compatibility middleware: #28 request context plus one structured access log line.

    Request-ID validation/generation, ContextVar/scope state and ``X-Request-ID`` header
    injection all live in the parent :class:`RequestContextMiddleware`; this subclass only
    opts into access logging for the same request ID.
    """

    def __init__(self, app: Any, *, logger_name: str = "wealthtracker.access") -> None:
        super().__init__(app, access_logger=logging.getLogger(logger_name))


async def check_database(timeout_seconds: float = 3.0) -> None:
    """Run ``SELECT 1`` on a fresh connection with a bounded timeout; raises on failure."""
    from sqlalchemy import text

    from wealthtracker.db import get_engine

    async def _probe() -> None:
        async with get_engine().connect() as connection:
            await connection.execute(text("SELECT 1"))

    await asyncio.wait_for(_probe(), timeout=timeout_seconds)


def _safe_detail_details(details: Mapping[str, object] | None) -> dict[str, str]:
    allowed = {"job", "error_type", "script", "step"}
    result: dict[str, str] = {}
    if not details:
        return result
    for key, value in details.items():
        if key not in allowed:
            continue
        text = "".join(ch if ord(ch) >= 32 else "?" for ch in str(value))
        result[key] = text[:200]
    return result


def build_error_report(
    settings: Settings,
    *,
    error_type: str,
    request_id: str | None = None,
    method: str | None = None,
    path: str | None = None,
    status: int = 500,
) -> dict[str, Any]:
    """Build a safe generic-webhook error report (no bodies/headers/query/exception text)."""
    return {
        "event": "unhandled_error",
        "app": settings.app_name,
        "environment": settings.environment,
        "timestamp": _utc_timestamp(),
        "request_id": request_id or get_request_id("-") or "-",
        "method": method,
        "path": _safe_path(path),
        "status": status,
        "error_type": error_type,
    }


def _sentry_target(dsn: str) -> tuple[str, dict[str, str], str]:
    parsed = urlsplit(dsn)
    project_id = parsed.path.lstrip("/")
    host = parsed.hostname or ""
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    if parsed.port is not None:
        host = f"{host}:{parsed.port}"
    endpoint = f"{parsed.scheme}://{host}/api/{project_id}/store/"
    auth_parts = [
        "sentry_version=7",
        "sentry_client=wealth-tracker/0.1",
        f"sentry_key={unquote(parsed.username or '')}",
    ]
    if parsed.password:
        auth_parts.append(f"sentry_secret={unquote(parsed.password)}")
    headers = {
        "Content-Type": "application/json",
        "X-Sentry-Auth": "Sentry " + ", ".join(auth_parts),
    }
    return endpoint, headers, project_id


def _sentry_event(report: Mapping[str, Any]) -> dict[str, Any]:
    method = report.get("method") or ""
    path = report.get("path") or ""
    return {
        "event_id": uuid.uuid4().hex,
        "timestamp": report["timestamp"],
        "platform": "python",
        "level": "error",
        "logger": "wealthtracker",
        "environment": report["environment"],
        "release": "wealth-tracker",
        "transaction": f"{method} {path}".strip(),
        "tags": {"request_id": report["request_id"], "app": report["app"]},
        "exception": {
            "values": [
                {
                    "type": report["error_type"],
                    "value": "Unhandled application error",
                }
            ]
        },
        "request": {"method": method, "url": path},
    }


async def send_error_report(
    settings: Settings,
    *,
    error_type: str,
    request_id: str | None = None,
    method: str | None = None,
    path: str | None = None,
    status: int = 500,
    transport: httpx.AsyncBaseTransport | None = None,
    timeout: float | None = None,
) -> bool:
    """Send an error report to the configured hook(s) under ONE overall timeout deadline.

    Both configured targets (Sentry DSN and generic webhook) share the same deadline so the
    total time spent never exceeds ``WT_ERROR_TRACKING_TIMEOUT_SECONDS`` (or explicit
    ``timeout``). Never raises and never logs URLs, secrets or exception messages.
    """
    dsn_value = settings.error_tracking_dsn.get_secret_value().strip()
    webhook_value = settings.error_tracking_webhook_url.get_secret_value().strip()
    if not dsn_value and not webhook_value:
        return False
    report = build_error_report(
        settings,
        error_type=error_type,
        request_id=request_id,
        method=method,
        path=path,
        status=status,
    )
    resolved_timeout = (
        timeout if timeout is not None else settings.error_tracking_timeout_seconds
    )
    delivered = False

    async def _post_sentry(client: httpx.AsyncClient) -> None:
        nonlocal delivered
        try:
            endpoint, headers, _project_id = _sentry_target(dsn_value)
            response = await client.post(
                endpoint, json=_sentry_event(report), headers=headers
            )
            if response.is_success:
                delivered = True
            else:
                logger.warning(
                    "Error tracking rejected event (HTTP %s)", response.status_code
                )
        except Exception as exc:  # noqa: BLE001 - error hook must never crash request
            logger.warning("Error tracking delivery failed (%s)", type(exc).__name__)

    async def _post_webhook(client: httpx.AsyncClient) -> None:
        nonlocal delivered
        try:
            response = await client.post(webhook_value, json=report)
            if response.is_success:
                delivered = True
            else:
                logger.warning(
                    "Error tracking webhook rejected event (HTTP %s)",
                    response.status_code,
                )
        except Exception as exc:  # noqa: BLE001 - error hook must never crash request
            logger.warning(
                "Error tracking webhook delivery failed (%s)", type(exc).__name__
            )

    try:
        async with httpx.AsyncClient(
            timeout=resolved_timeout, transport=transport
        ) as client:
            try:
                async with asyncio.timeout(resolved_timeout):
                    if dsn_value:
                        await _post_sentry(client)
                    if webhook_value:
                        await _post_webhook(client)
            except TimeoutError:
                logger.warning("Error tracking delivery timed out")
    except Exception as exc:  # noqa: BLE001 - defensive outer guard
        logger.warning("Error tracking delivery failed (%s)", type(exc).__name__)
        return delivered
    return delivered


async def report_unhandled_error(
    settings: Settings,
    exc: BaseException,
    *,
    request_id: str | None = None,
    method: str | None = None,
    path: str | None = None,
    status: int = 500,
    transport: httpx.AsyncBaseTransport | None = None,
) -> bool:
    """Report an unhandled exception using only its class name and safe request metadata."""
    return await send_error_report(
        settings,
        error_type=type(exc).__name__,
        request_id=request_id,
        method=method,
        path=path,
        status=status,
        transport=transport,
    )


def build_alert_payload(
    settings: Settings,
    *,
    source: str,
    event: str,
    summary: str,
    details: Mapping[str, object] | None = None,
) -> dict[str, Any]:
    """Build a safe alert payload for scheduler/backup/restore failures."""
    clean_summary = "".join(ch if ord(ch) >= 32 else "?" for ch in summary)[:300]
    return {
        "event": "wealthtracker.alert",
        "source": source[:80],
        "alert": event[:80],
        "summary": clean_summary,
        "timestamp": _utc_timestamp(),
        "app": settings.app_name,
        "environment": settings.environment,
        "details": _safe_detail_details(details),
    }


async def send_alert(
    settings: Settings,
    *,
    source: str,
    event: str,
    summary: str,
    details: Mapping[str, object] | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    timeout: float | None = None,
) -> bool:
    """POST an operational alert to ``WT_ALERT_WEBHOOK_URL``; never raises."""
    url = settings.alert_webhook_url.get_secret_value().strip()
    if not url:
        return False
    payload = build_alert_payload(
        settings, source=source, event=event, summary=summary, details=details
    )
    resolved_timeout = timeout if timeout is not None else settings.alert_webhook_timeout_seconds
    try:
        async with httpx.AsyncClient(
            timeout=resolved_timeout, transport=transport
        ) as client:
            response = await asyncio.wait_for(
                client.post(url, json=payload), timeout=resolved_timeout
            )
        if response.is_success:
            return True
        logger.warning("Alert webhook rejected alert (HTTP %s)", response.status_code)
        return False
    except Exception as exc:  # noqa: BLE001 - alerting must never crash jobs/requests
        logger.warning("Alert webhook delivery failed (%s)", type(exc).__name__)
        return False


__all__ = [
    "AccessLogRedactionFilter",
    "JsonLogFormatter",
    "KeyValueFormatter",
    "MAX_REQUEST_ID_LENGTH",
    "REQUEST_ID_HEADER",
    "REQUEST_ID_HEADER_LOWER",
    "REQUEST_ID_MAX_LENGTH",
    "RequestIdLogFilter",
    "RequestObservabilityMiddleware",
    "build_alert_payload",
    "build_error_report",
    "check_database",
    "configure_logging",
    "get_request_id",
    "install_access_log_redaction_filter",
    "redact_sensitive_query_params",
    "report_unhandled_error",
    "request_id_context",
    "reset_request_id",
    "resolve_request_id",
    "send_alert",
    "send_error_report",
    "set_request_id",
    "validate_request_id",
]
