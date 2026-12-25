# Validation Guide

How to build, run and verify each milestone. Keep this file updated as features land.

## Automated checks

```sh
just install     # uv sync --extra dev
just lint        # ruff check .
just test        # pytest -q  → currently 85 passed
just test-cov    # coverage report
```

Expected after the business-ledger milestone: **85 passed**, `ruff` clean.

## Local run

```sh
just install     # Python deps
just infra       # Postgres via docker compose
just migrate     # Alembic
just ui-install  # npm install in apps/web
just dev         # everything above in order, then API + UI together
```

`just dev` serves two processes:

| Surface | URL |
|---|---|
| React UI (Vite dev server, proxies `/api` and `/mcp`) | `http://localhost:5173` |
| REST API | `http://localhost:8000/api/v1` |
| OpenAPI docs | `http://localhost:8000/docs` |
| MCP (Streamable HTTP) | `http://localhost:8000/mcp` |
| Health | `http://localhost:8000/health` |

Single-port mode: `just serve` builds the SPA and serves UI + API + MCP from `http://localhost:8000`
(client-side routes fall back to `index.html`).

Zero-Docker fallback: `WT_DATABASE_URL=sqlite+aiosqlite:///./wealthtracker.db WT_AUTO_CREATE_TABLES=true just serve`.

## Manual API smoke test

```sh
# 1. First-run register (creates household + owner, sets wt_session + wt_csrf cookies)
curl -s -c /tmp/wt.cookies -X POST http://localhost:8000/api/v1/auth/register \
  -H 'Content-Type: application/json' \
  -d '{"household_name":"Our household","name":"Aravindh","email":"you@example.com","password":"password123"}'

# 2. Read the CSRF cookie (JS-readable) and send it on every write
CSRF=$(awk '$6=="wt_csrf"{print $7}' /tmp/wt.cookies)

# 3. Create an asset. A business is a capital-account ledger: value comes from its entries
#    (any current_value_paise sent is ignored; the opening investment is the first entry).
curl -s -b /tmp/wt.cookies -X POST http://localhost:8000/api/v1/assets \
  -H 'Content-Type: application/json' -H "X-CSRF-Token: $CSRF" \
  -d '{"category":"business","name":"CBE Shop","invested_paise":100000000,"acquired_on":"2026-01-10","owner_allocations":{"Aravindh":100}}'

# 3b. Business ledger entries (asset id 1): profit split (reinvested vs taken out) and a
#     capital withdrawal, then read the statement (running capital, XIRR, by_owner, monthly).
curl -s -b /tmp/wt.cookies -X POST http://localhost:8000/api/v1/assets/1/business-transactions \
  -H 'Content-Type: application/json' -H "X-CSRF-Token: $CSRF" \
  -d '{"kind":"profit","amount_paise":20000000,"reinvested_paise":12000000,"owner":"Aravindh","on":"2026-06-30"}'
curl -s -b /tmp/wt.cookies -X POST http://localhost:8000/api/v1/assets/1/business-transactions \
  -H 'Content-Type: application/json' -H "X-CSRF-Token: $CSRF" \
  -d '{"kind":"capital_withdrawal","amount_paise":30000000,"owner":"Aravindh","on":"2026-10-15"}'
curl -s -b /tmp/wt.cookies http://localhost:8000/api/v1/assets/1/business

# 4. Create a loan (schedule auto-generated)
curl -s -b /tmp/wt.cookies -X POST http://localhost:8000/api/v1/loans \
  -H 'Content-Type: application/json' -H "X-CSRF-Token: $CSRF" \
  -d '{"name":"Axis Shop Loan","type":"shop","principal_paise":190000000,"annual_rate_pct":"12","tenure_months":60}'

# 5. Net worth
curl -s -b /tmp/wt.cookies http://localhost:8000/api/v1/networth

# 6. Income, insurance, history, activity, metal rates
curl -s -b /tmp/wt.cookies -X PUT http://localhost:8000/api/v1/income/2026-12 \
  -H 'Content-Type: application/json' -H "X-CSRF-Token: $CSRF" -d '{"take_home_paise":23843400}'
curl -s -b /tmp/wt.cookies -X POST http://localhost:8000/api/v1/insurance-policies \
  -H 'Content-Type: application/json' -H "X-CSRF-Token: $CSRF" \
  -d '{"name":"Tata AIA Life","category":"life","premium_paise":5261200,"frequency":"annual","next_due_on":"2027-01-10"}'
curl -s -b /tmp/wt.cookies -X POST http://localhost:8000/api/v1/history/snapshots \
  -H 'Content-Type: application/json' -H "X-CSRF-Token: $CSRF" -d '{"month":"2026-12"}'
curl -s -b /tmp/wt.cookies http://localhost:8000/api/v1/activity
curl -s -b /tmp/wt.cookies -X PUT http://localhost:8000/api/v1/metal-rates/override \
  -H 'Content-Type: application/json' -H "X-CSRF-Token: $CSRF" -d '{"gold24k_per_gram":"13750.00"}'
```

