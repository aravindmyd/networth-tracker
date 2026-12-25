"""FastAPI application assembly.

Mounts the REST API and the MCP server, and serves the built React SPA when present.
All adapters call the shared domain-service layer.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse

from wealthtracker import models  # noqa: F401  (register tables on Base.metadata)
from wealthtracker.api.routes import router as api_router
from wealthtracker.auth.csrf import csrf_middleware
from wealthtracker.config import Settings
from wealthtracker.db import Base, get_engine, init_db
from wealthtracker.jobs.scheduler import create_scheduler
from wealthtracker.mcp.server import server as mcp_server
from wealthtracker.security import mcp_auth_app, security_middleware
from wealthtracker.services.errors import DomainError, NotFoundError

settings = Settings()
_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_SPA_DIST = _PROJECT_ROOT / "apps" / "web" / "dist"

# MCP Streamable HTTP app. Path "/" inside the app because it is mounted at /mcp; host
# "0.0.0.0" disables localhost-only DNS rebinding protection (the bearer gate/OAuth and the
# reverse proxy protect the endpoint).
_mcp_app = mcp_server.streamable_http_app(streamable_http_path="/", host="0.0.0.0")


@asynccontextmanager
async def lifespan(_: FastAPI):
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
# Added after CSRF so it is the outermost middleware (redirects/errors still get headers).
app.middleware("http")(security_middleware(settings))

app.include_router(api_router)

# MCP (Streamable HTTP). Interim bearer-token gate; OAuth 2.1 is still pending.
app.mount("/mcp", mcp_auth_app(_mcp_app, settings))


@app.exception_handler(NotFoundError)
async def not_found_handler(_: Request, exc: NotFoundError) -> JSONResponse:
    return JSONResponse(status_code=404, content={"detail": str(exc)})


@app.exception_handler(DomainError)
async def domain_error_handler(_: Request, exc: DomainError) -> JSONResponse:
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "app": settings.app_name, "environment": settings.environment}


# Serve the built React SPA (apps/web/dist) when available, with client-side routing fallback.
# Vite emits JS/CSS under /assets/*; real files are served directly, while the client route
# "/assets" (the Assets page) and all other non-file paths fall back to index.html.
if _SPA_DIST.is_dir():

    @app.get("/{full_path:path}", include_in_schema=False)
    async def spa_fallback(full_path: str) -> FileResponse:
        if full_path.startswith(("api/", "mcp/")) or full_path in {"api", "mcp"}:
            raise HTTPException(status_code=404, detail="Not found")
        dist = _SPA_DIST.resolve()
        candidate = (dist / full_path).resolve()
        if full_path and candidate.is_file() and dist in candidate.parents:
            return FileResponse(candidate)
        return FileResponse(dist / "index.html")
