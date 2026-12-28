# Wealth Tracker: Tech Stack

Chosen technologies and current implementation notes.

| Layer | Choice | Notes |
|---|---|---|
| Language | Python 3.12 | type-hinted; mypy strict on `domain/` |
| Web/API | FastAPI (async) + Pydantic v2 | one process serves REST, MCP and the built SPA |
| Frontend | React 19 + TypeScript + Vite (SPA), React Router 7 | hand-rolled CSS design system; typed `fetch` wrapper with generated OpenAPI TypeScript contracts (`swagger-typescript-api`; committed snapshot + sync checks); no UI kit/state library; installable PWA shell (manifest/icons + production service worker with build-stamped caches, canonical subpath-safe exclusions, allowlisted shell/static cache only; never authenticated API data) |
| Design system | Clean compact UI: Inter typography, white canvas, `#2F6FBD` primary, bordered cards, responsive mobile shell | see [`DESIGN_GUIDE.md`](DESIGN_GUIDE.md) |
| MCP | official `mcp` Python SDK v2 (`MCPServer`) | Streamable HTTP at `/mcp/`; OAuth 2.1 (PKCE, consent, scopes, hashed/revocable household-bound tokens) + static bearer fallback |
| Auth (web) | email + password sessions | Argon2id, server-side hashed session tokens, HttpOnly cookie + CSRF double-submit, login/reset/OAuth throttling plus configurable general API/agent limits backed by a shared Redis-compatible sliding-window store (Redis `TIME` atomic Lua, TTL cleanup, hashed keys; pre-auth normalized-IP bucket + verified-token buckets after auth; bounded in-process single-worker fallback with 100k per-key / global timestamp caps + LRU; startup/health ping; fail-closed 503 on shared-store outage), self-service password reset via email (hashed single-use tokens, all-session + OAuth revocation); MCP OAuth 2.1 + Settings Agent access UI (OAuth grants + hashed scoped REST agent tokens + bearer auth) built; invites, TOTP 2FA and per-account lockout notifications planned |
| Database | PostgreSQL + SQLAlchemy 2.0 (async, `asyncpg`) + Alembic | SQLite (`aiosqlite`) for tests and zero-Docker fallback; money as integer paise (`BigInteger`) |
| Jobs | APScheduler (in-process) | daily metal-rate refresh (10:00 IST), month-end snapshots (last day 23:55 IST), daily reminders/in-app notifications (08:00 IST), recurring monthly investments (09:00 IST); `WT_METAL_SCHEDULER_ENABLED=false` pauses all four jobs |
| Email | Resend-compatible API via `httpx` (optional) | reminder digests and password-reset links when `WT_EMAIL_API_KEY` is configured; skipped gracefully when blank |
| Deps/env | `uv` | `pyproject.toml` + `uv.lock` (includes async `redis`; `fakeredis[lua]` dev/test fake); `.env` / `WT_*` env vars |
| Task runner | `just` | `Justfile` (all recipes have plain-command equivalents) |
| Packaging | Docker multi-stage image + Python wheel/sdist (Hatch) | wheel bundles built SPA + migrations; `wealth-tracker` CLI; `linux/amd64,linux/arm64` container images published to GHCR and (after maintainer Docker Hub repo/secrets setup) Docker Hub, the Compose default; release-oriented tags (`latest` stable release, `X.Y.Z`/`X.Y`, `main`, `sha-*`) and synced Docker Hub description |
| Self-hosting | Docker Compose: app + PostgreSQL 16 + Redis 7 + Caddy HTTPS | `docker-compose.yml` (Redis holds ephemeral rate-limit counters; no volume/port), `docker-compose.build.yml` (local/arm64 build override), `install.sh`, bootstrap/backup/restore scripts, GHCR + conditional Docker Hub image workflows |
| Tests | `pytest` + `pytest-asyncio` + `httpx` | unit (domain) + integration (API/services/MCP/security/packaging) |
| Lint/types | `ruff` + `mypy` + `tsc --noEmit` | CI runs all three plus wheel/Docker builds |

## Layout

```text
src/wealthtracker/
  config.py          # pydantic-settings (WT_*), production guardrails
  db.py              # async engine + session factory
  models.py          # SQLAlchemy models
  schemas.py         # Pydantic request/response schemas
  domain/            # pure logic (no I/O): money, amortization, net worth, disposal, returns, ledgers
  services/          # domain services (session-scoped, transactions + audit; export/CSV import, email, password reset, reminders, agent tokens)
  api/               # REST routers (/api/v1) + OAuth 2.1 endpoints
  auth/              # passwords, cookies, CSRF, session tokens, shared/in-memory rate limiting
  oauth.py           # OAuth metadata, PKCE, redirect validation, hashed tokens
  mcp/               # MCP server, tools, resources
  jobs/              # APScheduler wiring (rates, snapshots, reminders, monthly investments)
  security.py        # HTTPS redirect, headers/CSP/no-store, MCP bearer gate
  resources.py       # locate packaged SPA / migrations
  cli.py             # `wealth-tracker serve|migrate`
  main.py            # app assembly (API + MCP + built SPA)
migrations/          # Alembic environment + revisions
apps/web/            # React + TypeScript + Vite SPA (separate build)
apps/web/public/     # PWA manifest, service worker template, offline fallback and icons
apps/web/scripts/    # Build-time service-worker version stamping
scripts/             # bootstrap, backup, restore, docker entrypoint
deploy/caddy/        # Caddyfiles
docs/                # documentation
```

See [`ARCHITECTURE.md`](ARCHITECTURE.md) for the high-level design, [`LLD.md`](LLD.md) for
the backend low-level design, and [`DEVELOPMENT.md`](DEVELOPMENT.md) for contributor
commands.
