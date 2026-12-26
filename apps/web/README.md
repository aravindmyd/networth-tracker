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
npm run typecheck   # tsc --noEmit
npm run test:navigation  # safe next-route navigation tests
npm run test:sw     # service-worker cache/offline policy tests (Node)
npm run test:chart  # net-worth chart scale + nearest-point tests (Node)
npm run test:donut  # allocation donut geometry/hit-test/placement + interaction tests (Node)
npm run test:realestate  # real-estate area × rate helper tests (Node)
npm run test:classes  # asset class labels/defaults/group/override tests (Node)
npm run test:ledger  # member investment sub-ledger helper tests (Node)
npm run test:summary  # Assets summary filter/search, signed gain/loss and XIRR card helpers (Node)
npm run test:deposits  # FD/RD deposit summary/preview BigInt tests (Node)
npm run preview     # serve dist/ on :4173 with API/MCP proxy
```

## Layout

- `src/api.ts` — typed fetch wrapper, CSRF header, 401 handler, API request/response types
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
- `src/pages/` — Login, Register, Dashboard, Assets, AssetDetail, Loans, LoanDetail,
  Insurance, Businesses, BusinessDetail, History, Settings (owners, views, income, metal
  override, change password)
- `src/styles.css` + `src/theme.css` — base primitives and the active clean theme (see
  [`docs/DESIGN_GUIDE.md`](../../docs/DESIGN_GUIDE.md))
- `public/` — PWA manifest, icons, `offline.html` and plain-JS `sw.js` template (copied to `dist/`)
- `scripts/stamp-service-worker.mjs` — stamps `dist/sw.js` with a deterministic build hash
- `tests/` — Node navigation, service-worker, chart, donut, real-estate, asset-class, member-ledger, asset-summary and deposit tests (`npm test` runs all)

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
`skipWaiting()` + activate `clients.claim()`; updates precache into new-version caches but
wait for old clients to close before activating (no immediate `skipWaiting`), then delete old
`wealth-tracker-*` caches. Offline mode is shell/static only: authenticated ledger data is
never cached and writes need a network connection. `OfflineNotice` shows a banner when
offline or API requests fail.

API types mirror `src/wealthtracker/schemas.py`; keep both in sync when adding fields.
Money values are integer paise on the wire and formatted for display in the UI. The app uses
cookie auth with same-origin requests (no CORS), and Vite's dev server origin is allowed by
the backend's development Origin check.
