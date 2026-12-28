# Wealth Tracker web

React 19 + TypeScript + Vite single-page app for Wealth Tracker. It is a separate build from
the backend and talks to `/api/v1` with cookie auth (`wt_session`) and CSRF (`wt_csrf` →
`X-CSRF-Token`). In production the built assets in `dist/` are served by FastAPI on the same
origin; in development Vite proxies `/api` and `/mcp` to FastAPI.

## Run locally

Start the backend first (from the repository root). The easiest way is `just dev` at the root,
which starts both the API and this Vite dev server.

```sh
# terminal 1 (repo root) — backend on :8000
uv run uvicorn wealthtracker.main:app --reload --host 0.0.0.0 --port 8000

# terminal 2 (apps/web)
npm ci
npm run dev        # http://localhost:5173, proxies /api and /mcp to localhost:8000
```

Prerequisite: Node.js 22 (>=22.12; CI uses Node 22; navigation tests rely on built-in
TypeScript type stripping; see `.nvmrc` at the repo root). Full setup and contributor
workflow: [`docs/DEVELOPMENT.md`](../../docs/DEVELOPMENT.md).

## Scripts

```sh
npm run dev         # Vite dev server on :5173 with API/MCP proxy
npm run build       # tsc --noEmit && vite build && stamp dist/sw.js -> dist/
npm run typecheck   # tsc --noEmit (app) + tsc -p tsconfig.e2e.json (Playwright config/e2e)
npm run typecheck:e2e  # Playwright config/e2e TypeScript only
npm run generate:api  # export openapi.json from FastAPI + regenerate src/generated/api.ts
npm run check:api     # verify snapshot vs FastAPI app AND generated TS (needs backend Python)
npm run check:api:types  # verify generated TS vs committed openapi.json (Node-only)
npm run test:api      # snapshot/generated-contract/alias guard tests (Node)
npm run test:invite   # household invite helper tests (role/email/link/status/accept-form)
npm run test:navigation  # safe next-route navigation tests
npm run test:sw     # service-worker cache/offline policy tests (Node)
npm run test:chart  # net-worth chart scale + nearest-point tests (Node)
npm run test:donut  # allocation donut geometry/hit-test/placement + interaction tests (Node)
npm run test:realestate  # real-estate area × rate helper tests (Node)
npm run test:classes  # asset class labels/defaults/group/override tests (Node)
npm run test:ledger  # member investment sub-ledger helper tests (Node)
npm run test:summary  # Assets summary filter/search, signed gain/loss and XIRR card helpers (Node)
npm run test:deposits  # FD/RD deposit summary/preview BigInt tests (Node)
npm run test:fullbackup  # full backup UI validation/limit helper tests (Node)
npm run test:e2e    # Playwright browser E2E against built single-port app (temp SQLite)
npm run preview     # serve dist/ on :4173 with API/MCP proxy
```

## Layout

- `openapi.json` — committed FastAPI OpenAPI schema snapshot (`scripts/export_openapi.py`)
- `src/generated/api.ts` — generated TypeScript data contracts (`npm run generate:api`; do not edit)
- `src/api.ts` — typed fetch wrapper, CSRF header, 401 handler and aliases to generated API types
- `src/auth.tsx` — AuthContext (`user`, `login`, `register`, `logout`, `refresh`) and
  `RequireAuth` route guard
- `src/ownerFilter.tsx` — persisted global Household/member/custom-view selection
- `src/format.ts` — `formatInr`, `formatCompact`, `formatPercent`, dates and rupee parsing
- `src/labels.ts`, `src/metals.ts` — display labels and metal/purity helpers
- `src/assetSummary.ts` — Assets filter/search, signed gain/loss and XIRR card helpers
- `src/deposits.ts` — FD/RD deposit preview/validation helpers (BigInt fixed-point mirroring the backend)
- `src/useApi.ts` — small loading/error/reload hook
- `src/components/` — shell (`Layout`), chart, activity feed, `ErrorBoundary`, `OfflineNotice`,
  metal/deposit fields, shared UI primitives
- `src/invite.ts` — pure invite-link/token/email-summary/accept-form helpers
- `src/components/MembersAccess.tsx` — Settings → Members & access owner invite/user/role/session UI (read-only note for members)
- `src/pages/` — Login, Register, ForgotPassword, ResetPassword, AcceptInvite, Dashboard, Assets, AssetDetail, Loans, LoanDetail,
  Insurance, Businesses, BusinessDetail, History, Notifications, Settings (members & access, owners, views, income, metal
  override, sessions, change password, agent access), OAuthConsent
- `src/styles.css` + `src/theme.css` — base primitives and the active clean theme (see
  [`docs/DESIGN_GUIDE.md`](../../docs/DESIGN_GUIDE.md))
