"""FastAPI application assembly.

Mounts the REST API and the MCP server, and serves the built React SPA when present.
All adapters call the shared domain-service layer.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from wealthtracker import __version__, models  # noqa: F401  (register tables on Base.metadata)
from wealthtracker.api.routes import router as api_router
from wealthtracker.auth.csrf import csrf_middleware
from wealthtracker.auth.rate_limit import (
    RateLimitUnavailableError,
    close_rate_limit_store,
    initialize_rate_limit_store,
    ping_rate_limit_store,
)
from wealthtracker.config import Settings
from wealthtracker.db import Base, get_engine, init_db
from wealthtracker.errors import (
    SERVER_ERROR_MESSAGE,
    code_for_status,
    error_response,
    sanitize_validation_errors,
)
from wealthtracker.jobs.scheduler import create_scheduler
from wealthtracker.mcp.server import server as mcp_server
from wealthtracker.observability import (
    RequestObservabilityMiddleware,
    check_database,
    configure_logging,
)
from wealthtracker.request_context import install_request_context_logging
from wealthtracker.resources import resolve_static_dir
from wealthtracker.schemas import ErrorEnvelopeOut, ErrorInfoOut, ValidationIssueOut
from wealthtracker.security import (
    DocumentUploadBodyLimitMiddleware,
    FullBackupBodyLimitMiddleware,
    GlobalBodyLimitMiddleware,
    ImportBodyLimitMiddleware,
    OAuthBodyLimitMiddleware,
    UploadBodyLimitMiddleware,
    install_access_log_redaction_filter,
    mcp_auth_app,
    rate_limit_middleware,
    security_middleware,
)
from wealthtracker.services.errors import ConflictError, DomainError, NotFoundError
from wealthtracker.services.idempotency import idempotency_middleware

settings = Settings()
_SPA_DIST: Path | None = resolve_static_dir(settings)
logger = logging.getLogger(__name__)

# Configure structured logging (WT_LOG_FORMAT/WT_LOG_LEVEL) and ensure uvicorn access logs
# redact sensitive query params regardless of whether the server is started via
# `wealth-tracker serve` or `uvicorn`. Request IDs are owned by request_context (#28).
configure_logging(settings)
install_access_log_redaction_filter()
install_request_context_logging()

# MCP Streamable HTTP app. Path "/" inside the app because it is mounted at /mcp; host
# "0.0.0.0" disables localhost-only DNS rebinding protection (OAuth/static auth and the
# reverse proxy protect the endpoint).
_mcp_app = mcp_server.streamable_http_app(streamable_http_path="/", host="0.0.0.0")


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    install_access_log_redaction_filter()
    install_request_context_logging()
    settings.validate_production_security()
    settings.validate_uploads_dir()
    scheduler = None
    try:
        # Build/ping eagerly so a configured-but-down shared rate-limit store fails startup
        # (Compose waits for Redis healthy) instead of surfacing on the first auth request.
        await initialize_rate_limit_store(settings)
        init_db()
        if settings.auto_create_tables:
            async with get_engine().begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
        if (
            settings.metal_scheduler_enabled
            or (settings.backup_s3_enabled and settings.backup_s3_configured)
            or (settings.imap_enabled and settings.imap_configured)
        ):
            scheduler = create_scheduler(settings)
            scheduler.start()
        async with _mcp_app.router.lifespan_context(_mcp_app):
            yield
    finally:
        if scheduler is not None:
            scheduler.shutdown(wait=False)
        await close_rate_limit_store()


app = FastAPI(title=settings.app_name, version=__version__, lifespan=lifespan)
app.middleware("http")(idempotency_middleware)
app.middleware("http")(csrf_middleware)
app.add_middleware(ImportBodyLimitMiddleware, max_bytes=settings.import_max_bytes)
app.add_middleware(FullBackupBodyLimitMiddleware)
app.add_middleware(OAuthBodyLimitMiddleware, max_bytes=settings.oauth_max_body_bytes)
app.add_middleware(UploadBodyLimitMiddleware)
app.add_middleware(DocumentUploadBodyLimitMiddleware)
app.add_middleware(GlobalBodyLimitMiddleware)
# General API/agent rate limit (inside security headers so 429/503 still get security headers).
app.middleware("http")(rate_limit_middleware(settings))
# Added after CSRF so it is the outermost middleware (redirects/errors still get headers).
app.middleware("http")(security_middleware(settings))
# Added last so it is outermost: request_context owns the single request-ID
# context/header injection, while RequestObservabilityMiddleware adds one structured access
# log line for the same id on every HTTP response (including middleware/error responses).
app.add_middleware(RequestObservabilityMiddleware)

app.include_router(api_router)

# MCP (Streamable HTTP) with OAuth 2.1 authentication and static-token fallback.
app.mount("/mcp", mcp_auth_app(_mcp_app, settings))


@app.exception_handler(RateLimitUnavailableError)
async def rate_limit_unavailable_handler(
    request: Request, exc: RateLimitUnavailableError
) -> JSONResponse:
    """Fail closed when the configured shared rate-limit store is unavailable."""
    return error_response(
        status_code=503,
        code=code_for_status(503),
        message=SERVER_ERROR_MESSAGE,
        legacy_detail=SERVER_ERROR_MESSAGE,
        request=request,
        headers={"Retry-After": "1"},
        exception=exc,
    )


@app.exception_handler(RequestValidationError)
async def request_validation_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    """Return sanitized validation errors without echoing input or context values.

    Pydantic/FastAPI's default payload includes ``input`` and ``ctx``, which can expose
    plaintext passwords, reset tokens or other submitted secrets in 422 responses.
    """
    details = sanitize_validation_errors(exc)
    return error_response(
        status_code=422,
        code="validation_error",
        message="Request validation failed",
        details=details,
        legacy_detail=details,
        request=request,
    )


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(
    request: Request, exc: StarletteHTTPException
) -> JSONResponse:
    """Map FastAPI/Starlette HTTPException details into the path-aware error shape."""
    status_code = int(exc.status_code)
    if status_code >= 500:
        return error_response(
            status_code=status_code,
            code=code_for_status(status_code),
            message=SERVER_ERROR_MESSAGE,
            details=None,
            legacy_detail=SERVER_ERROR_MESSAGE,
            request=request,
            headers=exc.headers,
            exception=exc,
        )
    detail = exc.detail
    message = detail if isinstance(detail, str) and detail else "Request failed"
    details = None if isinstance(detail, str) else detail
    return error_response(
        status_code=status_code,
        code=code_for_status(status_code),
        message=message,
        details=details,
        legacy_detail=detail,
        request=request,
        headers=exc.headers,
    )


@app.exception_handler(NotFoundError)
async def not_found_handler(request: Request, exc: NotFoundError) -> JSONResponse:
    return error_response(
        status_code=404,
        code="not_found",
        message=str(exc),
        request=request,
    )


@app.exception_handler(ConflictError)
async def conflict_error_handler(request: Request, exc: ConflictError) -> JSONResponse:
    return error_response(
        status_code=409,
        code="conflict",
        message=str(exc),
        request=request,
    )


@app.exception_handler(DomainError)
async def domain_error_handler(request: Request, exc: DomainError) -> JSONResponse:
    """Map domain/upload/backup errors using their status_code (default 400)."""
    status_code = int(getattr(exc, "status_code", 400))
    if status_code >= 500:
        return error_response(
            status_code=status_code,
            code=code_for_status(status_code, domain=True),
            message=SERVER_ERROR_MESSAGE,
            details=None,
            legacy_detail=SERVER_ERROR_MESSAGE,
            request=request,
            exception=exc,
        )
    return error_response(
        status_code=status_code,
        code=code_for_status(status_code, domain=True),
        message=str(exc),
        request=request,
    )


@app.get("/health", response_model=None)
async def health() -> dict[str, str] | JSONResponse:
    try:
        await ping_rate_limit_store()
    except RateLimitUnavailableError:
        return JSONResponse(
            status_code=503,
            content={
                "status": "unavailable",
                "app": settings.app_name,
                "environment": settings.environment,
            },
            headers={"Retry-After": "1"},
        )
    return {"status": "ok", "app": settings.app_name, "environment": settings.environment}


@app.get("/ready", response_model=None)
async def readiness() -> dict[str, object] | JSONResponse:
    """Readiness probe: concurrent DB ``SELECT 1`` + shared-store ping under one deadline."""
    checks: dict[str, str] = {}

    async def _database_probe() -> None:
        await check_database(settings.readiness_timeout_seconds)

    async def _store_probe() -> None:
        await ping_rate_limit_store()

    async def _run(operation: Any) -> BaseException | None:
        try:
            await operation
            return None
        except Exception as exc:  # noqa: BLE001 - report only safe class names
            return exc

    database_task = asyncio.create_task(_run(_database_probe()))
    store_task = asyncio.create_task(_run(_store_probe()))
    tasks = {database_task, store_task}
    pending: set[asyncio.Task[BaseException | None]] = set(tasks)
    try:
        done, pending = await asyncio.wait(
            tasks, timeout=settings.readiness_timeout_seconds
        )
    finally:
        # Normal timeout or client cancellation: always cancel and await every unfinished
        # probe so no orphaned DB/store task continues after the request is gone.
        leftovers = [task for task in tasks if not task.done()]
        for task in leftovers:
            task.cancel()
        if leftovers:
            await asyncio.gather(*leftovers, return_exceptions=True)

    failures: dict[str, BaseException] = {}
    for name, task in (("database", database_task), ("rate_limit_store", store_task)):
        if task in pending or task not in done:
            failures[name] = TimeoutError()
            checks[name] = "unavailable"
            continue
        try:
            error = task.result()
        except BaseException as exc:  # defensive: cancelled/failed task
            error = exc
        if error is None:
            checks[name] = "ok"
        else:
            failures[name] = error
            checks[name] = "unavailable"

    ready = not failures
    if "database" in failures:
        logger.warning(
            "Readiness database check failed (%s)",
            type(failures["database"]).__name__,
        )
    if "rate_limit_store" in failures:
        logger.warning(
            "Readiness rate-limit store check failed (%s)",
            type(failures["rate_limit_store"]).__name__,
        )

    body: dict[str, object] = {
        "status": "ready" if ready else "not_ready",
        "app": settings.app_name,
        "environment": settings.environment,
        "checks": checks,
    }
    if not ready:
        return JSONResponse(status_code=503, content=body, headers={"Retry-After": "1"})
    return body


@app.get("/ready/", response_model=None, include_in_schema=False)
async def readiness_trailing_slash() -> RedirectResponse:
    return RedirectResponse(url="/ready", status_code=307)


def _spa_file_response(path: Path) -> FileResponse:
    """Serve a built SPA file with safe caching/type headers.

    The HTML shell and PWA metadata must revalidate (`no-cache`) so service-worker/shell
    updates are picked up, while API/MCP/auth responses remain `no-store` (security.py).
    Hashed assets keep the default response; service workers always re-check `sw.js`.
    """
    headers: dict[str, str] = {}
    media_type: str | None = None
    if path.name == "manifest.webmanifest":
        media_type = "application/manifest+json"
        headers["Cache-Control"] = "no-cache"
    elif path.name == "sw.js":
        headers["Cache-Control"] = "no-cache"
        headers["Service-Worker-Allowed"] = "/"
    elif path.name in {"index.html", "offline.html"}:
        headers["Cache-Control"] = "no-cache"
    return FileResponse(path, media_type=media_type, headers=headers or None)


def register_spa_routes(application: FastAPI, static_dir: Path) -> None:
    """Mount the built SPA static files + client-side routing fallback on ``application``.

    Vite emits JS/CSS under /assets/*; real files (including manifest.webmanifest, sw.js,
    offline.html and icons) are served directly, while the client route "/assets" (the
    Assets page) and all other non-file paths fall back to index.html. Paths under /api/
    and /mcp/ are never shadowed by the SPA fallback.
    """
    spa_dir = static_dir.resolve()

    @application.get("/{full_path:path}", include_in_schema=False)
    async def spa_fallback(full_path: str) -> FileResponse:
        normalized = full_path.rstrip("/")
        is_oauth_spa = normalized == "oauth/consent"
        is_protocol_path = (
            full_path.startswith(("api/", "mcp/", ".well-known/"))
            or full_path in {"api", "mcp", ".well-known"}
            or (
                full_path.startswith("oauth/") or full_path == "oauth"
            ) and not is_oauth_spa
        )
        if is_protocol_path:
            raise HTTPException(status_code=404, detail="Not Found")
        candidate = (spa_dir / full_path).resolve()
        if full_path and candidate.is_file() and spa_dir in candidate.parents:
            return _spa_file_response(candidate)
        return _spa_file_response(spa_dir / "index.html")


# Serve the built React SPA when available. The build may come from the wheel
# (wealthtracker/static), WT_STATIC_DIR, or apps/web/dist in a checkout.
if _SPA_DIST is not None:
    register_spa_routes(app, _SPA_DIST)

def _install_error_openapi_schema(application: FastAPI) -> None:
    """Publish the error envelope component schemas in the OpenAPI document."""
    base_openapi = application.openapi

    def custom_openapi() -> dict:
        schema = base_openapi()
        components = schema.setdefault("components", {}).setdefault("schemas", {})
        for model in (ValidationIssueOut, ErrorInfoOut, ErrorEnvelopeOut):
            component = model.model_json_schema(ref_template="#/components/schemas/{model}")
            nested = component.pop("$defs", {})
            for name, definition in nested.items():
                components.setdefault(name, definition)
            components.setdefault(model.__name__, component)
        return schema

    application.openapi = custom_openapi  # type: ignore[method-assign]


_install_error_openapi_schema(app)
