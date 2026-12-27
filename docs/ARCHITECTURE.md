# Architecture

This is a high-level map of how Wealth Tracker fits together. For table-by-table schema
details, service contracts and the endpoint catalogue see [`LLD.md`](LLD.md); for the stack
choices see [`TECH_STACK.md`](TECH_STACK.md).

## One service, three adapters

The FastAPI process is the single source of truth. The web UI, the REST API and the MCP
server are three adapters over the same domain-service layer, so money math, household
scoping and audit events are identical no matter who calls them.

```mermaid
flowchart LR
    Browser["React SPA<br/>(apps/web)"] -->|"/api/v1<br/>cookie + CSRF"| API["FastAPI REST routes"]
    Agents["MCP clients<br/>(AI assistants)"] -->|"/mcp/<br/>Bearer token"| MCP["MCP server<br/>(Streamable HTTP)"]
    API --> Services["services/<br/>transactions + audit"]
    MCP --> Services
    Services --> Domain["domain/<br/>pure calculations"]
    Services --> DB[("PostgreSQL<br/>SQLAlchemy async")]
    API --> Static["Built SPA<br/>static files"]
    Scheduler["APScheduler<br/>refresh, snapshots,<br/>reminders, investments"] --> Services
```

- **In production**, one container runs the API, MCP endpoint and built SPA on port 8000.
  Caddy terminates TLS and reverse-proxies to it. PostgreSQL and an ephemeral Redis
  (shared rate-limit counters) run in separate containers.
  The Compose stack defaults to the Docker Hub image (`aravindmdy/wealth-tracker:latest`,
  the latest stable release); `WT_VERSION=main` follows default-branch development builds.
  The GHCR mirror (`ghcr.io/aravindmyd/networth-tracker`) mirrors the same tags and is
  selectable via `WT_IMAGE`; `docker-compose.build.yml` builds locally (required on arm64
  since published images are `linux/amd64` only). The maintainer repository/secrets setup in
  GitHub Actions enables Docker Hub publishing and metadata sync.
- **In development**, Vite serves the SPA on port 5173 and proxies `/api` and `/mcp` to
  FastAPI on port 8000. PostgreSQL is started by `docker-compose.development.yml` (or use SQLite).
- **Packaging**, the React build is bundled into the Python wheel at `wealthtracker/static`
  and Alembic migrations at `wealthtracker/migrations`, so the wheel is self-contained.
  Container images are published to GHCR by `.github/workflows/publish.yml` and, when
  maintainer Docker Hub credentials exist, also to Docker Hub (the Compose default) with
  stable `latest`/semver tags, `main` development tags and synced repository metadata.

## Request lifecycle

1. **Middleware** (`request_context.py`, `observability.py`, `security.py`, `auth/csrf.py`) runs first:
   `request_context.py` owns request-ID validation/generation (`X-Request-ID` header),
   the single `ContextVar`/`request.state.request_id`, and header injection. Issue #47's
   `RequestObservabilityMiddleware` is a thin subclass that adds one structured access log
   line for the same ID (method, path only, status, duration; no headers/bodies/query
   secrets). Inside it, HTTPS redirect (production), security headers/CSP/no-store, general
   pre-auth client-IP rate limiting for all `/api/*` and `/mcp/*` paths (shared Redis using
   server `TIME`, or bounded in-process fallback), authentication cookie lookup, CSRF
   double-submit check and Origin validation for unsafe `/api/v1/*` requests run. Verified
   agent/OAuth/static credentials add per-token buckets after authentication; startup,
   `/health` (liveness) and `/ready` (concurrent DB `SELECT 1` + configured store ping under
   one overall deadline, safe structured checks) probe dependencies. Production
   Compose/Dockerfile healthchecks call loopback `/ready` with trusted
   `X-Forwarded-Proto: https` so HTTPS redirects stay intact for untrusted plain HTTP.
   Unhandled errors use #28's path-aware error envelope/logging (`request_id`, safe
   path/method, exception class + stack locations only) and can report to the opt-in
   error-tracking hook with the same request ID (one overall timeout deadline);
   scheduler/backup/restore failures can alert an optional generic webhook.
2. **Route handler** (`api/routes/*`) validates the request with Pydantic schemas from
   `schemas.py` and resolves the current user, household and session.
