# Development guide

This guide covers local setup, the codebase workflow and the checks used in CI. For
self-hosting with Docker see [`DEPLOYMENT.md`](DEPLOYMENT.md); for architecture see
[`ARCHITECTURE.md`](ARCHITECTURE.md); for settings see [`CONFIGURATION.md`](CONFIGURATION.md).

## Prerequisites

| Tool | Version | Used for |
|---|---|---|
| Python | 3.12+ | backend (`uv` manages a 3.12 toolchain if needed) |
| [`uv`](https://docs.astral.sh/uv/) | latest | Python dependencies and builds (`uv.lock`) |
| Node.js + npm | 22 (>=22.12, CI uses Node 22; see `.nvmrc`) | React SPA (`apps/web`); navigation tests use Node TS type stripping |
| Docker + Compose v2 | 24+ | local PostgreSQL (`docker-compose.development.yml`) and optional container testing |
| [`just`](https://github.com/casey/just) | latest | task shortcuts (`Justfile`); all recipes have plain-command equivalents |

You can skip Docker and `just` if you prefer; see the manual steps below.

## Quick start

```sh
just dev
```

`just dev` performs, in order:

1. `setup`: copies `.env.example` to `.env` if missing.
2. `install`: `uv sync --extra dev`.
3. `infra`: starts PostgreSQL (`localhost:5432`) and Redis (`localhost:6379`) from
   `docker-compose.development.yml`. Local dev leaves `WT_RATE_LIMIT_REDIS_URL` blank
   (in-process fallback); set `WT_RATE_LIMIT_REDIS_URL=redis://localhost:6379/0` in `.env`
   to exercise the shared store.
4. `migrate`: applies Alembic migrations (`alembic upgrade head`).
5. `ui-install`: `npm ci` in `apps/web`.
6. Starts FastAPI with `--reload` on <http://localhost:8000> and Vite on
   <http://localhost:5173> together; Ctrl-C stops both.

| Surface | Dev URL |
|---|---|
| React UI (Vite, proxies `/api` and `/mcp` to `:8000`) | <http://localhost:5173> |
| REST API / OpenAPI | <http://localhost:8000/api/v1> · <http://localhost:8000/docs> |
| MCP (Streamable HTTP) | <http://localhost:8000/mcp/> |
| Health/readiness | <http://localhost:8000/health> · <http://localhost:8000/ready> |

Open <http://localhost:5173> and register the first household (password 12+ characters). In
development Caddy is not involved, so plain HTTP is fine.

### Manual setup (without `just`)

```sh
cp .env.example .env
uv sync --extra dev
docker compose -f docker-compose.development.yml up -d --wait
uv run alembic upgrade head
(cd apps/web && npm ci)

# terminal 1: API
uv run uvicorn wealthtracker.main:app --reload --host 0.0.0.0 --port 8000

# terminal 2: UI
(cd apps/web && npm run dev -- --host 0.0.0.0 --port 5173)
```

### Single-port mode (built SPA + API + MCP)

```sh
just serve        # builds apps/web/dist, then uvicorn on :8000
```

or manually `(cd apps/web && npm run build)` then `uv run uvicorn wealthtracker.main:app --port 8000`.
FastAPI serves real files from `apps/web/dist` and falls back to `index.html` for client
routes such as `/assets` and `/settings`.

### Zero-Docker SQLite

For a quick backend experiment without PostgreSQL:

```sh
WT_DATABASE_URL=sqlite+aiosqlite:///./wealthtracker.db \
WT_AUTO_CREATE_TABLES=true \
WT_METAL_SCHEDULER_ENABLED=false \
uv run uvicorn wealthtracker.main:app --reload --port 8000
```

SQLite is supported as a fallback and for tests; PostgreSQL is the supported deployment
database. With `just`, use `just serve` after setting those variables to also get the UI.

### Resetting local state

- Dev database: `just infra-down` then remove the volume
  (`docker volume rm wealth-tracker-dev_wealthtracker_dev_pgdata`) and re-run `just infra migrate`.
  `just infra-down` keeps data; `docker compose -f docker-compose.development.yml down -v` wipes it.
- SQLite: delete `wealthtracker.db` (gitignored) and start with `WT_AUTO_CREATE_TABLES=true`.
- Frontend/build caches: `rm -rf apps/web/dist apps/web/node_modules` then `just ui-install ui-build`.
- `.env` can be recreated from `.env.example` (local development values are non-secret).

## Repository layout

```text
src/wealthtracker/     Python package (FastAPI app + CLI)
  domain/              pure math and rules; strict mypy; no I/O
  services/            transactional business operations + audit
  api/routes/          REST endpoints under /api/v1
  auth/                passwords, cookies, CSRF, tokens, shared/in-memory rate limiting
  mcp/server.py        MCP tools and resources
  oauth.py             OAuth 2.1 metadata/PKCE/redirect/hashed token helpers
  jobs/                APScheduler (metal-rate refresh, month-end snapshots, reminders,
                       monthly investments)
  models.py            SQLAlchemy 2.0 ORM (27 application tables)
  schemas.py           Pydantic v2 request/response models
  config.py            Settings (WT_* env vars) + production guardrails
  security.py          HTTPS redirect, headers/CSP/no-store, rate limits/body caps, MCP bearer gate
  request_context.py   single owner of request-ID validation/generation, ContextVar + X-Request-ID middleware
  errors.py            structured REST error envelopes, protocol shapes and safe error logging
  observability.py     structured log formatters/filters/redaction + access log, /ready DB probe,
                       optional error tracking + operational alert webhooks (delegates request IDs)
  resources.py         Locate bundled SPA build and migrations
  cli.py               `wealth-tracker serve|migrate`
apps/web/              React 19 + TypeScript + Vite SPA
  openapi.json         committed FastAPI OpenAPI schema snapshot
  src/api.ts           typed fetch wrapper (cookies, CSRF, 401 hook) + schema aliases
  src/generated/api.ts generated TypeScript data contracts (do not edit)
  src/auth.tsx         AuthContext + RequireAuth
  src/ownerFilter.tsx  global household/member/custom-view selector
  src/components/      Layout, Chart/charts, SearchPalette, ActivityFeed, ErrorBoundary,
                       MetalFields, AgentAccess, MembersAccess, ImportExport, icons, ui primitives
  src/pages/           Login, Register, ForgotPassword, ResetPassword, AcceptInvite, Dashboard,
                       Assets, AssetDetail, Loans, LoanDetail, Insurance, Businesses,
                       BusinessDetail, History, Notifications, Settings, OAuthConsent
  src/styles.css       base primitives (legacy reference)
  src/theme.css        active clean blue Inter design system tokens/components
  e2e/                 Playwright specs, auth setup and shared fixtures/support
  playwright.config.ts Playwright projects: setup, desktop chromium, 390px mobile-chromium
  tsconfig.e2e.json    TypeScript config for Playwright config/specs (`npm run typecheck:e2e`)
  scripts/run-e2e.mjs  builds SPA, starts single-port FastAPI on temp SQLite, runs E2E, cleans up
  scripts/generate-api.mjs  regenerates/checks snapshot-derived TypeScript contracts
scripts/export_openapi.py  exports/checks apps/web/openapi.json from FastAPI app.openapi()
migrations/            Alembic environment + 18 revisions (PostgreSQL/SQLite)
tests/
  unit/domain/         pure math tests (money, amortization, net worth, disposal, returns…)
  integration/         API, service, MCP, security and packaging tests (SQLite)
scripts/               bootstrap.sh, backup.sh, restore.sh, docker-entrypoint.sh,
                       smoke_compose.sh (throwaway Compose stack + backup/restore validation)
install.sh             interactive home-lab installer
deploy/caddy/          optional Caddyfile examples (automatic + internal CA)
docs/                  documentation (index: docs/README.md), incl. screenshots and OPERATIONS.md
.github/               CI and GHCR/Docker Hub publish workflows, issue/PR templates
docker-compose.yml     home-lab stack (published Docker Hub image by default + Postgres + Caddy HTTPS; WT_IMAGE override)
docker-compose.build.yml  local build override for docker-compose.yml
docker-compose.development.yml  local development Postgres + Redis
Dockerfile             multi-stage image (non-root, healthcheck)
hatch_build.py         wheel build hook: build SPA + bundle static and migrations
```

For a guided tour of how requests flow and where features live, read
[`ARCHITECTURE.md`](ARCHITECTURE.md). Detailed rules and roadmap live in [`LLD.md`](LLD.md);
feature specifications are in the other docs under `docs/`.

## Backend development

### Conventions

- Money is **integer paise** (`BigInteger` columns, `Paise` newtype in domain, JSON integers).
  Never use floats for money; rates/weights use `Decimal`/`Numeric`.
- Business math belongs in `domain/` (pure, unit-testable). Services orchestrate
  transactions, load/save ORM models and write `activity_events`. Routes only validate and
  delegate.
- Every household-scoped query must filter by `household_id` from the authenticated user;
  never trust client-supplied household/owner IDs for isolation.
- Service functions raise `DomainError` (400; upload/full-backup subclasses may carry
  `status_code` 413/415/422) or `NotFoundError` (404); Pydantic handles 422. REST error
  responses use the structured envelope `{"error": {"code", "message", "details",
  "request_id"}, "detail": ...}` via `errors.py` (legacy `detail` kept for compatibility);
  request IDs come from `request_context.py`; error logging/access logs share that ID. Do not
  add ad-hoc `JSONResponse` error payloads for REST routes except documented OAuth/MCP
  protocol shapes.
- Add an `activity_events` row for financial mutations (`services/audit.py`).
- Uploaded binaries live under `WT_UPLOADS_DIR` (images at root, document attachments in
  `documents/`; both private UUID filenames and `0700`/`0600` permissions). Metadata is in
  `asset_images`/`entity_documents`; never embed binaries in JSON exports. Back/restore and
  orphan-cleanup helpers must cover both trees (`tests/integration/test_uploads_archive.py`).
- Pydantic schemas in `schemas.py`; password fields use `SecretStr` and should never be
  logged.
- No raw string SQL with user input; use SQLAlchemy expressions/parameters.

### Adding or changing an endpoint

1. Add/adjust Pydantic schemas (`schemas.py`).
2. Implement the rule in `domain/` if it is pure calculation; extend the service in
   `services/` (transaction + audit).
3. Add the route in `api/routes/` with auth dependency (`api/deps.py`). Unsafe routes are
   automatically covered by CSRF/Origin middleware.
4. Add tests in `tests/integration/test_*_api.py` (household isolation, validation errors,
   happy path) and domain tests in `tests/unit/domain/` where relevant.
5. If the schema changed, regenerate the committed OpenAPI snapshot and TypeScript contracts:
   `npm --prefix apps/web run generate:api` (or `cd apps/web && npm run generate:api`).
   The exporter imports `wealthtracker.main:app` in isolation; it needs the backend
   environment (`.venv/bin/python` or `WT_PYTHON`), not a running server/DB/Redis.
6. Update the relevant form/detail page and, if the endpoint returns a plain dict/list or
   changes a UI-only union, the explicit type in `apps/web/src/api.ts`; then update the
   endpoint catalogue in [`LLD.md`](LLD.md) and feature docs as needed.

### Database migrations

Models are in `src/wealthtracker/models.py`; revisions in `migrations/versions/`. The current
head is `c8f2a6d4e1b9` (18 revisions; `migrations/env.py` reads `WT_DATABASE_URL`; issues #28 and #47 add no migration).

```sh
just revision "add quantity to assets"   # uv run alembic revision --autogenerate -m "..."
# review the generated file; add data migrations/backfills as needed
just migrate                             # uv run alembic upgrade head
```

- Do not edit migrations that have already been applied to a shared database; add a new one.
- Migrations must work on PostgreSQL (deployment) and SQLite (tests/fallback). Avoid
  PostgreSQL-only DDL unless guarded.
- Test both upgrade and, where practical, downgrade on a disposable database. The test
  suite exercises migrations via `tests/integration/test_packaging.py` on SQLite.
- The wheel bundles `migrations/` at `wealthtracker/migrations`; `wealth-tracker migrate`
  finds it automatically from an installed package.
- Production requires `WT_AUTO_CREATE_TABLES=false`; Compose runs migrations automatically
  on app startup.

## Frontend development

The SPA lives in `apps/web` (React 19, TypeScript strict, Vite, React Router 7; no UI kit or
state library). Styling follows the clean blue design system in
[`DESIGN_GUIDE.md`](DESIGN_GUIDE.md) (Inter typography, white canvas, `#2F6FBD` primary,
bordered cards; CSS tokens in `src/theme.css` loaded after base `src/styles.css`).

```sh
cd apps/web
npm ci
npm run dev          # Vite dev server, proxies /api and /mcp to localhost:8000
npm run build        # tsc --noEmit && vite build && stamp dist/sw.js -> apps/web/dist
npm run typecheck    # tsc --noEmit for src + tsc -p tsconfig.e2e.json (Playwright config/e2e)
npm run typecheck:e2e  # E2E TypeScript only
npm run generate:api  # export FastAPI OpenAPI snapshot + regenerate src/generated/api.ts
npm run check:api     # verify snapshot vs FastAPI app AND generated TS (needs backend Python deps)
npm run check:api:types  # verify only generated TS vs committed openapi.json (Node-only)
npm run test:api      # snapshot/generated-contract/alias guard tests (Node)
npm run test:navigation  # safe next-route navigation tests
npm run test:sw      # service-worker cache/offline policy tests (Node)
npm run test:appupdates  # in-app version comparison, SW update and reload helper tests (Node)
npm run test:chart   # net-worth chart scale/nearest-point tests (Node)
npm run test:donut   # allocation donut geometry/hit-test/placement + interaction state tests (Node)
npm run test:realestate  # real-estate area × rate BigInt/limits/note/history tests (Node)
npm run test:classes  # asset class labels, defaults, group mappings, prototype-key and shared-fixture parity tests (Node)
npm run test:ledger  # member investment sub-ledger helper tests (selection, ownership notices, XIRR coverage) (Node)
npm run test:summary  # Assets summary filter/search, signed gain/loss (incl. no-buy-price jewellery) and XIRR card helpers (Node)
npm run test:deposits  # FD/RD deposit formulas/preview BigInt tests (Node)
npm run test:invite  # household invite helpers: role/email/link/email-status/accept-form validation (Node)
npm run test:fullbackup  # Full backup UI validation/limits helper tests (Node)
npm run test:e2e    # Playwright browser E2E against built single-port app (temp SQLite)
npm run preview      # serve dist on :4173 with proxy
```

- All API calls go through `src/api.ts` (`request<T>`), which adds `X-CSRF-Token` from the
  readable `wt_csrf` cookie and handles 401 via the auth hook. In development Vite proxies
  `/api` and `/mcp` to FastAPI on port 8000; `changeOrigin` is allowed by the backend's
  development Origin allowlist.
- API types are generated from the FastAPI schema: `scripts/export_openapi.py` writes the
  canonical committed snapshot `apps/web/openapi.json`, and `apps/web/scripts/generate-api.mjs`
  runs `swagger-typescript-api` (data contracts only, union enums, sorted types) from that
  snapshot to produce `apps/web/src/generated/api.ts`. `src/api.ts` keeps the runtime
  fetch/CSRF/401/download/XHR helpers and aliases the generated contracts; response aliases
  use `RequiredFields` because FastAPI marks defaulted fields optional in OpenAPI even
  though responses always include them, and `ReplaceField`/`OptionalField` preserve strict
  request contracts (required `PolicyCategory` on create, optional enum policy updates
  without null, and `Record<string, unknown>` for `details`/`collateral`). Explicit types
  remain only for dict-returning OAuth endpoints (`OAuthToken`, `OAuthConsentDetails`) and
  UI-only unions/filters (`DocumentEntityKind`, `LoanStatusFilter`, `PolicyCategory`,
  `PremiumFrequency`, `PrepaymentMode`). `apps/web/tests/types/apiContract.ts` is included
  by `tsconfig.json` as a compile-time guard for request enum/nullability and dictionary
  strictness.
- Keep pages keyboard-accessible and mobile-first; the shell switches at 1024px and cards/
  page padding switch at 768px, with a 390px mobile layout smoke-tested. Installed-app polish:
  keep `viewport-fit=cover`, the white `theme-color`/`default` iOS status bar style and the
  manifest link in `apps/web/index.html`; use `env(safe-area-inset-*)` with `max()`/`calc()`
  fallbacks for top bar, page side padding (base rule covers 769px-1024px landscape),
  sidebar, bottom nav, floating Add button, sheets and sticky/fixed panels in `theme.css`;
  keep standalone chrome non-selectable with content and form controls selectable. The
  offline banner reserves the top inset itself (directly or inside `.app-notices`) and
  resets the shared `--safe-top` value, while the sticky top bar and sidebar remain offset
  below the notice stack without double-padding or overlapping. `BrowserRouter` owns history
  (no popstate override), so Android back
  navigates between sub-pages and detail pages return to their lists; sheets close on route
  change, Escape or backdrop. `npm run test:pwamobile` guards the metadata/CSS and mobile E2E
  covers simulated portrait/landscape safe areas and back navigation.
- Auth state is `src/auth.tsx`; global owner/custom-view state is `src/ownerFilter.tsx`.
  Money formatting helpers are in `src/format.ts`; real-estate area × rate parsing/preview
  helpers (exact BigInt half-up) are in `src/realEstate.ts`; Assets summary filter/search,
  signed gain/loss and XIRR-card label/hint helpers are in `src/assetSummary.ts`.
- When adding API fields, run `npm run generate:api` from `apps/web` (or
  `npm --prefix apps/web run generate:api` from the repo root), then update the relevant
  form/detail page. The pytest snapshot test catches backend schema changes that were not
  committed; `npm run check:api`/`check:api:types` catches stale or manually edited generated
  TypeScript. Do not hand-edit `openapi.json` or `src/generated/api.ts`, and never commit
  manual changes to `apps/web/dist`.
- PWA/offline changes live in `apps/web/public/` (`manifest.webmanifest`, `sw.js`,
  `offline.html`, `icons/`), `scripts/stamp-service-worker.mjs`,
  `src/components/OfflineNotice.tsx`, `src/components/UpdateBanner.tsx`,
  `src/appUpdate.ts`, `src/components/AppUpdatesCard.tsx`, `src/installPrompt.ts` and
  `src/components/InstallAppCard.tsx`. `npm run build` stamps the
  `__WT_BUILD_VERSION__`
  placeholder in `dist/sw.js` with a content hash of the built dist (including the SW
  template), so changed builds automatically produce new `sw.js` bytes and new
  `wealth-tracker-shell-<hash>`/`wealth-tracker-assets-<hash>` cache names; do not manually
  bump a cache version. The worker canonicalizes app-relative paths (subpath `BASE_URL`
  scope, decoding/dot normalization, rejecting encoded separators) and must keep excluding
  `/api`, `/mcp`, `/oauth`, `/.well-known`, `/health`, `/ready`, docs/OpenAPI, `sw.js`, non-GET/range/
  auth/cross-origin requests and `no-store`/`private`/`Vary: *|Cookie|Authorization`
  responses; never cache authenticated data. Shell navigations/manifest are network-first
  (shell updates only for validated shell HTML, skipping sensitive routes and offline/error
  pages); cache-first is restricted to `/assets/`, `/icons/`, `/manifest.webmanifest` and
  `/offline.html`, leaving all other same-origin GETs network-only. First install uses
  `skipWaiting()` + activate cleanup/`clients.claim()`; updates stay waiting, post
  `{ type: 'SW_UPDATE_AVAILABLE', version }` to window clients, answer `GET_VERSION` queries,
  and activate/delete old caches only after each page posts `{ type: 'SKIP_WAITING' }` or old
  clients close. `UpdateBanner` listens for that message (and `controllerchange`), shows
  Reload and Dismiss actions, remembers dismissal per version in sessionStorage for the tab,
  and reloads once after sending `SKIP_WAITING` to a worker that is actually waiting/installing.
  If no waiting worker exists or posting fails, it reloads immediately; a `controllerchange`
  from another tab updating also reloads an open banner once. `Settings → App → App updates`
  (`AppUpdatesCard`) reuses the same helpers to compare `__APP_VERSION__` with public
  `GET /api/v1/version`, detect a waiting worker on mount, and reload once (with a shared reload
  guard) after updating; see [`CLIENT_UPDATES.md`](CLIENT_UPDATES.md). `OfflineNotice` is shown
  for `navigator.onLine === false` or API network failures and says figures may be out of date.
  `Set-Cookie` checks are defense-in-depth only (browsers hide it from SW responses); backend
  `no-store`/`private` headers are authoritative.

### OpenAPI snapshot and generated TypeScript types

```sh
# from the repo root (omit --prefix inside apps/web)
uv run python scripts/export_openapi.py --check   # snapshot-only check
npm --prefix apps/web run generate:api            # regenerate snapshot + generated TS
npm --prefix apps/web run check:api               # full sync check (Python + Node)
npm --prefix apps/web run check:api:types         # Node-only generated-TS check
npm --prefix apps/web run test:api                # snapshot/core-shape/alias guard tests
```

- `scripts/export_openapi.py` adds `src/` to `sys.path`, clears `WT_*` environment variables,
  changes to an empty temp cwd, and disables bytecode writes before importing
  `wealthtracker.main:app` and calling `app.openapi()`. It never starts uvicorn, opens a
  database connection, or requires PostgreSQL/Redis; JSON is emitted with `indent=2`,
  `sort_keys=True`, and a trailing LF newline. Snapshot reads use `newline=""` and writes
  use `newline="\n"` so CRLF drift is detected rather than normalized. The Python test
  `tests/unit/test_openapi_schema.py` runs the exporter in an isolated subprocess (including
  ambient `WT_*`/`.env` overrides) and verifies temp stale/CRLF/backend-mutation copies fail.
- `scripts/generate-api.mjs` invokes that exporter for write/check modes (Python interpreter
  selection: `WT_PYTHON`, then `.venv/bin/python`, then `python3`), then calls
  `swagger-typescript-api` 13.15.0 programmatically with fixed options
  (`generateClient: false`, `generateRouteTypes: false`, `enumStyle: 'union'`,
  `sortTypes: true`) and compares/writes `apps/web/src/generated/api.ts`. It prepends only
  the auto-generated header (no `@ts-nocheck`/`eslint-disable`); two runs are byte-identical
  (verified with repeated hashes and stale-file failure checks). Optional `--schema <path>`
  and `--output <path>` flags support temp-copy checks. `openapi-typescript` 7.13.0 was
  evaluated first but its TypeScript compiler API dependency fails under this project's
  TypeScript 7.1.2. `swagger-typescript-api` 13.15.0 has no `peerDependencies`; it pins
  `typescript` `^6.0.3` as a regular nested dependency used for generation while the app
  keeps TypeScript 7.1.2.
- `apps/web/src/generated/api.ts` is type-only and erased by the build, so runtime request
  behavior (cookies, CSRF, 401 hook, error extraction, downloads, XHR uploads) stays in
  `apps/web/src/api.ts`. `npm run test:api` (`apps/web/tests/apiClient.test.mjs`, 5 tests)
  asserts core paths/schemas/fields, that `api.ts` consumes generated aliases rather than
  duplicating those interfaces, and that temp-copy generated-TS/snapshot drift makes the
  check exit nonzero. `apps/web/tests/types/apiContract.ts` (included in `npm run typecheck`
  and `npm run build`) guards policy request enums/requiredness and dictionary fields at
  compile time. Limitations: wrapper path/method strings are not compile-time checked
  against OpenAPI operations, and endpoints whose handlers return plain dicts/lists rather
  than Pydantic models are not in `components.schemas` (the OAuth token/consent-details
  interfaces stay explicit).

### Browser E2E

The Playwright suite (`apps/web/e2e`, config `apps/web/playwright.config.ts`) exercises the
built SPA served single-port by FastAPI against a throwaway SQLite database:

```sh
cd apps/web
npm run test:e2e                  # builds dist, starts temp server, runs Playwright, cleans up
WT_E2E_SKIP_BUILD=1 npm run test:e2e   # reuse an existing apps/web/dist
PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH=/usr/bin/chromium npm run test:e2e  # system Chromium
just e2e                          # root shortcut
```

`scripts/run-e2e.mjs` builds the SPA by default, picks a free loopback port, creates a temp
directory, and starts uvicorn with `cwd` set to that temp directory plus `PYTHONPATH`
pointing at the checkout `src/`, so a developer `.env` in the repo root is never loaded.
It clears inherited `WT_*` variables, sets `WT_ENVIRONMENT=development`, a temp
`WT_DATABASE_URL=sqlite+aiosqlite:///...`, `WT_AUTO_CREATE_TABLES=true`, a temp
`WT_UPLOADS_DIR`, `WT_METAL_SCHEDULER_ENABLED=false`, blank `WT_EMAIL_API_KEY`, a random
`WT_SECRET_KEY` and a temporary `WT_MCP_AUTH_TOKEN`, then waits for `/health`. The
Playwright child environment also omits inherited `WT_*` vars and receives only
`WT_E2E_BASE_URL`, `WT_E2E_MCP_TOKEN` and (when set) `WT_E2E_CHROMIUM_EXECUTABLE_PATH`.
The runner tracks all child process trees (build, uvicorn, Playwright/Chromium), terminates
them on normal exit or SIGINT/SIGTERM (POSIX process groups; `taskkill /T` on Windows), and
always removes the temp directory/database/uploads. No live PostgreSQL, GoodReturns, email
or external network is used. Windows support uses `shell: true` only for `.cmd` shims and
normalizes the SQLite URL path; POSIX is the validated path.

Playwright projects: `setup` registers the first household through the UI and saves session
state (`e2e/.auth/`, gitignored); `chromium` runs desktop specs at 1440x1000; `mobile-chromium`
runs `mobile.spec.ts` at 390x844. The config uses `Asia/Kolkata`, one worker, `retries: 1` in
CI (`0` locally), trace `retain-on-failure`, screenshots `only-on-failure` and `video: off`.
Contexts block service workers (`serviceWorkers: 'block'`) and abort every request outside the
single-port test origin (Google Fonts fall back to system fonts). Tests fail on uncaught
`pageerror`, unexpected console errors (expected blocked/external font noise and deliberate
4xx API validation responses are filtered) and same-origin 5xx responses; fresh contexts use
the same `openFreshPage` diagnostics wrapper. Auth state, reports and traces are gitignored
and explicitly excluded from the sdist (`pyproject.toml` excludes `/apps/web/e2e/.auth`,
`/apps/web/playwright-report`, `/apps/web/test-results` and `/apps/web/blob-report`), so
`e2e/.auth/state.json` can never be packaged. Failures write `apps/web/test-results`
(trace/screenshot) and `apps/web/playwright-report` (HTML report). Coverage includes auth
(register, login/wrong password, logout, change password + sign-in with the new password,
client-side forgot/reset validation without sending mail), real-estate assets (add, edit,
property-rate update, totals/net worth, archive/restore, search/filter/XIRR with a second
asset excluded), loans (schedule, mark EMI paid, prepayment/payment history), insurance
(create, mark premium paid/advance next due), business capital-account ledger,
stocks/investment account + member sub-ledger + monthly plan, custom views/owner filter/
income/metal override (retry-safe owner income API assertions, persisted member filter,
unassigned asset exclusion and combined-view net worth matched against the scoped API),
REST health/OpenAPI/login/agent-token lifecycle, MCP Streamable HTTP
initialize/tools/list/tools/call with the static test token, 390px mobile
navigation/cards/dialogs/overflow checks and keyboard skip-link/search-palette Escape smoke.

CI uses `npx playwright install --with-deps chromium`; browser binaries are never committed.
When Playwright's browser is unavailable (e.g. a sandbox with system Chromium), set
`PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH` (or `WT_E2E_CHROMIUM_EXECUTABLE_PATH`) to an executable
path; `WT_E2E_PYTHON` overrides the interpreter (default `.venv/bin/python`), `WT_E2E_PORT`
fixes the loopback port, and `WT_E2E_SKIP_BUILD=1` reuses `dist/`. The runner passes extra
arguments after `--` to `playwright test`, e.g.
`npm run test:e2e -- --grep "register the first household|mobile"` (include the setup spec
title so a filtered run still runs the registration project before dependent specs).

## Tests and quality gates

```sh
just test        # uv run pytest -q (full unit + integration suite)
just test-cov    # coverage report (pytest-cov)
just lint        # uv run ruff check . (line length 120, py312 rules)
just typecheck   # uv run mypy src (strict checks on domain)
just check       # lint + typecheck + test + ui-check-api + ui-test + ui-build
just ui-check-api  # Node-only: generated API types match openapi.json
just ui-generate-api  # regenerate openapi.json + generated API types from FastAPI
just e2e         # Playwright browser E2E (built SPA + temp SQLite; needs Chromium)
just smoke-compose  # ./scripts/smoke_compose.sh (Docker daemon; Compose stack + backup/restore)
just smoke-staging  # WT_SMOKE_BASE_URL=https://... script probe (no Docker)
just format      # uv run ruff format . (optional; check what it touches first)
```

- Tests use SQLite in memory (`tests/integration/conftest.py`), `httpx.ASGITransport` and
  `pytest-asyncio` (`asyncio_mode = "auto"`). No network calls: metal provider tests
  monkeypatch HTTP clients/responses. Shared rate-limit tests use `fakeredis[lua]` (in-memory
  Redis-compatible server/client) with a faked Redis server `TIME` clock (units) and
  deterministic in-memory clocks; no live Redis is required or contacted. See
  `tests/unit/test_rate_limit.py` and `tests/integration/test_rate_limit_shared.py`.
  `WT_RATE_LIMIT_REDIS_URL` is scrubbed from the test environment by `tests/conftest.py` so
  the default remains the in-memory fallback.
- OpenAPI/client contract tests: `tests/unit/test_openapi_schema.py` (3 tests) runs the
  exporter in an isolated subprocess under custom `WT_*`/`.env`, and verifies temp stale,
  CRLF and backend-mutation snapshots fail; `apps/web/tests/apiClient.test.mjs`
  (`npm run test:api`, 5 tests) verifies core OpenAPI paths/schemas, generated TypeScript
  fields, `api.ts` aliases and temp generated-TS/snapshot drift failure modes. The
  compile-time guard `apps/web/tests/types/apiContract.ts` is part of `npm run typecheck`.
  `npm run check:api` verifies both files locally; CI runs the Python check in the backend
  job and `npm run check:api:types` in the Node-only frontend job.
- Observability/ops tests live in `tests/unit/test_observability.py`,
  `tests/integration/test_observability_ops.py`, `tests/integration/test_observability_scripts.py`
  and `tests/unit/test_config.py` (request-id validation/context/log filters/formatters,
  `/health` + `/ready` DB/store failure paths, safe error-tracking payloads with mocked
  transports, scheduler/backup/restore alerts with fake transports/curl/docker, no live
  network). `/ready` is covered in Playwright's health smoke as well.
- Security tests live in `tests/integration/test_security.py`; OAuth 2.1/MCP scope and
  household-binding tests in `tests/integration/test_oauth_mcp.py`; REST agent-token tests in
  `tests/integration/test_agent_tokens.py`; password-reset tests in
  `tests/integration/test_password_reset.py`; reminder tests in
  `tests/integration/test_reminders_service.py` and `tests/integration/test_notifications_api.py`;
  recurring monthly investments in `tests/integration/test_monthly_investments.py`; CSV import
  in `tests/integration/test_csv_import_api.py`; OAuth/password-reset migration tests in
  `tests/integration/test_oauth_migration.py` and
  `tests/integration/test_password_reset_migration.py`; packaging/CLI tests in
  `tests/integration/test_packaging.py`.
- Browser E2E specs live in `apps/web/e2e/` and run via `npm run test:e2e` / `just e2e`
  (see Browser E2E above); they are separate from the fast Node/Python suites and run in the
  dedicated CI `e2e` job.
- `ruff` is the linter; no formatter is enforced by CI beyond `ruff check`. TypeScript is
  strict and `npm run build` fails on type errors.
- Please run `just check` before opening a PR.

### MCP development

- The MCP server is defined in `src/wealthtracker/mcp/server.py` using the official `mcp`
  Python SDK v2 (`MCPServer`), mounted as Streamable HTTP at `/mcp/` (a `/mcp` request is
  redirected 307 to `/mcp/`). Lifespan starts the SDK session manager.
- Auth wrapper in `src/wealthtracker/mcp/auth.py` resolves OAuth access tokens (hashed lookup,
  expiry/revocation/audience checks) and the static `WT_MCP_AUTH_TOKEN` fallback; handlers read
  the per-request principal from the MCP request context. `WT_MCP_ENABLED=false` returns 404.
- In development an empty static token still allows local unauthenticated use; production
  allows OAuth-only MCP, requires explicit https `WT_PUBLIC_BASE_URL`, and (when a static
  fallback token is set) requires it to be ≥32 chars. `WT_MCP_ENABLED=false` disables all
  MCP/OAuth access. Missing request auth context fails closed.
- OAuth helpers and endpoints live in `src/wealthtracker/oauth.py` and
  `src/wealthtracker/api/routes/oauth.py`; model/migration tables are `oauth_clients`,
  `oauth_auth_codes`, `oauth_tokens`.
- Tools reuse services (never raw SQL) and separate read/write scopes: read tools/resources
  require `wealth:read`, write tools require `wealth:write`; unknown tools require write and
  `tools/list` filters by token scopes. OAuth calls bind to the token household and reject
  mismatched `household_id`; `household_id` stays optional for OAuth and legacy-compatible
  for static calls. MCP write services forward `source=agent` and OAuth client actor for
  activity audit markers. Add tests for scope denial, cross-household denial, validation and
  audit. OAuth endpoints enforce per-IP rate limits (shared Redis store using server `TIME`
  when configured, bounded in-process fallback otherwise), body caps and opportunistic
  cleanup. `POST /api/v1/auth/login`, password-reset endpoints and OAuth endpoints use
  dedicated limiters on top of the general limiter, which applies a pre-auth normalized-IP
  bucket to every `/api/*` and `/mcp/*` path plus a per-verified-credential bucket after
  authentication (unvalidated Authorization headers are ignored). A configured shared store
  outage fails closed with HTTP 503; `/health` reports 503 and startup fails if a configured
  store cannot be pinged.
- Run `/docs` for REST OpenAPI; MCP client examples are in [`MCP_SERVER.md`](MCP_SERVER.md) and [`API_AND_MCP.md`](API_AND_MCP.md).

## Packaging and release

The app ships in two forms:

1. **Docker image** (`Dockerfile`): Node stage builds `apps/web/dist`; Python 3.12 stage
   installs locked dependencies via `uv sync --frozen --no-dev` with `WT_SKIP_WEB_BUILD=1`
   (reusing the built SPA), runs as non-root UID 10001, exposes port 8000, has a `/health`
   `HEALTHCHECK`, and starts through `scripts/docker-entrypoint.sh` (applies migrations when
   `WT_RUN_MIGRATIONS=true`). Build with `just docker-build`; try a throwaway SQLite
   container with `just docker-run`.
2. **Python wheel/sdist**:
   ```sh
   just package     # uv build -> dist/wealth_tracker-0.1.0-py3-none-any.whl + .tar.gz
   ```
   `hatch_build.py` builds the SPA (`npm ci` if needed, `npm run build`) and bundles:
   - `apps/web/dist` → `wealthtracker/static/` (the wheel serves the UI with no repo checkout);
   - `migrations/` → `wealthtracker/migrations/`;
   - the `wealth-tracker` console script (`wealthtracker.cli:main`).
   Set `WT_SKIP_WEB_BUILD=1` to skip the npm build when `apps/web/dist` is already built.
   The sdist includes the frontend sources, OpenAPI snapshot, scripts, `public/` PWA assets
   and docs, and excludes `node_modules`/build caches. The wheel contains the stamped `sw.js` (no
   `__WT_BUILD_VERSION__` placeholder), manifest, offline page and all icons. Install the wheel in a clean venv and check
   `wealth-tracker migrate`, `wealth-tracker serve`, `/` and `/health` before releasing.

### Versioning and releases

Wealth Tracker follows [Semantic Versioning](https://semver.org/) (`vMAJOR.MINOR.PATCH`):

- **Patch (`v1.0.1`)**: bug fixes, copy/style tweaks, docs, and small refactors.
- **Minor (`v1.1.0`)**: backwards-compatible features, new API endpoints, or database migrations.
- **Major (`v2.0.0`)**: breaking API, backup-format, or configuration changes.
- **Pre-release (`v1.1.0-rc.1`)**: publishes `:1.1.0-rc.1` and `:sha-*` without moving `:1.1` or `:latest`.

Keep all release version files in sync with `scripts/bump_version.py` (`pyproject.toml`,
`src/wealthtracker/__init__.py`, `apps/web/package.json`, `apps/web/package-lock.json`, and
`apps/web/openapi.json`; `cli.py`, `main.py`, and `mcp/server.py` read `__version__`):

```sh
python3 scripts/bump_version.py 1.0.0
python3 scripts/bump_version.py --check v1.0.0
```

Release steps (fully automated):
1. Merge your PR to `main` (include `feat:` / `release:minor` for a minor bump, or
   `BREAKING CHANGE` / `feat!:` / `release:major` for a major bump; everything else defaults
   to a patch bump).
2. After all CI checks pass on `main`, `.github/workflows/ci.yml` (`tag-and-release` job)
   automatically runs `scripts/bump_version.py`, commits `chore(release): v<X.Y.Z> [skip ci]`
   to `main`, pushes the annotated `v<X.Y.Z>` tag, creates the GitHub Release, and dispatches
   `.github/workflows/publish.yml` so `:X.Y.Z`, `:X.Y`, `:latest`, and `:sha-*` are published
   to GHCR and Docker Hub (`aravindmdy/wealth-tracker`).

### Container publishing (GHCR + Docker Hub)

`.github/workflows/publish.yml` runs on pushes to `main` and `v*` tags. Runs are serialized
per ref with `cancel-in-progress: false` so an in-progress publish is not partially cancelled,
and both jobs have `timeout-minutes: 30`. The workflow default permission is `contents: read`
and it has two independent jobs:

- **`publish-ghcr`** logs in with the built-in `GITHUB_TOKEN`, extracts metadata for
  `ghcr.io/${{ github.repository }}` (job permission `packages: write`) and pushes the same
  tag set as Docker Hub.
- **`publish-dockerhub`** pushes `aravindmdy/wealth-tracker`, adds OCI labels (`title`,
  `description`, `source`, `url`, `documentation`, `licenses`) and manifest annotations
  (`version`, `source`, `url`, `documentation`, `revision`), and syncs the Docker Hub
  short/full repository description from `docs/DOCKERHUB_SHORT_DESCRIPTION.txt` and
  `docs/DOCKERHUB.md` after a successful push (`publish.yml` syncs via
  `scripts/update_dockerhub_metadata.py` using the same gated credentials; the token is
  never printed).

Both metadata-action steps set `flavor: latest=false` and use the same release-oriented tag
rules: stable non-prerelease semver `vX.Y.Z` tags move `latest` (semver-gated rule, so
non-semver `v*` tags do not match); prereleases such as `vX.Y.Z-rc1` publish their exact
semver version plus `sha-*` and never move `latest` or `X.Y`; `X.Y.Z` exact versions; `X.Y`
stable minor line; `main` tracks the default branch; `sha-*` is a commit-pinned tag on every
build. Both jobs build `linux/amd64,linux/arm64` multi-arch images. Docker metadata-action otherwise defaults to
`latest=auto`, so `flavor: latest=false` plus explicit semver/enable expressions keep
prerelease and non-semver tags from touching `latest`/`X.Y`. Tag evaluation is per-workflow:
re-running an older stable `vX.Y.Z` workflow would republish that tag's `latest`/`X.Y`
aliases, so avoid re-running old release tags (prefer pinning exact `X.Y.Z` tags or marking
released tags immutable in GitHub/Docker Hub settings).

Docker Hub credentials are mapped with step-level `env` only on the first gate step (which
checks that both are non-empty and writes `enabled=true|false` to `$GITHUB_OUTPUT`), the
`docker/login-action` step and the metadata-sync step (`DOCKERHUB_USERNAME`,
`DOCKERHUB_TOKEN`). `DOCKERHUB_USERNAME` may be a repository secret or variable
(`secrets.DOCKERHUB_USERNAME || vars.DOCKERHUB_USERNAME`); `DOCKERHUB_TOKEN` must be a
repository secret. There is no job-level credential env, no hard-coded value and no
credential reference in any `if:` expression. All subsequent
checkout/setup-buildx/login/metadata/push/metadata-sync steps are guarded by
`if: steps.gate.outputs.enabled == 'true'`. When either credential is missing, the gate writes a
skip notice to the log and `$GITHUB_STEP_SUMMARY`, the remaining steps skip and the job
stays green, so main builds and the GHCR job are unaffected. Actions follow the publish/CI
convention of release-tag pins (Dependabot updates them) and checkouts disable persisted
credentials. Live image publishing has not been verified in the development sandbox (no
Docker daemon/credentials); metadata files are validated locally and by tests.

**Releases:** update the version in `pyproject.toml`, `apps/web/package.json` and FastAPI,
update `CHANGELOG.md`, commit, then create and push an annotated tag (`vX.Y.Z`). The release
tag publishes `X.Y.Z`, `X.Y`, `sha-*` and moves `latest` (stable tags only). `main` pushes
publish only `main` + `sha-*`; use `WT_VERSION=main` to opt into unreleased builds.

**One-time maintainer setup (outside the repository):**

1. Create or confirm the **public** Docker Hub repository `aravindmdy/wealth-tracker`
   (the first successful push can auto-create it; verify it is public).
2. Create a Docker Hub personal access token for that repository: **Read & Write** is enough
   for image push only, while **Read, Write, Delete** is required for automated repository
   metadata sync (the PATCH API returns HTTP 403 without Delete scope). No account/admin
   scope is required.
3. In GitHub **Settings → Secrets and variables → Actions**, add `DOCKERHUB_USERNAME`
   (`aravindmdy`) as a repository secret or variable and `DOCKERHUB_TOKEN` (the token) as a
   repository secret. Never commit these values, echo them, or put them in `if:` expressions.
4. Push/merge to `main` and verify both jobs (`main`, `sha-*`, synced Docker Hub metadata),
   then push an annotated release tag (`git tag -a v0.1.0 -m "v0.1.0" && git push origin
   v0.1.0`) and verify `0.1.0`, `0.1`, `sha-*` and `latest` on Docker Hub plus the pull-count
   and version badges. If Docker Hub credentials are missing, publishing and metadata sync
   are skipped cleanly; use `WT_IMAGE=ghcr.io/aravindmyd/networth-tracker` (GHCR mirror) or
   the `docker-compose.build.yml` source build. `install.sh` falls back automatically and
   updates `WT_IMAGE` in `.env` only when the GHCR fallback succeeds, logging how to switch
   back.

**Platforms:** images are built for `linux/amd64,linux/arm64` only. `linux/arm64` via QEMU/buildx is
intentionally deferred for now: the multi-stage Node + Python build is slow under QEMU and
cannot be validated in the Docker-less development sandbox; until a native arm64 runner or
tested QEMU job is added, arm64 hosts (e.g. 64-bit Raspberry Pi) should build from source
with `docker-compose.build.yml` (see [`DEPLOYMENT.md`](DEPLOYMENT.md)).

Local users pull the Docker Hub image by default in `docker-compose.yml`
(`WT_IMAGE=aravindmdy/wealth-tracker`, `WT_VERSION=latest` = latest stable release; set
`WT_VERSION=main` for development builds, override with
`WT_IMAGE=ghcr.io/aravindmyd/networth-tracker` for GHCR, or use
`docker-compose.build.yml` for local/arm64 source builds). Validation tests parse the
workflow and Compose YAML, check `flavor: latest=false`, tag rules, metadata-sync/credential
step isolation, Docker Hub metadata files/script and installer fallbacks, and unit-test the
installer `.env` helpers without requiring Docker.

### Resources and static files

- `resources.resolve_static_dir()` checks `WT_STATIC_DIR`, then
  `wealthtracker/static/index.html` (wheel), then `apps/web/dist/index.html` (checkout).
  `main.py` registers the SPA fallback only when a build exists; otherwise the API/MCP still
  run.
- `resources.resolve_migrations_dir()` checks the packaged migrations directory first, then
  the repo `migrations/`.
- Path traversal in static serving is prevented by resolving and checking the candidate stays
  inside the SPA directory.
- `apps/web/public/` (manifest, service worker template, `offline.html`, icons) is copied by
  Vite into `dist/` and therefore bundled in the wheel/sdist; `apps/web/scripts/` is in the
  sdist so the build hook can stamp the SW when building from sdist. `index.html` uses Vite
  `%BASE_URL%` for manifest/icon paths; the service worker is registered only in production
  builds and uses the Vite base as its scope. Backend static serving keeps sensitive SPA
  routes (`/login`, `/register`, `/forgot-password`, `/reset-password`, `/accept-invite`,
  `/oauth/consent`) `no-store`; `/mcp` 307 redirects also receive security headers and
  `no-store`.

## CI

`.github/workflows/ci.yml` runs on pushes to `main` and pull requests:

- **backend:** Python 3.12, `uv sync --extra dev`, `ruff check .`, `mypy src`,
  `pytest -q` (includes the `app.openapi()`-vs-snapshot test), then
  `uv run python scripts/export_openapi.py --check`.
- **frontend:** Node 22, `npm ci`, `npm run check:api:types` (generated TS vs committed
  `openapi.json`; no Python needed), `npm run typecheck` (`tsc --noEmit` for `src` + `tsc -p tsconfig.e2e.json`), `npm run test:navigation`, `npm run test:sw`, `npm run test:chart`, `npm run test:donut`, `npm run test:realestate`, `npm run test:classes`, `npm run test:ledger`, `npm run test:summary`, `npm run test:deposits`, `npm run test:api`, `npm run test:invite`, `npm run test:fullbackup`, `npm run build` (`tsc --noEmit && vite build && stamp SW`).
  Together with the backend snapshot check, CI fails when a backend OpenAPI change is not
  reflected in the committed snapshot or when generated TypeScript drifts from the snapshot.
- **package:** `uv build` and verifies the wheel bundles the SPA (including stamped `sw.js`, manifest, offline page and SVG/PNG/maskable/apple-touch/favicon icons), migrations and CLI.
- **e2e:** Python 3.12 + Node 22, `uv sync --frozen --extra dev`, `npm ci`, `npm run build`,
  `npx playwright install --with-deps chromium`, then `WT_E2E_SKIP_BUILD=1 npm run test:e2e`
  (20-minute timeout). Actions are pinned to the same verified commit SHAs/comments as
  `security.yml`; on failure (`if: ${{ !cancelled() && failure() }}`) it uploads
  `apps/web/playwright-report` and `apps/web/test-results` as `playwright-e2e-artifacts`
  (`if-no-files-found: ignore`, 14-day retention).
- **docker:** builds the Docker image (no push) to catch Dockerfile/Compose regressions.
- **compose-smoke:** runs `./scripts/smoke_compose.sh` on the GitHub Ubuntu runner (Docker
  daemon available): builds a throwaway image, starts app+db+redis+Caddy on random loopback
  ports, waits for `/ready`, registers/uploads, runs `scripts/backup.sh`, mutates data,
  runs `scripts/restore.sh`, verifies restored data/uploads/login and request-id/log checks,
  then tears everything down (25-minute timeout). Checkout is pinned to the same commit SHA
  as the hardened jobs with `persist-credentials: false`; the total run log is uploaded as
  the `compose-smoke-log` artifact only on failure. Sandboxes without a Docker daemon can
  still run the script syntax/external-mode/partial-up cleanup/alert tests locally but must
  let CI perform the real Compose run.

`.github/workflows/security.yml` runs on pull requests, pushes to `main`, weekly (Monday
02:23 UTC) and manual dispatch. Only pull-request runs cancel concurrency; audits time out
after 10 minutes and the container scan after 30. Checkouts disable persisted credentials:

- **python-audit:** exports locked runtime + dev requirements (including platform-marker
  entries; `pip-audit` evaluates markers for the runner OS) to
  `$RUNNER_TEMP/requirements-audit.txt` with
  `uv export --frozen --all-extras --no-emit-project --no-hashes` and runs
  `pip-audit==2.10.1` with `--no-deps --disable-pip --strict`; fails on known
  vulnerabilities.
- **npm-audit:** `npm ci` then `npm audit --audit-level=high` in `apps/web`; fails on
  high/critical advisories.
- **container-scan:** builds the image locally (no push), uploads an SPDX SBOM
  (`sbom-spdx` artifact via `anchore/sbom-action`) when generated (SBOM failure fails the
  job), and scans OS/library packages with Trivy (`HIGH,CRITICAL`, `ignore-unfixed: true`,
  `limit-severities-for-sarif: true`, failing on fixable findings). The last input is needed
  because `trivy-action` otherwise removes the severity filter for SARIF output and lower
  severities could affect the exit code; with it, SARIF and failure gating cover only
  HIGH/CRITICAL. SARIF is saved as the `trivy-sarif` artifact when Trivy produces it
  (including when Trivy exits non-zero on findings); if Trivy fails before writing SARIF,
  no SARIF artifact is uploaded. GitHub Code Scanning ingestion is opt-in via repository
  variable `ENABLE_CODE_SCANNING == 'true'` and is currently disabled (the private repository
  does not have Code Scanning enabled). To enable it, enable Code Scanning/GitHub Advanced
  Security for the repo, then add a repository variable at **Settings → Secrets and
  variables → Actions → Variables → New repository variable** with name
  `ENABLE_CODE_SCANNING` and value `true`. When enabled, Code Scanning upload failures are
  tolerated only on fork pull requests. This is the only job with extra permissions
  (`actions: read` for workflow-run metadata plus `security-events: write` for SARIF on
  private repositories), used when the upload is enabled; no secrets are used.

`.github/dependabot.yml` checks weekly for `uv` (root), npm (`/apps/web`), Docker (`/`) and
GitHub Actions (`/`) updates with `chore(deps)` commit prefixes; minor/patch Python, npm and
Actions updates are grouped, while major and Docker updates open separately. CI/publish
workflows pin actions to release tags except the CI `e2e` job and the security workflow,
which pin actions to verified commit SHAs with version comments (Dependabot updates both
forms). The config is committed, but
Dependabot alerts/security updates and optional Code Scanning/GitHub Advanced Security must
be enabled in the repository's GitHub settings; set repository variable
`ENABLE_CODE_SCANNING=true` after enabling Code Scanning.

Reproduce the dependency audits locally (network is needed for advisory data; Docker is
additionally required for the image scan):

```sh
AUDIT_REQ="${TMPDIR:-/tmp}/requirements-audit.txt"
uv export --frozen --all-extras --no-emit-project --no-hashes --output-file "$AUDIT_REQ"
uvx pip-audit==2.10.1 --requirement "$AUDIT_REQ" \
  --no-deps --disable-pip --strict --progress-spinner off
(cd apps/web && npm ci && npm audit --audit-level=high)
# container scan requires Docker plus Trivy/Syft; see .github/workflows/security.yml
```

`.github/workflows/publish.yml` publishes `ghcr.io/aravindmyd/networth-tracker` (using
`GITHUB_TOKEN`, no extra secrets) and, when `DOCKERHUB_USERNAME`/`DOCKERHUB_TOKEN` repository
secrets are configured, `aravindmdy/wealth-tracker` on Docker Hub (otherwise that independent
job is skipped with a notice; see Container publishing above). Run the same checks locally with
`just check` (plus `just docker-build` if Docker is available).

## Troubleshooting development

| Symptom | Fix |
|---|---|
| `just dev` fails on port 5432 | Another Postgres is running; stop it or change the dev DB URL/port. |
| `docker compose -f docker-compose.development.yml up` errors about `.env` | Run `just setup`, or unset conflicting Compose variables. |
| Login/register returns `403 Origin not allowed` | Use the Vite origin (`http://localhost:5173` / `http://127.0.0.1:5173`), or add your origin to `WT_ALLOWED_ORIGINS`. Check you are not calling the API from a different hostname/port. |
| `POST /api/v1/...` returns `403 CSRF` | Send the `X-CSRF-Token` header equal to the `wt_csrf` cookie; use `src/api.ts` for browser calls. |
| Login works but immediately 401s over a LAN IP in dev | Secure cookies/https assumptions: use HTTPS (production Compose) or localhost for dev. In dev `WT_SESSION_COOKIE_SECURE=false`; check you did not set `WT_ENVIRONMENT=production` locally. |
| `uv run` reinstalls every time / hardlink warning | Cache and project files are on different filesystems; set `UV_LINK_MODE=copy` (already set in Docker) to silence. |
| `/ready` returns 503 in dev | Check DB URL/migrations (`db` field) and shared Redis URL/ping (`rate_limit_store` field); see [`OPERATIONS.md`](OPERATIONS.md). Leave `WT_RATE_LIMIT_REDIS_URL` blank for the single-worker in-memory fallback. |
| Smoke test fails without Docker | `./scripts/smoke_compose.sh` local mode needs a running Docker daemon + Compose v2; use `WT_SMOKE_BASE_URL=https://staging...` for external mode or rely on CI `compose-smoke`. |
| Python can't import `wealthtracker` | Run through `uv run` (syncs editable project) or `uv sync --extra dev`. |
| SPA shows old build in single-port mode | Rebuild with `just ui-build` (or `just serve`), and hard-refresh the browser. |
| Migration errors on SQLite | Some PostgreSQL-specific DDL may need SQLite handling; tests use SQLite, so run `just test` early. |
| MCP calls from Vite dev proxy return 404/405 | Use `/mcp/` (trailing slash); Vite proxies `/mcp` to FastAPI which redirects `/mcp` → `/mcp/`. |
| Tests leave `wealthtracker.db` | SQLite fallback file created by manual runs; it is gitignored and safe to delete. |
