# Wealth Tracker: Backend Low-Level Design (LLD)

**Status:** v1.0: design baseline for the FastAPI backend. The UI is a separate JS SPA
(see §16) that consumes this backend via `/api/v1`; MCP clients use `/mcp/`.

Legend: `[built]` already implemented and tested · `[planned]` specified here, next to build.

---

## 1. Scope & guiding rules

- The backend is the **single source of truth** for money math, permissions and audit.
- Web UI, REST API and MCP are **three adapters over one domain-service layer**.
- All data is scoped to a **household** (tenant). There is no cross-household access.
- Money is **integer paise** everywhere; no floats. Dates are ISO `YYYY-MM-DD` on the wire
  (UI renders `DD/MM/YYYY`); timestamps are UTC, business timezone `Asia/Kolkata`.
- Nothing is hard-deleted in v1: archive/sell/close, and keep the history.
- Every financial mutation writes an `activity_events` row.

Locked product decisions: **1A** net-worth headline = remaining total (principal shown
secondary); **2A** owner allocations; **3A** MCP read + controlled writes.

---

## 2. Architecture

```
                    ┌──────────────────────────────┐
                    │  React SPA (separate build)   │
                    └──────────────┬───────────────┘
                                   │ /api/v1 (cookie + CSRF)
                    ┌──────────────▼───────────────┐
   MCP clients ───► │  FastAPI app                 │
   /mcp/ (bearer,   │  ├─ api/  (REST routers)     │
   OAuth 2.1)  │  ├─ mcp/  (MCPServer)        │
                    │  └─ auth/ (sessions)         │
                    └──────────────┬───────────────┘
                                   │
                    ┌──────────────▼───────────────┐
                    │  services/  (orchestration,   │
                    │  transactions, audit)         │
                    └──────┬───────────────┬───────┘
                           │               │
              ┌────────────▼───┐    ┌──────▼────────┐
              │ domain/ (pure) │    │ models/ + DB   │
              │ money, loans,  │    │ PostgreSQL      │
              │ net worth…     │    │ (SQLAlchemy)    │
              └────────────────┘    └───────────────┘
```

Request flow: `adapter → Pydantic schema validation → service → domain helpers → ORM → DB`;
service commits the transaction and appends an `activity_events` row.

---

## 3. Package layout `[built; planned additions marked]`

```text
src/wealthtracker/
├── main.py                  # app assembly, lifespan, exception handlers, routers, /mcp mount, SPA static
├── cli.py                   # `wealth-tracker serve|migrate` console script
├── resources.py             # locate bundled SPA build + migrations (wheel or checkout)
├── config.py                # Settings (pydantic-settings, WT_ prefix), production guardrails
├── security.py              # HTTPS redirect, headers/CSP/no-store, body limits/rate limits; re-exports MCP auth wrapper + redaction helpers
├── request_context.py       # single request-ID owner: validation/generation, ContextVar/log filter, X-Request-ID middleware
├── errors.py                # structured REST error envelope, path-aware protocol exceptions, safe error logging
├── observability.py         # structured logs/redaction/access log, /ready DB probe, optional error tracking + alert webhooks
├── db.py                    # async engine, session factory, Base
├── models.py                # SQLAlchemy ORM models (27 tables incl. OAuth clients/codes/tokens + password reset tokens + entity documents + household invites)
├── schemas.py               # Pydantic request/response models (SecretStr for passwords)
├── domain/                  # pure logic, no I/O (strict mypy)
│   ├── money.py             # Paise, rounding, rupee conversion
│   ├── formatting.py        # Indian grouping, compact, percent, date
│   ├── amortization.py      # EMI, schedule, recast
│   ├── networth.py          # liability basis, totals, EMI ratio
│   ├── disposal.py          # realised gain, proportional cost basis
│   ├── deposits.py          # FD/RD validation, maturity/accrual and cash-flow formulas
│   └── returns.py, business.py, investments.py, units_nav.py, metals.py, dates.py,
│       valuations.py, asset_classes.py (asset class/group labels, overrides, search text)
├── services/                # orchestration + transactions + audit (all built)
│   ├── networth.py, assets.py, loans.py, insurance.py, income.py,
│   ├── accounts.py, views.py, history.py, metal_rates.py, investments.py,
│   ├── audit.py, errors.py, email.py, password_reset.py, invites.py, reminders.py,
│   ├── agent_tokens.py, asset_images.py, entity_documents.py
│   ├── export_import.py [built] (JSON backup/restore + CSV exports)
│   ├── full_backup.py [built] (portable per-household ZIP ledger + images/documents, manifest/checksums, limits, staged atomic restore)
│   └── csv_import.py [built] (CSV templates + preview/atomic import for 16 modules); Excel sheet importer [planned]
├── api/
│   ├── deps.py              # session/current_user/current_household
│   └── routes/              # auth, oauth, account, agent_tokens, views, core (networth/assets/loans),
│                            # asset_images, documents, insurance, income, history, metal_rates,
│                            # upcoming, notifications, export_import
├── mcp/server.py            # MCPServer v2, mount at /mcp/ (tools + resources, scope/household checks) [built]
├── mcp/auth.py              # OAuth/static bearer auth wrapper, scopes, request auth context [built]
├── auth/                    # passwords, cookies, csrf, tokens, rate_limit (shared Redis + in-memory fallback) [built]
├── jobs/scheduler.py        # APScheduler: metal-rate refresh, snapshots, reminders, monthly investments [built]; non-raising wrappers with optional failure alerts
└── oauth.py                 # OAuth 2.1 metadata helpers, PKCE, redirect validation, hashed tokens [built]
```

> There is no server-rendered template layer: `main.py` serves the REST API, the MCP endpoint,
> and the built React SPA (from the wheel's `wealthtracker/static`, `WT_STATIC_DIR`, or
> `apps/web/dist`) with an `index.html` fallback for client routes. See
> [`ARCHITECTURE.md`](ARCHITECTURE.md) for the current map.

---

## 4. Configuration & environment

All settings are read from env vars prefixed `WT_` (or `.env`). `[built]` unless noted. The
complete reference, including Compose/container/script variables, is
[`CONFIGURATION.md`](CONFIGURATION.md).

| Variable | Default | Purpose |
|---|---|---|
| `WT_APP_NAME` | Wealth Tracker | app title |
| `WT_ENVIRONMENT` | development | dev/prod switches |
| `WT_DATABASE_URL` | sqlite+aiosqlite:///./wealthtracker.db | `just dev` uses Postgres from `docker-compose.development.yml`; prod uses Postgres (`postgresql+asyncpg://…`) |
| `WT_AUTO_CREATE_TABLES` | true | dev/SQLite only; **false** for Postgres (Alembic owns schema) |
| `WT_STATIC_DIR` | empty | optional SPA build override; auto-detects wheel `static/` or `apps/web/dist` |
| `WT_LOG_FORMAT` / `WT_LOG_LEVEL` | text / INFO `[built]` | structured `key=value` or `json` logs, `DEBUG`–`CRITICAL`; request_id context/filter; access logs method/path-only/status/duration; no headers/bodies/query secrets; sensitive query redaction preserved; `uvicorn.access` duplicate disabled |
| `WT_READINESS_TIMEOUT_SECONDS` | 3 `[built]` | overall deadline (0.1–10) for concurrent `/ready` DB `SELECT 1` + shared-store ping; `/health` keeps liveness semantics; Compose/Dockerfile healthchecks use `/ready` via loopback + trusted `X-Forwarded-Proto: https` with readiness+2s urllib margin inside 15s Docker timeout |
| `WT_ERROR_TRACKING_DSN` / `WT_ERROR_TRACKING_WEBHOOK_URL` / `WT_ERROR_TRACKING_TIMEOUT_SECONDS` | empty / empty / 2 `[built]` | opt-in fail-safe Sentry-compatible and/or generic JSON unhandled-error hook (masked `SecretStr` URLs validated: HTTPS except loopback HTTP, reject IPv4-mapped IPv6, link-local/metadata/unspecified/multicast/reserved IPs, legacy numeric IPv4 (hex/octal/short/integer) and malformed/empty hosts; `@` allowed in path/query (not userinfo); only safe request metadata + exception class, never body/headers/query/message; ONE shared overall deadline across both targets, 0.1–10, not per target; IPv6 endpoint bracketed) |
| `WT_ALERT_WEBHOOK_URL` / `WT_ALERT_WEBHOOK_TIMEOUT_SECONDS` | empty / 2 `[built]` | opt-in generic JSON operational alerts for scheduler job failures and host backup/restore script failures (masked secret, same HTTPS-except-loopback/special-target URL policy, bounded, best-effort; host scripts use strict anchored URL parser (exact loopback hosts/no prefix, @ path/query allowed, userinfo/numeric/mapped/metadata/trailing-colon empty port rejected; Python ipaddress full IPv4/IPv6 policy, no-Python fallback supports IPv4/hostnames + only [::1] IPv6 and same length limits), read URL/timeout from env then `.env` simple parser, validate timeout >0 <=30 default 5, escape JSON, pass URL via private curl config not process args, alert on missing `.env`/early operational failures/signals) |
| `WT_SECRET_KEY` | change-me | session/OAuth signing; production requires ≥32 random characters |
| `WT_SESSION_COOKIE_SECURE` | false | forced true in production |
| `WT_SESSION_TTL_DAYS` | 14 `[built]` | web session lifetime |
| `WT_FORCE_HTTPS` | unset | blank = true in production, false otherwise; HTTPS redirect + HSTS |
| `WT_ALLOWED_ORIGINS` | empty | extra comma-separated origins allowed for unsafe API requests |
| `WT_AUTH_MAX_LOGIN_ATTEMPTS` / `WT_AUTH_LOGIN_WINDOW_SECONDS` | 5 / 300 `[built]` | failed-login throttle per IP+email (bounds 1–10,000 / 1–86,400; shared Redis when configured; bounded in-process fallback) |
| `WT_PASSWORD_RESET_TTL_MIN` / `WT_PASSWORD_RESET_REQUEST_MAX_REQUESTS` / `WT_PASSWORD_RESET_CONFIRM_MAX_ATTEMPTS` / `WT_PASSWORD_RESET_RATE_LIMIT_WINDOW_SECONDS` | 30 / 5 / 10 / 900 `[built]` | password-reset token lifetime (1–1440 min) and per-IP(+email) throttles (shared store when configured) |
| `WT_INVITE_TTL_HOURS` / `WT_INVITE_CREATE_MAX_REQUESTS` / `WT_INVITE_ACCEPT_MAX_ATTEMPTS` / `WT_INVITE_RATE_LIMIT_WINDOW_SECONDS` | 168 / 30 / 10 / 900 `[built]` | household invite lifetime in hours (1–720, default 7 days), per-owner create throttle and per-IP accept throttle over the shared window (shared store when configured) |
| `WT_RATE_LIMIT_REDIS_URL` / `WT_RATE_LIMIT_REDIS_PREFIX` / `WT_RATE_LIMIT_REDIS_TIMEOUT_SECONDS` | empty / `wealthtracker:ratelimit` / `2` `[built]` | Redis/Redis-compatible shared sliding-window store (`SecretStr` URL validated: no query/fragment, optional numeric DB path; atomic Lua using Redis `TIME`; hashed namespaced keys; TTL; startup ping + `/health` & `/ready` 503; fail-closed 503 on outage; Compose 64 MiB allkeys-lru) or bounded in-process single-worker fallback when blank (per-key cap 100,000 covering max config, global 100,000 timestamps/50,000 keys + LRU) |
| `WT_API_RATE_LIMIT_MAX_REQUESTS` / `WT_API_RATE_LIMIT_WINDOW_SECONDS` | 600 / 60 `[built]` | general `/api/v1` + `/mcp/` limit per window: always pre-auth per normalized client IP for all API/MCP paths, plus per verified credential after auth; arbitrary Authorization headers never create buckets; `0` disables both buckets and skips general-limiter store calls (max 10,000); dedicated login/reset/OAuth limits remain stricter |
| `WT_MCP_ENABLED` / `WT_MCP_AUTH_TOKEN` | true / empty `[built]` | MCP disable switch + optional static bearer fallback accepted alongside OAuth access tokens; production allows OAuth-only with empty token; if set in production it must be ≥32 chars |
| `WT_METAL_PROVIDER` / `_GOODRETURNS_CITY` / `_GOODRETURNS_*_URL` / `_RATE_*` / `_SCHEDULER_ENABLED` | goodreturns / chennai / derived city pages / 10 / true | Gold/silver provider and APScheduler master switch (daily rate refresh, month-end snapshots, 08:00 IST reminders, 09:00 IST monthly investments); see `CONFIGURATION.md` |
| `WT_EMAIL_FROM` / `_API_URL` / `_API_KEY` | `wealth@example.com` / `https://api.resend.com/emails` / empty `[built]` | Resend-compatible email for reminder digests and password-reset links; blank/whitespace sender/URL reset to defaults, invalid values rejected, blank key disables outbound email (in-app notifications still recorded; reset requests return generic success without sending); API key is `SecretStr` (masked in repr/model_dump/logs) |
| `WT_MCP_READ_SCOPE` / `_WRITE_SCOPE` | wealth:read / wealth:write `[built]` | OAuth scopes enforced for `tools/list` filtering, per-tool calls and resource reads |
| `WT_PUBLIC_BASE_URL` | empty `[built]` | canonical public origin for OAuth issuer/resource metadata, token audience, password-reset links and invite accept links; **required https origin in production** (prevents Host-header poisoning); blank derives OAuth URLs from request origin in development, while password-reset/invite email links accept only loopback dev fallback origins (`localhost`, `127.0.0.1`, `::1` with valid port) |
| `WT_ACCESS_TOKEN_TTL_MIN` | 30 `[built]` | OAuth access token lifetime in minutes (1–1440) |
| `WT_REFRESH_TOKEN_TTL_DAYS` | 30 `[built]` | OAuth refresh token lifetime in days (1–3650) |
| `WT_OAUTH_MAX_BODY_BYTES` / `WT_OAUTH_RATE_LIMIT_WINDOW_SECONDS` / `WT_OAUTH_*_MAX_REQUESTS` | 65536 / 60 / 60-300 `[built]` | OAuth/consent body cap and per-IP rate limits for register/token/consent/revoke (shared store when configured) |
| `WT_STALE_VALUATION_DAYS` | 45 `[built]` | stale-valuation threshold in days (1–3650); computed on read |
| `WT_FULL_BACKUP_MAX_BYTES` / `WT_FULL_BACKUP_MAX_UNCOMPRESSED_BYTES` / `WT_FULL_BACKUP_MAX_FILES` / `WT_FULL_BACKUP_MAX_COMPRESSION_RATIO` | 512 MiB / 1 GiB / 10,000 / 100 `[built]` | hard limits for portable full household backup ZIP download/restore (1 KiB–4 GiB / 1 KiB–8 GiB / 2–100,000 / 1–1000); restore body cap adds 1 MiB multipart overhead; zip-bomb ratio enforced; manifest cap `min(archive/uncompressed caps, 64 KiB + 1024 bytes × max files)`, central-dir allowance `64 KiB + 2048 bytes × entries`, `backup.json` capped by `WT_IMPORT_MAX_BYTES`, same max-64 JSON nesting enforced build/preflight/restore |

---

## 5. Data model

### 5.1 Conventions

- Surrogate PK `id` (integer). FKs indexed. All tables `household_id`-scoped unless a child of a household-scoped parent.
- Money columns: `BigInteger` paise, suffix `_paise`.
- Rates/quantities: `Numeric(…, …)`, not float.
- Enums stored as strings (portable), validated in the domain/Pydantic layer.
- JSON columns use portable `JSON`. Timestamps `DateTime(timezone=True)` with Python-side `default=func.now()`.
- **Migrations:** Alembic (`migrations/env.py`, async). Initial revision `5dfdc3d8af43` creates all 16 tables `[built]`.
  `just revision "msg"` autogenerates; `just migrate` applies.

### 5.2 Tables `[built]`

**households**: `id`, `name`, `timezone` (Asia/Kolkata), `financial_year_start_month` (4), `created_at`.

**owners**: `id`, `household_id→households`, `name`, `active`. Defaults: Asha, Priya, Joint.

**custom_views**: `id`, `household_id→households` (indexed), `name` (varchar 80, unique per household case-insensitively in service), `members` JSON list of canonical owner names (non-empty), `created_at`. Saved groups for combined views; see `docs/CUSTOM_VIEWS.md`.

**assets**: `id`, `household_id`, `category` (business, real_estate, nps, epf, fd, rd, gold, silver, jewellery, stocks, mutual_funds, bank, cash, other), `name`, `owner_allocations` JSON (`{owner: pct}`; non-empty splits are canonical household owner names with positive whole-number integer percentages 1–100 totaling exactly 100, max 100 rows; empty `{}` = Unassigned; validated on create, asset PATCH, dedicated ownership PATCH and CSV assets import; JSON backup import intentionally accepts any finite numeric shares 0–100 per entry and preserves stored zero/partial/fractional allocations, including from new backups), `acquired_on`, `invested_paise`, `current_value_paise`, `monthly_investment_paise` (default 0; optional fixed monthly amount for NPS/EPF/stocks/mutual_funds: manual one-click and daily scheduled monthly investment plan), nullable `units` and `nav_paise` (exact Decimals: `ExactDecimal(20,6)`/`ExactDecimal(20,4)`, stored as `VARCHAR(40)` canonical decimal text on SQLite and `NUMERIC(20,6)`/`(20,4)` on PostgreSQL) for optional stocks/mutual-fund quantity tracking (migration `c8f2a6d4e1b9`; paired/positive CHECK constraints `ck_assets_units_nav_pair`, `ck_assets_units_positive`, `ck_assets_nav_paise_positive` using `CAST(... AS NUMERIC) > 0`), `valuation_on`, `status` (active/sold/archived), `notes`, `details` JSON (category-specific fields), `created_at`. (`retirement` was removed and migrates to `nps`; old `bank_cash` was split into `bank` and `cash` and existing rows migrate to `bank`.) Cash assets have a single balance (`invested_paise = current_value_paise`; omitted current value defaults to the entered amount); the Assets form shows one "Cash balance" field, and Dashboard shows separate Bank and Cash lines.

**details (real estate)**: `assets.details` stores optional `area_sqft`, `base_price_paise`, `registration_paise`, `brokerage_paise`, plus optional `rate_paise_per_sqft` and dated `rate_history` (`[{on, rate_paise_per_sqft, note?}]`). Total cost = base price + registration + brokerage and is what gets stored in `invested_paise` (the SPA computes it live; backend stores both). When `area_sqft` and `rate_paise_per_sqft` are both present, `current_value_paise = round_half_up(area_sqft × rate_paise_per_sqft)` is authoritative server-side (see §6.5); without a rate, legacy/manual values are preserved. Real-estate `PATCH details` merges supplied keys into stored details (explicit `null` clears a key); other categories keep prior replacement behaviour.

**details (jewellery)**: `assets.category='jewellery'` stores `metal_type` (`gold`/`silver`/`platinum`, default `gold`), `quality` (gold `22K`/`24K`/`18K` default `22K`; silver `999`/`925`/`800`; platinum `950`/`999`/`900`), and `weight_gms` (>0 net precious-metal weight excluding stones/other materials, stored as a canonical decimal string to avoid JSON float drift). `invested_paise` is the optional total buy price (making + GST; non-negative), `acquired_on` the optional purchase date (not in future), `notes` ≤1000 chars, and optional chart override `details.asset_class`. Current value and valuation date are server-computed from live metal rates (see §6.8); manual `current_value_paise`/`valuation_on` PATCH and manual valuations are rejected. Missing rates mark `AssetOut.current_value_available=false` with `valuation_message` and keep value 0/valuation date null.

**details (FD/RD)**: `assets.category` `fd` or `rd` uses optional deposit-term keys in `details`: `principal_paise` (FD) or `monthly_installment_paise` (RD) positive integer paise (≤9×10^15), `annual_rate_pct` (0–100, up to 4 decimals, canonical decimal string), `start_on` (ISO date, not future), `tenure_months` (1–600) and `maturity_on` (derived via `add_months`, calendar month-end clamping; callers may supply a matching whole-month maturity date instead of tenure), `compounding_frequency` (`simple`/`annual`/`half_yearly`/`quarterly` default/`monthly`), `payout_frequency` (`cumulative` default/`periodic`; periodic FD requires simple compounding and excludes paid-out interest from current value; RD must be cumulative). Unknown/unrelated details keys are preserved. Any non-blank term key requires the full valid set; no term keys = legacy manual mode (manual current value/invested/valuations unchanged). Output `AssetOut.deposit_summary` (typed `DepositSummaryOut`) is server-computed, never persisted in `details`.

**units + NAV (stocks/mutual funds, migration `c8f2a6d4e1b9`)**: `assets.units` and `assets.nav_paise` are optional Decimal values for `stocks`/`mutual_funds` only; both are supplied together or both omitted, positive and finite, `units ≤ 1,000,000,000,000` with ≤6 decimals, `nav_paise ≤ 100,000,000,000,000` paise with ≤4 decimals, and `round_half_up(units × nav_paise)` must be ≥1 and fit int64/BigInteger paise. Value rounding uses an explicit 60-digit Decimal context so multiplications near the int64/paise ceiling stay exact. The computed value is authoritative on create (a supplied `current_value_paise` must be blank/0 or match); each units/NAV update (`POST /assets/{id}/units-nav`, active assets only) appends an `investment_transactions` `value_update` row carrying the same `units`/`nav_paise` snapshot (and `amount_paise = round_half_up(units × nav_paise)`), then replays/syncs the ledger, sets `valuation_on`, and writes `asset.units_nav_updated` with before/after values. Asset-level `units`/`nav_paise` mirror the latest (date,id) `value_update` snapshot; legacy or manual value updates clear them. Contributions/redemptions still adjust ledger value/cost and XIRR normally between snapshots (the latest snapshot value may then differ from ledger `current_value_paise` until the next units/NAV update; the UI names it "Latest snapshot value" and explains the difference). JSON/full-backup import replays every investment ledger through `domain.investments.replay` in `(on, payload order)` and requires asset `invested_paise`/`current_value_paise` to equal the replayed cost basis/value (un-replayable ledgers and tampered totals are rejected before writes), while snapshot/asset pairing remains validated; create CSV still computes from units × NAV. Generic `PATCH /assets/{id}` rejects `units`/`nav_paise`; manual `value_update` additions/edits are rejected while units tracking is active, units snapshot rows cannot be edited (removing the latest snapshot rolls back to the previous snapshot/legacy ledger), and non-stocks/MF assets reject units/NAV. Existing rows keep NULL columns (legacy rupee-only assets and ledger values untouched; no quantity/NAV basis exists to backfill). Investment ledger mutation paths (add/edit/remove and units/NAV) lock the asset row with PostgreSQL `SELECT ... FOR UPDATE`/`populate_existing` (SQLite ignores locks) before reading history so totals and audit summaries are not stale. Archived/sold assets reject writes but history stays readable; all queries are household-scoped, REST bearer `wealth:read`/`wealth:write` scopes apply, and JSON/CSV exports preserve canonical decimal strings/snapshots while older backups/CSVs without the fields stay importable.

**asset_images**: `id`, `asset_id→assets` (indexed), `household_id→households` (indexed), `filename` unique UUID + extension (`jpg`/`png`/`webp`), `original_name` (≤255), `content_type` (`image/jpeg`/`image/png`/`image/webp`), `size_bytes`, `sort_order`, `created_at`; unique `(asset_id, sort_order)`. Added with `platinum999_per_gram` in migration `c4a7e2f1d9b3`; binaries live under `WT_UPLOADS_DIR`, never in the DB.

