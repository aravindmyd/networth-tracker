"""Structured REST errors, protocol-aware error shapes and request-correlated logging.

Surfaces are selected from the request path so pre-route middleware and exception handlers
never wrap protocol-specific responses incorrectly:

- REST (``/api/v1`` except the OAuth consent flow): structured envelope
  ``{"error": {"code", "message", "details", "request_id"}, "detail": ...}``.
- OAuth (``/oauth``, ``/oauth/*``, OAuth metadata, and ``/api/v1/oauth/consent`` including
  trailing/subpaths): ``{"error": "...", "error_description": "..."}``.
- MCP (``/mcp``, ``/mcp/*``): legacy ``{"detail": "..."}`` shape.
- Other paths (health, static/SPA, downloads): legacy ``{"detail": "..."}`` rather than
  wrapping them in the REST envelope.

Every HTTP status >= 500 is rendered with the fixed generic message ``"Internal server
error"`` and logging only the request ID/status/code/safe path/method plus exception class
and stack frame locations (never exception text, bodies, queries or tokens). Logged paths
are percent-encoded and length-capped to prevent control-character/newline/field forging.
"""

from __future__ import annotations

import logging
import re
import traceback
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote

from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.requests import Request

from wealthtracker.request_context import REQUEST_ID_HEADER, resolve_request_id
from wealthtracker.schemas import ErrorEnvelopeOut

logger = logging.getLogger("wealthtracker.errors")

UNSET = object()

REST_ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    "default": {
        "model": ErrorEnvelopeOut,
        "description": (
            "Structured REST error envelope (also see specific status responses and "
            "X-Request-ID correlation header)."
        ),
    },
}
SERVER_ERROR_MESSAGE = "Internal server error"
OAUTH_CONSENT_PATH = "/api/v1/oauth/consent"
_MAX_LOG_PATH_LENGTH = 256
_SAFE_LOG_PATH_CHARS = "/-._~:@"
_SAFE_METHOD_RE = re.compile(r"^[A-Za-z0-9_-]{1,16}$")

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


def oauth_code_for_status(status_code: int) -> str:
    """Map an HTTP error status to an OAuth-style error code for non-OAuth routes."""
    if status_code in {429, 503}:
        return "temporarily_unavailable"
    if status_code == 401:
        return "unauthorized"
    if status_code == 404:
        return "not_found"
    if status_code >= 500:
        return "server_error"
    return "invalid_request"


def normalize_error_path(path: str | None) -> str:
    """Decode/normalize a request path for protocol classification only (no logging)."""
    if not path:
        return "/"
    value = str(path).split("?", 1)[0].split("#", 1)[0]
    for _ in range(2):
        decoded = unquote(value)
        if decoded == value:
            break
        value = decoded
    stripped = value.rstrip("/")
    return stripped or "/"


def error_surface_for_path(path: str | None) -> str:
    """Return ``rest``, ``oauth``, ``mcp`` or ``legacy`` for a request path."""
    normalized = normalize_error_path(path)
    if (
        normalized == "/oauth"
        or normalized.startswith("/oauth/")
        or normalized == "/.well-known/openid-configuration"
        or normalized.startswith("/.well-known/oauth-")
        or normalized == OAUTH_CONSENT_PATH
        or normalized.startswith(f"{OAUTH_CONSENT_PATH}/")
    ):
        return "oauth"
    if normalized == "/mcp" or normalized.startswith("/mcp/"):
        return "mcp"
    if normalized == "/api/v1" or normalized.startswith("/api/v1/"):
        return "rest"
    return "legacy"


def sanitize_log_path(path: str | None) -> str:
    """Return a single-line, bounded, percent-encoded path safe for key=value logs."""
    if not path:
        return "-"
    encoded = quote(str(path), safe=_SAFE_LOG_PATH_CHARS)
    if len(encoded) > _MAX_LOG_PATH_LENGTH:
        encoded = f"{encoded[: _MAX_LOG_PATH_LENGTH - 3]}..."
    return encoded or "-"


def sanitize_log_method(method: str | None) -> str:
    """Return a safe bounded method token for logs."""
    if not method:
        return "-"
    value = str(method)
    if _SAFE_METHOD_RE.fullmatch(value):
        return value
    return quote(value, safe="")[:16] or "-"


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
    """Build the primary REST envelope plus the deprecated top-level detail field."""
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
    parts = []
    for frame in frames[-12:]:
        filename = quote(Path(frame.filename).name, safe=".-_")
        name = quote(frame.name, safe="._")
        parts.append(f"{filename}:{frame.lineno}:{name}")
    return " <- ".join(parts) if parts else "-"


