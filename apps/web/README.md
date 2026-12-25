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

Prerequisite: Node.js 20.19+ (22 LTS recommended; see `.nvmrc` at the repo root). Full setup
and contributor workflow: [`docs/DEVELOPMENT.md`](../../docs/DEVELOPMENT.md).

## Scripts

```sh
npm run dev         # Vite dev server on :5173 with API/MCP proxy
npm run build       # tsc --noEmit && vite build -> dist/
npm run typecheck   # tsc --noEmit
npm run preview     # serve dist/ on :4173 with API/MCP proxy
```

## Layout

- `src/api.ts` — typed fetch wrapper, CSRF header, 401 handler, API request/response types
- `src/auth.tsx` — AuthContext (`user`, `login`, `register`, `logout`, `refresh`) and
  `RequireAuth` route guard
- `src/ownerFilter.tsx` — persisted global Household/member/custom-view selection
- `src/format.ts` — `formatInr`, `formatCompact`, `formatPercent`, dates and rupee parsing
- `src/labels.ts`, `src/metals.ts` — display labels and metal/purity helpers
- `src/useApi.ts` — small loading/error/reload hook
- `src/components/` — shell (`Layout`), chart, activity feed, `ErrorBoundary`, metal fields,
  shared UI primitives
- `src/pages/` — Login, Register, Dashboard, Assets, AssetDetail, Loans, LoanDetail,
  Insurance, Businesses, BusinessDetail, History, Settings (owners, views, income, metal
  override, change password)
- `src/styles.css` + `src/theme.css` — base primitives and the active clean theme (see
  [`docs/DESIGN_GUIDE.md`](../../docs/DESIGN_GUIDE.md))

API types mirror `src/wealthtracker/schemas.py`; keep both in sync when adding fields.
Money values are integer paise on the wire and formatted for display in the UI. The app uses
cookie auth with same-origin requests (no CORS), and Vite's dev server origin is allowed by
the backend's development Origin check.
