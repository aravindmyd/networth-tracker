# Wealth Tracker web

React 19 + TypeScript + Vite single-page app for Wealth Tracker. It talks to the FastAPI backend at `/api/v1` with cookie auth (`wt_session`) and CSRF (`wt_csrf` → `X-CSRF-Token`).

## Run locally

Start the backend first (from the repository root):

```sh
uv run uvicorn wealthtracker.main:app --host 0.0.0.0 --port 8000
```

Then, in this directory:

```sh
npm install
npm run dev        # http://localhost:5173, proxies /api and /mcp to localhost:8000
```

## Build

```sh
npm run build      # tsc --noEmit && vite build -> dist/
npm run preview    # serve dist/ on http://localhost:4173, proxies /api and /mcp to localhost:8000
```

## Layout

- `src/api.ts` — typed fetch wrapper, CSRF, 401 hook, request/response types
- `src/auth.tsx` — AuthContext (`user`, `login`, `register`, `logout`, `refresh`) and route guard
- `src/format.ts` — `formatInr`, `formatCompact`, `formatPercent`, dates and rupee parsing
- `src/labels.ts` — display labels for categories, statuses and frequencies
- `src/useApi.ts` — small loading/error/reload hook
- `src/components/` — shell (`Layout`), chart, activity feed, shared UI primitives
- `src/pages/` — Login, Register, Dashboard, Assets, AssetDetail, Loans, LoanDetail, Insurance, History, Settings
- `src/styles.css` — the ledger design system (paper, ink, hairline rules, serif figures)

Fonts (Newsreader and IBM Plex Sans) load from Google Fonts in `index.html`, with Georgia and system-ui as fallbacks.