**entity_documents**: `id`, `household_id→households` (indexed), nullable `asset_id→assets`, `loan_id→loans`, `insurance_policy_id→insurance_policies` (all indexed), `filename` unique UUID + extension (`pdf`/`jpg`/`png`/`webp`/`txt`), `original_name` (≤255), `content_type` (≤100; PDF/JPEG/PNG/WebP/UTF-8 text), `size_bytes`, nullable `uploaded_by` (≤120; REST bearer token name when applicable), `created_at`. Named CHECK constraints guarantee exactly one entity FK (`ck_entity_documents_one_entity`), an allowlisted `content_type` (`ck_entity_documents_content_type`: `application/pdf`, `image/jpeg`, `image/png`, `image/webp`, `text/plain`) and positive `size_bytes` (`ck_entity_documents_size_positive`). Added in migration `d2e8f4a1c6b9`; binaries live under `WT_UPLOADS_DIR/documents/`, never in the DB or JSON exports.

**asset_valuations**: `id`, `asset_id→assets`, `on`, `value_paise`, `source` (manual/live/import/rate), `note`. Rate-driven real-estate value changes append `source="rate"`.

**disposals**: `id`, `asset_id→assets`, `on`, `quantity_sold` Numeric nullable, `proceeds_paise`, `expenses_paise`, `cost_basis_paise`, `note`.

**business_transactions**: `id`, `asset_id→assets` (indexed), `kind` (investment/profit/capital_withdrawal), `owner` (family member; nullable), `on`, `amount_paise`, `reinvested_paise` (profit entries only; default 0), `note`, `created_at`. See `docs/BUSINESS_LEDGER.md` for the full capital-account model.

**investment_transactions**: `id`, `asset_id→assets` (indexed), `kind` (investment/redemption/value_update), `on`, `amount_paise` (contribution/redemption amount, or new total value for `value_update`), nullable `units`/`nav_paise` exact-Decimal snapshots (`VARCHAR(40)` text on SQLite, `NUMERIC(20,6)`/`(20,4)` on PostgreSQL) for stocks/mutual-fund `value_update` rows (migration `c8f2a6d4e1b9`, paired/positive CHECK constraints `ck_investment_transactions_units_nav_pair`, `ck_investment_transactions_units_positive`, `ck_investment_transactions_nav_paise_positive` with `CAST(... AS NUMERIC) > 0`), `note`, `created_at`. Ledger for categories nps, epf, stocks, mutual_funds; see `docs/INVESTMENT_LEDGER.md`.

**loans**: `id`, `household_id`, `type` (personal/shop/gold/other), `name`, `lender`, `owner`, `principal_paise`, `annual_rate_pct`, `tenure_months`, `emi_paise`, `base_tenure_months`, `base_emi_paise` (original pre-recast base terms, server default 0; set at creation and refreshed by term edits while zero payments exist; migration `b6d1f4a9c8e2`), `first_due_on`, `opening_paid_instalments`, `outstanding_principal_paise`, `remaining_total_paise`, `status` (active/closed), `closed_on`, `closure_type` (normal/foreclosed), `collateral` JSON (gold metadata only), `created_at`.

**loan_schedule_items**: `id`, `loan_id`, `number`, `due_on`, `emi_paise`, `principal_paise`, `interest_paise`, `balance_paise`.

**loan_payments**: `id`, `loan_id`, `on`, `amount_paise`, `principal_paise`, `interest_paise`, `fees_paise`, `mode`, `note`, `is_prepayment`, `recast_snapshot` JSON nullable (stored as SQL NULL when absent; pre-recast terms + remaining schedule lines captured for regular-loan prepayments), `split_explicit` Boolean non-null default false (manual principal/interest split marker; migration `b6d1f4a9c8e2` backfills historical non-gold no-prepayment rows by replaying auto splits and marking rows whose stored principal/interest differ as explicit, skipping prepayment loans and gold).

**insurance_policies**: `id`, `household_id`, `category` (life/health/vehicle/other), `name`, `owner` (family member; nullable), `insurer`, `policy_no`, `covered`, `sum_insured_paise`, `premium_paise`, `frequency`, `due_rule` JSON, `next_due_on`, `status`.

**premium_payments**: `id`, `policy_id`, `on`, `amount_paise`, `period_covered`, `note`.

**income_records**: `id`, `household_id`, `month` ("YYYY-MM"), `owner` (family member; nullable = unassigned), `take_home_paise`. Unique per (household, month, owner) in service logic.

**monthly_snapshots**: `id`, `household_id`, `month`, `source` (imported/manual/auto), `assets_paise`, `liabilities_paise`, `net_worth_paise`, `invested_paise`, `note`, `locked`.

**metal_rates**: `id`, `fetched_at`, `gold24k_per_gram`, `gold22k_per_gram`, `gold18k_per_gram`, `silver999_per_gram`, `platinum999_per_gram` (nullable; migration `c4a7e2f1d9b3`), `source`, `override`.

**activity_events**: `id`, `household_id`, `occurred_at`, `actor`, `source` (web/import/agent), `entity_type`, `entity_id`, `action`, `summary`, `before_json`, `after_json`.

