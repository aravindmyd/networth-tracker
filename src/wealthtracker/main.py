"""FastAPI application assembly.

Mounts the REST API and the MCP server, and serves the built React SPA when present.
All adapters call the shared domain-service layer.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse

from wealthtracker import models  # noqa: F401  (register tables on Base.metadata)
from wealthtracker.api.routes import router as api_router
from wealthtracker.auth.csrf import csrf_middleware
from wealthtracker.auth.rate_limit import (
    RATE_LIMIT_UNAVAILABLE_DETAIL,
    RateLimitUnavailableError,
    close_rate_limit_store,
    initialize_rate_limit_store,
    ping_rate_limit_store,
)
from wealthtracker.config import Settings
from wealthtracker.db import Base, get_engine, init_db
from wealthtracker.jobs.scheduler import create_scheduler
from wealthtracker.mcp.server import server as mcp_server
from wealthtracker.resources import resolve_static_dir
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

settings = Settings()
_SPA_DIST: Path | None = resolve_static_dir(settings)

# Ensure uvicorn access logs redact sensitive query params (e.g. password-reset tokens)
# regardless of whether the server is started via `wealth-tracker serve` or `uvicorn`.
install_access_log_redaction_filter()

# MCP Streamable HTTP app. Path "/" inside the app because it is mounted at /mcp; host
# "0.0.0.0" disables localhost-only DNS rebinding protection (OAuth/static auth and the
# reverse proxy protect the endpoint).
_mcp_app = mcp_server.streamable_http_app(streamable_http_path="/", host="0.0.0.0")


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    install_access_log_redaction_filter()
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
        if settings.metal_scheduler_enabled:
            scheduler = create_scheduler(settings)
            scheduler.start()
        async with _mcp_app.router.lifespan_context(_mcp_app):
            yield
    finally:
        if scheduler is not None:
            scheduler.shutdown(wait=False)
        await close_rate_limit_store()


app = FastAPI(title=settings.app_name, version="0.1.0", lifespan=lifespan)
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

app.include_router(api_router)

# MCP (Streamable HTTP) with OAuth 2.1 authentication and static-token fallback.
app.mount("/mcp", mcp_auth_app(_mcp_app, settings))


@app.exception_handler(RateLimitUnavailableError)
async def rate_limit_unavailable_handler(
    _: Request, __: RateLimitUnavailableError
) -> JSONResponse:
    """Fail closed when the configured shared rate-limit store is unavailable."""
    return JSONResponse(
        status_code=503,
        content={"detail": RATE_LIMIT_UNAVAILABLE_DETAIL},
        headers={"Retry-After": "1"},
    )


@app.exception_handler(RequestValidationError)
async def request_validation_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
    """Return validation errors without echoing request input or context values.

    Pydantic/FastAPI's default handler includes ``input`` and ``ctx``, which can expose
    plaintext passwords, reset tokens or other submitted secrets in 422 responses.
    """
    detail = [
        {key: error[key] for key in ("type", "loc", "msg") if key in error}
        for error in exc.errors()
    ]
    return JSONResponse(status_code=422, content={"detail": detail})


@app.exception_handler(NotFoundError)
async def not_found_handler(_: Request, exc: NotFoundError) -> JSONResponse:
    return JSONResponse(status_code=404, content={"detail": str(exc)})


@app.exception_handler(ConflictError)
async def conflict_error_handler(_: Request, exc: ConflictError) -> JSONResponse:
    return JSONResponse(status_code=409, content={"detail": str(exc)})


@app.exception_handler(DomainError)
async def domain_error_handler(_: Request, exc: DomainError) -> JSONResponse:
    return JSONResponse(status_code=400, content={"detail": str(exc)})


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
        if full_path.startswith(("api/", "mcp/")) or full_path in {"api", "mcp"}:
            raise HTTPException(status_code=404, detail="Not found")
        candidate = (spa_dir / full_path).resolve()
        if full_path and candidate.is_file() and spa_dir in candidate.parents:
            return _spa_file_response(candidate)
        return _spa_file_response(spa_dir / "index.html")


# Serve the built React SPA when available. The build may come from the wheel
# (wealthtracker/static), WT_STATIC_DIR, or apps/web/dist in a checkout.
if _SPA_DIST is not None:
    register_spa_routes(app, _SPA_DIST)