Expected security behaviour (also covered by tests):
- `GET /api/v1/networth` without cookies → `401`.
- `POST /api/v1/assets` with session cookie but no/incorrect `X-CSRF-Token` → `403`.
- Second `POST /api/v1/auth/register` → `409`.
- Wrong password login → `401`.
- A second household cannot read the first household's assets (`404`).

## Frontend validation

```sh
just ui-build     # tsc --noEmit && vite build → apps/web/dist
just ui-dev       # Vite dev server on :5173 (proxy /api and /mcp → :8000)
```

- The built SPA is served by FastAPI at `/` with SPA fallback for deep links
  (`/login`, `/assets`, `/loans`, `/loans/:id`, `/insurance`, `/history`, `/settings`).
  Vite's `/assets/*.js|css` files are served directly; the client route `/assets` still resolves
  to `index.html`. Verified with an ASGI smoke test and a live Vite-preview + uvicorn run.
- Through the Vite preview proxy: register → CSRF cookie → create asset → networth returned 200.
- An `ErrorBoundary` wraps the app so a screen-level render error shows a reload message instead of a blank page.
- Headless Chromium smoke (Playwright + system Chromium) was run on both Vite dev and FastAPI single-port builds:
  register → dashboard, login → dashboard, every screen with empty and seeded data, detail pages, **0 page errors**.
  This is a manual smoke check, not yet wired into CI.
