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
from wealthtracker.config import Settings
from wealthtracker.db import Base, get_engine, init_db
from wealthtracker.jobs.scheduler import create_scheduler
from wealthtracker.mcp.server import server as mcp_server
from wealthtracker.resources import resolve_static_dir
from wealthtracker.security import (
    ImportBodyLimitMiddleware,
    OAuthBodyLimitMiddleware,
    mcp_auth_app,
    security_middleware,
)
from wealthtracker.services.errors import DomainError, NotFoundError

settings = Settings()
_SPA_DIST: Path | None = resolve_static_dir(settings)

# MCP Streamable HTTP app. Path "/" inside the app because it is mounted at /mcp; host
# "0.0.0.0" disables localhost-only DNS rebinding protection (OAuth/static auth and the
# reverse proxy protect the endpoint).
_mcp_app = mcp_server.streamable_http_app(streamable_http_path="/", host="0.0.0.0")


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    settings.validate_production_security()
    init_db()
    if settings.auto_create_tables:
        async with get_engine().begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
    scheduler = None
    if settings.metal_scheduler_enabled:
        scheduler = create_scheduler(settings)
        scheduler.start()
    try:
        async with _mcp_app.router.lifespan_context(_mcp_app):
            yield
    finally:
        if scheduler is not None:
            scheduler.shutdown(wait=False)


app = FastAPI(title=settings.app_name, version="0.1.0", lifespan=lifespan)
app.middleware("http")(csrf_middleware)
app.add_middleware(ImportBodyLimitMiddleware, max_bytes=settings.import_max_bytes)
app.add_middleware(OAuthBodyLimitMiddleware, max_bytes=settings.oauth_max_body_bytes)
# Added after CSRF so it is the outermost middleware (redirects/errors still get headers).
app.middleware("http")(security_middleware(settings))

app.include_router(api_router)

# MCP (Streamable HTTP) with OAuth 2.1 authentication and static-token fallback.
app.mount("/mcp", mcp_auth_app(_mcp_app, settings))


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


@app.exception_handler(DomainError)
async def domain_error_handler(_: Request, exc: DomainError) -> JSONResponse:
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "app": settings.app_name, "environment": settings.environment}


# Serve the built React SPA when available, with client-side routing fallback. The build may
# come from the wheel (wealthtracker/static), WT_STATIC_DIR, or apps/web/dist in a checkout.
# Vite emits JS/CSS under /assets/*; real files are served directly, while the client route
# "/assets" (the Assets page) and all other non-file paths fall back to index.html.
if _SPA_DIST is not None:
    _SPA_DIR = _SPA_DIST.resolve()

    @app.get("/{full_path:path}", include_in_schema=False)
    async def spa_fallback(full_path: str) -> FileResponse:
        if full_path.startswith(("api/", "mcp/")) or full_path in {"api", "mcp"}:
            raise HTTPException(status_code=404, detail="Not found")
        candidate = (_SPA_DIR / full_path).resolve()
        if full_path and candidate.is_file() and _SPA_DIR in candidate.parents:
            return FileResponse(candidate)
        return FileResponse(_SPA_DIR / "index.html")