3. **Service layer** (`services/*`) performs the business operation inside one database
   transaction, calls pure functions in `domain/*` for math, and appends an
   `activity_events` audit row.
4. **ORM models** (`models.py`) persist data with SQLAlchemy 2.0 async. All household data
   is scoped by `household_id`; cross-household IDs look like 404s.
5. **Errors** are translated centrally (`errors.py`): REST errors use
   `{"error": {"code", "message", "details", "request_id"}}` (plus deprecated `detail`
   compatibility) with consistent 400/401/403/404/409/413/415/422/429/500 mappings,
   sanitized 422 details, generic secret-free 500s and structured request-correlated logs.
   OAuth flow payloads, MCP JSON-RPC/auth errors, health and successful static/download
   responses keep their protocol-specific shapes (`X-Request-ID` is still added to every
   response).

## Backend layout

```text
src/wealthtracker/
├── main.py              FastAPI assembly, lifespan, middleware, /mcp mount, SPA fallback
├── cli.py               `wealth-tracker serve|migrate` entry point
├── resources.py         Locate bundled SPA build and migrations (wheel or checkout)
├── config.py            Pydantic settings (WT_* env vars), production guardrails
├── security.py          HTTPS redirect, headers/CSP/no-store, API/agent rate limit/body caps, MCP bearer-token gate
├── request_context.py   Single request-ID owner: validation/generation, ContextVar/log filter,
│                        X-Request-ID middleware/header injection
├── errors.py            Path-aware REST error envelope, protocol exceptions, safe error logging
├── observability.py     Structured logs/redaction/access line, /ready DB probe, optional error
│                        tracking + alert webhooks (delegates request IDs to request_context)
├── db.py                Async engine/session setup
├── models.py            SQLAlchemy ORM models (27 application tables)
├── schemas.py           Pydantic request/response schemas (SecretStr password fields)
├── domain/              Pure, I/O-free logic: money, amortization, net worth, disposal,
│                        returns/XIRR, business + investment ledgers, metals, dates
├── services/            Transactional orchestration: networth, assets, loans, insurance,
│                        income, accounts (incl. household users/roles/session revocation),
│                        views, history, metal_rates, investments, audit, export_import,
│                        full_backup, csv_import, password_reset, invites (hashed single-use
│                        invites + accept), reminders, agent_tokens, asset_images,
│                        entity_documents
├── api/
│   ├── deps.py          Session/user/owner/household/agent-token dependencies (get_current_owner/require_owner)
│   └── routes/          auth (login/register/reset/accept-invite), oauth, account (household/owners/
│                        users/invites), agent_tokens, views, core (assets/loans), asset_images,
│                        documents, insurance, income, history, metal_rates, upcoming,
│                        notifications, export_import
├── auth/                Argon2id passwords, cookies, CSRF, session tokens, shared/in-memory rate limiting
├── oauth.py             OAuth 2.1 metadata/PKCE/redirect/hashed token helpers
├── mcp/server.py        MCP tools + resources
└── jobs/scheduler.py    Metal-rate refresh, snapshots, reminders and monthly investments
                         (non-raising wrappers with optional failure alerts)
```

### Key design rules

- **Money is integer paise** everywhere (DB `BigInteger`, API JSON integers). Rates and
  weights use `Numeric`, never floats. Display formatting lives in `domain/formatting.py`
  and the TypeScript `format.ts`.
- **No hard deletes for financial history** where possible: assets are archived/restored or
  sold, loans are closed; explicit removal endpoints exist for correcting mistakes and are
  audited.
- **Audit everything**: every financial mutation writes an `activity_events` row with
  actor, source (`web` / `agent` / `import`) and before/after context where useful.
- **One transaction per service call**: validation errors do not leave partial writes.
- **Households and roles**: one household can have multiple users with their own logins,
  sessions and roles (`owner`/`member`). Owners manage household administration, users,
  invites, custom views, metal overrides, agent tokens and backups/imports; members share
  the ledger and day-to-day financial modules and manage their own credentials/sessions/OAuth
  grants. Invites are single-use SHA-256-hashed tokens with one-time accept links + optional
  email; deactivation/session revocation immediately invalidates sessions and OAuth grants.
  OAuth MCP tokens and REST agent tokens are bound to a household (explicit mismatched
  `household_id` values rejected, cross-household records denied); bearer tokens work on
  domain endpoints while cookie-only admin routes stay owner-session-only. The static MCP
  fallback keeps legacy parameters.

