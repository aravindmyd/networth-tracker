# Wealth Tracker

Private, mobile-first household net-worth ledger with an MCP-compliant backend.

- **Backend:** FastAPI (async) + Pydantic v2 + SQLAlchemy 2.0 (async) + Alembic.
- **MCP:** official `mcp` Python SDK (v2 `MCPServer`), Streamable HTTP at `/mcp` (OAuth 2.1 next).
- **Frontend:** React 19 + TypeScript + Vite SPA in `apps/web` (React Router, ledger design system from the approved screens, no UI kit).
- **Auth:** email+password sessions (argon2id, HttpOnly cookie + CSRF double-submit).
- **Money:** integer paise everywhere; Indian rupee formatting.

## Quick start

Prereqs: `uv`, `just`, Docker (for Postgres), Node 20+ / npm.

```sh
just install     # uv sync --extra dev
just dev         # env + Python deps + Postgres (compose) + migrations + npm install,
                 # then API on :8000 and UI on :5173 together
just test        # pytest  (54 backend tests)
just lint        # ruff
just ui-build    # production build of the SPA → apps/web/dist
just serve       # API + built SPA + MCP on a single port :8000
```

| Surface | Dev (`just dev`) | Single-port (`just serve`) |
|---|---|---|
| UI | `http://localhost:5173` (Vite, proxies `/api` + `/mcp`) | `http://localhost:8000` |
| REST API | `http://localhost:8000/api/v1` | same |
| OpenAPI docs | `http://localhost:8000/docs` | same |
| MCP | `http://localhost:8000/mcp` | same |

Zero-Docker fallback: `WT_DATABASE_URL=sqlite+aiosqlite:///./wealthtracker.db WT_AUTO_CREATE_TABLES=true just serve`.

## Docs

- `docs/TECH_STACK.md` — final stack and layout
- `docs/DESIGN_GUIDE.md` — visual design guide (ledger design system)
- `docs/LLD.md` — detailed backend low-level design
- `docs/VALIDATION.md` — how to build, run and verify (automated + manual checks, test map, UI validation)