- `public/` — PWA manifest, icons, `offline.html` and plain-JS `sw.js` template (copied to `dist/`)
- `scripts/stamp-service-worker.mjs` — stamps `dist/sw.js` with a deterministic build hash
- `scripts/run-e2e.mjs` — builds the SPA, starts FastAPI on a free loopback port with temp SQLite/uploads and runs Playwright, then cleans up
- `scripts/generate-api.mjs` — regenerates/checks `openapi.json`-derived contracts with `swagger-typescript-api`
- `playwright.config.ts` + `e2e/` — Playwright config/fixtures and specs (`setup`, desktop `chromium`, `mobile-chromium`); auth state/reports/traces are gitignored
- `tests/`: Node navigation, service-worker, chart, donut, real-estate, asset-class, member-ledger, asset-summary, deposit, full-backup helper, API-contract, invite and PWA metadata/CSS tests (`npm test` runs all); `tests/types/apiContract.ts` is a compile-time enum/nullability/dictionary/full-backup guard included by `tsconfig.json`

## Browser E2E

Playwright specs run against the production build served single-port by FastAPI with a
throwaway SQLite database, no live network/email/GoodReturns/Postgres and no service worker:

```sh
npm run test:e2e                      # builds dist, starts temp server, runs Playwright, cleans up
WT_E2E_SKIP_BUILD=1 npm run test:e2e  # reuse existing dist/
PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH=/usr/bin/chromium npm run test:e2e  # system Chromium
```