## Data model at a glance

| Area | Tables |
|---|---|
| Household & access | `households`, `owners`, `custom_views`, `users`, `user_sessions`, `password_reset_tokens`, `household_invites`, `oauth_clients`, `oauth_auth_codes`, `oauth_tokens`, `agent_tokens` |
| Assets & ledgers | `assets`, `asset_valuations`, `disposals`, `business_transactions`, `investment_transactions` |
| Loans | `loans`, `loan_schedule_items`, `loan_payments` |
| Insurance & income | `insurance_policies`, `premium_payments`, `income_records` |
| History & rates | `monthly_snapshots`, `metal_rates`, `activity_events` |

Exact columns and relationships are in [`LLD.md` §5](LLD.md#5-data-model).

## Frontend

```text
apps/web/src/
├── api.ts               Typed fetch wrapper, CSRF header, 401 handling, generated type aliases
├── generated/api.ts     Generated TypeScript API contracts from openapi.json (do not edit)
├── auth.tsx             AuthContext + RequireAuth route guard (login/register/acceptInvite)
├── ownerFilter.tsx      Global household/member/custom-view selection (persisted)
├── invite.ts            Pure invite-link/email-summary/accept-form/role helpers
├── format.ts / labels.ts / metals.ts
├── styles.css           Ledger design system (tokens + components)
├── components/          Layout, Chart, ActivityFeed, ErrorBoundary, OfflineNotice, MetalFields,
│                        AgentAccess, MembersAccess, ImportExport, ui
└── pages/               Login, Register, ForgotPassword, ResetPassword, AcceptInvite, Dashboard,
                         Assets, AssetDetail, Loans, LoanDetail, Insurance, Businesses,
                         BusinessDetail, History, Notifications, Settings, OAuthConsent
apps/web/public/
├── manifest.webmanifest PWA manifest (relative scope/start_url, 192/512/maskable icons)
├── sw.js                Plain-JS service worker template (shell/static cache only; stamped at build)
├── offline.html         Precached offline navigation fallback page
└── icons/               Branded SVG + PNG icons (192/512/maskable, apple-touch, favicon)
apps/web/scripts/
├── stamp-service-worker.mjs  Replaces SW build-version placeholder with a dist content hash
└── generate-api.mjs          Regenerates/checks openapi.json-derived TypeScript contracts
apps/web/openapi.json    Committed snapshot of FastAPI app.openapi() (root scripts/export_openapi.py)
```

Routes: `/`, `/assets`, `/assets/:id`, `/loans`, `/loans/:id`, `/insurance`, `/businesses`,
`/businesses/:id`, `/history`, `/notifications`, `/settings`, `/login`, `/register`,
`/forgot-password`, `/reset-password`, `/accept-invite`, `/oauth/consent`. The SPA is same-origin in
production; there is no CORS middleware by design. The design tokens and component rules
live in [`DESIGN_GUIDE.md`](DESIGN_GUIDE.md).

**Offline model:** production builds register `sw.js` (scope from Vite `BASE_URL`) stamped with
a build-content hash so each changed build produces new worker bytes and versioned caches.
It precaches the validated shell HTML plus extracted same-origin JS/CSS assets, manifest,
icons and `offline.html` (skipping HTML/non-allowlisted URLs), serves navigations/manifest
network-first (updating only the root shell URL for actual shell HTML; never offline/error/
sensitive routes), falls back to cached shell then `offline.html` then a minimal no-store 503,
and cache-first only `/assets/*`, `/icons/*`, `/manifest.webmanifest` (network-first) and
`/offline.html`. Paths are canonicalized app-relative (subpath-safe, decoded/normalized,
encoded separators rejected); it never intercepts/caches `/api`, `/mcp`, `/oauth`,
`/.well-known`, `/health`, `/ready`, docs/OpenAPI, `sw.js`, non-GET/range/authorized/cross-origin
requests or responses with `no-store`/`private` or `Vary: *|Cookie|Authorization` (the
`Set-Cookie` check is defense-in-depth only since browsers hide that header), so authenticated
ledger data and writes always require the network. First install skips waiting and claims
clients; updates wait for old clients to close before activating/deleting old caches. FastAPI
serves the shell/metadata with `no-cache` (revalidation), forces `no-store` on API/MCP/auth/
health and sensitive SPA routes (`/login`, `/register`, `/forgot-password`,
`/reset-password`, `/oauth/consent`), and applies security headers/no-store to `/mcp`
redirects. Vite dev does not register the worker.

## MCP integration

The official `mcp` Python SDK exposes Streamable HTTP at `/mcp/` (the app redirects `/mcp`
→ `/mcp/` for clients that omit the trailing slash). Tools cover reading net worth, assets,
loans and activity plus controlled writes for assets, valuations, disposals, loans,
payments, prepayments and closing. A `wealth://household/summary` resource and asset/loan
resource templates are also available.

Authentication is OAuth 2.1 for MCP (Protected Resource Metadata, authorization-server
metadata, dynamic public client registration, authorization-code + mandatory PKCE S256,
browser consent, scopes `wealth:read`/`wealth:write`, hashed/rotating/revocable tokens bound
to canonical `/mcp/` audience and household) with the optional static bearer token
(`WT_MCP_AUTH_TOKEN`) retained as an optional legacy fallback (must be ≥32 chars if set in
production). Production allows OAuth-only MCP, requires an explicit https
`WT_PUBLIC_BASE_URL`, and `WT_MCP_ENABLED=false` disables all MCP access. Details and
examples: [`API_AND_MCP.md`](API_AND_MCP.md).

## Background jobs

APScheduler runs inside the app process. Implemented jobs refresh gold/silver rates daily
at 10:00 Asia/Kolkata from GoodReturns (or the optional spot provider), revaluing metal
assets while keeping the last good rate on failure; save month-end snapshots at 23:55
IST on the last day of each month; and record daily reminder notifications at 08:00 IST
(EMIs 3 days before, premiums/maturities 30/7/1 days before, monthly valuation/stale checks)
with per-period dedupe and optional Resend-compatible email digests (skipped gracefully when
`WT_EMAIL_API_KEY` is blank); and create due recurring monthly investment contributions at
09:00 IST. `WT_METAL_SCHEDULER_ENABLED=false` pauses all four APScheduler jobs (metal
refresh, snapshots, reminders and monthly investments); manual actions and in-app views
continue to work. Stale asset valuations are computed on read; see
[`LLD.md` §11](LLD.md#11-jobs-built-apscheduler-ist).

## Deployment topology

```text
Internet/LAN ──HTTPS──> Caddy (80/443) ──HTTP──> app:8000 ──> db:5432 (Postgres)
                        [certificates]          [FastAPI + SPA + MCP]   [volume]
                                                │
                                                ├─► redis:6379 (ephemeral rate limits)
                                                └─► optional HTTPS webhooks: error tracking,
                                                    operational alerts (outbound, fail-safe)
```

Health model: `/health` is liveness (process + configured shared rate-limit store ping;
in-memory fallback always ok); `/ready` is readiness (concurrent DB `SELECT 1` + store ping
under one overall deadline, structured `checks`, `no-store`, `/ready/` redirect no-store;
unauthenticated so restrict at proxy/network). Compose's app healthcheck, the image-level
Dockerfile healthcheck and the installer wait on `/ready` (loopback checks send trusted
`X-Forwarded-Proto: https`; public plain HTTP still redirects). Logs are structured
key=value or JSON with request ids; the `compose-smoke` CI job validates the real stack plus
backup/restore flow (see [`OPERATIONS.md`](OPERATIONS.md)).

The Compose stack also runs an ephemeral `redis:7-alpine` service (64 MiB maxmemory +
`allkeys-lru`, no host port/volume) and points `WT_RATE_LIMIT_REDIS_URL` at it so
login/reset/OAuth and general API/agent limits are shared across workers/instances; an
explicitly blank URL falls back to the bounded in-process single-worker store. Redis Lua uses
Redis `TIME` for windows; startup eagerly pings a configured store, `/health` probes it, and
unavailable stores fail closed with HTTP 503. Compose files, Caddy configs, scripts and the
backup/restore flow are documented in [`DEPLOYMENT.md`](DEPLOYMENT.md). Local development is
documented in [`DEVELOPMENT.md`](DEVELOPMENT.md).