def log_api_error(
    *,
    request_id: str,
    status_code: int,
    code: str,
    path: str | None,
    method: str | None = None,
    exception: BaseException | None = None,
) -> None:
    """Emit one structured, secret-free error log line (safe path/method, no exception text)."""
    log = logger.error if status_code >= 500 else logger.warning
    base = "api_error request_id=%s status=%d code=%s path=%s method=%s"
    args: list[Any] = [
        request_id,
        status_code,
        code,
        sanitize_log_path(path),
        sanitize_log_method(method),
    ]
    if exception is not None and status_code >= 500:
        message = f"{base} exception=%s stack=%s"
        args.extend([type(exception).__name__, _stack_summary(exception)])
    else:
        message = base
    log(message, *args)


def _path_and_method(
    request: Request | None, path: str | None, method: str | None
) -> tuple[str | None, str | None]:
    if request is not None:
        if path is None:
            try:
                path = request.url.path
            except Exception:
                path = None
        if method is None:
            method = request.method
    return path, method


def _finalize_error_fields(
    *,
    surface: str,
    status_code: int,
    message: str,
    code: str | None,
    details: Any,
    legacy_detail: Any,
    oauth_code: str | None,
    request_id: str,
) -> tuple[dict[str, Any], str]:
    if status_code >= 500:
        final_message = SERVER_ERROR_MESSAGE
        final_details = None
        final_legacy: Any = SERVER_ERROR_MESSAGE
    else:
        final_message = message
        final_details = details
        final_legacy = message if legacy_detail is UNSET else legacy_detail

    if surface == "oauth":
        final_code = oauth_code or oauth_code_for_status(status_code)
        payload: dict[str, Any] = {
            "error": final_code,
            "error_description": final_message,
        }
    elif surface == "rest":
        final_code = code or code_for_status(status_code)
        payload = build_error_payload(
            code=final_code,
            message=final_message,
            details=final_details,
            request_id=request_id,
            legacy_detail=final_legacy,
        )
    else:
        final_code = code or code_for_status(status_code)
        detail_value = final_legacy if isinstance(final_legacy, str) else final_message
        payload = {"detail": detail_value}
    return payload, final_code


def error_response(
    *,
    status_code: int,
    message: str,
    code: str | None = None,
    request: Request | None = None,
    path: str | None = None,
    method: str | None = None,
    details: Any = None,
    legacy_detail: Any = UNSET,
    request_id: str | None = None,
    headers: Mapping[str, str] | None = None,
    exception: BaseException | None = None,
    log: bool = True,
    oauth_code: str | None = None,
    surface: str | None = None,
) -> JSONResponse:
    """Create a path-aware JSON error response with request ID header and safe logging."""
    rid = request_id or resolve_request_id(request)
    raw_path, raw_method = _path_and_method(request, path, method)
    selected_surface = surface or error_surface_for_path(raw_path)
    payload, final_code = _finalize_error_fields(
        surface=selected_surface,
        status_code=status_code,
        message=message,
        code=code,
        details=details,
        legacy_detail=legacy_detail,
        oauth_code=oauth_code,
        request_id=rid,
    )
    merged_headers = dict(headers) if headers else {}
    if selected_surface == "oauth":
        merged_headers["Cache-Control"] = "no-store"
        merged_headers["Pragma"] = "no-cache"
    elif selected_surface == "mcp":
        merged_headers.setdefault("Cache-Control", "no-store")
    response = JSONResponse(
        status_code=status_code,
        content=payload,
        headers=merged_headers or None,
    )
    response.headers[REQUEST_ID_HEADER] = rid
    if log:
        log_api_error(
            request_id=rid,
            status_code=status_code,
            code=final_code,
            path=raw_path,
            method=raw_method,
            exception=exception,
        )
    return response


def internal_error_response(
    request: Request | None,
    exception: BaseException,
    *,
    path: str | None = None,
    method: str | None = None,
    status_code: int = 500,
    surface: str | None = None,
) -> JSONResponse:
    """Return the generic path-aware 5xx error (never includes exception details/traceback)."""
    return error_response(
        status_code=status_code,
        code=code_for_status(status_code),
        message=SERVER_ERROR_MESSAGE,
        legacy_detail=SERVER_ERROR_MESSAGE,
        request=request,
        path=path,
        method=method,
        exception=exception,
        surface=surface,
    )