**agent_tokens** `[built]`: `id`, `household_id`, `name`, `token_hash` unique SHA-256, `scopes` (space-separated `wealth:read`/`wealth:write`), `last_used_at`, `expires_at` nullable UTC timestamp added by migration `e5b8c2a1f4d7`, `revoked`, `created_by_user_id` nullable `users` FK (indexed; migration `f4b1c9d2e7a3`; backfilled to the household's first active owner where available, legacy NULL creator rows remain accepted). REST bearer tokens; plaintext is returned once at creation and never stored/logged; token creation records the current owner, deactivation/demotion revokes tokens created by that user, and bearer auth re-checks any recorded creator is still an active owner.

### 5.3 Auth tables

**users** `[built]`: `id`, `household_id`, `email` unique, `password_hash` (argon2id), `name`, `role` (`owner`/`member`, validated in schemas/services), `active`, `created_at`, `last_login_at`. Multiple users can belong to one household; each has an independent login and sessions.

**user_sessions** `[built]`: `id`, `user_id`, `token_hash` unique, `csrf_token`, `created_at`, `expires_at`, `revoked_at`, `ip`, `user_agent`.

**password_reset_tokens** `[built]`: `id`, `token_hash` unique SHA-256 (plaintext token only in the emailed link), `user_id` FK, `household_id` FK, `expires_at`, `used_at` (single-use), `revoked_at`, `created_at`. Migration `9f4c2a7b1e5d`.

**household_invites** `[built]`: `id`, `household_id→households` (indexed), `email` (normalized lowercase, indexed), `role` (`owner`/`member`, CHECK `ck_household_invites_role`), `token_hash` unique SHA-256 (indexed; plaintext only in the one-time accept path returned to the owner and optional email), `invited_by_user_id→users` (indexed), `expires_at` (indexed), `accepted_at` nullable, `revoked_at` nullable, `created_at` server default, `accepted_user_id→users` nullable indexed. Added in migration `f4b1c9d2e7a3` (16th revision; 27 application tables remained; same revision also adds nullable `agent_tokens.created_by_user_id` FK/index with active-owner backfill; `e5b8c2a1f4d7` later adds `agent_tokens.expires_at` and `c8f2a6d4e1b9` adds units/NAV columns, keeping 27 tables / 18 revisions); pending = accepted/revoked null and unexpired.

**oauth_clients** `[built]`: `client_id` PK, `client_name`, `redirect_uris` JSON, `grant_types` JSON, `scopes` JSON, `token_endpoint_auth_method` (`none`), `created_at`. Dynamically registered public clients are PKCE-only and store no client secret.

**oauth_auth_codes** `[built]`: `id`, `code_hash` unique SHA-256, `family_id` (token-family binding for replay revocation), `client_id` FK, `user_id` FK, `household_id` FK, `redirect_uri`, `scopes` JSON, `audience` (canonical `/mcp/` resource), `code_challenge`, `code_challenge_method` (`S256`), `expires_at` (10 min), `used_at` (single-use), `created_at`.

**oauth_tokens** `[built]`: `id`, `token_hash` unique SHA-256, `kind` (`access`/`refresh`), `family_id` (rotation/reuse family), `client_id` FK, `user_id` FK, `household_id` FK, `scopes` JSON, `audience` (canonical `/mcp/` resource), `expires_at`, `revoked_at`, `last_used_at`, `created_at`. Access/refresh token plaintext is returned only in the token response and never stored or logged.

**idempotency_keys** `[planned]`: `id`, `household_id`, `key`, `endpoint`, `request_hash`, `status_code`, `response_json`, `created_at`, `expires_at`; unique `(household_id, key)`.

**Asset quantity fields** `[planned]` (partial disposals): `assets.quantity_total` Numeric nullable, `assets.quantity_unit` (g / units / sqft). Stocks/mutual-fund units + NAV tracking is separately built on `assets.units`/`nav_paise` + `investment_transactions` snapshots (above); partial-disposal proportional cost basis remains planned.

---

## 6. Domain algorithms

### 6.1 Money `[built]`
`Paise = NewType("Paise", int)`. `from_rupees(Decimal|str)` → round half-up to paise.
`round_paise(Decimal)` → half-up. `to_rupees(paise)` → Decimal. No float in money paths.

### 6.2 Indian formatting `[built]`
- `format_inr(paise)`: rightmost 3 digits then groups of 2 → `₹1,01,88,573`; paise shown only if non-zero (`₹1,234.56`).
- `format_compact(paise)`: `≥ ₹1 crore` → `₹X.XX Cr`; `≥ ₹10,000` → `₹X.X L`; else full. (Note: `₹1,88,255` → `₹1.9 L`; precise figures use `format_inr`.)
- `format_percent(Decimal)`: 1 decimal, half-up. `format_date(date)`: `DD/MM/YYYY`.

### 6.3 Amortization `[built]`
- Monthly rate `r = annual_rate_pct / 12 / 100`.
- EMI `= P·r·(1+r)^n / ((1+r)^n − 1)`, rounded half-up to paise; if `r = 0`, `P / n`.
- Schedule loop: `interest = round(balance·r)`; `principal = EMI − interest`; final instalment sets `principal = balance`, `emi = principal + interest`; `balance` never negative. Invariants: `Σ principal == P`, final balance `0`.
- Due dates: add months with month-end clamping.
- Prepayment recast: `remaining_months(balance, rate, emi) = ceil(ln(E/(E−rP)) / ln(1+r))`; reduce-tenure keeps EMI and shortens term; reduce-EMI recomputes EMI over remaining months.
- Service keeps denormalised `outstanding_principal_paise` and `remaining_total_paise` on `loans`; payments reduce both; prepayment rebuilds the schedule and recomputes remaining total.
- **Loans already running when added** (`opening_paid_instalments`): build the full original schedule from `first_due_on`, then skip the first `N` instalments. `N` is explicit when supplied, otherwise auto-counted as the number of due dates on/before today (past-dated `first_due_on` only). Stored schedule = remaining instalments with **original numbers preserved**; outstanding principal = closing balance after the skipped instalments; remaining total = sum of remaining EMIs. `N` must be `< tenure_months`.
- Instalment lookup for payments = `opening_paid_instalments + count(non-prepayment payments) + 1`; prepayments do not advance it. Prepayment recasts renumber the new schedule from that next unpaid number and keep `tenure_months = paid_before + remaining_lines` (reduce-tenure shortens it; reduce-EMI keeps it). Fully prepaying clears the schedule and remaining total.
- **Editing a loan** (`PATCH /loans/{id}`): metadata (name, type, lender, owner, collateral) is editable at any time. Term fields (`principal_paise`, `annual_rate_pct`, `tenure_months`, `emi_paise`, `first_due_on`, `start_on`, `maturity_on`, `opening_paid_instalments`) are editable only while the loan is active and **zero payments** have been recorded: the full original schedule is rebuilt from the edited terms, skipping the paid instalments, and outstanding/remaining total are recomputed. When any of principal/rate/tenure changes, EMI is recalculated unless `emi_paise` is explicitly sent (`null` = recalculate). Once a payment exists the terms are locked (metadata still editable); closed loans are metadata-only. The UI shows the fields only while editable.
- **Editing/removing any recorded payment or prepayment** (`PATCH /loans/{id}/payments/{payment_id}`, `DELETE /loans/{id}/payments/{payment_id}`, plus `/loans/{id}/prepayments/{payment_id}` PATCH/DELETE aliases): active loans only; closed loans reject edits/removals (`payments on a closed loan cannot be edited/removed`). `PATCH` accepts `on`, `amount_paise` (must remain > 0), optional `principal_paise` + `interest_paise` for regular non-gold payments (both together, non-negative, sum equal to `amount_paise`), `fees_paise` (non-negative; regular payments only), `mode` (max 40 chars; regular-loan prepayments must be `reduce_tenure` or `reduce_emi`) and `note` (max 500 chars; same limits on POST bodies); returns the updated `PaymentOut` (now includes `split_explicit`). Dates cannot be in the future and edits must stay between the neighbouring payment dates (gold first payment also cannot precede the pledge start date). Gold-loan principal/interest splits are recalculated from simple-interest accrual and cannot be set directly; prepayment principal/interest/fees cannot be edited directly. `DELETE` returns updated `LoanOut` (includes `has_legacy_prepayment`). Any deletion writes `loan.payment_removed`; deleting a prepayment also writes `loan.prepayment_reversed`, and edits write `loan.payment_updated` with the old/new amount and date. Regular scheduled/bullet loans retain base terms (`base_tenure_months`, `base_emi_paise`) set at creation and refreshed when terms are edited while zero payments exist; they are not changed after payments are recorded unless all payments are removed. Every non-gold prepayment stores a `recast_snapshot` (pre-recast EMI/tenure/outstanding/remaining total + remaining schedule lines). Edits/removals deterministically replay remaining history from that base baseline: auto-derived regular payments use the next-unpaid schedule line split rules (exact, partial proportional, extra-to-principal), **explicit principal/interest splits are persisted with `split_explicit=true` and honored on replay when valid** (non-negative, sum == `amount_paise`, principal <= then-outstanding principal); a PATCH split override marks the payment explicit, while changing an explicit payment's amount without supplying a new split clears the marker and derives a fresh schedule split; prepayments validate amount <= then-outstanding principal and recast schedule/EMI/tenure, downstream payment allocations + snapshots + schedule + balances are refreshed, and gold payments replay accrued simple interest from the pledge date (rejecting any payment above total due at that date). Fully prepaying clears the schedule and reversing reopens the original schedule. Removing all payments restores the original terms-editable state. Legacy non-gold prepayments with `recast_snapshot IS NULL` reject edits/older-removal/reversal with HTTP 400 `DomainError` (`has_legacy_prepayment=true` in `LoanOut`, returned consistently by GET/list/PATCH/DELETE via `present_loan`), while latest regular-payment removal keeps the old baseline fallback. Import validates base terms (positive base tenure/EMI for scheduled non-gold loans; `tenure_months` 0–1200 shared with LoanCreate/LoanUpdate service+schema validation) and snapshot structure/version; missing base columns in older backups fall back to current tenure/EMI, and `_base_regular_state` falls back to current tenure when schedule rows exist. Older backups missing `split_explicit` infer flags from stored splits using the same auto-split replay for non-gold no-prepayment loans (custom splits become explicit, auto rows stay auto); prepayment loans conservatively mark missing regular-payment splits explicit; gold ignores the marker. JSON export/import preserves base terms, recast snapshots, and `split_explicit`. UI: Payments table shows Edit and Remove on every active-loan row (closed loans show a locked note; legacy loans show a note and disable ineligible Edit/Remove controls with accessible labels covering both prepayment and non-latest regular cases); Edit opens an inline focused panel for date/amount/mode/note (note maxLength 500) with recast warning, busy/disabled/error handling, Escape cancel and trigger focus restoration; Remove shows a confirmation panel explaining regular prepayment recast reversal, gold accrued-interest recalculation, or regular downstream recalculation; success notices announce the recalculation and focus returns to the edited row trigger or removal notice. Quick Mark EMI paid still clamps when earlier overpayments left outstanding below the scheduled principal (scheduled split is not marked explicit).
- **Gold loans**: bullet loans with no EMI schedule (`tenure_months` is forced to 0, `emi_paise` 0, `first_due_on` null even if a tenure is sent) and an interest rate. They carry `start_on` (pledging date; defaults to today) and `maturity_on` (closing date; defaults to `start_on + 11 months`, month-end clamped); closing date must be after start date. Creating a gold loan stores `annual_rate_pct`; editing terms before any payment can change principal, rate, `start_on` and `maturity_on` (passing a new `start_on` without `maturity_on` re-derives closing = start + 11 months). `closed_on` records the actual closing date passed to `POST /loans/{id}/close` (`on`), and `LoanOut` exposes `start_on`, `maturity_on`, `closed_on`, `closure_type`. UI: Add/Edit gold loan shows Start date (pledging), Closing date and Annual interest rate plus collateral; changing start date auto-sets closing to +11 months (still editable); the list row shows from/closes dates, rate and repaid %; detail shows Start date, Closing date, Interest rate and (when closed) Closed on; Close form has a "Closed on" date field.
- **Loan progress**: the Loans list shows the repayment bar with a visible `%` and a hover/assistive label (`"NN% repaid"`); the same `% repaid` is included in the row meta text so it remains visible on mobile where the progress column is hidden. `Meter` in the SPA now exposes `title` and `aria-label` with the percentage for all progress/share meters.
- **Quick "Mark EMI paid"**: `POST /loans/{id}/emi-paid` (optional body `{on?}`; default today) finds the next unpaid scheduled instalment (`opening_paid_instalments + non-prepayment payments + 1`) and records a payment for that instalment's `emi_paise` with its scheduled principal/interest split. Errors: closed loan (`loan is closed`), gold/bullet loan with no schedule (`no EMI schedule`), no remaining instalment (`no pending EMI to mark paid`). Returns `{id, on, amount_paise, principal_paise, interest_paise}`. Service: `loans.py::mark_next_emi_paid`. UI: active scheduled loans expose a **Record payment** action on the Loans list (sheet with EMI due / partial / dated modes) and the Loan detail page uses the shared EntityPage template with **Record payment** as the header primary action and a Payments tab containing the record-payment form plus history. EMI due mode shows instalment #, due date, total EMI and principal/interest split; confirming with **Confirm EMI paid** records the payment and reloads, and after the final instalment the form falls back to partial/custom mode. The form also supports partial/extra and dated payments, mode and notes.

### 6.4 Net worth `[built]`
- Active assets: `Σ current_value_paise`; `invested` separately; allocation per category with share %. Term-driven FD/RD values and invested amounts are computed as of business today from `details` on read (via the assets service `effective_asset_values`) in household and owner/custom-view aggregates and snapshots, so daily accrual stays current without GET side effects; legacy/manual FD/RD use stored columns.
- Active loans: liability = `Σ remaining_total_paise` (basis 1A, default) or `Σ outstanding_principal_paise`.
- `net_worth = assets − liabilities`.
- `emi_ratio = monthly_emi / monthly_income × 100`; `None` if income ≤ 0; `surplus = income − EMI`.
- Only `status = active` records are included; sold/archived/closed are excluded from current totals and remain in history.
- Owner view (`?owner=<name>`): non-business assets are counted at that owner's share from `owner_allocations` (unassigned assets are excluded); a **business** asset contributes that owner's **capital balance** from `business_transactions` (investments + reinvested profit − capital withdrawals assigned to them) and their out-of-pocket investments as `invested_paise` (owner_allocations is ignored for business in the owner view); loans are limited to loans tagged with that owner; income for the EMI ratio is that owner's latest month; household view sums all members' income in the latest month that has any income. With no `owner`, household totals use full asset values (a business's `current_value_paise` is its total capital balance) and all active loans. Owner matching is case-insensitive. The same owner selector is global in the UI and also filters asset/loan/insurance lists; see `docs/OWNER_FILTER.md`.
- **Custom view (multi-owner) view** (`?view_id=<id>` or `compute_net_worth(..., owners=[...])`): selected members' non-business `owner_allocations` shares are summed (e.g. 30% + 30% = 60%; other members' shares excluded); business assets use the sum of selected members' ledger capital and contributed investments; loans include only loans owned by selected members; income is the sum of each selected owner's latest recorded month. Asset lines aggregate categories and `share_pct` is relative to the view's assets. Household/owner behaviour is unchanged when no view is given. Full spec: `docs/CUSTOM_VIEWS.md`.

### 6.5 Disposal `[built]`
- `realised_gain = proceeds − selling_expenses − cost_basis`.
- v1: full disposal (cost basis = invested); proportional basis for partial disposals is `[planned]` with quantity fields.
- **Editing / removing assets**: `PATCH /assets/{id}` edits metadata, owner allocation, value fields, details and status. `owner_allocations` and the dedicated `GET/PATCH /assets/{id}/owners` endpoints (see §7.1) accept an empty `{}` for Unassigned or a validated split of existing household owners (canonical spelling via ordered Unicode casefold matching; active or inactive existing owners accepted consistently with ledger/CSV resolution; legacy ambiguous casefold-duplicate names rejected; duplicates, unknown/cross-household owners, blank/over-long names, >100 rows, zero/negative/>100 and non-total-100 shares rejected 400; floats/strings/booleans rejected 422 as percentages are whole-number integers). Editing a split immediately changes current net-worth owner/custom-view totals and owner-scoped asset lists (all computed on read); historical monthly snapshots are not rewritten. Single↔multi↔Unassigned conversions are supported, and archived/sold assets may be edited like other asset metadata (they stay excluded from active totals; sold cannot be restored). Ownership changes write `asset.owners_updated` (actor/source, before/after; ownership-only changed PATCH replaces the generic `asset.updated`, metadata-only PATCH writes `asset.updated`, combined edits write both, ownership-only no-op/empty PATCH writes none); update paths take a PostgreSQL row lock (`SELECT ... FOR UPDATE`; SQLite ignores it) so concurrent edits serialize and audit before/after stays current (SQLite last-writer-wins). Business `owner_allocations` edits remain metadata and never redistribute ledger capital; loans/insurance have no split percentages. `status` toggles `active ↔ archived` (archive removes it from active assets and net worth; restore brings it back). Marking an asset `sold` via PATCH is rejected; that must go through a disposal. Sold assets cannot be restored via status edit. Removing a loan (`DELETE /loans/{id}`) hard-deletes the loan, schedule items and payment history and writes `loan.removed` to activity.
- **Real-estate area × current rate valuation**: `details.area_sqft` (positive finite sq.ft, ≤ 10,000,000, at most 6 decimals) plus `details.rate_paise_per_sqft` (positive integer paise per sq.ft, ≤ 1,000,000,000) makes `current_value_paise = round_half_up(area × rate)` authoritative on create/update; rate requires area and the computed value must fit ≤ 9,000,000,000,000,000 paise. On create/update a supplied `current_value_paise` of 0/omitted or the exact computed value is accepted; a divergent manual value is rejected with 400. Future `valuation_on` is rejected for rate-driven create/update (legacy no-rate assets retain existing future-date behaviour). Manual `POST /assets/{id}/valuations` is rejected while rate-driven; assets without a rate keep manual current values and manual valuations. Optional `details.rate_history` entries `{on, rate_paise_per_sqft, note?}` are accepted in any order then normalized ascending with unique non-future ISO dates (≤500 entries, notes ≤200 chars, unknown keys rejected); explicit payloads >500 and automatic current-date appends beyond 500 return 400 (no silent trimming). Real-estate `PATCH details` merges supplied keys into stored details, preserving omitted rate/cost fields; explicit `null` clears keys (for example `rate_paise_per_sqft: null` returns to manual mode while retaining history). Creating with a rate or changing it (or changing the explicit valuation date) upserts the current rate in history for `valuation_on` (default business today, must not be future), same-date replaces and preserves an existing note unless a new note is supplied; changing only area with the same rate recomputes value without adding a rate entry; omitted `rate_history` preserves prior history; metadata-only edits preserve value/valuation date. Rate/area/valuation-date changes append an `asset_valuations` row (`source="rate"`, note `Area … sq.ft × …/sq.ft`) for active **and archived** assets, set `valuation_on`, and audit `asset.updated` plus `asset.valued`. Sold rate-driven assets keep `current_value_paise = 0`, skip recomputation/valuation rows/rate audits, and reject `details`/`current_value_paise`/`valuation_on` PATCH keys (even explicit `null`; metadata-only PATCH remains allowed via API and the SPA metadata-only sold Edit form); removing the rate restores the manual path while retaining history. Switching category into `real_estate` with details omitted re-validates stored details (malformed stored details from another category return 400 instead of being swallowed), rejects a stored future `valuation_on` for rate-driven results, and otherwise recomputes from area × rate, rejecting divergent manual values. `PATCH /assets/{id}` acquires a PostgreSQL `SELECT … FOR UPDATE` row lock on the asset (SQLite ignores; compiled lock test only, no live PG run). JSON/CSV export-import preserve these details; JSON import validates/normalizes strict real-estate details and computed values only when rate/rate-history fields are present (older backups without rate fields keep raw legacy details and manual values), treats sold rate-driven assets as exempt from computed-value equality while requiring/preserving `current_value_paise = 0`, and rejects active/archived mismatches. CSV import creates through the asset service (strict area/rate validation always applies) and reports row/column errors for invalid details or divergent values. UI: Add/Edit forms have a current-rate input and read-only computed current value/live preview (Edit clears via explicit null); detail shows area/rate/equation and a Property rate panel (update rate/date/note, newest-first history, same-date note preservation, date reset to today after save) with manual valuation hidden while rate-driven.

### 6.6 Business capital-account ledger `[built]`
**Full specification: `docs/BUSINESS_LEDGER.md`** (schema, formulas, API example, UI, worked example).
- Each business/shop is a separate asset of category `business`. It has **no manual valuation**: value = total capital balance. `business_transactions` is a dated member capital-account ledger; kinds are `investment` (out-of-pocket capital in), `profit` (`amount_paise` = total profit earned; `reinvested_paise` stays in capital, the remainder is profit taken out) and `capital_withdrawal` (member pulls capital out).
- `assets.invested_paise` = Σ investment amounts; `assets.current_value_paise` = Σ investment + Σ reinvested profit − Σ capital withdrawals; `valuation_on = null`. These are recomputed from the ledger after every add/edit/remove; business assets reject `POST /valuations`, PATCH of invested/current/valuation_on, disposal, and category changes to/from business.
- Creating a business with an opening investment records the first `investment` entry (`note="Opening investment"`, dated `acquired_on` or today), attributed to the single owner if the business has one. Amount > 0, dates not in the future, and every owner's capital balance must stay ≥ 0 after any change (over-withdrawals and removals that would go negative are rejected with 400).
- `GET /assets/{id}/business` returns transactions (date, id ascending) plus totals, XIRR, simple return, per-member `by_owner` rows and whole-business `monthly` rows. Totals: invested, profit, reinvested, profit taken out, withdrawn, capital balance. `simple_return_pct = profit ÷ invested`; monthly `return_pct = month's profit ÷ opening capital`; both `null` when the denominator ≤ 0 (1 decimal, half-up).
- **XIRR** (`domain/returns.py`, ACT/365, bisection): cash flows = investments as outflows, profit taken out and capital withdrawn as inflows, and current capital balance (per scope) as terminal value today. `null` when no solution (e.g. no outflows).
- `PATCH/DELETE /assets/{id}/business-transactions/{txn_id}` edit/remove entries and re-sync asset totals, owner summaries, monthly history and XIRR. Only active business assets accept ledger changes.
- `owner` is a validated family member (or `null` = Unassigned), canonicalised case-insensitively. Owner-filtered net worth uses the ledger capital assigned to that owner (§6.4).
- UI: Business detail shows a **capital account** (stats, bank-statement table with running balance and member/type/month filters, monthly profit history, per-member account table with "View statement", add/edit/remove ledger entry forms with reinvested/taken-out split). Add/Edit asset hide current value/invested/valuation for business; opening investment is edited as a ledger entry.
- Migration `83e80a78197a` adds `reinvested_paise` and (per decision 7A) resets prior business ledger rows and business asset values to 0.

### 6.7 Gold-loan collateral `[built]`
- `loans.collateral` (JSON) carries reference-only gold metadata: `loan_id` (bank loan/account ID) and `gross_weight_g` (grams). Entered when adding/editing a gold loan and shown on the loan detail; never auto-linked to a gold asset.

### 6.8 Gold, silver and jewellery valuation & daily rate refresh `[built]`
- Gold/silver assets store `details.grams` and `details.purity` (gold: 999/916/750; silver: 999/925/800). Jewellery stores `details.metal_type`, `details.quality` and `details.weight_gms` (see §5.2). Purchase/buy price = `invested_paise`.
- Per-gram rupee rate by purity (`domain.metals.rate_for_purity`): gold 999→`gold24k_per_gram`, 916→`gold22k_per_gram` (or derived 24K×916/999), 750→`gold18k_per_gram` (or 24K×750/999); silver 999→`silver999_per_gram`, 925→999×925/999, 800→999×800/999; platinum 999→`platinum999_per_gram`, 950→999×950/999, 900→999×900/999. `jewellery_purity` maps jewellery qualities (gold 24K/22K/18K → 999/916/750; silver/platinum quality = purity).
- Current value = round_half_up(Decimal(weight) × rupees_per_gram × 100) paise (non-positive rates are treated as unavailable). Gold/silver values are set on create/edit and recomputed for all active metal assets whenever a new `metal_rates` row is stored (manual override or live refresh); metal assets without grams/purity keep their manual value. Jewellery is always recomputed on create/edit, details changes, status transitions (notably archive→restore, which always re-applies the latest rate even if rates changed or disappeared while archived) and rate changes; it never falls back to buy price. Partial jewellery `details` PATCHes merge incoming keys over existing details so omitted `metal_type`/`quality`/`asset_class` are preserved (`asset_class: null` clears the override). If the required rate is missing (e.g. `platinum999_per_gram` is null), jewellery stores `current_value_paise=0`/`valuation_on=None`, `present_asset` and filtered/owner-share list rows return `current_value_available=false` + `valuation_message` (metal-specific), and net worth/snapshots/owner-share aggregates exclude that asset entirely (both value and invested) until a rate becomes available; negative asset values are never summed. `POST /assets/{id}/valuations` rejects jewellery. `POST /assets/{id}/disposals` rejects jewellery with no buy price (rather than reporting 100% gain); selling clears `valuation_on`. When a rate is applied, `valuation_on` is the rate's `fetched_at` converted to `Asia/Kolkata` (not the edit date); metadata-only PATCHes (name/notes) preserve it while edits to metal/quality/weight/details reapply the latest rate.
- **Jewellery buy price/gain**: optional `invested_paise`; frontend gain/loss is `current_value_paise − invested_paise` only when available and buy price > 0. XIRR uses purchase date + current value when both buy price/date exist (≥30 days). Jewellery defaults to chart class `jewellery` (Jewellery) while honoring `details.asset_class` overrides; gold and silver coin/bar assets default to chart class `gold`, displayed as **Silver / Gold Coins**. The Assets page has dedicated **Silver / Gold Coins** (`coins`) and **Jewellery** (`jewellery`) filter pills; overrides move an asset into that class's donut slice and filter.
- **Daily job:** APScheduler `AsyncIOScheduler` (Asia/Kolkata) started in FastAPI lifespan runs job `daily_metal_rate_refresh` (`run_metal_rate_refresh`) at `WT_METAL_RATE_REFRESH_HOUR:00` (default 10:00). The live provider is selected by `WT_METAL_PROVIDER` (default `goodreturns`): it fetches the GoodReturns gold, silver and platinum pages for `WT_METAL_GOODRETURNS_CITY` (default `chennai`; explicit `_GOODRETURNS_GOLD_URL`/`_SILVER_URL`/`_PLATINUM_URL` override the derived URLs): 24K/22K/18K per gram, silver 999 per gram and optional platinum 999 per gram (Indian retail rates including duty/premiums, excluding GST/TCS/making charges) stores a non-override `MetalRate` with `source="goodreturns.in <City>"` (e.g. `goodreturns.in Chennai`) and revalues holdings. Platinum is optional/tolerant: a 404/unparseable/failed platinum page leaves `platinum999_per_gram=null` while gold/silver refresh; missing platinum makes platinum jewellery unavailable (and a later override/refresh clears/reapplies values). The parser accepts only explicit 999-platinum-per-gram context and rejects ambiguous pages (950-only, mixed-metal generic intros, per-10g prices, unlabeled tables). Manual overrides validate every provided rate as a finite positive Decimal with at most 2 decimal places and reject blank/invalid/non-positive values with HTTP 400. `WT_METAL_PROVIDER=spot` instead converts gold-api.com XAU/XAG spot (USD/oz) × USD/INR from open.er-api.com (`source="gold-api.com spot × USD/INR"`; excludes Indian duty, so lower than retail; no platinum). Failures are logged and the last known rates stay. `POST /metal-rates/refresh` triggers the same flow on demand; `WT_METAL_SCHEDULER_ENABLED=false` disables all APScheduler jobs (metal refresh, month-end snapshots, daily reminders and monthly investments). See `docs/METAL_RATES.md`.
- UI: Add/Edit gold/silver shows weight (g), purity and purchase price with a live computed current-value preview; jewellery shows metal type, dependent quality, net weight, optional buy price/purchase date and a live value/gain preview or clear unavailable message. Settings shows Gold 24k/22k/18k, Silver 999 and Platinum 999 with a "Refresh live rates now" button and manual override fields.

### 6.8a FD/RD term deposits `[built]`
- **Formulas/conventions** (`domain/deposits.py`, Decimal precision 50, round half-up to paise): tenure via `add_months(start_on, tenure_months)` with month-end clamping; ACT/365 elapsed years `days/365`; after maturity values are capped at maturity value; before start FD value = principal / RD value = 0 (start dates cannot be in the future via API). Compound factor = `(1 + r/(100×n))^(n×t)` for `n` = 1/2/4/12 (`annual`/`half_yearly`/`quarterly`/`monthly`); simple = `1 + r/100 × t`.
- **FD**: `maturity_value = round(principal × factor(total_days))`; `current_value = min(round(principal × factor(elapsed_days)), maturity_value)` (cumulative/simple). `periodic` payout: `current_value = maturity_value = principal`, `accrued_interest_paise = 0`, `total_interest_paise = round(principal × r/100 × total_days/365)` (interest paid out periodically is excluded from the deposit balance). `invested_paise = principal`; `total_committed_paise = principal`.
- **RD**: installment due dates `add_months(start_on, i)` for i = 0..n-1 (first installment on start date); `maturity_value = round(Σ installment × factor(days(due,maturity)))` (sum unrounded then round once); `installments_paid` = due dates ≤ as_of (all at/after maturity); `current_value = maturity_value` when as_of ≥ maturity else `min(round(Σ_paid installment × factor(days(due,as_of))), maturity_value)`; `invested_paise = installment × installments_paid`; `total_committed_paise = installment × tenure_months`; `accrued_interest_paise = current − invested`; `total_interest_paise = maturity − total_committed`. `progress_pct` = elapsed/total days capped 0–100 (formatted one decimal); status `upcoming`/`active`/`matured` (sold overridden).
- **Server-authoritative behaviour**: on create/update with valid terms, `current_value_paise` omitted/0 or exact computed value accepted, divergent value returns 400; `invested_paise` and `acquired_on=start_on` are derived server-side; stored current/invested are refreshed; `valuation_on` is null (never stale). `PATCH details` merges keys with explicit null clearing (drops opposite FD/RD amount key when switching; recomputes/drops maturity when start/tenure/maturity changes); partial clearing that leaves incomplete terms returns 400; clearing all term keys returns to manual mode and freezes today's effective `current_value_paise`/`invested_paise` (unless the caller explicitly supplies manual replacements), setting `valuation_on=today`. Calendar overflow from far-future start/tenure (e.g. 9999-12-31 + 1 month) is converted to a 400 `DepositValidationError` on create/PATCH/JSON/CSV import instead of a 500; valid years 0001–0099 work and rate strings accept plain non-negative decimals (0–100, ≤4 decimals) canonicalised identically by frontend/backend (`.5`→`0.5`; scientific notation/underscores rejected). Switching category into `fd`/`rd` from another category re-validates stored details (malformed terms return 400) and recomputes, rejecting divergent manual values; switching out retains terms and stored/manual value (Edit UI sends retained details when leaving FD/RD and prefills/recomputes on return). Archived updates recompute accrual; archived term deposits use dated deposit cash flows for XIRR (sold deposits return `xirr_pct=null`). Sold term deposits have `current_value_paise=0`, `valuation_on=null`, summary `status="sold"`, reject `details`/`current_value_paise`/`valuation_on` PATCH keys including explicit null, and reject category changes (metadata edits still work); disposal cost basis for RD uses effective invested as of the disposal `on` date (default today) and persists that date's invested amount. Manual `POST /valuations` rejected for term deposits. Reads (`present_asset`, full/owner/custom-view lists with scaled values and scaled summary, net worth, XIRR, MCP list ordering) compute effective values on read without mutating DB rows; RD/FD XIRR uses dated cash flows (FD principal outflow + terminal current/maturity; periodic FD includes interest to date/term; RD installment outflows on due dates + terminal current/maturity). JSON export writes effective values; JSON import validates/normalizes terms, recomputes active/archived term values (accepts stale/older stored values), requires 0 for sold term deposits, and preserves legacy manual values/details; CSV export writes effective values, templates carry `details`, CSV import uses `create_asset` (strict terms/current validation, row/column errors). MCP serializer returns effective values and `deposit_summary`, and `list_assets` sorts by effective current value. UI: Add/Edit FD/RD `DepositFields` with terms toggle (starts on for new; on for valid term assets, off for legacy), live BigInt fixed-point preview mirroring server formulas (including periodic-interest overflow cap returning null), read-only current/maturity values/date, validation errors; unchecking fills manual fields and clears term keys; Asset detail summary panel + progressbar + no valuation form for term deposits. No schema migration.

### 6.9 Snapshots `[built]`
- Month-end (IST) job at 23:55 on the last day computes net worth + per-category lines for every household and upserts `monthly_snapshots` (`source=auto`), skipping locked months. Manual `POST /history/snapshots` records `source=manual`; each snapshot job/manual call recalculates only its target month when unlocked, while locked months are left unchanged.
- JSON export/import preserves snapshots and their `locked` flag (merge updates unlocked months; locked months are skipped in merge and replaced in replace mode). The Dashboard compares current totals with the previous month-end snapshot where available.

### 6.10 Investment-account ledger (NPS, EPF, stocks, mutual funds) `[built]`
**Full specification: `docs/INVESTMENT_LEDGER.md`.**
- Categories `nps`, `epf`, `stocks`, `mutual_funds` each have a dated `investment_transactions` ledger: `investment` (monthly contribution: cost and value +amount), `redemption` (partial/full withdrawal up to value available on that date: value −amount, cost basis reduced proportionally, realised gain tracked) and `value_update` (`amount_paise` = new total value; statement shows gain/loss vs previous value). Chronological replay by date then id validates redemptions; add/edit/remove replays and rejects changes that would make a later redemption exceed available value.
- Ledger is the source of truth: `assets.invested_paise` = cost basis, `assets.current_value_paise` = account value, `assets.valuation_on` = latest value-update date. Valuation, disposal, direct PATCH of those values and category changes are rejected for ledger categories.
- `GET /assets/{id}/investment` returns statement rows with `invested_after_paise`, `value_after_paise`, `amount_delta_paise`, `realised_gain_paise`, plus contributions, redemptions, realised gain, invested, current value, `gain_paise = value + redemptions − contributions`, simple return = gain ÷ contributions, XIRR (contributions out, redemptions in, terminal value today; value updates are not cash flows) and `monthly_plan` (`amount_paise`, `month`, `status` = unset/inactive/pending/recorded/skipped, `source` = auto/manual/null for recorded, `recorded_transaction_id`, `recorded_paise`, `recorded_on`). `POST/PATCH/DELETE /assets/{id}/investment-transactions` manage entries.
- **Per-member sub-ledgers (issue #39, no migration):** `GET /assets/{id}/investment-ledger` (alias `/investment-ledger/member-ledgers`; optional case-insensitive `?owner=` narrowing returned members only) derives each owner's sub-ledger on read from the existing `investment_transactions` ledger + current validated `owner_allocations` (no new table/column, no per-entry attribution). Historical contributions/redemptions/value changes are scaled retrospectively by current shares (matching owner-filtered net worth scaling; ownership edits rescale immediately while household totals/snapshots stay unchanged). For validated 100% splits, deterministic largest-remainder allocation (sorted owner names, penny ties to earlier owner) reconciles penny-exact to the household ledger; redemption cost basis is allocated by member cost (scaled by the ownership factor for legacy partial splits), redemptions/value losses are capped at member balances before overflow redistribution (no negative balances/drift), and value-update gains/losses are allocated as the household delta with cost basis unchanged (rounding may assign 0 paise to a tiny holder). Legacy fractional reconciliation/member shares keep fractional precision instead of collapsing to 100.0%/0.0%. Unassigned `{}` returns empty `members` with `ownership_state="unassigned"` and unchanged household totals; partial/over-100 legacy JSON allocations are reported as `partial`/`over_allocated` (partial leaves residual unallocated; over-100 normalised proportionally). Inactive owners remain listed with `owner_active=false`; archived assets remain readable. Member totals include contributions, redemptions, realised gain, invested, current value, gain, simple return and member XIRR (same money-weighted methodology on scaled dated flows + terminal value business-today, `xirr_cash_flow_count`/`xirr_covered`, `null` when no solution), `share_pct`, and member statement rows; response also carries matching `household` totals, `member_count`/`xirr_member_count` and `reconciliation` differences/`reconciles`. Cookie or bearer `wealth:read`; missing/cross-household 404; non-ledger 400. JSON/CSV export formats are unchanged; member breakdowns are derived on read.
- Asset creation records the opening investment and, when the entered current value differs, an opening value update (`acquired_on` or `business_today()` in Asia/Kolkata). Ledger defaults and future-date checks use the shared business-today helper; existing stocks/MF/retirement assets are backfilled by migration `5483abce7074`; `retirement` is removed and mapped to `nps`.
- UI: investment asset detail shows an Investment account with stats (value, invested cost, total gain + simple return, XIRR), a newest-first statement with running Invested/Value after columns and type/month filters, and add/edit/remove forms (investment, redemption, value update). A **By family member** panel (issue #39) adds accessible member tabs (roving tabindex, arrows/Home/End), per-member stats/tally, a read-only member statement and explicit Unassigned/legacy-partial/inactive-owner/empty/loading/error states. Business and investment assets hide the generic valuation/sale forms. Dashboard and Assets list row links open the full detail page.
- **Monthly investment plan + recurring automation**: ledger assets have an optional `monthly_investment_paise` (set/cleared via `PATCH /assets/{id}`; non-negative, only allowed for nps/epf/stocks/mutual_funds). The daily 09:00 IST `monthly_investments` job creates one current-month `investment` entry (note `"Monthly investment"`, dated the run day) for each active ledger asset with a positive amount, idempotently per asset/month (Asia/Kolkata): an existing manual one-click entry or a prior auto-run `activity_events` marker prevents duplicates, missed days within the month catch up, missed closed months are skipped (no backfill), and archived/sold/unset assets are skipped. Auto entries use audit action `asset.investment`, `source="system"`, `actor="scheduler"` with `after_json.dedupe_key = monthly_investment:asset:<id>:<YYYY-MM>` plus `transaction_id`/`transaction_fingerprint`/`month`/`amount_paise`; no migration. Amount/date-only edits to an auto entry stay `recorded`/`auto` (same row identity); editing its note away from `"Monthly investment"` or removing it leaves the month `skipped` (not recreated until next month); editing a manual entry's note away from `"Monthly investment"` or removing it returns the month to `pending` so the next run can auto-create. A manual replacement reusing a deleted SQLite rowid is still `source="manual"` because the fingerprint includes `created_at`. The Investment account shows a Monthly investment block: Set amount / Change amount, the fixed amount per month, a status pill (Pending / Recorded / Auto-recorded / Paused / Skipped this month), and a one-click **Invest ₹X for <Month>** button (with confirmation only while pending and active); it posts a normal `investment` transaction dated today with note `"Monthly investment"`. The regular Add ledger entry form remains for extra/variable contributions. Details in `docs/INVESTMENT_LEDGER.md` §5.1.

### 6.11 Global owner filter `[built]`
**Full specification: `docs/OWNER_FILTER.md`.**
- A global Household / member selector in the app shell (persisted per household in localStorage, falls back to Household when a member is deactivated) filters Dashboard, Assets, Loans and Insurance; Settings and History stay household-level. New asset/loan/policy forms default the owner to the selected member.
- `GET /assets?owner=` returns only assets the member owns, valued at their share: non-business assets use `owner_allocations` percentages; business assets use the member's ledger capital balance and contributed investments (included when capital > 0). `GET /loans?owner=` and `GET /insurance-policies?owner=` filter case-insensitively by `owner`; detail endpoints remain full records. Editing an existing asset's owner split via `PATCH /assets/{id}` or `/assets/{id}/owners` updates all owner/custom-view totals and lists immediately on the next read (no cache/aggregate table); historical monthly snapshots stay as recorded. Investment-ledger asset detail likewise derives per-member sub-ledgers from the current split on read (`GET /assets/{id}/investment-ledger`; see §6.10).
- Business pages are shared: clicking a business from Household or a member-filtered Assets list opens the full business page with all members' entries. The Dashboard has a Businesses list (owner-scoped values in member view) linking to that shared page.
- **Custom views** (saved groups of members, e.g. "Me + Spouse") are managed in Settings → Custom views (`/settings#views`) and appear in the Viewing bar alongside Household/members. Selecting one filters Dashboard/Assets/Loans/Insurance with combined calculations (`view_id` query param) and persists like a member selection; removing it falls back to Household. Full spec: `docs/CUSTOM_VIEWS.md`.

### 6.12 Stale valuation tracking `[built]`
- `WT_STALE_VALUATION_DAYS` (default 45, bounds 1–3650) defines staleness for active assets relative to today in `Asia/Kolkata`: `valuation_stale` is true when `valuation_on` is known and `(today - valuation_on).days > threshold` (exactly threshold days is still fresh). `valuation_age_days` is the non-negative age (`null` when there is no known valuation date, and always `null`/false for ledger-only business assets).
- `AssetOut` includes `valuation_age_days` and `valuation_stale` on asset list/detail responses (including owner/custom-view scaled rows). Sold and archived assets keep their real age but are never stale; business assets are excluded (`valuation_age_days = null`, `valuation_stale = false`); investment accounts use `valuation_on` synced from their latest `value_update`; metals use `valuation_on` from the applied rate's `fetched_at` date in `Asia/Kolkata`. Missing valuation dates do not flag stale (no acquired-date fallback); future-dated valuations clamp to age 0.
- Creating an asset without an explicit `valuation_on` uses `business_today()` (Asia/Kolkata). Recording a valuation requires an active asset (sold/archived assets are rejected), is rejected for rate-driven real estate (update the rate/area via PATCH details instead), and always appends `asset_valuations` history; the asset's `current_value_paise` and `valuation_on` advance only when it has no date or the valuation date is on/after the stored `valuation_on` (same-date last write wins), so backdated/out-of-order rows never roll back a newer current value/date. Directly changing `current_value_paise` via PATCH refreshes `valuation_on` to `business_today()` (metadata-only edits do not; metal value edits use the applied rate date; rate-driven real estate derives its value from details and rejects divergent PATCH values, details/current-value/valuation PATCHes on sold rate-driven assets, and future `valuation_on`). Investment ledger opening entries, default dates and future-date checks and metal-purchase defaults/future-date checks also use `business_today()`. `Assets.tsx` and `AssetDetail.tsx` show an amber "Valuation stale · N days old · Last valued on <date>" badge; detail adds one actionable hint.
- Staleness is computed on read (no schema flag/migration or DB column). The daily `send_reminders` job in §11 creates monthly stale-valuation in-app notifications using the same rule. Live-priced categories (`gold`, `silver`, `jewellery`) with no valuation date (e.g. jewellery missing a metal rate) do not generate a manual "valuation due" reminder; jewellery is never nudged for manual valuation or stale-valuation reminders (its value comes from shared metal rates). Term-driven FD/RD keep `valuation_on=None` because they are valued on read as of today, so `_candidate_for_asset` skips them for valuation/stale reminders and `_event_is_unresolved` returns false for their persisted valuation events (a previously manual asset converted to term mode resolves its reminder); legacy/manual FD/RD retain normal valuation/stale reminder behaviour.

### 6.13 Asset images & uploads `[built]`

- `asset_images` metadata rows belong to an asset + household; binaries live under `WT_UPLOADS_DIR` (default `data/uploads`; Compose `/data/uploads` volume) as UUID-named files (`<32 hex>.jpg|png|webp`), never under the SPA/static tree and never in the database. The uploads directory is created `0700` (existing directories chmod `0700`), files are written `0600`, and startup rejects a `WT_UPLOADS_DIR` path that is a file.
- Upload endpoint accepts one or more multipart `files` (or `file`), enforces per-asset limit (`WT_UPLOAD_MAX_IMAGES_PER_ASSET`, default 5) and per-file size (`WT_UPLOAD_MAX_IMAGE_BYTES`, default 5 MiB), validates declared type + magic bytes for JPEG/PNG/WebP only (SVG/HTML rejected; mismatch rejected), sanitises original filename, writes all files or none, and records one `asset.image_uploaded` audit event per file. A request-body middleware caps POST `/assets/{id}/images` at `max_images × max_image_bytes + 1 MiB` (declared Content-Length and streamed bytes, HTTP 413 before Starlette multipart parsing); ownership + current count (`preflight_image_upload`) are checked before reading the body, and multipart parsing is limited to the remaining file slots/4 fields. Uploads lock the parent asset row (`SELECT … FOR UPDATE`) and metadata has unique `(asset_id, sort_order)`, so concurrent uploads cannot exceed the limit. List returns metadata ordered by `sort_order`/id; content is served with stored `Content-Type`, `X-Content-Type-Options: nosniff`, `Cache-Control: private, no-store`, `Content-Disposition: inline`; delete removes metadata + stored file (`asset.image_removed`); serve/list/upload/delete are household-scoped (asset ownership checked first), path-safe (UUID filename regex + resolved-parent check; DB corruption yields 404), CSRF/cookie consistent and bearer tokens require `wealth:read`/`wealth:write` per method. `GET /uploads/config` exposes both limits so the SPA validates dynamically. Missing files 404; deleting a missing file still removes metadata. `cleanup_orphan_files` removes unreferenced UUID-named files only and is wired to `wealth-tracker cleanup-uploads`; `scripts/backup.sh` briefly quiesces the app for a consistent DB+uploads snapshot; `scripts/restore.sh` validates the uploads archive before restoring DB/uploads and uses `wealth-tracker uploads-restore` (safe staging extraction + swap with rollback; `wealth-tracker uploads-restore --verify-only` available); replace JSON import deletes old image metadata/files and skips imported metadata (no binaries in JSON).

### 6.14 Assets filtered XIRR & gain/loss summary `[built]`

- **Endpoint:** `GET /api/v1/assets/xirr` accepts `status=active|sold|archived|all` (default `active`), `group=all|real_estate|business|equity|debt|coins|jewellery|other` (default `all`), `search` (optional), and `owner` or `view_id` (mutually exclusive, like `/assets` and `/networth`). Invalid enum values return 422; owner+view returns 400. Returns `{xirr_pct, xirr_asset_count, asset_count, status, group, xirr_applicable}`.
- **Filter semantics:** group mapping mirrors the SPA (`domain/asset_classes.py` + `labels.ts`, both checked against shared `tests/fixtures/asset_taxonomy.json`): valid own-key `details.asset_class` overrides move assets between groups (`gold` → `coins`, `jewellery` → `jewellery`, business/equity/real_estate/debt direct; `cash`/`other` → `other`); invalid overrides (including prototype keys such as `constructor`/`toString`) are ignored and fall back to the category default (`gold`/`silver` → coins, `jewellery` → jewellery, `stocks`/`mutual_funds` → equity, `nps`/`epf`/`fd`/`rd` → debt, `bank`/`cash`/unknown → other). `search` is a trimmed case-insensitive substring over the same space-joined fields as the Assets page: name, category label, class label (with valid override), `owner_allocations` keys, and asset status label.
- **Owner/view scope:** visibility and share scaling match `/assets` (`list_assets_for_owner`) via the shared owner-key normalizer: whitespace-only owner means no owner filter and padded owner names are trimmed, consistent with net-worth/list filters; non-business assets require a positive selected owner share and flows are scaled by that share; business assets require a positive selected-member ledger capital and flows include only selected members' transactions; unassigned assets are excluded for member/view scopes. Business ledgers loaded for visibility are passed into the cash-flow accumulator so scoped business assets are queried once, not twice; group/search filtering stays in Python because `details.asset_class`/label search text depends on JSON metadata and shared label maps (status is filtered in SQL).
- **Cash-flow reuse:** active-scope XIRR reuses the extracted `portfolio_xirr` flow accumulator (business ledger investments/profits/withdrawals + terminal selected capital; investment ledger contributions/redemptions + terminal value; metal purchase lots; dated assets purchase/open date + current value; 30-day minimum; ACT/365 XIRR). `asset_count` is the number of visible assets in the filtered scope and `xirr_asset_count` the number contributing dated flows. Default active/all/no-search matches the household `portfolio_xirr` at `/networth`.
- **Status policy:** XIRR is defined for active assets only. For `sold`, `archived`, and `all` statuses the endpoint returns `xirr_pct=null`, `xirr_asset_count=0`, `xirr_applicable=false` and the filtered `asset_count` matching the corresponding `/assets` list scope; the UI shows `—` with `XIRR is shown for active assets only`. No disposal/archive cash-flow reconstruction is attempted, so a household/global number can never contradict the filter.
- **Assets page summary cards (in order):** (1) `Total assets`, (2) `Total invested`, (3) signed `Total gain / loss`, (4) filtered **XIRR**. `Total assets`/`Total invested` include every matching asset where `current_value_available` is true (unavailable live-priced assets are excluded from totals and count as `unavailable`). Gain/loss is `Σ(current_value_paise − invested_paise)` over matching assets where `current_value_available` is true **and a cost is known**: available `jewellery` with `invested_paise <= 0` is excluded from `gainLossPaise` (matching the table row `—` / detail "Add a buy price to track gain or loss"), while its live value still counts in `Total assets` and 0 in `Total invested`; other zero-cost categories follow the row display as before. Therefore gain equals `Total assets − Total invested` only when no no-buy-price jewellery is present. `AssetSummary` tracks `availableCount`, `unavailableCount`, `gainEligibleCount` and `unknownCostCount`; the hint is `Excludes N unavailable asset(s)`, `Excludes N without a buy price` (combined with ` · ` when both apply) or `Current value − invested`, and when no gain-eligible assets remain (e.g. only no-buy-price jewellery) the card shows `—` neutral with that exclusion hint. Never an aggregate percentage. For non-active statuses (`sold`/`archived`/`all`) the gain card shows `—` with `Shown for active assets only` (sold values are zeroed and archived assets are outside active totals); an empty filter shows `—` with `No matching assets`. Values are `+₹…` green, `−₹…` red, or neutral `₹0` with a sign/text cue, not colour alone. Asset count stays in the PageHead subtitle (`N active assets` / sold / archived / assets shown) and filter pills.
- **XIRR card UX:** label is `Portfolio XIRR` for group All without search, `Filtered XIRR` for All with search, and `<Group label> XIRR` for a specific group (`Real Estate XIRR`, `Silver / Gold Coins XIRR`, `Jewellery XIRR`, etc.). Hints use the filtered coverage (`Weighted across X of Y assets`; no dates/short history/empty messages) and the note names the selected scope/counts. Search is debounced (250 ms); owner/view bootstrap gates the request; the request key is part of hook state so filter changes immediately show `—` / `Updating XIRR…` and stale in-flight responses are ignored (loading/error never leaves a previous group/search value); note is hidden while loading/error. Group/search/owner/view/status changes issue only the request for the new scope; no household `/networth` request is made by the Assets page. Pure helpers in `apps/web/src/assetSummary.ts` with Node tests (`npm run test:summary`, `tests/assetSummary.test.mjs`).
- **Layout:** 4-card grid on desktop, 2 columns at ≤768px and 1 column at ≤420px (verified at 390px) with no horizontal overflow.

### 6.15 Entity document attachments (assets, loans, insurance) `[built]`

- **Scope & policy:** assets (active, archived or sold), loans (active or closed while the row exists) and insurance policies can each hold private supporting documents. Metadata lives in `entity_documents` (household + exactly one entity FK via CHECK, unique UUID filename, indexes, migration `d2e8f4a1c6b9`); binaries live under `WT_UPLOADS_DIR/documents/` with random UUID names (`<32 hex>.<ext>`) and `0600` files in a `0700` directory. No public URL, no inline serving, no binaries in JSON/CSV exports.
- **Validation:** allowlist PDF (magic `%PDF-`), JPEG, PNG, WebP and non-empty UTF-8 plain text (`text/plain`; rejects NUL/C0 except whitespace, DEL/C1 controls; not starting after leading whitespace with HTML/SVG/script/XML markup; BOM-only/whitespace-only rejected). Declared MIME must be allowed and match detected binary content (aliases `image/jpg`/`image/pjpeg` normalized). SVG/HTML/JS/archives/executables/unknown binary → 415; content/declared mismatch, empty file or count overflow → 400; per-file size (`WT_UPLOAD_MAX_DOCUMENT_BYTES`, default 10 MiB) → 413. Limits: up to `WT_UPLOAD_MAX_DOCUMENTS_PER_ENTITY` (default 10, 1–100) documents per entity and aggregate batch `WT_UPLOAD_MAX_DOCUMENT_BATCH_BYTES` (default 100 MiB, 1 KiB–256 MiB); effective cap `min(max_documents × max_document_bytes, batch_bytes)`; `GET /api/v1/documents/config` exposes all three to the SPA. Each multipart file streams in chunks to a private `0700` staging file (`0600`) under `WT_UPLOADS_DIR` with per-file/aggregate caps during streaming (no whole-batch buffering), request body cap middleware uses the effective batch cap + 1 MiB overhead (declared/streamed 413 before multipart parsing), ownership/capacity preflight runs before parsing, multipart files/fields are bounded, and all staged files validate incrementally from disk before copying with `O_EXCL` into `documents/`. Parent rows lock with `SELECT … FOR UPDATE`; on validation/flush/audit/commit/copy failure staging and newly written files are cleaned and the transaction rolls back. Entity schema enforces `ck_entity_documents_content_type` allowlist and `ck_entity_documents_size_positive`.
- **Filenames/serving:** original names are percent-decoded once, reduced to a basename, stripped of control chars/quotes/backslashes, length-capped and defaulted to `document.<ext>`. Storage paths are rebuilt from the DB filename after strict UUID regex + resolved-parent validation (corrupt/traversal DB values → 404); stored disallowed content types or non-positive sizes are defensively rejected as 404. Download returns stored `Content-Type`, `X-Content-Type-Options: nosniff`, `Content-Disposition: attachment` with the sanitized original name (RFC 5987 for non-ASCII), and private/no-store cache policy.
- **API/auth:** `GET/POST /assets/{id}/documents`, `/loans/{id}/documents`, `/insurance-policies/{id}/documents`; `GET .../documents/{document_id}/content`; `DELETE .../documents/{document_id}`; `GET /documents/config`. List returns metadata only (`id`, `original_name`, `content_type`, `size_bytes`, `uploaded_by`, `created_at`, `url`). Every query checks household + entity ownership (cross-household/cross-entity → 404; deleted loan/policy/asset → 404). Cookie writes require CSRF/Origin checks; REST bearer tokens use `wealth:read` for GET/download and `wealth:write` for POST/DELETE. Uploads audit `document.uploaded` and deletes `document.removed` (entity type/id, before/after metadata; bearer source=agent with token name as actor and `uploaded_by`).
- **Lifecycle/backups:** delete removes metadata and stored file after commit (missing file still clears metadata safely); loan and policy deletion lock the parent row with `SELECT … FOR UPDATE` before deleting document rows; replace JSON import locks household asset/loan/policy rows before collecting/deleting old metadata/files, which are unlinked only after commit. JSON export includes `documents` metadata arrays under assets/loans/insurance policies (no binaries); import validates metadata and skips it with `skipped.entity_documents`; CSV exports omit documents. `scripts/backup.sh` archives the full uploads tree including `documents/`; `scripts/restore.sh`/`wealth-tracker uploads-restore` validates/stages/swaps both trees; `wealth-tracker cleanup-uploads` cleans unreferenced UUID image files and `documents/` files only (unknown files untouched). UI: reusable `DocumentsPanel` on AssetDetail/LoanDetail and an Insurance policy action/Sheet with dynamic limits (including batch ceiling), multi-upload progress, stale-response cancellation/keying, list with type/size/date/uploader, authenticated blob download, inline delete confirmation with cancel-trigger and post-delete heading focus restoration, retryable loading/empty/error states, accessible labels and responsive 1440/390 layout.

### 6.16 Full household backup & restore (images + documents) `[built]`

- **Purpose/scope:** per-household, owner-only cookie-session endpoints (`GET
  /api/v1/backup/full`, `GET /api/v1/backup/full/config`, `GET
  /api/v1/backup/full/status`, `POST /api/v1/restore/full`) combining the existing JSON export
  (metadata only inside `backup.json`) with every binary asset image/entity document
  referenced by the household's metadata. Host `scripts/backup.sh`/`restore.sh` remain the
  whole-instance scope (all households, DB, credentials/global settings). Other households,
  credentials/password hashes/sessions/agent/OAuth tokens and global metal rates are excluded
  and never modified.
- **Archive v1:** `manifest.json` (`format: wealthtracker.full_backup`, `version: 1`,
  `created_at`, backup ref with size/SHA-256, `entries` list for every non-manifest file with
  path/kind/size/SHA-256, `media` deterministic mapping using asset/loan/policy/entity indexes
  + image/document indexes in export order, optional count-only `warnings` for globally
  unreferenced/orphan live uploads with no paths), `backup.json` (`ExportPayload` v1),
  `uploads/<uuid>.<ext>` images and `uploads/documents/<uuid>.<ext>` documents. All entries
  are written `ZIP_STORED` (uncompressed ratio 1.0) so any downloaded archive restores under
  the same configured compression-ratio limit including `1`. Creation validates stored
  media paths/sizes and content with the existing image/document validators (including
  unreadable/same-size invalid-content failures as clear 400/415), enforces the same max-64
  JSON nesting limit on stored ledger JSON at build/preflight (clear 400/preflight issue before
  producing an archive), computes checksums while streaming to a private temp ZIP in a worker
  thread, enforces archive/uncompressed/file-count limits, `WT_IMPORT_MAX_BYTES` for
  `backup.json`, and the derived manifest cap `min(archive/uncompressed caps,
  64 KiB + 1024 bytes × max files)`, then streams with `StreamingResponse` and deletes the temp
  file in all paths; download records `household.full_backup_downloaded` without touching
  ledger/uploads and returns `X-WealthTracker-Omitted-Orphan-Files`. `config`/`status` expose
  configured limits, orphan count and preflight readiness/issues; orphan counting resolves a
  symlinked `WT_UPLOADS_DIR` base like upload services while reporting counts only.
- **Pre-body auth/parse:** `POST /restore/full` declares only `Request` + auth/session
  dependencies (no FastAPI `File`/`Form` parameters), so Starlette does not parse/spool the
  multipart body before auth. Any `Authorization` header is rejected 401, owner role 403, and
  the restore limiter is consumed before any body read (429 rejects without reading).
  Non-multipart content types are rejected without reading; only then is
  `request.form(max_files=1, max_fields=3)` called manually, duplicate/unknown/missing fields
  rejected, confirmation/password validated after parsing (exact `REPLACE` + current password
  `verify_password`), and every upload closed in `finally`. Parser-level multipart errors
  (malformed multipart, >1 file or >3 fields via `MultiPartException`/HTTP/value errors) are
  sanitized 400; semantic field-validation errors (missing/duplicate/unknown/wrong-type/
  overlong fields) are sanitized 422; confirmation/password mismatches are 400, never echoing
  passwords. The route's `openapi_extra` documents the required `multipart/form-data` body
  (`file` binary, `confirmation`, `password`) and 400/401/403/413/415/422/429 responses without
  adding pre-parsed dependency parameters. Failure audits use a fresh DB session with a safe
  generic summary (or an "outcome unconfirmed / manual verification needed" summary when a
  commit outcome cannot be confirmed).
- **Restore validation/staging:** upload spooled in chunks to a private 0600 temp file with
  exact `WT_FULL_BACKUP_MAX_BYTES` cap (middleware caps body at limit + 1 MiB) and temp cleanup
  on cancellation/`BaseException`; EOCD/Zip64 metadata is pre-scanned from a bounded tail
  read and the central-directory bytes (`cd_offset..cd_offset+cd_size`) are stream-scanned
  before `ZipFile`/`infolist()`: each central-directory header signature/lengths/bounds is
  validated, actual record count is counted and rejected when it exceeds the EOCD-declared
  count or configured `WT_FULL_BACKUP_MAX_FILES`, malformed/truncated/trailing bytes are
  rejected, and no `ZipInfo` objects are constructed until after the scan (literal EOCD
  `0xFFFF` = 65,535 entries with no Zip64 locator is accepted then checked against configured
  bounds `64 KiB + 2048 bytes × entries`; valid Zip64 archives pass). Whole ZIP validated in a
  worker thread before live writes: corrupt/encrypted/
  unsupported compression; zip-slip traversal/absolute/drive/backslash/control/dot/reserved
  paths; duplicates with paths named; directory/symlink/device/invalid regular-file mode;
  archive/uncompressed/file-count/compression-ratio limits (header + actual streamed bytes);
  exact manifest/entry set with unexpected/missing paths named; sizes/SHA-256; JSON depth
  pre-scan (max 64) + `RecursionError` handling for clear 400 (no C-stack crash/500; the
  same max-64 rule is enforced on build/preflight so server-made archives always restore);
  manifest/backup schema failures 422; `backup.json` header-capped/read-capped at
  `WT_IMPORT_MAX_BYTES`; export schema and `_validate_import_payload` rules; every JSON media
  metadata index has exactly one mapped archive file (missing/extra/duplicate mappings named
  in errors); staged image/document files validated with existing content/size validators
  (magic bytes/MIME/allowlists/plain-text/size caps). Staging dir uses sequential internal
  names and is cleaned in `finally`; errors map 413 limits, 415 unsupported media, 422 schema,
  400 other invalid/unsafe/checksum/business errors.
- **Threading & transaction boundary / atomic replace:** routes capture needed auth/metadata
  primitives and end the auth read transaction (`_end_read_transaction` rollback, plus service
  rollbacks after metadata/reference reads) before body parsing/spooling or offloaded work;
  no ORM attribute is lazily accessed post-rollback. ZIP validation/extraction/hash/write,
  media validation/content checks, orphan scan, ZIP build and media install/cleanup run in
  worker threads via `anyio.to_thread.run_sync(..., abandon_on_cancel=False)` and never
  receive/touch the async DB session; DB work stays async on the event loop, and no pooled DB
  connection is checked out idle-in-transaction during ZIP/media work. Validated files are
  installed under new random UUID filenames with `O_EXCL`/`0600`/`0700` before the fresh DB
  transaction starts; `import_payload(mode="replace", media_plan=...)` requires the plan
  installed and deletes/restores ledger rows exactly like JSON replace (users/sessions/
  tokens/global rates untouched), inserts new `AssetImage`/`EntityDocument` rows preserving
  metadata, flushes and commits. Pre-commit validation/file-install failures roll back DB and
  unlink only newly installed files (cleanup still runs if rollback raises; session closed),
  leaving old household rows/files and other households' files intact; old files are unlinked
  only after a confirmed commit. **Every submit/commit exception is treated as ambiguous**:
  SQLAlchemy session transaction state (including real DBAPI `do_commit` failures after a
  real commit) is never proof of rollback. A fresh-session probe retries up to 4 times with a
  short bounded wait: positive committed observation => keep new files and treat as success;
  if never positively confirmed (no-row probes, probe errors, lost ack, rollback failure)
  => preserve newly installed files for reconciliation, return clear 400 and failed audit
  summary "outcome unconfirmed; manual verification is needed" rather than "no changes were
  saved" (normal non-full JSON imports instead raise generic 400 `Import completion could not
  be confirmed; verify data before retrying` without file wording). Cancellation/`BaseException`
  around install/commit rolls back/cleans uncommitted files, preserves already-committed
  files, and staging is cleaned in `finally`. Records `import.completed` +
  `household.full_restore_completed` in the same transaction (audit summary/imported subset
  includes credit cards, bills and bill splits alongside assets, loans, policies and media);
  response `ImportResult` replace counts restored entities including credit cards/bills and
  media with a `Full backup restored:` message listing those counts. UI (Settings → Import &
  export) separates the full card from JSON-only/CSV cards: preflight `status` then direct
  same-origin download targeted at a hidden iframe (no JS Blob buffering; server sends
  `SAMEORIGIN` + CSP `frame-ancestors 'self'` only on `/api/v1/backup/full` success/error so
  the same-origin error body can be parsed into an in-page alert without main-page navigation,
  while other paths remain `DENY`/`'none'`) with orphan-count warning/notice, upload progress/
  validation/error/success states, destructive warning, exact `REPLACE` + password fields,
  invalid-field focus and reload after success; JSON/CSV flows remain unchanged.
- **Concurrency caveat:** large ZIP build/restore consumes a worker thread and disk/CPU for
  its duration; concurrent operations share the bounded worker pool (anyio default ~40), and
  SQLite/PostgreSQL write serialization still applies.

---

## 7. REST API (`/api/v1`)

### 7.1 Conventions
- JSON only. Request/response bodies use **paise integers** for money; ISO dates (`YYYY-MM-DD`); months `YYYY-MM`.
- Auth `[built]`: web session cookie (`wt_session` HttpOnly/Secure in prod/SameSite=Lax) + `X-CSRF-Token` on unsafe methods. Unsafe requests with an `Origin` header must pass the Origin allowlist (same host, dev Vite origins, or `WT_ALLOWED_ORIGINS`). Login and password-reset requests are throttled per IP(+email), reset confirm per IP; reset request/confirm are CSRF-token exempt like login/register. Reset request responses are identical for known/unknown/inactive emails; deliverable requests commit hashed token + pending audit before responding and send email/update audit status in a background task. Reset links use `WT_PUBLIC_BASE_URL` (mandatory https in prod; loopback-only dev fallback) and carry the token in the query string (application access logs record path only; the preserved `AccessLogRedactionFilter` redacts sensitive query params including `token` if a query appears in a log line; still mitigate with single-use hashing/no-referrer/no-store/URL scrubbing; invite links use fragments that never reach the server). Confirmation revokes all sessions, other reset tokens and OAuth/MCP tokens/pending codes; normal password change also revokes OAuth grants. **REST agent tokens** use `Authorization: Bearer wt_agent_...` on domain `/api/v1` endpoints: hashed lookup, household binding, safe methods require `wealth:read` and unsafe methods require `wealth:write` (403 `insufficient_scope`; invalid/revoked 401). When an `Authorization` header is present, bearer auth is authoritative and the session cookie is ignored; bearer calls are CSRF-exempt (no ambient cookie credential) but still pass the Origin allowlist. Cookie-only endpoints (auth/sessions, OAuth consent and token management, agent-token management, export/import including full backup/restore, household users/invites) reject bearer headers; owner-only admin routes among them (including full backup/restore) also reject member sessions with 403. MCP keeps OAuth 2.1 tokens plus optional static fallback described in §8/§9 and does not accept agent tokens.
- **Password reset & credential locks `[built]`:** password-reset request locks the user row by email (`lock_user_by_email_for_update`) before checking active state/issuing a token; confirmation purges stale tokens, previews the token to identify its user, locks the user, then locks the token (`user -> token` order matching lifecycle revocation) before rechecking active/used/revoked/expiry and updating the password. Deactivation/revoke-sessions/password-change lock the same user row, so reset issuance/confirmation serializes with revocation; SQLite ignores `FOR UPDATE` and serializes writes (compile/behavior tests, no live multi-worker PG race test).
- **Roles & invites `[built]`:** owners have all capabilities; members share the household ledger and day-to-day financial modules plus self-service password/sessions/OAuth grants, but owner administration is rejected with 403 for member sessions (and bearer tokens are rejected 401 on cookie-only admin routes). Owner-only: `PATCH /household`, `POST/PATCH /owners`, `POST/PATCH/DELETE /views`, `PUT /metal-rates/override`, `POST /metal-rates/refresh`, all `/agent-tokens`, all JSON/CSV export/import endpoints except authenticated CSV templates, all full-backup endpoints, and all `/household/users` + `/household/invites` routes. `get_current_owner` / `require_owner` in `api/deps.py` is the shared gate. Owners create single-use hashed invites (`WT_INVITE_TTL_HOURS`) returning a one-time `accept_path`/`accept_url` using the **URL fragment** (`/accept-invite#token=…`, kept out of request lines/proxy logs/Referer) plus optional email delivery status; duplicate existing-account/pending-invite conflicts use a uniform 409 detail. Household row locks serialize invite creation and owner-set mutations; revoke is a conditional pending-only UPDATE so accept/revoke cannot both commit. Public `POST /auth/accept-invite` is Origin-checked, CSRF-exempt and IP rate-limited, creates an active user in the inviting household with the invited email/role, marks the invite accepted atomically under a row lock and signs them in with normal cookies/CSRF. Owner administration supports list/revoke pending invites, list users, role changes, deactivate/reactivate (revokes sessions + OAuth grants/codes + pending password-reset tokens + creator-owned REST agent tokens; last active owner protected; self-deactivation rejected with 400), and revoke member sessions (also revokes pending reset tokens); all actions audit safely with the owner email as actor and no tokens/passwords. Login and OAuth consent/code/refresh issuance lock the user row (`FOR UPDATE`) and serialize with deactivation/revoke-sessions (which lock the same row) so credentials cannot commit after revocation; SQLite serializes writes instead (lock SQL compiled, no live multi-worker race test).
- Tenant `[built]`: REST endpoints derive `household_id` from the authenticated user or agent token; client-supplied household ids are never trusted. (MCP tools still take `household_id` arguments in the single-household beta.)
- Errors `[built]` (issue #28 + review hardening): REST `/api/v1` (except OAuth consent) non-2xx JSON uses the structured envelope `{"error": {"code": "...", "message": "...", "details": ..., "request_id": "..."}, "detail": ...}` with a deprecated top-level `detail` compatibility field. Codes map consistently: 400 `domain_error` (service/upload/full-backup rule) or `bad_request` (route HTTPException validation), 401 `unauthorized`, 403 `forbidden` (CSRF/Origin/owner/scope, preserving `WWW-Authenticate`), 404 `not_found`, 405 `method_not_allowed` (preserving `Allow`), 409 `conflict`, 413 `payload_too_large`, 415 `unsupported_media_type`, 422 `validation_error`, 429 `rate_limited` (+`Retry-After`), 502 `bad_gateway`, 503 `service_unavailable` (+`Retry-After`) and 500 `internal_error`; other statuses use snake_case codes. **All status >=500 force the fixed generic message/legacy detail `"Internal server error"` and `details: null`** regardless of exception/domain detail (no exception text/traceback/SQL/secrets); known headers are preserved. Validation 422 `error.details`/legacy `detail` contain sanitized `type`/`loc`/`msg` only (no `input`/`ctx`). Every HTTP response carries `X-Request-ID`; middleware accepts one trimmed safe 1–128 char `[A-Za-z0-9._:-]` incoming ID (duplicates/unsafe/missing get fresh `req_<32 hex>`), stores it in contextvar/scope state and attaches it to log records, and REST errors repeat it in `error.request_id`. Structured error log lines contain only `request_id`/`status`/`code`/`method` and a percent-encoded, 256-char-capped `path` (no query; spaces/control chars/U+2028/U+2029/quotes encoded to prevent log injection) plus exception class/stack locations for 5xx, never request bodies, tokens, or exception text. **Path-aware protocol surfaces:** OAuth (`/oauth`, `/oauth/*`, OAuth well-known metadata, and `/api/v1/oauth/consent` including trailing slash/subpaths) uniformly returns `{"error", "error_description"}`/redirects across body cap, CSRF/Origin, auth, validation, pre-auth/route rate limits, 404/405 and 5xx (`invalid_request` for 400/403/405/413/415/422, `unauthorized` 401, `not_found` 404, `temporarily_unavailable` for 429 and 503 (503 takes precedence over the generic 5xx `server_error` code mapping; the description is still fixed `"Internal server error"` for all >=500), and `server_error` for other 5xx; route-specific OAuth codes preserved; `Allow`/`Retry-After`/`WWW-Authenticate` preserved; no-store). MCP `/mcp*` uniformly keeps legacy `{"detail": "..."}` for middleware/auth/body/rate-limit/404/405/500 plus JSON-RPC/auth/`WWW-Authenticate` (never REST envelope); `/health` keeps its health body (including 503 `status: unavailable`); non-API middleware errors use legacy detail; successful static/SPA/CSV/ZIP/streaming responses are unchanged; SPA fallback excludes unknown `/oauth/*` except `/oauth/consent` so OAuth 404 is JSON. OpenAPI attaches a shared `default` `ErrorEnvelopeOut` response to REST operations and models `ValidationIssueOut` with typed details (optional detail-object extension); the SPA parses `error.message`/`error.details` first and falls back to legacy `detail`/OAuth/HTML/network errors (`apiError.ts`), with full-backup iframe error parsing sharing the same helper. Issue #47 builds on this shared context with structured key=value/JSON logs, one access-log line per request, `/ready` probes, optional error tracking and alert webhooks; `RequestObservabilityMiddleware` delegates request-ID/header handling to `RequestContextMiddleware` (one ContextVar/middleware/header owner).
- Idempotency: unsafe requests accept `Idempotency-Key`; replay returns stored response `[planned]`.
- Pagination: `?limit=&cursor=` → `{"items": [...], "next_cursor": "..."}` `[planned]` (lists currently return arrays).
- OpenAPI is generated by FastAPI at `/openapi.json` and `/docs`; `docs/API_AND_MCP.md` has
  curl examples. The web client keeps a committed snapshot (`apps/web/openapi.json`, exported
  by `scripts/export_openapi.py` with canonical sorted JSON in an isolated cwd/env) and
  generated type-only data contracts (`apps/web/src/generated/api.ts`, generated by
  `apps/web/scripts/generate-api.mjs` via `swagger-typescript-api` 13.15.0 with client/route
  emission disabled, union enums and sorted types). `apps/web/src/api.ts` keeps the runtime
  fetch/CSRF/401/download/XHR wrapper and aliases the generated contracts; explicit types
  remain only for dict-returning OAuth response interfaces and UI-only filter/union types.
  `tests/unit/test_openapi_schema.py` asserts `app.openapi()` matches the snapshot; Node
  `npm run check:api:types` asserts generated TS matches the snapshot; local
  `npm run check:api` runs both. CI runs the Python check in the backend job and the Node
  check in the frontend job (no server/DB/Redis required). No runtime behavior or migration
  change.

### 7.2 Endpoint catalogue

**Auth & household** `[built]` (multiple users per household with owner/member roles)
| Method | Path | Purpose |
|---|---|---|
| POST | `/auth/register` `[built]` | first-run: create household + owner user (closed after first user) |
| POST | `/auth/login` `[built]` | email+password → session + CSRF cookies |
| POST | `/auth/accept-invite` `[built]` | public invite acceptance (token, name, password; token comes from `/accept-invite#token=…` fragment): policy check, atomic user creation in inviting household with invited role, single-use hash token, auto-login cookies; Origin-checked, CSRF-exempt, IP rate-limited; generic invalid/expired error, 409 duplicate account |
| POST | `/auth/logout` `[built]` | revoke session, clear cookies |
| GET | `/auth/me` `[built]` | current user + csrf token |
| POST | `/auth/password` `[built]` | change password (revokes other sessions) |
| POST | `/auth/password-reset/request` `[built]` | email a single-use reset link; always generic success (no enumeration), throttled per IP+email; async background delivery after committing pending token/audit (no token when email/origin unavailable) |
| POST | `/auth/password-reset/confirm` `[built]` | consume token + set policy-compliant password; revokes all sessions, other reset tokens and OAuth/MCP tokens/pending codes, generic invalid/expired error, throttled per IP |
| GET | `/auth/sessions` `[built]` | list sessions |
| DELETE | `/auth/sessions/{id}` `[built]` | revoke one session |
| GET/PATCH | `/household` `[built]` | read (any member) / update (owner-only) household name, timezone, FY start |
| GET/POST | `/owners` · PATCH `/owners/{id}` `[built]` | owner list (any member) / add/edit/deactivate (owner-only) |
| GET/POST | `/views` · PATCH/DELETE `/views/{id}` `[built]` | custom views (saved member groups): list (any member), create/update/remove (owner-only); validated names/members, audit `view.*` |
| GET | `/household/users` `[built]` | owner-only list household users (id, email, name, role, active, created_at, last_login_at) |
| PATCH | `/household/users/{id}` `[built]` | owner-only change role (`owner`/`member`) or active flag under household/user row locks; blocks demoting/deactivating last active owner and self-deactivation (400); deactivation revokes sessions + OAuth grants/codes + pending reset tokens + creator-owned REST agent tokens; demotion revokes creator-owned tokens; audited |
| POST | `/household/users/{id}/revoke-sessions` `[built]` | owner-only revoke all web sessions + OAuth grants/pending codes + pending password-reset tokens for a household user under user row lock; returns counts incl. `password_reset_tokens_revoked`, audited |
| GET/POST | `/household/invites` `[built]` | owner-only list pending invites / create invite (`email`, `role` default `member`) under household row lock returning one-time `accept_path`/`accept_url` (`/accept-invite#token=…` fragment) and `email_status`; hashed token persisted, optional email, uniform 409 for existing account/pending invite, per-owner throttle, audit `invite.created` |
| DELETE | `/household/invites/{id}` `[built]` | owner-only conditional pending-only revoke (household-scoped; accepted → 400; idempotent; audit `invite.revoked`) |

**OAuth 2.1 for MCP** `[built]`
| Method | Path | Purpose |
|---|---|---|
| GET | `/.well-known/oauth-protected-resource` (+ `/mcp` aliases) | Protected Resource Metadata: canonical `/mcp/` resource, authorization server, scopes, documentation |
| GET | `/.well-known/oauth-authorization-server` (+ `/.well-known/openid-configuration`) | Authorization-server metadata: endpoints, PKCE S256, public clients, scopes |
| POST | `/oauth/register` | Dynamic public client registration (validated redirect URIs, no secret, least-privilege scopes) |
| GET | `/oauth/authorize` | Browser authorization endpoint (validates request, redirects to login/consent) |
| POST | `/oauth/token` | Authorization-code + PKCE exchange and refresh-token rotation (family revocation on reuse) |
| POST | `/oauth/revoke` | RFC 7009 token-family revocation |
| GET/POST | `/api/v1/oauth/consent` `[cookie + CSRF]` | Consent details and approve/deny decision (issues single-use hashed code) |
| GET | `/api/v1/oauth/tokens` `[cookie]` | Signed-in user OAuth tokens with client id/name, scopes, created/last-used/expiry/revoked-at, kind and active/revoked/expired status (no hashes) |
| DELETE | `/api/v1/oauth/tokens/{id}` `[cookie + CSRF]` | Revoke one OAuth grant family (ownership + household checked) |
| DELETE | `/api/v1/oauth/clients/{client_id}/tokens` `[cookie + CSRF]` | Revoke all of the signed-in user's OAuth grant families and pending unused authorization codes for one client; succeeds with only pending codes; returns `{status: "ok", revoked_grants, revoked_codes}`; audit `oauth.client_tokens_revoked` |

**Net worth** `[built]`
| Method | Path | Purpose |
|---|---|---|
| GET | `/networth?basis=remaining_total\|principal&owner=&view_id=` | summary: assets, liabilities, net worth, invested, monthly EMI, income, EMI ratio, category lines; `owner` shows that owner's share; `view_id` shows a custom view's combined totals (`owner` and `view_id` are mutually exclusive) |

**Assets** `[built]` (category/status/owner filters built; cursor pagination `[planned]`)
| Method | Path | Purpose |
|---|---|---|
| GET | `/assets?status=active\|sold\|archived\|all&category=&owner=&view_id=` | list; `category` filters by asset type; `owner` or `view_id` (mutually exclusive) returns only that member's/custom view's assets valued at their combined share (business = combined ledger capital); rows include computed `valuation_age_days`/`valuation_stale` `[built]` |
| GET | `/assets/xirr?status=active\|sold\|archived\|all&group=all\|real_estate\|business\|equity\|debt\|coins\|jewellery\|other&search=&owner=&view_id=` | filtered money-weighted XIRR summary `{xirr_pct, xirr_asset_count, asset_count, status, group, xirr_applicable}`; active-only XIRR (other statuses return null/false with filtered asset count); group/search/owner/view match the Assets page; enum validation 422, owner+view 400 `[built]` |
| POST | `/assets` | create (category, name, owners, invested, current value, dates, notes; optional stocks/MF `units` + `nav_paise` pair computes value and records opening value snapshot) `[built]` |
| GET | `/assets/{id}` | detail (including computed `valuation_age_days`/`valuation_stale` and `units`/`nav_paise` when tracked) `[built]` |
| PATCH | `/assets/{id}` | edit fields (incl. `monthly_investment_paise` for ledger accounts); rejects `units`/`nav_paise` (use `/units-nav`); validates/canonicalizes `owner_allocations`; archive/restore via `status` (sold only through disposal); ownership change writes `asset.owners_updated` `[built]` |
| GET | `/assets/{id}/owners` | presented `AssetOut` including canonical `owner_allocations` (cookie read scope or bearer `wealth:read`) `[built]` |
| PATCH | `/assets/{id}/owners` | replace existing asset owner split (`{owner_allocations: {...}}` or direct mapping; `{}` = Unassigned; validated as above; cookie + CSRF or bearer `wealth:write`; audit `asset.owners_updated`) `[built]` |
| GET | `/assets/{id}/valuations` | valuation history `[built]` |
| POST | `/assets/{id}/valuations` | record valuation `{value_paise, on?, source?, note?}` for an active asset; appends history and advances current value/date only if newest (same-date wins) `[built]` |
| POST | `/assets/{id}/disposals` | sell (full; partial `[planned]`) |
| GET | `/assets/{id}/business` | capital-account statement: transactions, totals, XIRR, simple return, `by_owner`, `monthly` `[built]` |
| POST | `/assets/{id}/business-transactions` | add `investment`, `profit` (with `reinvested_paise`) or `capital_withdrawal` `[built]` |
| PATCH | `/assets/{id}/business-transactions/{txn_id}` | edit a ledger entry; asset totals recalculated `[built]` |
| DELETE | `/assets/{id}/business-transactions/{txn_id}` | remove a ledger entry; asset totals recalculated `[built]` |
| GET | `/assets/{id}/investment` | investment-account statement: rows with running cost/value, aggregate `units`/`nav_paise` snapshot, totals, gain, simple return, XIRR, and current-month `monthly_plan` state; value_update rows include `units`/`nav_paise` snapshots `[built]` |
| GET | `/assets/{id}/investment-ledger` (alias `/investment-ledger/member-ledgers`) | derived per-member sub-ledgers from current `owner_allocations`: household totals + reconciliation + `ownership_state`; member share/flows/returns/XIRR coverage/statement rows; optional case-insensitive `?owner=` filter; cookie or bearer `wealth:read`; non-ledger 400/cross-household 404 `[built]` |
| POST | `/assets/{id}/investment-transactions` | add `investment`, `redemption` or `value_update` `[built]` |
| PATCH | `/assets/{id}/investment-transactions/{txn_id}` | edit a ledger entry; replay validation + asset totals recalculated `[built]` |
| DELETE | `/assets/{id}/investment-transactions/{txn_id}` | remove a ledger entry; replay validation + asset totals recalculated; removing a units/NAV snapshot rolls asset fields back to the prior snapshot or legacy mode `[built]` |
| GET | `/assets/{id}/units-nav` | units/NAV valuation snapshot history newest-first (`id`, `on`, `units`, `nav_paise`, `value_paise`, `note`) for a stocks/mutual-fund asset; household-scoped; non-stocks/MF 400 `[built]` |
| POST | `/assets/{id}/units-nav` | record `{units, nav_paise, on?, note?}` (Decimal strings; both positive/bounded) on an active stocks/mutual-fund asset; appends a `value_update` snapshot with `amount_paise = round_half_up(units × nav_paise)` and audits `asset.units_nav_updated` with before/after; cross-household 404, bearer `wealth:write` `[built]` |
| GET | `/uploads/config` | authenticated upload limits (`upload_max_images_per_asset`, `upload_max_image_bytes`) for dynamic UI validation `[built]` |
| GET | `/assets/{id}/images` | list image metadata (`id`, `asset_id`, `original_name`, `content_type`, `size_bytes`, `sort_order`, `created_at`, `url`) for an owned asset `[built]` |
| POST | `/assets/{id}/images` | multipart upload (`files`/`file`, JPEG/PNG/WebP magic-validated, limits/count, body cap 413, preflight capacity, household-scoped, CSRF or `wealth:write` bearer); returns metadata list `[built]` |
| GET | `/assets/{id}/images/{image_id}/content` | serve stored image with safe content type, `nosniff`, private no-store cache policy `[built]` |
| DELETE | `/assets/{id}/images/{image_id}` | delete metadata + stored file; audit `asset.image_removed`; requires CSRF or `wealth:write` bearer `[built]` |
| GET | `/documents/config` | authenticated document limits (`upload_max_documents_per_entity`, `upload_max_document_bytes`, `upload_max_document_batch_bytes`) for dynamic UI validation `[built]` |
| GET | `/assets/{id}/documents` · `/loans/{id}/documents` · `/insurance-policies/{id}/documents` | list attached document metadata for an owned entity (`id`, `original_name`, `content_type`, `size_bytes`, `uploaded_by`, `created_at`, `url`) `[built]` |
| POST | `/assets/{id}/documents` · `/loans/{id}/documents` · `/insurance-policies/{id}/documents` | multipart document upload (`files`/`file`, PDF/JPEG/PNG/WebP/UTF-8 text, magic/declared-type checks, streaming staging + incremental validation, per-entity/per-file/batch limits, 413 body cap, preflight count, household-scoped, CSRF or `wealth:write` bearer; audit `document.uploaded`); returns metadata list `[built]` |
| GET | `/assets/{id}/documents/{document_id}/content` · `/loans/{id}/documents/{document_id}/content` · `/insurance-policies/{id}/documents/{document_id}/content` | download stored document as attachment (`nosniff`, stored content type, private/no-store) `[built]` |
| DELETE | `/assets/{id}/documents/{document_id}` · `/loans/{id}/documents/{document_id}` · `/insurance-policies/{id}/documents/{document_id}` | delete metadata + stored file after commit; audit `document.removed`; CSRF or `wealth:write` bearer `[built]` |

**Loans** `[built]`
| Method | Path | Purpose |
|---|---|---|
| GET | `/loans?status=active\|closed\|all&type=&owner=&view_id=` | list; `type` (personal/shop/gold/other) and `owner` (case-insensitive) or `view_id` (mutually exclusive with owner) filters combine with status `[built]` |
| POST | `/loans` | create + generate schedule |
| GET | `/loans/{id}` | detail |
| PATCH | `/loans/{id}` | edit metadata any time; edit and rebuild terms (principal, rate, tenure 0–1200, EMI, first due, opening paid) while active with no payments; returns presented `LoanOut` including `has_legacy_prepayment` `[built]` |
| GET | `/loans/{id}/schedule` | schedule items |
| POST | `/loans/{id}/payments` | record instalment (split auto-filled if omitted); date must be <= today and non-decreasing; amount > 0 `[built]` |
| POST | `/loans/{id}/emi-paid` | quick action: mark next unpaid scheduled EMI paid with its scheduled split; date must be <= today and non-decreasing `[built]` |
| POST | `/loans/{id}/prepayments` | extra principal `{amount_paise, mode: reduce_tenure\|reduce_emi}`; date <= today and non-decreasing, amount <= outstanding principal `[built]` |
| GET | `/loans/{id}/payments` | payment ledger `[built]` |
| PATCH | `/loans/{id}/payments/{payment_id}` | edit date/amount/parts/fees/mode/note of any recorded payment or prepayment and replay balances/schedule `[built]` |
| PATCH | `/loans/{id}/prepayments/{payment_id}` | prepayment-only alias of payment PATCH; rejects non-prepayments `[built]` |
| DELETE | `/loans/{id}/payments/{payment_id}` | remove any recorded payment or reverse a prepayment; replay remaining history and recalculate `[built]` |
| DELETE | `/loans/{id}/prepayments/{payment_id}` | prepayment-only alias of payment DELETE; rejects non-prepayments `[built]` |
| POST | `/loans/{id}/close` | settle & archive `{on?, final_payment_paise, closure_type, note?}` |
| DELETE | `/loans/{id}` | permanently remove the loan + its schedule + payment history + attached documents/files `[built]` |

**Insurance** `[built]`
`GET /insurance-policies?status=&owner=&view_id=` (owner filter case-insensitive; `view_id` matches any member in a custom view, mutually exclusive with owner), `POST /insurance-policies` (validated `owner`), `GET/PATCH/DELETE /insurance-policies/{id}` (PATCH can reassign or clear owner; DELETE removes policy + premium payments + attached documents/files, audit `policy.removed`), `GET/POST /insurance-policies/{id}/premiums` (active policies only; date <= today; historical/backdated rows before `next_due_on` and today append history without advancing `next_due_on`, while current/overdue payments advance it).

**Income** `[built]`
`GET /income` (all records: month, owner, take_home_paise), `GET /income/latest` (latest record per owner + unassigned), `PUT /income/{month}` `{take_home_paise, owner?}` (owner must be an existing family member or null).

**Expenses & Money Flow** `[built]`
| Method | Path | Purpose |
|---|---|---|
| GET | `/expense-categories` | list household categories (read-only, no default re-seeding) |
| POST | `/expense-categories` | create category with optional non-negative `monthly_budget_paise`; case-insensitive unique name; audit `expense_category.created` |
| PATCH | `/expense-categories/{id}` | rename or edit bucket/color/budget/sort order; omitted fields unchanged, `monthly_budget_paise: null` clears; loan-bucket guard for categories with expenses; audit `expense_category.updated` |
| DELETE | `/expense-categories/{id}` | delete unused category (`{"status":"removed"}`, audit `expense_category.deleted`); 409 with reference count when expenses use it; 404 cross-household |
| GET | `/expenses/summary?month=&owner=&view_id=` | Money Flow summary including `by_category` spending |
| GET | `/expenses/calendar/totals` · `/expenses/calendar/entries` | calendar totals and cursor-paginated day entries |
| GET/POST | `/expenses` | cursor-paginated list / create expense |
| GET/PATCH/DELETE | `/expenses/{id}` | read, edit, or remove an expense |

**History & activity** `[built]` (entity filters built; full date/actor/range filters `[planned]`)
`GET /history` (snapshots), `POST /history/snapshots` (manual/auto upsert; locked months are not overwritten),
`GET /activity?entity_type=&entity_id=&limit=` (excludes system `reminder.*` and `reminders.*` events; those remain in the DB for notifications/audit). Full date/actor filters `[planned]`.

**Upcoming obligations** `[built]`
`GET /upcoming?days=1..365` (default 60; 422 outside the range; authenticated household only, `Asia/Kolkata`/household-timezone "today") returns a typed, date-sorted list of `{kind, title, due_date, days_until, overdue, amount_paise, source_type, source_id, loan_id, policy_id}`. Includes unpaid active loan EMIs from the remaining schedule (overdue items included), active insurance premiums at `next_due_on`, and active loan/gold-loan maturities (regular scheduled loans use the last pending instalment unless `maturity_on` is set; legacy gold loans without `maturity_on` fall back to `start_on` + 11 months and are skipped if both are NULL; gold-loan amounts include accrued interest through the household-timezone today, matching loan detail). Read-only; the scheduled `send_reminders` job reuses this logic and surfaces persisted alerts in `GET /notifications`.

**In-app notifications** `[built]`
`GET /notifications?limit=1..200` (default 50; authenticated household only) returns unresolved persisted reminder events newest-first as `{id, occurred_at, kind, title, summary, due_date, days_until, overdue, amount_paise, source_type, source_id, loan_id, policy_id, asset_id, period}` (`kind` = `emi`, `insurance_premium`, `loan_maturity`, `gold_loan_maturity`, `valuation`, `stale_valuation`). Before returning, each event is reconciled against the household's current state (`GET /upcoming` semantics for EMIs/premiums/maturities, active asset state for valuation/stale) and resolved reminders are omitted; paying an EMI, advancing a premium, closing a loan/policy, revaluing an asset or clearing staleness hides the stale alert. `days_until`/`overdue` are recomputed relative to the household-timezone today; `period` remains the original due date or `YYYY-MM`. Backed by `activity_events` (`action = reminder.<kind>`, `source = system`, structured metadata + `dedupe_key` + delivery metadata in `after_json`) with no new migration; the header bell popover and `/notifications` page consume it with loading/empty/error states. `GET /activity` excludes `reminder.*`/`reminders.*` system rows so the normal activity feed and the History activity tab (`/history?tab=activity`) show only user actions.

**Metal rates** `[built]`: `GET /metal-rates/latest` (any member), `PUT /metal-rates/override` (owner-only manual override row; revalues metal assets; audit `metal_rate.override`), `POST /metal-rates/refresh` (owner-only fetch live rates from the configured provider now (GoodReturns retail rates for the configured city, Chennai default; revalues metal assets; audit `metal_rate.refreshed`).
**Import/export** `[built JSON backup/restore, portable per-household full ZIP backup/restore with images/documents (owner cookie+CSRF, password re-auth, limits/checksums/rollback), CSV exports for all 16 modules (including goals) and CSV import for assets/valuations/loans/loan_payments/insurance/premiums/income/owners/expenses/credit_cards/credit_card_bills/goals/business_transactions/investment_transactions/snapshots/custom_views; Excel sheet importer is planned]`
| Method | Path | Purpose |
|---|---|---|
| GET | `/export` | Owner-only versioned full household JSON backup including goals, expenses and credit cards/bills without statement passwords (attachment; excludes credentials/sessions/tokens; media metadata only) |
| GET | `/export/{module}.csv` | Owner-only flat CSV for one module (assets, valuations, loans, loan_payments, insurance, premiums, income, expenses, credit_cards, credit_card_bills, business_transactions, investment_transactions, snapshots, owners, custom_views, goals) |
| GET | `/backup/full/config` | Owner-only cookie-authenticated configured full backup size/uncompressed/file-count/compression-ratio limits + `orphan_upload_files` global count |
| GET | `/backup/full/status` | Owner-only cookie preflight `{ready, issues[], orphan_upload_files}` for the Settings UI direct download |
| GET | `/backup/full` | Owner-only cookie session download of portable full backup ZIP (ledger JSON + referenced images/documents; manifest/checksums/orphan warnings; excludes secrets/other households/global rates; `X-WealthTracker-Omitted-Orphan-Files` header; only path with `X-Frame-Options: SAMEORIGIN` + production CSP `frame-ancestors 'self'` on success/errors; audit `household.full_backup_downloaded`) |
| POST | `/restore/full` | Owner-only cookie+CSRF multipart (`file` ZIP, exact `confirmation=REPLACE`, current `password`; OpenAPI `openapi_extra` schema + error responses); auth/owner/rate-limit before body read + manual capped form parse (parser errors 400, semantic field errors 422); no open DB transaction during worker validation/staging/install; atomic replace restore with EOCD/Zip64 literal-65,535 + stream central-directory scan/manifest/backup caps/limits/zip-safety and bounded-retry ambiguous-commit handling (all commit exceptions preserve files unless probe positively confirms committed); audits `household.full_restore_completed`/`household.full_restore_failed` (unconfirmed outcome summary when applicable) |
| GET | `/import/{module}/template.csv` | Authenticated CSV template (members allowed) for assets, valuations, loans, loan_payments, insurance, premiums, income, owners, expenses, credit_cards, credit_card_bills, goals, business_transactions, investment_transactions, snapshots or custom_views |
| POST | `/import/{module}.csv?dry_run=true\|false` | Owner-only preview (`dry_run=true`, default, rolled-back validation) or atomically import a raw `text/csv` body; row errors report row/column, history rows resolve unique household parent names (`asset_name`/`loan_name`/`policy_name`), commit records `import.completed` |
| POST | `/import?mode=merge\|replace&confirm=replace` | Owner-only import a JSON backup; merge is additive, replace requires `confirm=replace`; single transaction, validates everything first, records `import.completed`; attachments metadata-only/skipped; `ImportResult.message` summarizes restored counts including credit cards/bills, bill splits, goals, expenses, owners, custom views, loan history and premiums; ambiguous commit failure returns generic 400 `Import completion could not be confirmed; verify data before retrying` (no full-backup/file wording) |

**Agent tokens** `[built]` (cookie + CSRF management; bearer auth for domain `/api/v1` endpoints; existing `agent_tokens` table extended with nullable `created_by_user_id` FK/index by migration `f4b1c9d2e7a3` with active-owner backfill)
| Method | Path | Purpose |
|---|---|---|
| GET | `/agent-tokens` | Owner-only list household agent tokens: `{id, name, scopes[], last_used_at, revoked, active}`; never returns token hashes or plaintext |
| POST | `/agent-tokens` | Owner-only create `{name, scopes?}` (`scopes` list or space-separated string / `scope` alias); trim/dedupe/validate scopes against `wealth:read`/`wealth:write`, default least-privilege `wealth:read`; records `created_by_user_id` (locks creator row); returns metadata plus plaintext `token`/`token_type: Bearer` **once**; audit `agent.token_created` |
| DELETE | `/agent-tokens/{id}` | Owner-only soft-revoke (`revoked=true`) a household token; 404 cross-household; idempotent; audit `agent.token_revoked` |

Bearer semantics: `Authorization: Bearer wt_agent_...`; fixed REST scopes `wealth:read` (safe `GET`/`HEAD`/`OPTIONS`) and `wealth:write` (unsafe `POST`/`PUT`/`PATCH`/`DELETE`). Bearer lookup rejects tokens whose recorded creator is inactive or no longer an owner (legacy NULL-creator tokens remain valid). Malformed headers (missing/duplicate/wrong-scheme/non-Bearer syntax) return 401 with `WWW-Authenticate: Bearer error="invalid_request"`; non-ASCII/oversized/wrong-prefix/unknown/revoked tokens return 401 `invalid_token` (format/prefix rejected before DB lookup). On authenticated in-scope requests, `last_used_at` is stamped atomically with `WHERE id=? AND revoked=false` only after scope passes; 401/403 responses leave it unchanged. Insufficient scope returns 403 (`insufficient_scope`). Bearer calls are CSRF-exempt (the cookie is ignored when `Authorization` is present) while the Origin allowlist still applies. Bearer writes audit with `source="agent"` and actor = token name. Agent tokens cannot manage tokens/OAuth/import-export or access another household; MCP does not accept them.

### 7.3 Operational endpoints (outside `/api/v1`)

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` `[built]` | Liveness (existing semantics): `{status,app,environment}` 200 (or 503 `{status:"unavailable",...}` with `Retry-After: 1` if configured shared rate-limit store ping fails); unauthenticated, `no-store`, security headers, production HTTPS redirect applies |
| GET | `/ready` `[built]` | Readiness: DB `SELECT 1` + configured shared rate-limit store ping run CONCURRENTLY under one overall `WT_READINESS_TIMEOUT_SECONDS` deadline (0.1–10); 200 `{status:"ready",app,environment,checks:{database:"ok",rate_limit_store:"ok"}}` or 503 `{status:"not_ready",...,checks:{...}}` with `Retry-After: 1`; no secrets/exception text; unauthenticated, `no-store`, HTTPS guardrails apply (no app cache/rate-limit; restrict at proxy/network honestly documented). `/ready/` redirects 307 no-store; cancelled requests cancel/await both probe tasks. Compose app healthcheck, image Dockerfile `HEALTHCHECK` (via loopback + trusted `X-Forwarded-Proto: https`, 15s Docker timeout, readiness+2s margin) and installer wait use `/ready`. |
| GET | `/api/v1/version` `[built]` | Public unauthenticated `VersionOut` (`version`, optional `latest_version`, `release_url`, `update_available`, `release_check_status`, `release_check_error`, `checked_at`; `?refresh=1` bypasses TTL cache) for Settings → App & updates → App updates; `no-store`, normal security/request-id headers. |

HTTP responses also carry `X-Request-ID` (validated/sanitized incoming or generated), matching the
structured access log record (`event=http_request`, method, path, status, duration_ms, request_id).

---

## 8. MCP server (`/mcp/`)

- **SDK:** official `mcp` Python SDK v2 (`mcp.server.mcpserver.MCPServer`), mounted as Streamable HTTP ASGI at `/mcp/` (the app redirects `/mcp` → `/mcp/` with 307); target spec `2026-07-28`. The session-manager lifespan runs inside the FastAPI lifespan.
- **State:** stateless HTTP session manager; opaque ids; cursor pagination; write tools accept `idempotency_key` `[planned]`.
- **Scopes `[built]`:** `wealth:read` (read tools/resources) and `wealth:write` (mutation tools), configurable via `WT_MCP_READ_SCOPE` / `WT_MCP_WRITE_SCOPE`. `tools/list` is filtered by the token scopes; per-tool and resource calls enforce the required scope (`403` with `WWW-Authenticate: Bearer error="insufficient_scope", scope=...` when missing).
- **Auth `[built]`:** OAuth 2.1 access tokens (`Authorization: Bearer wt_at_...`, hashed lookup, expiry, revocation, audience and active-user checks) plus the optional static `WT_MCP_AUTH_TOKEN` fallback (constant-time compare; legacy full scopes, explicit `household_id` accepted for compatibility). `401` challenges include `resource_metadata="<base>/.well-known/oauth-protected-resource"` and `scope="wealth:read wealth:write"`; invalid/expired tokens use `error="invalid_token"`, and non-ASCII bearer headers are rejected safely. `WT_MCP_ENABLED=false` returns `404` for all MCP access. Production allows OAuth-only with an empty static token (still requires explicit https `WT_PUBLIC_BASE_URL`); a configured static token must be ≥32 chars. Development with an empty static token keeps local unauthenticated use; missing request auth context defaults fail-closed (no implicit read/write scopes), and unknown tool names require write scope. OAuth tool calls always bind to the token household: a supplied mismatching `household_id` is rejected with a tool error, and asset/loan resources are checked against the same household. MCP write tools audit with `source="agent"` and OAuth client name as actor. Client setup: `docs/API_AND_MCP.md`.

### 8.1 Tool catalogue (88 tools: 34 read, 54 write)

Core net worth, asset, loan, insurance, and income tools (`src/wealthtracker/mcp/server.py`):

| Tool | Scope | Input | Behaviour |
|---|---|---|---|
| `get_net_worth` | read | `household_id?` | summary + allocation |
| `get_net_worth_history` | read | `household_id?` | monthly net-worth snapshots |
| `get_upcoming_obligations` | read | `household_id?, days?` | upcoming loan EMIs and insurance premiums |
| `list_assets` | read | `status?` | assets |
| `get_asset` | read | `asset_id` | asset detail |
| `list_loans` | read | `status?` | loans (includes `next_due_on`) |
| `get_loan` | read | `loan_id` | loan detail (includes `next_due_on`) |
| `list_insurance_policies` | read | `status?` | insurance policies |
| `list_transactions` | read | `limit?` | recent activity, newest first |
| `create_asset` | write | `household_id, name, category, invested_paise?, current_value_paise?, units?, nav_paise?, notes?` | add asset; stocks/MF units+NAV computes value |
| `record_valuation` | write | `asset_id, value_paise, note?` | valuation (active asset; current value advances only if newest) |
| `record_units_nav` | write | `asset_id, units, nav_paise, on?, note?` | stocks/MF units x NAV valuation snapshot; audit source/actor; cross-household not found |
| `dispose_asset` | write | `asset_id, proceeds_paise, expenses_paise?` | full sale + gain |
| `create_loan` | write | `household_id, name, principal_paise, annual_rate_pct?, tenure_months?, type?, lender?, emi_paise?` | loan + schedule |
| `record_loan_payment` | write | `loan_id, amount_paise, principal_paise?, interest_paise?` | payment (date <= today, non-decreasing) |
| `record_prepayment` | write | `loan_id, amount_paise, mode?` | recast schedule (date <= today, non-decreasing, <= outstanding) |
| `close_loan` | write | `loan_id, final_payment_paise?, closure_type?` | close/archive |
| `create_insurance_policy` | write | policy fields | add insurance policy |
| `record_premium_payment` | write | `policy_id, amount_paise, paid_on?` | record premium payment |
| `update_monthly_income` | write | `month, take_home_paise, owner?` | upsert monthly take-home total |

Cashflow tools (`src/wealthtracker/mcp/tools_cashflow.py`):
- Read (7): `list_expenses`, `get_expense`, `get_expense_summary`, `list_expense_categories`, `list_recurring_expenses`, `list_income`, `get_latest_income`.
- Write (10): `create_expense`, `update_expense`, `delete_expense`, `create_expense_category`, `update_expense_category`, `delete_expense_category`, `create_recurring_expense`, `update_recurring_expense`, `delete_recurring_expense`, `log_recurring_expense`.

Credit cards and goals tools (`src/wealthtracker/mcp/tools_cards_goals.py`):
- Read (5): `list_credit_cards`, `list_credit_card_bills`, `list_goals`, `get_goals_summary`, `get_goal`.
- Write (10): `create_credit_card`, `update_credit_card`, `delete_credit_card`, `upsert_credit_card_bill`, `mark_credit_card_bill_paid`, `toggle_credit_card_bill_split`, `delete_credit_card_bill`, `create_goal`, `update_goal`, `delete_goal`.

Deep ledger tools (`src/wealthtracker/mcp/tools_ledger.py`):
- Read (8): `list_asset_valuations`, `get_loan_schedule`, `list_loan_payments`, `get_insurance_policy`, `list_cash_transactions`, `list_business_transactions`, `list_investment_transactions`, `get_latest_metal_rates`.
- Write (11): `update_asset`, `update_loan`, `update_insurance_policy`, `delete_insurance_policy`, `create_cash_transaction`, `delete_cash_transaction`, `create_business_transaction`, `delete_business_transaction`, `create_investment_transaction`, `delete_investment_transaction`, `record_metal_rates`.

Notifications, household/owners, custom views, snapshots, and itemized income tools (`src/wealthtracker/mcp/tools_admin_income.py`):
- Read (5): `list_notifications`, `get_household`, `list_owners`, `list_custom_views`, `list_income_entries`.
- Write (12): `dismiss_notification`, `dismiss_all_notifications`, `restore_notification`, `create_owner`, `update_owner`, `create_custom_view`, `update_custom_view`, `delete_custom_view`, `create_net_worth_snapshot`, `create_income_entry`, `update_income_entry`, `delete_income_entry`.

OAuth tool calls may omit `household_id` (the token household is used); static/non-OAuth callers may still pass `household_id` with the legacy default of 1. Notification dismissal/restore tools require a user-bound OAuth token. `tests/unit/test_mcp_parity.py` enforces exact classification (`tool_names == (READ_TOOL_NAMES ^ WRITE_TOOL_NAMES)`), disjointness, and non-exposure of `statement_password`.
Not exposed via MCP: `GET /credit-cards/{card_id}/statement-password`, asset images, entity documents, import/export, settings updates, user/token management.

### 8.2 Resources
- `wealth://household/summary`, `wealth://networth/history`, `wealth://activity/recent` `[built]`
- `wealth://assets/{asset_id}`, `wealth://loans/{loan_id}`, `wealth://insurance/{policy_id}` `[built as templates]`

### 8.3 Prompts `[planned]`
`monthly_net_worth_review`, `loan_payment_plan`, `insurance_renewal_review`.

### 8.4 Tool result & error contract
- Return structured content; annotate read/write. SDK serializes tool outputs; typed output schemas `[planned]`.
- Tool execution errors return `isError: true` with actionable text; protocol errors use JSON-RPC errors.
- Every call writes an audit event (`source=agent`, `actor=client_name`).

---

## 9. Auth & security `[built baseline incl. OAuth 2.1, multi-user invites/roles; 2FA planned]`

**Full security documentation: `docs/SECURITY.md`.** The web-session baseline is built:
- Email + password; **Argon2id** (time=3, memory=64 MiB, parallel=4); secrets masked via Pydantic
  `SecretStr`; password fields 8–20 chars for new registrations/changes (existing shorter or
  longer passwords can still log in up to 128 chars); common/name/email containment checks; rehash on login if needed;
  dummy-hash verify for unknown users; login failed-attempt throttling per IP+email
  (sliding window; shared Redis store when `WT_RATE_LIMIT_REDIS_URL` is set, otherwise
  bounded in-process LRU/timestamp-cap fallback; atomic Lua using Redis `TIME` + TTL cleanup
  + hashed key namespace; 429 + `Retry-After`; configured-store outage fails closed 503;
  post-success reset is best-effort so a reset-store failure does not fail the login; all
  API/MCP paths get a pre-auth normalized-IP general bucket plus verified-credential buckets
  after auth; `0` disables both with no store calls; MCP OAuth `last_used_at` updates only
  after the verified-token bucket allows the request).
- Session token (256-bit random) stored hashed in `user_sessions`; cookie `HttpOnly`,
  `SameSite=Lax`, `Secure` in production (forced), TTL 14 days, revocable. Logout revokes and
  clears cookies; password change revokes other sessions. Change-password UI in Settings.
- Self-service password reset (`POST /auth/password-reset/request` + `/confirm`, SPA
  `/forgot-password` + `/reset-password`): enumeration-safe generic request, rate-limited
  per IP+email; commits a pending single-use 256-bit token (stored only as SHA-256 hash,
  configurable TTL via `WT_PASSWORD_RESET_TTL_MIN`, default 30) and audit event, then sends
  email + updates audit status in a background task (no response wait; crash leaves pending;
  no token created when email or trusted origin unavailable). Reset links use
  `WT_PUBLIC_BASE_URL` (mandatory in production) or a loopback-only dev fallback, blocking
  Host-header poisoning. Confirmation enforces the password policy, revokes all active
  sessions, other unused reset tokens, OAuth/MCP tokens and pending OAuth codes, clears
  cookies and records safe audit events (no actor email/token); reuse/expiry/invalid tokens
  return the same generic 400. Reset endpoints are CSRF-token exempt (like login/register)
  but Origin-checked; validation 422 responses strip `input`/`ctx`; `/reset-password`
  strips the token from the URL via `history.replaceState` and sends `Referrer-Policy:
  no-referrer`.
- Household invites & roles (`WT_INVITE_TTL_HOURS`, default 168): owner-only invite
  create/list/revoke (household row lock; conditional pending-only revoke) returns a one-time
  fragment accept path `/accept-invite#token=…` (only SHA-256 token hash stored; optional
  Resend email with graceful skip/failed status), public Origin-checked/CSRF-exempt
  `POST /auth/accept-invite` atomically creates the invited user in the household with role
  `owner`/`member` and auto-login cookies, single-use/expiry/revocation with a uniform
  invalid/expired 400 and uniform 409 conflict detail, rate-limited create/accept, and audit
  events with no secrets. `/accept-invite` is `no-store`/`no-referrer` and strips the fragment
  token from the URL/history. Owners list users, change roles, deactivate/reactivate
  (revokes sessions, OAuth grants/codes, pending reset tokens and creator-owned REST agent
  tokens; last active owner and self-deactivation protected) and revoke sessions; login/OAuth
  issuance lock the user row against concurrent revocation. Members get 403 on owner-only
  admin/views/metal override/agent-token/export-import routes while sharing the ledger and
  self-service account features.
- CSRF double-submit token (`X-CSRF-Token`, constant-time compare) for unsafe API methods plus
  an **Origin** check on all unsafe `/api/v1/*` requests (same Host, dev Vite origins, or
  `WT_ALLOWED_ORIGINS`). Public login/register, password-reset request/confirm and
  `POST /auth/accept-invite` are CSRF-token exempt but still Origin-checked.
- Security middleware: production HTTPS→307 redirect, HSTS on secure responses, strict CSP in
  production, `nosniff`/`DENY`/`Referrer-Policy`/`Permissions-Policy`/COOP/noindex, and
  `Cache-Control: no-store` for `/api`, `/oauth`, `/.well-known/oauth-*`, `/mcp`, `/health`, `/ready`
  and sensitive SPA routes (`/login`, `/register`, `/forgot-password`, `/reset-password`,
  `/accept-invite`, `/oauth/consent`). The sole framing exception is `/api/v1/backup/full` (all methods and
  success/error responses): `X-Frame-Options: SAMEORIGIN` and production CSP
  `frame-ancestors 'self'` (other directives preserved), needed for the Settings hidden
  same-origin download iframe to read error bodies; every other path stays `DENY`/`'none'`.
  The outermost security middleware applies headers to exception-handler/body-limit/rate-limit/
  CSRF error responses and turns unhandled exceptions into a generic 500 with headers intact.
  Built SPA files served by `main.register_spa_routes()` use
  `Cache-Control: no-cache` for `index.html`, `offline.html`, `manifest.webmanifest`
  (`application/manifest+json`) and `sw.js` (`Service-Worker-Allowed: /`), while hashed
  `/assets/*` keep default caching; sensitive paths are forced `no-store` by `security.py`
  even if a static handler set another value, and `/mcp` 307 redirects receive the common
  security headers plus `no-store`.
  Production config guardrails fail closed on weak secret, `auto_create_tables=true`, missing
  explicit https `WT_PUBLIC_BASE_URL`, or a configured static MCP token shorter than 32 chars.
- First-run registration only when no user exists (409 after). Users can be added by owner
  invite; self-deactivation is rejected (400), and owner-set mutations/invite creation lock
  the household row on PostgreSQL (SQLite uses single-writer serialization; the SQL is
  compiled/tested, not a live multi-worker race test).
- **MCP auth**: OAuth 2.1 access tokens and optional static `WT_MCP_AUTH_TOKEN` fallback
  (constant-time check) when set; disabled via `WT_MCP_ENABLED=false`; production allows
  OAuth-only with empty static token (explicit https `WT_PUBLIC_BASE_URL` required), and a
  configured static token must be ≥32 chars (development allows local unauthenticated use).
  OAuth tokens are opaque random strings stored SHA-256-hashed with canonical `/mcp/`
  audience, scopes, user/household binding, expiry and revocation; refresh rotation revokes
  the previous access token and reuse revokes the whole token family.

**OAuth 2.1 for MCP `[built]`**
- Protected Resource Metadata at `/.well-known/oauth-protected-resource` (plus path-specific
  aliases) lists canonical resource `<base>/mcp/`, authorization server `<base>`, supported
  scopes and documentation. Authorization server metadata at
  `/.well-known/oauth-authorization-server` advertises endpoints, `S256` PKCE and public
  clients (`token_endpoint_auth_method=none`).
- Dynamic public client registration (`POST /oauth/register`) validates redirect URIs (HTTPS
  or loopback HTTP only, no fragments/credentials/wildcards, unique, 1–10 entries), limits
  grant types to `authorization_code`/`refresh_token`, rejects client secrets and defaults to
  least-privilege `wealth:read`.
- Authorization code + mandatory PKCE `S256`: `GET /oauth/authorize` redirects unauthenticated
  browsers to `/login?next=...` (SPA `next` validation rejects off-origin/control/auth-loop
  targets, preserves `next` through Register and does a full-page navigation for backend
  `/oauth/authorize`) and signed-in users to the SPA consent screen `/oauth/consent`;
  `GET/POST /api/v1/oauth/consent` (cookie + CSRF) returns validated decision fields and
  issues a single-use 10-minute hashed code bound to client, user, household, redirect URI,
  scopes, audience and token family. Repeated query/form/JSON parameters are rejected
  `invalid_request`. `POST /oauth/token` exchanges code + verifier, rotates refresh tokens
  (revoking the previous access token) and revokes families on reuse; replay of a used code
  revokes the family issued by its first exchange; `POST /oauth/revoke` revokes a token family
  (missing public-client `client_id` allowed; mismatch is a 200 no-op).
- Access/refresh tokens use configurable TTLs (`WT_ACCESS_TOKEN_TTL_MIN=30`,
  `WT_REFRESH_TOKEN_TTL_DAYS=30`) and never log plaintext. Expired codes/tokens are purged
  opportunistically on consent/token/revocation operations. `GET /api/v1/oauth/tokens`
  lists the signed-in user OAuth grants (no hashes) and `DELETE /api/v1/oauth/tokens/{id}`
  revokes a family. OAuth register/token/consent/revoke endpoints enforce per-IP rate
  limits (shared store using Redis `TIME` when configured, bounded in-process fallback
  otherwise) and request body caps; all `/api/*`/`/mcp/*` paths also get the pre-auth IP
  general bucket and verified OAuth/static tokens a per-token bucket. Configured-store
  startup ping and `/health` probing fail closed; reset/health store outages return 503.
  Dynamic registration remains unauthenticated per RFC 7591 and needs TLS/network exposure
  review. Settings → Agent access lists/revokes OAuth
  tokens and all tokens for a client, and manages REST agent tokens.
- Scopes `wealth:read`/`wealth:write` filter `tools/list` and are enforced per tool/resource
  call; MCP tools bind to the OAuth token household and reject mismatched `household_id`.
- **REST agent tokens** `[built]`: Settings → Agent access creates/lists/soft-revokes
  household-bound bearer tokens (`wt_agent_...`, SHA-256 hash stored in `agent_tokens`, no
  new migration; REST scopes are fixed to `wealth:read`/`wealth:write`). `GET/POST
  /api/v1/agent-tokens` and `DELETE /api/v1/agent-tokens/{id}` are cookie + CSRF management
  routes. On domain `/api/v1` endpoints a bearer header selects token auth (ignoring any
  cookie), enforces `wealth:read` on safe methods and `wealth:write` on unsafe methods,
  stamps `last_used_at` atomically only after auth + scope pass, and attributes writes to
  `source="agent"` with the token name as actor. Plaintext is shown once and never logged/
  audited; malformed headers return 401 `invalid_request`, invalid/revoked tokens return 401
  `invalid_token`, and insufficient scope 403. Cookie-only endpoints (auth/sessions, OAuth
  management, agent-token management, import/export) reject bearer auth; MCP continues to use
  OAuth 2.1/static tokens only.

**Tenant isolation**
- Every query filters by `household_id` derived from the session/token. No request body/query may override it.
- Agent tokens/OAuth tokens are bound to one household.

---

## 10. Services contracts

```python
# networth
async def compute_net_worth(session, household_id, basis=LiabilityBasis.REMAINING_TOTAL) -> dict

# assets
async def create_asset(session, payload: AssetCreate) -> Asset
async def record_valuation(session, asset_id, payload: ValuationCreate) -> AssetValuation
async def dispose_asset(session, asset_id, payload: DisposalCreate) -> Disposal
async def update_asset(session, asset_id, household_id, payload: AssetUpdate) -> Asset  # edits + archive/restore via status
async def list_valuations(session, asset_id, household_id) -> list[AssetValuation]
async def list_asset_images(session, asset_id, household_id) -> list[AssetImage]
async def preflight_image_upload(session, asset_id, household_id, *, max_images) -> int
async def upload_asset_images(session, asset_id, household_id, uploads, *, uploads_dir, max_images, max_bytes) -> list[AssetImage]
async def get_asset_image_file(session, asset_id, image_id, household_id, *, uploads_dir) -> tuple[AssetImage, Path]
async def delete_asset_image(session, asset_id, image_id, household_id, *, uploads_dir) -> None
async def cleanup_orphan_files(session, *, uploads_dir) -> int

# uploads archive (CLI wealth-tracker uploads-restore)
def verify_uploads_archive(archive_path) -> int
def restore_uploads_archive(archive_path, uploads_dir) -> int

# loans
async def create_loan(session, payload: LoanCreate) -> Loan
async def record_payment(session, loan_id, payload: PaymentCreate) -> LoanPayment
async def record_prepayment(session, loan_id, payload: PrepaymentCreate) -> LoanPayment
async def close_loan(session, loan_id, payload: CloseLoanRequest) -> Loan
async def update_loan(session, loan_id, household_id, payload: LoanUpdate) -> Loan
async def update_loan_payment(session, loan_id, payment_id, household_id, payload: PaymentUpdate) -> LoanPayment
async def remove_loan_payment(session, loan_id, payment_id, household_id) -> Loan
async def list_payments(session, loan_id, household_id) -> list[LoanPayment]
# not built: reopen_loan (closed loans stay closed); schedule is returned via loan presentation/routes
```
- Each mutating service: validate → mutate → append `activity_events` → `commit()`; returns ORM object or DTO.
- Errors: `NotFoundError` → 404; `DomainError` → 400/409; mapped centrally in the API.
- Services include assets (valuation history on active assets; current value advances only for newest date, same-date last write wins; business/investment ledgers incl. optional stocks/MF units+NAV snapshots with exact-Decimal rounding, replay validation, before/after audit and PostgreSQL row locks on all ledger mutations; jewellery validation + live metal valuation with explicit unavailable state; FD/RD deposit validation + read-time accrual/maturity/XIRR/cash flows; asset image metadata/storage/cleanup), loans (future/out-of-order payment and prepayment guards, prepayment capped at outstanding principal, deterministic history replay for editing/removing any payment or prepayment with recast snapshots, audit events `loan.payment_updated`/`loan.payment_removed`/`loan.prepayment_reversed`), insurance (active-policy premiums, future-date guard, historical/backdated rows do not advance `next_due_on`), income (upsert per month), snapshots (auto/manual build + list, locked-month protection), history (activity query excluding system reminders), metal rates (latest/override/refresh), household export/import (JSON/full-backup restore preserving goals, expenses, credit cards/bills/splits without statement passwords, loan base terms/recast snapshots and replay-validating investment ledgers with expected cost/value checks; sold jewellery preserves 0/no valuation date on import; CSV exports), CSV import (templates, strict parsing, unique active household parent-name resolution, per-parent non-decreasing dates, owner/card duplicate rejection, expense dedupe, goal upsert/link replacement/overlap validation, business/investment ledger imports with balance/replay/units-NAV rules, snapshot month upsert with locked-month skip, custom-view owner/member validation, rolled-back dry-run preview, atomic commit for assets/valuations/loans/loan_payments/insurance/premiums/income/owners/expenses/credit_cards/credit_card_bills/goals/business_transactions/investment_transactions/snapshots/custom_views), and REST agent-token lifecycle/scoped bearer auth. Only the sheet-specific Excel importer remains planned.

```python
# upcoming / reminders / email
async def list_upcoming(session, household_id, *, days=60, today=None) -> list[UpcomingItemOut]
async def run_daily_reminders(session, settings, *, today=None, email_sender=None, transport=None) -> ReminderRunSummary
async def list_notifications(session, household_id, *, limit=50, today=None, stale_days=45) -> list[NotificationOut]
async def send_email(settings, *, to, subject, text, transport=None, timeout=10.0) -> EmailResult
# send_email returns status "sent" | "skipped" | "failed"; never logs API key, recipients,
# subject or body; never raises for delivery failures. run_daily_reminders locks each Household
# row (SELECT ... FOR UPDATE on PostgreSQL), dedupes per entity/period, retries previously failed
# deliveries via after_json (`email_status`, `email_attempts`), records a non-notification audit
# row action "reminders.run", and isolates per-household and per-subsystem (savepoint) failures.

# export / import / CSV import
async def build_export(session, household_id) -> ExportPayload
async def export_module_csv(session, household_id, module) -> str
async def import_payload(session, household_id, payload, *, mode="merge", actor=None, uploads_dir=None, media_plan=None, full_restore_audit=False) -> ImportResult
async def import_module_csv(session, household_id, module, content, *, dry_run=True, actor=None) -> CsvImportResult
# full household ZIP backup/restore (images + documents; owner cookie session)
def manifest_max_bytes(settings) -> int
async def orphan_upload_file_count(session, *, uploads_dir) -> int
async def preflight_full_backup(session, household_id, *, uploads_dir, settings) -> FullBackupStatusOut
async def build_full_backup(session, household_id, *, uploads_dir, settings) -> BuiltFullBackup
async def spool_upload_to_temp(upload, *, max_bytes) -> Path  # private temp, cap, BaseException cleanup
async def restore_full_backup(session, household_id, archive_path, *, uploads_dir, settings, actor=None) -> ImportResult

# investment ledger / stocks & mutual-fund units + NAV
async def record_units_nav_update(session, asset_id, household_id, payload, *, commit=True, audit=True, actor=None, source="web") -> Asset
async def get_units_nav_history(session, asset_id, household_id) -> list[dict]

# recurring monthly investments
async def run_monthly_investments(session, *, today=None) -> MonthlyInvestmentRunSummary

# REST agent tokens
async def list_agent_tokens(session, household_id) -> list[AgentToken]
async def create_agent_token(session, household_id, payload, *, settings=None, actor=None, source="web") -> tuple[AgentToken, str]
async def revoke_agent_token(session, household_id, token_id, *, actor=None, source="web") -> AgentToken

# password reset / email
async def request_password_reset(session, settings, email, *, request_base_url) -> PasswordResetDelivery | None
async def deliver_password_reset_email(*, event_id, to, raw_token, base_url, ttl_minutes, settings, email_sender=None, transport=None) -> EmailResult
async def confirm_password_reset(session, token, new_password) -> User
async def purge_stale_password_reset_tokens(session, now=None) -> None
async def revoke_user_oauth_grants(session, user_id, now=None) -> tuple[int, int]
async def send_password_reset_email(settings, *, to, link, ttl_minutes, transport=None) -> EmailResult
# Tokens are 256-bit random values stored only as SHA-256 hashes with expiry/used/revoked
# timestamps (stale rows purged opportunistically). Request is enumeration-safe: unknown/
# inactive create nothing; deliverable active accounts commit token + pending audit and return
# delivery data so the route schedules email send + audit status update via BackgroundTasks
# (response does not await the provider; crash may leave audit pending). Unconfigured email or
# no trusted base URL creates no token and records a skipped audit. Reset links use
# WT_PUBLIC_BASE_URL (mandatory in prod) or a loopback-only dev fallback. Confirm validates
# expiry/single-use under a row lock, enforces the 8–20 password policy, revokes all sessions,
# other unused reset tokens, OAuth/MCP tokens and pending OAuth codes, and audits
# auth.password_reset_completed (no actor/email/token data). Normal change_password aligns by
# revoking OAuth grants/pending codes too.
```

---

## 11. Jobs `[built]` (APScheduler, IST)

| Job | Schedule | Behaviour |
|---|---|---|
| `daily_metal_rate_refresh` `[built]` | daily 10:00 IST | fetch 24K/22K/18K + silver 999 per gram; insert `metal_rates`; on failure keep last known; manual overrides never overwritten |
| `month_end_snapshot` `[built]` | last day, 23:55 IST | compute net worth + lines; upsert auto snapshot; skip locked months |
| `send_reminders` `[built]` | daily 08:00 IST | persists in-app reminders and optional Resend-compatible digest: EMIs start 3 days before and catch up on days 0–2 or once when overdue (stable `3d` window key), insurance premiums and loan/gold-loan maturities at exact 30/7/1 days before, monthly valuation reminders for active non-business assets not valued in the current month and stale-valuation alerts for active assets older than `WT_STALE_VALUATION_DAYS` (stale replaces the generic monthly alert for that asset); per-entity/period dedupe via `activity_events` `reminder.<kind>` + `after_json.dedupe_key` (due date + window or `YYYY-MM`); household row lock (`SELECT ... FOR UPDATE`) spans detection/write/send/commit; subsystem queries use savepoints; failed email deliveries retry on later runs without duplicate in-app notifications; skips email gracefully when `WT_EMAIL_API_KEY` is blank |
| `monthly_investments` `[built]` | daily 09:00 IST | for each household, active `nps`/`epf`/`stocks`/`mutual_funds` assets with `monthly_investment_paise > 0` and no current-month `"Monthly investment"` entry get one normal `investment` transaction dated that run day, full ledger replay/sync and an `asset.investment` audit (`source=system`, `actor=scheduler`, `after_json.dedupe_key = monthly_investment:asset:<id>:<YYYY-MM>` + creation `transaction_fingerprint`); per-asset/month idempotent (manual one-click/prior auto marker respected; SQLite rowid-reuse replacement stays manual); current-month catch-up only, missed closed months skipped; note edit away/removal of auto entry -> `skipped` for the rest of the month (amount/date-only edit stays recorded/auto), removing manual one-click -> `pending` and next run may auto-create; archived/sold/unset skipped; per-household `SELECT ... FOR UPDATE` lock on PostgreSQL (SQLite single process + explicit outer transaction before savepoints) with per-asset savepoints and household commit-failure rollback; committed-only run summary counts; no network/email, no migration |

Each scheduler wrapper catches exceptions, logs only a safe `error_type` (never exception text/secrets), calls the optional operational alert webhook (`source=scheduler`, `event=job_failed`, `details.job`/`error_type`) and never raises; alert delivery failures are swallowed. Jobs are idempotent (unique keys per run/period) and log/audit to `activity_events` where relevant.
`monthly_investments` serializes per household with the same `SELECT ... FOR UPDATE` lock; SQLite
ignores row locks (run one app/scheduler process) and uses an explicit `BEGIN` before per-asset
savepoints because pysqlite does not start a transaction for SELECT-only work (otherwise a
released SAVEPOINT would commit early and a later household rollback could not undo it).
Idempotency relies on the ledger row for the month plus the `activity_events` marker and its
immutable creation fingerprint, so concurrent PostgreSQL scheduler workers do not duplicate and
a replacement row that reuses a deleted SQLite rowid is not classified auto. The manual HTTP add
endpoint does not take that household lock, so an extremely narrow concurrent manual-vs-scheduler
race remains the same at-least-once caveat as reminders. Summary created/skipped counts are only
applied after the household commit succeeds; a failed household commit rolls back all its assets
and increments errors instead.
The daily reminder job records `reminder.<kind>` events (source `system`, actor `scheduler`),
with delivery metadata in `after_json` (`email_status`: `pending`/`sent`/`failed`/`skipped`/
`resolved`, `email_attempts`, optional safe `email_error` code), then a descriptive
`reminders.run` audit summary (`after_json` counts + `email_status`, no recipient addresses,
keys or message bodies). With email configured it sends one plain-text digest per household to
active household users. A failed delivery is retried on later runs (same or later day) using
the persisted failed reminder events, without inserting duplicate in-app notifications; a
failed reminder resolved in the meantime is marked `resolved` and is not retried. If email is
blank the run marks new reminders `skipped` and makes no HTTP request; previously failed
deliveries remain eligible to retry once email is configured. Each household is serialized by
a `SELECT ... FOR UPDATE` row lock on `Households` held across detection, dedupe, event/status
writes, optional email delivery and commit: concurrent PostgreSQL workers block, then the
follower sees the committed dedupe key and does not duplicate the notification or email.
SQLite ignores `FOR UPDATE`, so concurrent SQLite workers are not serialized by this row lock
(use one app process / rely on SQLite's single-writer behavior). `max_instances=1` only limits
one process. Guarantee/limits: in-app notifications are at-most-once per entity/period under
PostgreSQL locking; email is at-least-once on crash/failure after the provider accepts a
message but before commit (the lock/retry cannot distinguish that crash window), so a rare
duplicate email is possible. Subsystem load failures (upcoming query / assets query) run in
`SAVEPOINT`s (`session.begin_nested()`) so an aborted statement does not poison the PostgreSQL
transaction; per-entity errors are logged and skipped.
`GET /upcoming` `[built]` remains the live source for the Dashboard "Needs attention" list (not a
scheduled job): it lists unpaid EMIs/premiums and maturities including overdue items within the
requested window. `GET /notifications` `[built]` exposes unresolved persisted reminders
newest-first (reconciled against current entity state; resolved reminders are filtered out).
Staleness (`WT_STALE_VALUATION_DAYS`) is still computed on read for API/UI (no DB flag column);
the reminder job adds monthly stale notifications using the same valuation rule.

---

## 12. Error handling & audit

- Exception taxonomy: `NotFoundError`, `DomainError` (business rule; subclasses `ImageUploadError`/`DocumentUploadError`/`FullBackupError` carry `status_code` mapped to 400/413/415/422), validation (Pydantic 422), auth (401/403), conflict (409), rate limit (429). Central handlers in `main.py` use `errors.py` for the structured REST envelope, protocol-preserving exceptions, and secret-free structured error logs; middleware `RequestContextMiddleware` (`request_context.py`) generates/sanitizes `X-Request-ID` and injects it into responses + logging context. Request IDs are correlation-only and never used for authorization.
- Integrated observability interfaces (issues #28/#47): `request_context.py` is the single request-ID owner (`REQUEST_ID_HEADER`, `generate_request_id()`, `sanitize_request_id()`, `get_request_id()`/`set_request_id()`/`reset_request_id()`, `resolve_request_id()`, `request_id_context()`, `RequestContextMiddleware` pure ASGI, `install_request_context_logging()`/`RequestContextLogFilter`); `errors.py` exposes `code_for_status()`, `oauth_code_for_status()`, `normalize_error_path()`, `error_surface_for_path()`, `sanitize_log_path()`, `sanitize_log_method()`, `sanitize_validation_errors()`, `build_error_payload()`, `error_response()` (path-aware REST/OAuth/MCP/legacy), `internal_error_response()`, `log_api_error()` and `REST_ERROR_RESPONSES`. `observability.py` re-exports/delegates the request-ID seam, adds `RequestObservabilityMiddleware` (thin `RequestContextMiddleware` subclass emitting one structured access log line), `configure_logging` formatters/redaction filters, `/ready` DB probe, optional error tracking and alert webhooks. Cross-module tests in `tests/integration/test_request_id_correlation.py` assert REST `error.request_id == X-Request-ID == access-log request_id` across REST/OAuth/MCP/health and error/middleware paths.
- Transaction boundary: one service call = one transaction; audit row committed atomically.
- `activity_events` `action` names: `asset.created`, `asset.valued`, `asset.sold`, `loan.created`, `loan.payment`, `loan.payment_updated`, `loan.payment_removed`, `loan.prepayment_reversed`, `loan.prepayment`, `loan.closed`, `policy.created`, `premium.paid`, `income.updated`, `snapshot.generated`, `import.completed` (JSON and CSV imports), `household.full_backup_downloaded`, `household.full_restore_completed`, `household.full_restore_failed` (safe generic summary; outcome-unconfirmed/manual-verification summary when commit probe cannot confirm; no secrets/bytes), `agent.token_created`, `auth.password_reset_requested`, `auth.password_reset_completed`, `invite.created`, `invite.revoked`, `invite.accepted`, `user.role_changed`, `user.deactivated`, `user.reactivated`, `user.sessions_revoked`, `owner.updated`, `metal_rate.override`, `metal_rate.refreshed`, `reminder.<kind>` (persisted in-app reminders), `reminders.run` (daily run summary), etc. Password-reset/invite audit rows store no plaintext token/password or message body, only safe status/error codes, role/status metadata and revocation counts. JSON backups omit login-email activity actors (preserving token/agent names) so exported activity does not leak user email addresses. `GET /activity` omits `reminder.*`/`reminders.*`; `GET /notifications` reads only unresolved `reminder.*`.
- `source`: `web` | `agent` | `import` | `system` (scheduled jobs); `actor`: user email, MCP client name or `scheduler`.

---

## 13. Testing strategy

| Level | Tooling | Scope |
|---|---|---|
| Unit (domain) | pytest | money, formatting, amortization/recast, net worth, disposal, returns/XIRR, business + investment ledgers |
| Service integration | pytest-asyncio + SQLite (aiosqlite) | net worth aggregation, loans create/pay/prepay/close/edit/gold, metals parsing + refresh |
| API contract | httpx ASGITransport | endpoints, validation, auth, CSRF/Origin, security headers, structured REST error envelope/request-ID sanitization/no-secret 500s/protocol exceptions (`tests/integration/test_error_envelope.py`), rate limiting (shared Redis/in-memory store, general API/agent limits, fail-closed 503), tenant isolation, ledgers, views, convenience actions, import/export, CSV templates/preview/import for sixteen modules (including goals and remaining ledger/history modules), upcoming obligations, stale valuations, notifications, password reset (async email, OAuth revocation, 422 sanitization, loopback fallback, user-row request/confirm locks + inactive recheck + lock SQL compile); reminder windows/dedupe/email mocks; monthly investment job/idempotency/API state; REST agent-token lifecycle/bearer auth/scopes/audit; PWA static serving/headers/fallback/no-store/sensitive routes/explicit route order/MCP redirect headers, shell/manifest/SW/offline files, sdist/public/scripts assets; Docker Hub/GHCR workflow YAML + metadata sync + Compose/installer checks; loan payment editing/recast replay/explicit splits/migration + import validation; jewellery live valuation/missing-rate net-worth exclusion/platinum provider/archive-restore revaluation/partial-details merge/sold-import + override validation + asset image body-cap/preflight/permissions/safe-archive validation/limits/tenant/serve/delete/export metadata + MCP serializer parity; entity document validation/limits/body-cap/rollback/tenant/cross-entity/bearer/audit/entity-delete + replace cleanup/export-import metadata/archive inclusion/migration DDL + offline PostgreSQL SQL compile; asset owner-split editing/validation/audit/net-worth/bearer/CSV/JSON rules + PostgreSQL row-lock compile; real-estate rate valuation/precision/history/sold-archive/category-switch/merge-PATCH/import-export/CSV + PostgreSQL lock compile; per-member investment sub-ledger derivation/reconciliation/XIRR/legacy partial scaling + PostgreSQL row-lock compile; FD/RD deposit validation/formulas/precision/leap-year bounds/far-future overflow/accrual/net-worth/owner+custom views/snapshots/archive/sold/merge-clear/category-switch/import-export/CSV/MCP/reminders/XIRR/shared fixture; household invites/users roles (hashed single-use fragment tokens/no query leak, uniform 409 conflicts, link response, email skip/fail/sent, accept auto-login, conditional pending-only revoke, expiry/duplicate/race, rate limits, CSRF/Origin, member 403 vs financial routes, bearer policy incl. creator inactive/demoted rejection + legacy NULL, tenant boundaries, last-owner/self-deactivation guards, deactivation/demotion revocation of sessions/OAuth/reset tokens/creator-owned agent tokens, owner-email admin audit + metal refresh/global no-audit, Postgres row-lock/conditional-SQL compile, password-reset user-lock/recheck behavior + SQL compile, exact-household-email export redaction preserving @ token names/other emails, legacy query invite fallback + fragment scrubbing, migration upgrade/downgrade/re-upgrade + active-owner agent-token backfill + DDL/offline SQL); full household ZIP backup/restore manifest/checksums/limits/EOCD-Zip64 pre-scan including literal 65,535-entry acceptance + central-directory stream scan rejecting actual>declared/high-max/malformed/truncated/trailing before ZipFile + valid Zip64 acceptance/metadata caps/deep-JSON guards enforced at build+restore/zip-safety/build+restore media validation/pre-body auth-owner-rate-limit ASGI receive proof/owner cookie-only/CSRF/password+REPLACE/rate-limit/isolation/orphan warnings + symlinked uploads base/low-ratio round trip/worker-thread offload + no-open-request-transaction assertions/bounded-retry commit probe + all-commit-exceptions-ambiguous preserve/audit including DBAPI post-commit failure/unchanged pre-commit rollback-cancellation cleanup/OpenAPI multipart schema/same-origin frame headers on download path success+errors/missing-file errors + config bounds; generic non-full JSON import unconfirmed-commit error; OpenAPI snapshot canonical equality/isolation/failure-mode tests + generated TypeScript contract/alias/type-guard tests; **built; full backend pytest suite passes** |
| MCP contract | ASGI wrapper + endpoint tests | OAuth/static bearer auth (401/404, no 503 production anonymous), `/mcp/` redirect, scope-filtered `tools/list`, per-call 403 `insufficient_scope`, unknown-tool write fallback, fail-closed missing context, household binding/cross-household denial, resources, static fallback, agent audit actor/source; OAuth MCP + agent tokens covered in `tests/integration/test_oauth_mcp.py` and `tests/integration/test_agent_tokens.py` `[built]` |
| Browser E2E | Playwright + headless Chromium (CI `e2e` job) | `apps/web/e2e/` against built single-port FastAPI + temp SQLite: registration/login/wrong-password/logout/change-password, assets/loans/insurance/income, business/investment ledgers + member sub-ledger, custom views/owner filter/metal override, REST health/OpenAPI/login/agent-token lifecycle, MCP initialize/tools/list/call with temporary static token, keyboard skip-link/search Escape, full backup download/restore round trip with real-server `SAMEORIGIN`/`DENY` framing header assertions and confirmation/password validation, member invite/accept/separate login/member read-only Settings/owner deactivation+session invalidation, 390px mobile cards/nav/dialogs/no-overflow, full backup card layout, and asset/loan detail overview + focused-panel mobile checks (combined 23 tests defined including setup/invite-flow/mobile/#76 full-backup/#134 detail panels and R-05 entity-page tabs/action-menu/focus coverage; all 23 passed locally with system Chromium 159.0.8154.58) `[built]` |
| Packaging | pytest + CI | `.env.example` validation, static/migrations resolution, CLI migrate to SQLite, wheel contents, Docker build, Docker Hub/GHCR workflow YAML + Compose/installer checks |
| Migration | Alembic on disposable SQLite (CI); PostgreSQL via `just migrate` | fresh upgrade creates schema |
| Quality gates | `ruff`, `mypy` (strict checks on domain), `tsc --noEmit` + `tsc -p tsconfig.e2e.json`, pytest, OpenAPI snapshot/generated-contract checks | `.github/workflows/ci.yml` (`just check` + `npm run typecheck` + `check:api:types`/snapshot check; CI `e2e` job) |

Browser E2E runs via `npm run test:e2e` / `just e2e` and the CI `e2e` job (failure traces/screenshots uploaded as artifacts); see [`DEVELOPMENT.md`](DEVELOPMENT.md#browser-e2e).

---

## 14. Non-functional requirements

- **Security:** TLS only in prod; secrets via env; parameterised ORM queries; household scoping; token hashing; shared Redis/in-process-fallback rate limits for login/reset/OAuth plus configurable general API/agent limits (pre-auth normalized IP always + verified-token bucket after auth; Redis server-time Lua; bounded fallback; startup/health probing; fail closed 503 on shared-store outage); audit log.
- **Performance:** p95 < 300 ms for summary/list endpoints on a household dataset; indexed FKs; DB aggregation for net worth; cursor pagination.
- **Observability:** structured key=value/JSON logs with #28-owned `request_context.py` request-ID validation/context/header injection shared with the error envelope and #47's single access-log line (method/path/status/duration, redaction; no secrets/headers/bodies/query tokens); audit log; `/health` liveness + `/ready` DB/shared-store readiness; opt-in fail-safe Sentry-compatible DSN/generic webhook error tracking hook (safe metadata/class only); optional alert webhook for scheduler/backup/restore failures `[built]` (issues #28/#47; see [`OPERATIONS.md`](OPERATIONS.md)).
- **Backups:** `scripts/backup.sh` / `restore.sh` (gzipped `pg_dump` + uploads archive with retention, optional best-effort failure alert webhook) remain whole-instance host backups; application portable per-household full ZIP backup/restore (ledger JSON + images/documents, manifest/checksums/limits/rollback, owner cookie+CSRF/password re-auth) plus JSON-only export/import + CSV exports and CSV imports for sixteen modules (templates, preview, atomic commit) in Settings `[built]`; repeatable `scripts/smoke_compose.sh` + CI `compose-smoke` job validate the real Compose stack and backup→mutate→restore→uploads/login flow, and PostgreSQL major-version dump/restore + pg_upgrade paths are documented in `DEPLOYMENT.md` `[built]`; managed Postgres PITR, automated off-host backup rotation, staging/public deployment target and original spreadsheet importer `[planned]`.
- **Deployment:** multi-stage non-root Docker image + `docker-compose.yml` (app + PostgreSQL 16 + Redis 7 ephemeral rate-limit store + Caddy HTTPS; Compose defaults to Docker Hub `aravindmdy/wealth-tracker:latest` stable release once the maintainer repo/secrets setup and first publish complete, with `WT_IMAGE` override for the GHCR mirror `ghcr.io/aravindmyd/networth-tracker`, `WT_VERSION=main` for default-branch builds and a local source-build overlay for arm64, issues #58/#80/#83/#48; release-oriented tags `latest`/`X.Y.Z`/`X.Y`/`main`/`sha-*`, synced Docker Hub metadata; images are `linux/amd64,linux/arm64` only) `[built]`; entrypoint runs migrations when `WT_RUN_MIGRATIONS=true`; SPA served as static build; `/health` liveness + `/ready` readiness; Python wheel/sdist bundles SPA + migrations + CLI `[built]`. Guide: [`DEPLOYMENT.md`](DEPLOYMENT.md), [`OPERATIONS.md`](OPERATIONS.md).

---

## 15. Build status & roadmap

**Built & tested:** scaffold/tooling; domain layer; models + eighteen migrations (initial schema, auth tables, loan opening-paid, asset details/business transactions, income & business-transaction owners, business ledger reinvested profit + reset, investment ledger + insurance owner, gold loan dates + Bank/Cash split, custom views, monthly investment amount, OAuth 2.1 clients/codes/tokens, password reset tokens, loan recast snapshots/base terms, platinum rate/asset_images, entity_documents, household_invites, agent_tokens.expires_at, stocks/MF units + NAV columns/checks); stocks & mutual-fund units + NAV tracking (`GET/POST /assets/{id}/units-nav`, `get_units_nav_history`, `record_units_nav_update`, value snapshots on value_update ledger rows, MCP `record_units_nav`/serializer, JSON/CSV export/import compatibility); portable per-household full ZIP backup/restore with images/documents (manifest/checksums/limits/zip safety/owner cookie+CSRF/password re-auth/atomic DB+file rollback; issue #76, no migration); OAuth 2.1 for MCP (PKCE consent, scoped hashed/revocable household-bound tokens); Settings → Agent access (OAuth grant review/revoke incl. all tokens per client; hashed REST agent-token lifecycle and scoped bearer auth, later extended with nullable `agent_tokens.created_by_user_id` creator tracking/revocation in `f4b1c9d2e7a3`); Settings UX pass (overview setting cards + focused `#section` panels, styled file picker, tabbed Import & export workspace with full/JSON backup choices, separate restore cards and CSV tools) and Settings Sessions UI;
net-worth/assets/loans services (including **loans already in progress**: opening paid instalments / auto count, original
instalment numbering preserved across payments and prepayment recasts); **auth foundation** (users, argon2id passwords,
hashed session tokens, session + CSRF cookies, register/login/logout/me, tenant isolation); account endpoints (household,
owners, change password, session list/revoke); **multi-user households** (owner/member roles,
owner-only admin/views/metal override/agent-tokens/export-import enforcement via
`get_current_owner`, hashed single-use expiring invites with one-time accept link + optional
email, public accept auto-login, pending invite revoke, user list/role change/deactivate
(revoking sessions + OAuth grants; last active owner protected)/reactivate/session revocation,
audit events, Settings → Members & access and `/accept-invite` page); self-service password reset (hashed single-use expiring tokens,
enumeration-safe request, throttling, email delivery with mocked tests, all-session revocation, SPA forgot/reset
pages); PATCH + list endpoints for assets/loans/insurance (owner filters on
assets/loans/insurance); **insurance (per-owner), income (per family member), history/activity and metal-rate** services
+ REST; MCP server (13 tools + resources); SQLite/Postgres config; Docker/Compose/Just/Alembic; generated OpenAPI TypeScript contracts + CI sync checks; structured REST error envelope/request IDs (issue #28); **995 backend tests**;
security baseline (Argon2id policy + SecretStr masking + shared/in-memory sliding-window rate limiting with general API/agent limits, secure cookies, CSRF +
Origin checks, HTTPS redirect/HSTS/CSP/security headers/no-store, production config guardrails,
interim MCP bearer gate; `docs/SECURITY.md`); open-source packaging and home-lab deployment (MIT license,
wheel/sdist bundling SPA + migrations + `wealth-tracker` CLI, multi-stage non-root Dockerfile,
`docker-compose.yml` app + Postgres + Redis (ephemeral shared rate-limit store) + Caddy HTTPS (Docker Hub default once published via maintainer setup, GHCR mirror via `WT_IMAGE`, amd64 only), `docker-compose.build.yml` (source/arm64 build), interactive `install.sh`, bootstrap/backup/restore scripts, GHCR + conditional Docker Hub image workflows (Docker Hub skipped with summary notice when credentials are absent; `flavor: latest=false` on both; stable `latest` releases, `X.Y.Z`/`X.Y`, `main`, `sha-*` plus metadata sync), README Docker Hub pull-count/version badges (dynamic; populated after first publish), CI and
community docs: `README.md`, `CONTRIBUTING.md`, `docs/DEPLOYMENT.md`, `docs/DEVELOPMENT.md`,
`docs/CONFIGURATION.md`, `docs/OPERATIONS.md`, `docs/API_AND_MCP.md`, `docs/ARCHITECTURE.md`);
observability/ops (issue #47 integrated with #28 `request_context.py`/`errors.py` as sole request-ID/header/context owner, no migration: structured key=value/JSON logging + redaction/filters + log config validation, one access line per request, `/ready` DB + shared-store readiness while `/health` keeps liveness, opt-in fail-safe Sentry-compatible DSN/generic-webhook error tracking and alert webhook for scheduler/backup/restore failures, Compose smoke + backup/restore validation script and CI `compose-smoke` job, PostgreSQL major-upgrade + staging/public smoke docs);
React SPA in `apps/web` (see §16) with family-member (owner) management, a **global Household/member/custom-view
selector** across Dashboard, Assets, Loans and Insurance (persisted; owner- or view-scoped asset values, loans/policies,
combined net worth for saved groups of members; `docs/OWNER_FILTER.md`, `docs/CUSTOM_VIEWS.md`), **Settings → Custom
views** (create/edit/remove saved member groups, e.g. Me + Spouse), **Dashboard Businesses list opening the shared business page**,
owner-filtered net worth, owner selection on assets/loans, an **Edit loan** panel
(metadata always; terms until the first payment, with schedule rebuild), **edit / archive / restore assets** with **multi-owner split percentage editing on existing assets** (validated Family member/Share rows, add/remove, live total feedback, single/Unassigned flow, audit `asset.owners_updated`, immediate owner-filter/net-worth updates),
**remove loans**, **real-estate cost fields + current rate per sq.ft. valuation/history** (area × rate → current value, registration/brokerage → total cost), **business capital-account
ledger** (no valuation; investments, profit split into reinvested/taken out, capital withdrawals, bank-statement view
with running balance and member/type/month filters, monthly profit history, per-member capital accounts, XIRR + simple
return, edit/remove entries; shared across all members; `docs/BUSINESS_LEDGER.md`), **investment accounts for NPS, EPF,
stocks and mutual funds** (monthly investments, redemptions with proportional cost basis, value updates, statement with
running cost/value and type/month filters, gain/simple return/XIRR, edit/remove; `docs/INVESTMENT_LEDGER.md`),
**edit/remove insurance policies**, **daily reminders + in-app notifications** (08:00 IST job for EMIs 3 days before, premiums/maturities 30/7/1 days before, monthly valuation/stale alerts; per-period dedupe in `activity_events`; optional Resend-compatible email digest skipped when unconfigured; header bell + `/notifications` page), **gold loans with start/closing dates, interest rate and actual closing date**
plus **gold-loan collateral** (loan ID, gross weight), a **loan payments list** with paid instalments hidden from the
remaining schedule, **loan progress % visible on the bar (hover/aria) and in row meta**, **Record payment with an
EMI-due “Confirm EMI paid” flow** on the Loans list and the Loan detail **Payments** tab (header **Record payment** primary;
Edit loan, Prepayment, Close loan, Documents and Delete loan in **More actions**), **monthly investment plan with one-click monthly contribution and daily scheduled recurring contributions**
for NPS/EPF/stocks/mutual funds (fixed amount, auto/manual recorded state per month, no migration), **separate Bank and Cash
asset categories** (single cash balance field), **asset type (category) filter and loan type filter** with
**totals for the selected type/status/owner** on the Assets and Loans pages (URL params `?category=` and `?type=`,
Add forms default to the active type), **clickable Dashboard balance-sheet category rows and loan-type liability
breakdown** linking to the filtered Assets/Loans views, **gold/silver valued from grams + purity** using Indian retail rates
from GoodReturns for the configured city (Chennai default via `WT_METAL_GOODRETURNS_CITY`; explicit URL overrides available; spot provider optional via `WT_METAL_PROVIDER=spot`) refreshed daily at
10:00 IST, and **monthly income per family member**; **PWA/offline shell** (web manifest, icons, production service worker caching shell/static assets only, `offline.html` fallback, offline notice; see §16).

**Next / known gaps (in order):**
1. TOTP 2FA (deferred); forced rotation for legacy weak passwords; per-account lockout notifications (shared rate-limit store is built). User invites/multiple logins per household are built.
2. Remaining automation: optional retail metal markup/duty calculation and additional providers; optional persistent stale-flag storage; planned `get_upcoming_obligations` MCP tool.
3. Harden API: `Idempotency-Key`, cursor pagination, search/date filters, typed MCP output schemas (consistent REST error envelope/request IDs, REST agent bearer auth/OAuth token lifecycle and shared-store general API/agent rate limits are built).
4. Category-specific asset forms & valuation for the rest: bank account transaction tracking / cash ledger. (Stocks/MF units + NAV tracking, RD/FD fields/maturity accrual, derived per-member investment sub-ledgers, owner-split editing and real-estate rate valuation are built.)
5. Partial disposals (quantity-aware).
6. Remaining import: sheet-specific Excel workbook importer (blocked on a real workbook example); JSON backup/restore, CSV exports for all 16 modules, CSV imports for all 16 modules and Settings UI are `[built]`.
7. PWA/offline shell support is `[built; shell/static scope only]`: manifest/icons, production build-stamped service worker caching the app shell, precached static assets and `offline.html`, with sensitive-route `no-store`, subpath-safe canonical exclusions and safe update activation (no authenticated data cached; writes require network). Automated browser E2E is `[built]` (Playwright + headless Chromium suite in `apps/web/e2e/`, `npm run test:e2e` / `just e2e`, CI `e2e` job with failure artifacts). Observability hooks, readiness/health probes, alert webhooks, Compose smoke/restore validation and PostgreSQL major-upgrade docs are `[built]` (issue #47; see `docs/OPERATIONS.md`). Lighthouse/real-device install checks, an operator-owned monitoring/error-tracking receiver, staging/public deployment target and automated off-host backup rotation remain (Docker Compose/TLS/backups are provided, see `docs/DEPLOYMENT.md`).

---

## 16. UI integration contract

**Chosen frontend (built):** React 19 + TypeScript + **Vite** SPA in `apps/web`, React Router, a typed `fetch` API wrapper (cookie + CSRF), hand-rolled SVG charts, plain React forms; styling = the clean blue Inter design system in `src/theme.css` (white canvas, `#2F6FBD` primary, bordered cards, no heavy shadows) with SVG charts and responsive mobile layouts. No UI kit, no TanStack Query/Zod; `ErrorBoundary` guards against blank pages.

- **Base URL:** `/api/v1`; dev: Vite proxy `/api` and `/mcp` → `http://localhost:8000`. Prod: SPA built to static assets served by FastAPI (fallback to `index.html`) or a CDN; API same origin.
- **Auth:** `POST /api/v1/auth/login` sets the session cookie (`credentials: 'include'`); mutations send `X-CSRF-Token`; `GET /auth/me` bootstraps the app. `POST /api/v1/auth/accept-invite` (public `/accept-invite#token=…`, fragment preferred with legacy `?token=` fallback for pre-fix links, both scrubbed client-side) creates a separate member/owner user and sets the same cookies (auto-login). External scripts may instead use `Authorization: Bearer wt_agent_...` on domain `/api/v1` endpoints (no CSRF header); Settings → Agent access (owner-managed REST tokens; any user's own MCP OAuth grants) lists/revokes grants.
- **Types `[built]`:** `apps/web/openapi.json` (canonical snapshot of `app.openapi()`, exported by `scripts/export_openapi.py` in isolated cwd/env with no DB/Redis/server) and `apps/web/src/generated/api.ts` (data contracts only via `swagger-typescript-api` 13.15.0, union enums, sorted types; `npm run generate:api`) are committed. `apps/web/src/api.ts` remains the runtime wrapper (cookies/CSRF/401/download/XHR) and aliases generated contracts, using `RequiredFields` for responses whose Pydantic defaulted fields appear optional in OpenAPI and preserving nested aliases where needed. Strict aliases restore required `PolicyCategory`/optional enum policy requests (no null), narrow `details`/`collateral` to `Record<string, unknown>`, and cover the generated household-user/invite/accept/revoke types (with `ReplaceField`/partial narrowing for household roles and non-nullable update fields); compile-time guards live in `apps/web/tests/types/apiContract.ts` (included by `tsconfig.json`), now guard invite/user request enums/nullability, and cover full-backup `FullBackupConfig`/`FullBackupStatus` aliases of generated `FullBackupConfigOut`/`FullBackupStatusOut` including required fields. Explicit types are limited to dict-returning OAuth response shapes (`OAuthToken`, `OAuthConsentDetails`) and UI-only unions/filters. Drift checks: pytest runs the isolated exporter in subprocesses and checks snapshot equality, CRLF detection and temp stale/backend-mutation failures; `npm run check:api:types` compares generated TS to the snapshot (frontend CI) with temp drift failure tests; `npm run check:api` runs both locally; `npm run test:api` guards core paths/schemas/fields and aliases. Wrapper path/method strings and non-Pydantic OAuth response dicts are not compile-time validated.
- **Errors `[built]`:** prefer `error.message`/`error.details` from the REST envelope (with `request_id`/`X-Request-ID` correlation) via `apiError.ts`; fall back to legacy `detail`, OAuth `error`/`error_description`, or network/HTML messages. 401 → login redirect; 403/422/400 → inline error text (no separate permission toast yet).
- **Money:** API returns paise integers; the UI formats with the same Indian rules (`format_inr` / `format_compact`), a TS port of `domain/formatting.py`.
- **Screen map:** Dashboard `/`, Assets `/assets`, Asset detail `/assets/:id` (EntityPage summary strip + tabs Overview, Statement for investment accounts, Documents, Details; category panels in Overview via `#property-rate`, `#valuation`, `#purchases`, `#deposit`, `#sale`; legacy hashes `#details`, `#media`/`#documents`, `#edit`, `#statement`/`#investment-statement`, `#units-nav`, `#members`, `#monthly-plan`; **More actions** menu with Record sale, Restore and danger-last Archive), Loans `/loans` (+ Active/Closed tabs), Loan detail `/loans/:id` (EntityPage summary strip + tabs Overview, Schedule, Payments, Documents; `#record-payment` opens the Payments tab record form and `#details` maps Overview; sheets `#prepayment`, `#close`, `#edit`; **More actions** menu with Edit loan, Prepayment, Close loan, Documents and danger-last Delete loan), Insurance `/insurance`, Businesses `/businesses`, Business detail `/businesses/:id`, History `/history`, Notifications `/notifications` (header bell popover links here), Settings `/settings` (grouped overview cards; focused panels at `/settings#household`, `/settings#members`, `/settings#owners`, `/settings#views`, `/settings#income`, `/settings#metal-rates`, `/settings#import-export` (owner-only; tabs Backup / Restore / CSV tools), `/settings#sessions`, `/settings#change-password`, `/settings#agent`; Members & access has owner invite/user/role/session administration and a read-only note for members, Agent access has MCP OAuth grants and owner-only REST agent tokens), Login `/login` (supports safe `next` return for OAuth; links to Forgot password), Register `/register`, Forgot password `/forgot-password`, Reset password `/reset-password?token=…`, Accept invitation `/accept-invite#token=…` (fragment preferred, legacy query fallback, both scrubbed from URL, `no-referrer`), OAuth consent `/oauth/consent`. Members & access refreshes AuthContext after self-demotion so owner-only UI updates immediately.
- **Dev orchestration `[built]`:** `just dev` = `.env` + `uv sync` + Postgres (`docker-compose.development.yml`) + migrations + `npm ci` + backend reload + Vite dev server (UI `:5173`, API `:8000`); `just serve` builds the SPA and serves everything on `:8000`. Contributor guide: `docs/DEVELOPMENT.md`.
- **PWA/offline `[built; shell/static scope only]`:** `apps/web/public/` holds `manifest.webmanifest` (name/short_name/description/start_url/scope standalone/colors/icons with `./` relative URLs), SVG + PNG icons (192/512 any, 512 maskable, 180 apple-touch, 32 favicon), `offline.html` and plain-JS `sw.js`. `index.html` links them with Vite `%BASE_URL%` paths; `main.tsx` registers the worker only in production builds (`import.meta.env.PROD`) with scope/`updateViaCache: 'none'` so Vite dev/HMR is untouched. `npm run build` runs `apps/web/scripts/stamp-service-worker.mjs`, replacing `__WT_BUILD_VERSION__` in `dist/sw.js` with a 16-hex content hash of the built dist (including the SW template), so every changed build produces new worker bytes and versioned `wealth-tracker-shell-<hash>`/`wealth-tracker-assets-<hash>` caches (no manual cache version bump). Request URLs are canonicalized to app-relative paths (scope/base stripped correctly for subpath `BASE_URL` deployments, percent-decoding and dot-segment normalization, rejecting encoded separators/control characters) before exclusions or allowlists: fetch handling skips `/api`, `/mcp`, `/oauth`, `/.well-known`, `/health`, `/ready`, OpenAPI/docs, `sw.js`, non-GET, `Range`, `Authorization`, cross-origin and outside-scope URLs. Install precaches only validated shell HTML + extracted same-origin JS/CSS/icon/manifest URLs (skipping HTML/non-allowlisted URLs), manifest, icons and `offline.html`; stale hashed assets in the new version cache are pruned. Cacheability respects `Cache-Control: no-store`/`private` and comma-separated `Vary` tokens `*`/`Cookie`/`Authorization`; `Set-Cookie` is checked only as defense-in-depth (browsers hide it from SW `Response.headers`; backend `no-store` is authoritative). Navigations are network-first and update only the normalized root shell URL (`/index.html` maps to `/`) when the response is actual shell HTML (`#root` + module script), never for `offline.html`, non-shell/error HTML or sensitive routes (`/login`, `/register`, `/forgot-password`, `/reset-password`, `/accept-invite`, `/oauth/consent`); offline falls back to cached shell, then `offline.html`, then a minimal no-store 503. Cache-first applies only to allowlisted `/assets/*`, `/icons/*`, `/manifest.webmanifest` (network-first) and `/offline.html`; all other same-origin GETs stay network-only. First install calls `skipWaiting()` and activation cleans old `wealth-tracker-*` caches + `clients.claim()`; updates precache new-version caches but wait for old clients to close before activation (no immediate `skipWaiting`), then delete old caches. `OfflineNotice` shows a banner when offline/API unreachable; auth boot failures already render a clear retry screen. No authenticated data is cached; writes require network.