`scripts/run-e2e.mjs` clears inherited `WT_*` variables, sets `WT_ENVIRONMENT=development`,
`WT_AUTO_CREATE_TABLES=true`, temp `WT_DATABASE_URL`/`WT_UPLOADS_DIR`,
`WT_METAL_SCHEDULER_ENABLED=false`, blank `WT_EMAIL_API_KEY`, a temporary `WT_MCP_AUTH_TOKEN`
and random test secrets, runs uvicorn from the temp directory with `PYTHONPATH` pointing at
the repo `src/` (so a repo-root `.env` is not loaded), waits for `/health`, tracks child
process trees, and always stops the server/Playwright and deletes the temp directory. The
Playwright child receives only `WT_E2E_BASE_URL`, `WT_E2E_MCP_TOKEN` and optional
`WT_E2E_CHROMIUM_EXECUTABLE_PATH` (no other inherited `WT_*` vars).
`WT_E2E_PYTHON` overrides the interpreter (default repo `.venv/bin/python`); `WT_E2E_PORT`
fixes the port; `WT_E2E_SKIP_BUILD=1` reuses `dist/`; arguments after `--` pass to
`playwright test` (include the setup title for filtered runs, e.g.
`--grep "register the first household|mobile"`). Contexts block external requests (Google
Fonts fall back to system fonts), use `Asia/Kolkata`, one worker, CI retries 1, trace/
screenshot on failure only and video off; tests fail on uncaught page errors, unexpected
console errors and same-origin 5xx responses, with the same diagnostics wrapper for fresh
contexts. Failures write gitignored `test-results/` (trace/screenshot) and
`playwright-report/`; `e2e/.auth/` and report paths are explicitly excluded from the sdist.
Coverage spans auth (register, login/wrong password, logout, client-side forgot/reset
validation, change password), assets, loans, insurance, business/investment ledgers, custom
views/income/metal override, portable full backup download/restore with images/documents and
destructive confirmation/password validation, REST/MCP smoke, keyboard basics and 390px mobile
flows (including full backup preflight/direct download and card layout). See
[`docs/DEVELOPMENT.md`](../../docs/DEVELOPMENT.md#browser-e2e).

## PWA / offline

Production builds register `sw.js` (scope from Vite `BASE_URL`); Vite dev does not. `npm run
build` runs `scripts/stamp-service-worker.mjs`, replacing the `__WT_BUILD_VERSION__`
placeholder in `dist/sw.js` with a 16-hex content hash of the built dist (including the SW
template) so every changed build produces new `sw.js` bytes and versioned
`wealth-tracker-shell-<hash>` / `wealth-tracker-assets-<hash>` caches. Do not hand-edit the
version.

The worker canonicalizes request paths to app-relative paths (stripping the `BASE_URL`
scope for subpath deployments, decoding/normalizing dot segments, rejecting encoded path
separators/control characters) before applying exclusions and cache allowlists. It never
intercepts/caches `/api`, `/mcp`, `/oauth`, `/.well-known`, `/health`, OpenAPI/docs, `sw.js`,
non-GET/range/authorized/cross-origin requests, or responses marked `Cache-Control:
no-store`/`private` or `Vary: *`/`Cookie`/`Authorization`. (Browsers hide `Set-Cookie` from
SW `Response.headers`; the check is defense-in-depth only and backend `no-store` headers are
authoritative.) Only allowed static paths are cacheable: `/assets/*`, `/icons/*`,
`/manifest.webmanifest` (network-first), `/offline.html` and the shell (`/`/`/index.html`
normalized to the root shell URL). All other same-origin GETs stay network-only.

Navigations are network-first and update the cached shell only when the response is actual
shell HTML (contains `#root` + module script), never for offline/error/sensitive routes
(`/login`, `/register`, `/forgot-password`, `/reset-password`, `/oauth/consent`); offline
falls back to cached shell then `offline.html` then a minimal no-store 503. First install
`skipWaiting()` + activate `clients.claim()`. Updates precache into new-version caches and
stay waiting instead of activating immediately; they post
`{ type: 'SW_UPDATE_AVAILABLE', version }` to open window clients so `UpdateBanner` can show
"A new version is ready." with Reload and Dismiss actions. Dismissal is remembered per `version`
for the tab (sessionStorage), so refreshing with the same worker waiting stays dismissed while
a newer version shows again. Reload posts `{ type: 'SKIP_WAITING' }` only to a worker that is
actually waiting or installing and refreshes once on `controllerchange`; if no waiting worker
exists or the message fails, it reloads immediately. A `controllerchange` caused by another
tab applying the update reloads an open banner once too. Old clients closing also lets the new
worker activate and delete old `wealth-tracker-*` caches. Offline mode is shell/static only:
authenticated ledger data is
never cached and writes need a network connection. `OfflineNotice` shows a status banner when
the browser is offline or an API request fails with a network error, and warns that figures
may be out of date.

In-app installation lives in `src/installPrompt.ts` (captures `beforeinstallprompt`, reports
native prompt outcomes and detects standalone/iOS environments) and
`src/components/InstallAppCard.tsx`. When the browser offers a native prompt or on iOS
(where a sheet explains Share → Add to Home Screen), Settings shows an "App" group with an
"Install app" section in the desktop sub-navigation and mobile accordion. The section is
hidden when already running standalone, when installation is dismissed with "Not now"
(remembered in `localStorage` for 30 days) or when the browser offers no install path.

Mobile and installed-app polish: `index.html` sets `viewport-fit=cover` on the viewport
meta, keeps `apple-mobile-web-app-capable`, `apple-mobile-web-app-status-bar-style="default"`
(light status bar matching the white top bar), `theme-color="#FFFFFF"` and the manifest link.
`src/theme.css` applies `env(safe-area-inset-*)` padding with `max()`/`calc()` fallbacks to
`.topbar`, `.sidebar`, `.page` (including 769px-1024px landscape), `.mnav`, `.fab`, bottom
sheets, fixed panels and deep-link scroll offsets, leaving the layout unchanged when insets
are zero. In `display-mode: standalone`, overscroll/pull-to-refresh is contained and text
selection is disabled on shell chrome (`.sidebar`, `.topbar`, `.mnav`, buttons) while `.main`
content and form controls stay selectable. When the offline banner is shown (directly or
inside an `.app-notices` wrapper) it reserves the top inset itself and resets the shared
`--safe-top` value, so the sticky top bar and sidebar stay offset below the notice stack
without a double gap or overlap. Routing uses React Router's `BrowserRouter` with no popstate
overrides, so the Android back
gesture/button follows browser history between sub-pages (asset and loan details return to
their lists); open sheets and panels close on route change, Escape or backdrop.
`npm run test:pwamobile` checks the metadata and CSS, and mobile E2E simulates portrait
(47px top / 34px bottom) and landscape (47px left/right / 21px bottom at 844x390) safe-area
insets and verifies back navigation.

API types are generated from the FastAPI OpenAPI snapshot: `openapi.json` is exported by
`../../scripts/export_openapi.py` and `src/generated/api.ts` is generated by
`scripts/generate-api.mjs` using `swagger-typescript-api` 13.15.0 (data contracts only).
`src/api.ts` keeps the runtime fetch/CSRF/401/download/XHR helpers and aliases the generated
contracts; explicit types remain only for dict-returning OAuth response shapes and UI-only
unions. Run `npm run generate:api` when backend schemas change; `npm run check:api` verifies
the snapshot against the live FastAPI schema and the generated TS against the snapshot, while
`npm run check:api:types` runs the Node-only generated-TS check used by CI. Never hand-edit
`openapi.json` or `src/generated/api.ts`. Money values are integer paise on the wire and
formatted for display in the UI. The app uses cookie auth with same-origin requests (no
CORS), and Vite's dev server origin is allowed by the backend's development Origin check.