- **Business capital-account UI smoke** (headless Chromium, 1280px and 390px, 0 page errors): business Add asset
  hides current value; detail shows "Capital balance", no valuation/sale forms; opening investment; add
  Jothika investment, Aravindh profit (₹2,00,000 with ₹1,20,000 reinvested → live "Taken out: ₹80,000") and
  ₹3,00,000 capital withdrawal; statement newest-first with running balances (₹10,00,000 → ₹35,00,000 →
  ₹36,20,000 → ₹33,20,000), profit reinvested/taken-out columns; monthly profit history (Jun 2026 profit 5.7%);
  by-member table (Aravindh capital ₹8,20,000, XIRR 23.2%, simple 20.0%; Jothika ₹25,00,000); member filter
  (Jothika balance after within her account = ₹25,00,000), type filter (profit), month filter, "View statement",
  clear filters; edit profit reinvested to ₹1,00,000 → capital ₹33,00,000 and running balances recalculated;
  client validation (reinvested > profit); server error on over-withdrawal ("Jothika's capital balance cannot go
  below zero"). Statement table fits the desktop content width (936px, no horizontal overflow) and scrolls
  horizontally on mobile. Full model and worked example: `docs/BUSINESS_LEDGER.md`.
- Regression fixed: empty monthly history crashed <Dashboard> and <History> while computing the chart
  aria-label (`undefined.month`); now guarded, and both screens were re-verified empty and seeded.

## Test map

| File | Covers |
|---|---|
| `tests/unit/domain/test_money.py` | paise conversion, half-up rounding |
| `tests/unit/domain/test_formatting.py` | Indian grouping, compact (Cr/L), percent, date |
| `tests/unit/domain/test_amortization.py` | EMI, schedule invariants, due dates, remaining months, recast |
| `tests/unit/domain/test_networth.py` | liability basis (1A), net worth, EMI ratio, surplus |
| `tests/unit/domain/test_disposal.py` | realised gain/loss, proportional cost basis |
| `tests/unit/domain/test_business.py` | XIRR (10% one-year, same-day, no sign change), member balances, business totals, by-owner, monthly profit/return rows |
| `tests/integration/test_networth_service.py` | DB aggregation, principal vs remaining-total basis |
| `tests/integration/test_loans_service.py` | create schedule, payment, close; mid-life loans (explicit + auto opening paid), prepayment recast + instalment numbering; edit terms rebuild, lock after payment, opening-paid edit |
| `tests/integration/test_api.py` | auth flow, CSRF, tenant isolation, core API roundtrip, in-progress loan, edit loan details/terms + lock after payment, remove loan (schedule/payments/audit), edit/archive/restore asset |
| `tests/integration/test_modules_api.py` | insurance + premium advance, remove policy; income per family member + household/owner EMI ratio; history/activity; metal-rate override + automatic gold/silver valuation and revalue; business capital-account ledger: investments, profit split (reinvested vs taken out), capital withdrawals, derived asset value, household/owner net worth, XIRR/simple return, by-owner and monthly summaries, edit/remove, validation (over-withdrawal, reinvested > profit, future date, valuation/disposal blocked); real-estate details roundtrip |
| `tests/integration/test_metals_service.py` | spot payload parsing, per-purity rate helpers, live refresh stores non-override rate + revalues assets, daily 10:00 IST scheduler job |
| `tests/integration/test_account_api.py` | household/owners, PATCH + list endpoints, change password, session revoke; owner creation/duplicates + owner-filtered net worth |

DB-backed tests use in-memory SQLite (`aiosqlite` + `StaticPool`) for speed; migration files are validated
separately against SQLite (and will be run against Postgres via `just migrate`).

## Schema migrations

```sh
just migrate                       # alembic upgrade head
just revision "message"            # autogenerate a new revision
```

Revisions: `5dfdc3d8af43` initial schema (16 tables) → `dad5483d85d0` auth users and sessions → `dae92ddf9728` loan opening_paid_instalments (server default 0) → `45168e22850f` asset details JSON + business_transactions table → `738e274069ca` income & business_transaction owners (nullable) → `83e80a78197a` business_transactions.reinvested_paise (server default 0) + reset of prior business ledger rows/business asset values (decision 7A).

The last migration was verified against SQLite with seeded data: a business asset plus transaction and a gold asset; after upgrade business values are 0 with no rows, gold is untouched.

## Milestone checklist

- [x] Domain layer + tests
- [x] DB models + initial migration
- [x] Net worth / assets / loans services + API
- [x] MCP server (13 tools + resources) — **no auth yet**
- [x] Auth foundation (register/login/logout/me, CSRF, tenant isolation)
- [x] Account endpoints: household, owners, change password, session list/revoke
- [x] PATCH + list endpoints for assets (valuations), loans (payments), insurance (premiums)
- [x] Insurance, income, history/activity, metal-rate modules + API
- [x] In-progress loans: opening paid instalments (explicit or auto-counted), original instalment numbering, prepayment recast
- [x] Family members (owners): add/deactivate in Settings; real owner tabs + owner-filtered net worth on the Dashboard; owner on new assets/loans
- [x] Edit loan: metadata always; terms (principal, rate, tenure, EMI, first due, opening paid) until first payment, with schedule rebuild; locked after payment
- [x] Assets: Edit asset (name, category, owner, values, real-estate cost fields, notes); Remove → Archived (excluded from net worth) + Restore; sold assets only via disposal
- [x] Loans: Remove loan permanently (deletes loan, schedule, payment history; audit `loan.removed`)
- [x] Real estate: optional area (sq.ft), registration charges, brokerage; total cost computed live and stored; shown on detail
- [x] Business/shops: multiple business assets with a **member capital-account ledger** (`docs/BUSINESS_LEDGER.md`); no manual valuation — business value = investments + reinvested profit − capital withdrawals
- [x] Gold loan: Loan / account ID and Gross weight captured on add/edit and shown in list/detail
- [x] Business ledger entries: investment, profit (total profit split into reinvested and taken out), capital withdrawal; edit/remove with non-negative member balances enforced; valuation/disposal rejected for business
- [x] Business per family member: every entry carries a family member (or Unassigned); per-member capital balance, invested, profit, reinvested/taken out, withdrawn, XIRR and simple return; owner-filtered net worth uses ledger capital
- [x] Business statement UI: newest-first bank-style statement with running balance, member/type/month filters, member snapshot, monthly profit history (profit and monthly return), "View statement" per member, add/edit forms with live taken-out preview
- [x] Business returns: XIRR overall and per member (dated cash flows, terminal capital today), simple return, monthly return = month's profit ÷ opening capital
- [x] Gold/silver assets: weight (g), purity (gold 999/916/750; silver 999/925), purchase price → auto current value from latest metal rates; revalued on rate change
- [x] Daily metal-rate refresh at 10:00 Asia/Kolkata (APScheduler) from gold-api.com spot × USD/INR + on-demand "Refresh live rates now"
- [x] Monthly income per family member; household total vs per-owner income in the EMI ratio
- [x] Insurance policies: edit and remove (removes premium history, audit `policy.removed`)
- [x] Loan detail: payments table; paid instalments hidden from the remaining schedule
- [x] React + Vite SPA (`apps/web`) integrated with the API
- [ ] OAuth 2.1 for MCP + scopes + agent-access API/UI
- [ ] User invites / multiple logins per household; password reset; session-management UI; 2FA
- [ ] Month-end auto snapshots; email reminders + `/upcoming` + Dashboard "Coming up"; optional Indian retail metal-rate provider/markup
- [ ] API hardening (error envelope, idempotency, pagination/date filters, rate limits)
- [ ] Category-specific asset forms for the rest: stocks/MF quantity+price, RD/FD/NPS/EPF, bank/cash; real-estate current rate per sq.ft.
- [ ] Partial disposals (quantity-aware); multi-owner split editing; document attachments
- [ ] Import of existing sheet data + export/backup + import UI
- [ ] PWA/offline, automated browser E2E in CI, production hosting/domain/TLS/backups, GitHub push
