"""Request-ID generation, validation and context propagation for HTTP requests.

This module is intentionally small and dependency-free so later observability work
(structured logs/metrics) can reuse the same request context. ``RequestContextMiddleware``
assigns one safe request ID per HTTP request, stores it in a ContextVar and scope state,
and adds it to every response as ``X-Request-ID``. Incoming client IDs are accepted only
when they match a conservative 1-128 character ``[A-Za-z0-9._:-]`` charset after trimming;
invalid or duplicate values are replaced with a fresh server-generated ID.
"""

from __future__ import annotations

import logging
import re
import uuid
from contextvars import ContextVar, Token
from typing import Any

REQUEST_ID_HEADER = "X-Request-ID"
REQUEST_ID_HEADER_LOWER = REQUEST_ID_HEADER.lower()
MAX_REQUEST_ID_LENGTH = 128
_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")

_request_id_var: ContextVar[str | None] = ContextVar("wealthtracker_request_id", default=None)
_original_log_record_factory = logging.getLogRecordFactory()
_log_factory_installed = False


def generate_request_id() -> str:
    """Return a fresh safe server request ID."""
    return f"req_{uuid.uuid4().hex}"


def sanitize_request_id(value: str | None) -> str | None:
    """Return a safe incoming request ID, or None when it must be replaced."""
    if not isinstance(value, str):
        return None
    candidate = value.strip()
    if not candidate or len(candidate) > MAX_REQUEST_ID_LENGTH:
        return None
    if _REQUEST_ID_RE.fullmatch(candidate) is None:
        return None
    return candidate


def get_request_id() -> str | None:
    """Return the current request ID in this async context, if any."""
    return _request_id_var.get()


def set_request_id(value: str) -> Token[str | None]:
    """Set the current request ID; callers must reset the returned token."""
    return _request_id_var.set(value)


def reset_request_id(token: Token[str | None]) -> None:
    _request_id_var.reset(token)


def resolve_request_id(request: Any | None = None) -> str:
    """Return the active request ID or a fresh safe fallback for direct handler tests."""
    current = _request_id_var.get()
    if current:
        return current
    if request is not None:
        state = getattr(request, "state", None)
        state_value = getattr(state, "request_id", None)
        if isinstance(state_value, str) and state_value:
            return state_value
    return generate_request_id()


def _incoming_request_id(scope: dict[str, Any]) -> str | None:
    """Accept at most one valid X-Request-ID header; reject duplicates/unsafe values."""
    matches: list[str] = []
    for key, raw_value in scope.get("headers") or []:
        try:
            header_name = key.decode("latin-1").lower()
        except Exception:
            continue
        if header_name != REQUEST_ID_HEADER_LOWER:
            continue
        try:
            matches.append(raw_value.decode("latin-1"))
        except Exception:
            return None
    if len(matches) != 1:
        return None
    return sanitize_request_id(matches[0])


class RequestContextMiddleware:
    """Pure-ASGI middleware assigning/propagating request IDs and response headers."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        request_id = _incoming_request_id(scope) or generate_request_id()
        token = set_request_id(request_id)
        state = scope.get("state")
        if not isinstance(state, dict):
            state = {}
            scope["state"] = state
        state["request_id"] = request_id

        async def send_with_request_id(message: dict[str, Any]) -> None:
            if message.get("type") == "http.response.start":
                headers = [
                    (key, value)
                    for key, value in message.get("headers") or []
                    if key.lower() != b"x-request-id"
                ]
                headers.append((b"x-request-id", request_id.encode("latin-1")))
                message = {**message, "headers": headers}
            await send(message)

        try:
            await self.app(scope, receive, send_with_request_id)
        finally:
            reset_request_id(token)


class RequestContextLogFilter(logging.Filter):
    """Attach the current request ID to log records for structured formatters."""

    def filter(self, record: logging.LogRecord) -> bool:
        current = get_request_id()
        if current:
            record.request_id = current  # type: ignore[attr-defined]
        elif not hasattr(record, "request_id"):
            record.request_id = "-"  # type: ignore[attr-defined]
        return True


def _request_context_record_factory(*args: Any, **kwargs: Any) -> logging.LogRecord:
    record = _original_log_record_factory(*args, **kwargs)
    current = get_request_id()
    if current:
        record.request_id = current  # type: ignore[attr-defined]
    elif not hasattr(record, "request_id"):
        record.request_id = "-"  # type: ignore[attr-defined]
    return record


def install_request_context_logging() -> None:
    """Install log-record request_id propagation idempotently."""
    global _original_log_record_factory, _log_factory_installed
    if not _log_factory_installed or logging.getLogRecordFactory() is not _request_context_record_factory:
        _original_log_record_factory = logging.getLogRecordFactory()
        logging.setLogRecordFactory(_request_context_record_factory)
        _log_factory_installed = True
    for logger_name in ("wealthtracker", "uvicorn.access", "uvicorn.error"):
        target = logging.getLogger(logger_name)
        if not any(isinstance(existing, RequestContextLogFilter) for existing in target.filters):
            target.addFilter(RequestContextLogFilter())


__all__ = [
    "MAX_REQUEST_ID_LENGTH",
    "REQUEST_ID_HEADER",
    "REQUEST_ID_HEADER_LOWER",
    "RequestContextLogFilter",
    "RequestContextMiddleware",
    "generate_request_id",
    "get_request_id",
    "install_request_context_logging",
    "reset_request_id",
    "resolve_request_id",
    "sanitize_request_id",
    "set_request_id",
]
