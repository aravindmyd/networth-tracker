# Wealth Tracker — Tech Stack

Final decisions (locked with the user).

| Layer | Choice | Notes |
|---|---|---|
| Language | Python 3.12 | type-hinted throughout |
| Web/API | FastAPI (async) + Pydantic v2 | one service for UI, REST, MCP |
| Frontend | React 19 + TypeScript + Vite (SPA), React Router, TanStack Query, React Hook Form + Zod | separate JS app; consumes `/api/v1`; ledger design system ported to CSS tokens/components |
| Design system | Ported CSS tokens from the ledger screens (Newsreader + IBM Plex Sans, hairline/double rules) | source of truth: design guide + approved screens |
| MCP | `mcp` Python SDK (FastMCP) | Streamable HTTP at `/mcp`, target spec 2026-07-28 |
| Auth | Web: email+password (session cookie). MCP/API: OAuth 2.1 (code+PKCE, Protected Resource Metadata) via `authlib` | scopes `wealth:read` / `wealth:write` |
| Database | PostgreSQL + SQLAlchemy 2.0 (async, `asyncpg`) + Alembic | money as integer paise (`BigInteger`) |
| Jobs | APScheduler (in-process) | metal-rate refresh, month-end snapshots, email reminders, stale checks |
| Email | Resend (via `httpx`) | reminders + password reset |
| Deps/env | `uv` | `pyproject.toml` + `uv.lock` |
| Task runner | `just` | `Justfile` |
| Packaging | Docker (multi-stage, `python:3.12-slim`) | `Dockerfile` |
| Tests | `pytest` + `pytest-asyncio` + `httpx` | unit (domain) + integration (API/MCP) |
| Lint/types | `ruff` + `mypy` | strict for domain |

## Layout

```
src/wealthtracker/
  config.py          # pydantic-settings
  db.py              # async engine + session
  models.py          # SQLAlchemy models
  schemas.py         # Pydantic request/response schemas
  domain/            # pure logic (no I/O): money, formatting, amortization, networth, disposal
  services/          # domain services (session-scoped)
  api/               # REST routers (/api/v1)
  mcp/               # FastMCP server, tools, resources
  auth/              # session auth + OAuth 2.1
  jobs/              # APScheduler jobs
  auth/              # session auth + OAuth 2.1
  main.py            # app assembly (API + MCP + built SPA static)
apps/web/            # React + Vite + TS SPA (separate build)
```

See `docs/LLD.md` for the detailed backend design.
