"""Structured REST error envelope and request-correlated error logging.

REST errors use ``{"error": {"code", "message", "details", "request_id"}}`` and keep a
deprecated top-level ``detail`` field for backwards compatibility with existing 0.1.x
clients/UI. Protocol-specific endpoints (OAuth 2.1 ``/oauth/*``, MCP ``/mcp/``, health and
static/download success responses) are deliberately not wrapped here.

Error log lines contain only request_id/status/code/path/method (plus exception class and
stack locations for 5xx) and never request bodies, query strings, tokens or exception text.
"""

from __future__ import annotations

import logging
import traceback
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.requests import Request

from wealthtracker.request_context import REQUEST_ID_HEADER, resolve_request_id

logger = logging.getLogger("wealthtracker.errors")

UNSET = object()

ERROR_CODES_BY_STATUS: dict[int, str] = {
    400: "bad_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    406: "not_acceptable",
    408: "request_timeout",
    409: "conflict",
    410: "gone",
    413: "payload_too_large",
    414: "uri_too_long",
    415: "unsupported_media_type",
    422: "validation_error",
    429: "rate_limited",
    500: "internal_error",
    501: "not_implemented",
    502: "bad_gateway",
    503: "service_unavailable",
    504: "gateway_timeout",
}


def code_for_status(status_code: int, *, domain: bool = False) -> str:
    """Map an HTTP error status (and domain flag) to a stable machine-readable code."""
    if status_code == 400 and domain:
        return "domain_error"
    mapped = ERROR_CODES_BY_STATUS.get(status_code)
    if mapped is not None:
        return mapped
    return "http_error" if status_code < 500 else "server_error"


def sanitize_validation_errors(exc: RequestValidationError) -> list[dict[str, Any]]:
    """Return only safe ``type``/``loc``/``msg`` fields (never input/ctx/url)."""
    sanitized: list[dict[str, Any]] = []
    for error in exc.errors():
        item: dict[str, Any] = {}
        if "type" in error:
            item["type"] = str(error["type"])
        if "loc" in error:
            loc = error["loc"]
            item["loc"] = [str(part) if not isinstance(part, int) else part for part in loc]
        if "msg" in error:
            item["msg"] = str(error["msg"])
        sanitized.append(item)
    return sanitized


def build_error_payload(
    *,
    code: str,
    message: str,
    details: Any,
    request_id: str,
    legacy_detail: Any = UNSET,
) -> dict[str, Any]:
    """Build the primary envelope plus the deprecated top-level detail compatibility field."""
    return {
        "error": {
            "code": code,
            "message": message,
            "details": details,
            "request_id": request_id,
        },
        "detail": message if legacy_detail is UNSET else legacy_detail,
    }


def _stack_summary(exception: BaseException) -> str:
    frames = traceback.extract_tb(exception.__traceback__)
    parts = [
        f"{Path(frame.filename).name}:{frame.lineno}:{frame.name}"
        for frame in frames[-12:]
    ]
    return " <- ".join(parts) if parts else "-"


def log_api_error(
    *,
    request_id: str,
    status_code: int,
    code: str,
    path: str,
    method: str | None = None,
    exception: BaseException | None = None,
) -> None:
    """Emit one structured, secret-free error log line (server-side exception type/stack)."""
    log = logger.error if status_code >= 500 else logger.warning
    base = (
        "api_error request_id=%s status=%d code=%s path=%s method=%s"
    )
    args: list[Any] = [
        request_id,
        status_code,
        code,
        path or "-",
        method or "-",
    ]
    if exception is not None and status_code >= 500:
        message = f"{base} exception=%s stack=%s"
        args.extend([type(exception).__name__, _stack_summary(exception)])
    else:
        message = base
    log(message, *args)


def _path_and_method(
    request: Request | None, path: str | None, method: str | None
) -> tuple[str, str | None]:
    if request is not None:
        if path is None:
            try:
                path = request.url.path
            except Exception:
                path = None
        if method is None:
            method = request.method
    return path or "-", method


def error_response(
    *,
    status_code: int,
    code: str,
    message: str,
    request: Request | None = None,
    path: str | None = None,
    method: str | None = None,
    details: Any = None,
    legacy_detail: Any = UNSET,
    request_id: str | None = None,
    headers: Mapping[str, str] | None = None,
    exception: BaseException | None = None,
    log: bool = True,
) -> JSONResponse:
    """Create a REST JSON error response with request ID header/body and safe logging."""
    rid = request_id or resolve_request_id(request)
    payload = build_error_payload(
        code=code,
        message=message,
        details=details,
        request_id=rid,
        legacy_detail=legacy_detail,
    )
    response = JSONResponse(
        status_code=status_code,
        content=payload,
        headers=dict(headers) if headers else None,
    )
    response.headers[REQUEST_ID_HEADER] = rid
    if log:
        log_path, log_method = _path_and_method(request, path, method)
        log_api_error(
            request_id=rid,
            status_code=status_code,
            code=code,
            path=log_path,
            method=log_method,
            exception=exception,
        )
    return response


def internal_error_response(
    request: Request | None,
    exception: BaseException,
    *,
    path: str | None = None,
    method: str | None = None,
) -> JSONResponse:
    """Return the generic 500 envelope (never includes exception details/traceback)."""
    return error_response(
        status_code=500,
        code="internal_error",
        message="Internal server error",
        legacy_detail="Internal server error",
        request=request,
        path=path,
        method=method,
        exception=exception,
    )
