# Roadmap & TODO

**Last updated:** 2026-12-27 (issue #76 portable full household backup/restore ZIP with images & documents in Settings; issue #44 generated OpenAPI TypeScript contracts + CI sync check, issue #30 household invites and multiple logins per household, issue #38 document attachments for assets, loans and insurance, issue #46 Playwright browser E2E in CI, issue #31 shared Redis-backed rate-limit store; earlier: issue #71 Assets filtered XIRR and signed gain/loss summary, FD/RD fields and maturity calculations issue #33; docs sync + OAuth 2.1 MCP, reminders/notifications, CSV history import, loan payment removal, recurring monthly investments, password reset, Settings UX, Agent access/REST agent tokens, PWA/offline shell support, full UI/UX responsive + accessibility pass, History chart axis/tooltips, Asset Allocation donut interaction, loan payment editing/prepayment reversal, real-estate current rate per sq.ft. valuation/history, review hardening and issue #35 review fixes, per-member investment sub-ledgers issue #39; Docker Hub publishing/badges).

This is the handoff list for the next agent/contributor. It records what is already built,
what is only planned, and the order/constraints we agreed on. Keep this file updated as items
land (tick boxes or remove completed items and add the change to `CHANGELOG.md`).

---

## Current baseline (done — do not redo)

- FastAPI backend (async SQLAlchemy 2, Alembic, PostgreSQL; SQLite fallback/tests), React 19 +
  TypeScript + Vite SPA, MCP Streamable HTTP server at `/mcp/`.
- Domain + REST features: net worth, assets (including real estate cost fields plus area ×
  current rate per sq.ft. valuation and dated rate history, gold/silver
  by grams + purity, Bank/Cash split, FD/RD term deposits with server-computed maturity/accrued values and legacy manual fallback), loans (EMI schedules, payments, prepayments, closing,
  gold loans with dates/rate, edit, quick "Mark EMI paid", safe removal of the latest
  recorded payment with balance recalculation, progress, filters), insurance,
  income, history/snapshots/activity, owners, global owner filter, custom views, business
  capital-account ledger (XIRR/simple returns/statements), investment ledger for
  NPS/EPF/stocks/mutual funds (contributions/redemptions/value updates, monthly investment
  plan, automatic recurring monthly investments and derived per-member sub-ledgers),
  GoodReturns metal rates (configurable
  city, Chennai default) with scheduler/override/spot fallback, month-end auto snapshots,
  upcoming obligations, daily reminders/in-app notifications, stale-valuation indicators,
  and JSON backup/restore + CSV exports and CSV import for eight modules.
- Security baseline: Argon2id explicit params + password policy (12–128 chars for new/change;
  legacy short passwords can still log in), `SecretStr` auth payloads, rehash on login,
  dummy-hash unknown-user verify, login throttling, `HttpOnly`/`SameSite`/`Secure`(prod)
  cookies, CSRF constant-time compare + Origin allowlist, HTTPS redirect/HSTS/CSP/security
  headers/no-store, production fail-closed guardrails, OAuth 2.1 for MCP (PKCE, scopes,
  consent UI, hashed/revocable/household-bound tokens) plus interim MCP static-token fallback,
  Settings change-password UI, Settings Sessions UI (list/revoke devices), Settings UX pass
  (section cards, sticky section navigator with responsive chips, styled file picker and
  two-step CSV import layout), self-service password reset (hashed single-use expiring tokens,
  enumeration-safe request answered before async background email delivery, loopback-only dev
  reset-link fallback, throttling, all-session + OAuth/MCP token revocation, 422 secret
  sanitization, SPA `/forgot-password` and `/reset-password` pages with token URL scrubbing),
  Agent access UI (OAuth grant listing/revoke-all and hashed/scoped REST agent-token lifecycle
  + bearer auth on domain `/api/v1` endpoints), multi-user households with owner/member
  roles, owner-only admin enforcement, hashed single-use expiring invites returned once as an
  accept link + optional email, public `/accept-invite` auto-login page, owner user/invite
  administration (role change, deactivate/reactivate with session + OAuth revocation,
  last-active-owner guard, revoke sessions), and Settings → Members & access UI with
  read-only member views.
- PWA/offline shell: `apps/web/public/` manifest, icons, `offline.html` and production-only plain-JS
  service worker with build-stamped cache version (`scripts/stamp-service-worker.mjs` -> dist
  content hash); canonical subpath-safe exclusions, allowlisted cache-first shell/static
  precache, network-first navigation/manifest with validated shell updates and offline fallback;
  first install takes over, updates wait for old clients to close before cache cleanup. Backend
  serves static files with revalidate headers, keeps API/MCP/auth/health and sensitive SPA
  routes `no-store`, and applies security headers/no-store to `/mcp` redirects; no DB migration.
  Offline scope is shell/static only (no authenticated data cache; writes require network).
- Packaging/deployment: MIT license, `wealth-tracker serve|migrate` CLI, wheel/sdist bundles
  built SPA + migrations, multi-stage non-root Dockerfile + healthcheck + startup migrations,
  `docker-compose.yml` (app + PostgreSQL 16 + Redis 7 + Caddy HTTPS; Docker Hub image default once published via maintainer repo/secrets setup, `WT_IMAGE` override for GHCR mirror, amd64-only; issues #58/#48), `docker-compose.build.yml` (source/arm64 build), `docker-compose.development.yml`, interactive `install.sh` (Docker Hub -> GHCR ->
  source fallback; updates `WT_IMAGE` in `.env` only when GHCR fallback succeeds and logs it), `scripts/bootstrap.sh`,
  `backup.sh`, `restore.sh`, docs (`README.md`, `docs/README.md`, `DEPLOYMENT.md`,
  `CONFIGURATION.md`, `DEVELOPMENT.md`, `ARCHITECTURE.md`, `API_AND_MCP.md`, `SECURITY.md`),
  CI (backend/frontend/browser E2E/wheel/Docker), security scanning workflow + Dependabot,
  issue/PR templates, README Docker Hub pull quick-start/link/pull-count + version badges and
  maintainer setup notes.
- Verification baseline: **776 tests pass**, `ruff check .`/`ruff check src tests` and `mypy src` clean (83 source files), SPA
  build/typecheck clean, OpenAPI snapshot/generated-TS checks + compile-time API contract
  guards clean, navigation/SW/chart/donut/real-estate/asset-class/member-ledger/asset-summary/deposit/API-contract/invite/full-backup Node tests pass (116 Node tests); the Playwright suite defines **18 browser E2E specs** and passed **18/18 locally** with system Chromium 159.0.8154.58 on Alpine Linux (16 main specs including invite-flow/mobile + 2 issue #76 full-backup specs; CI `e2e` also runs the full suite against temp SQLite with failure traces/screenshots). Latest migration head: `f4b1c9d2e7a3` (16 revisions, 27 application tables; OAuth clients/auth codes/tokens + password_reset_tokens + loan recast snapshots/base terms + platinum rate/asset_images + entity_documents + household_invites; same revision also adds `agent_tokens.created_by_user_id` FK/index/backfill). REST agent tokens use existing `agent_tokens` table plus nullable `created_by_user_id` FK/backfill; per-member investment sub-ledgers and filtered Assets XIRR are derived on read; FD/RD terms live in details JSON; shared rate-limit store uses Redis/in-memory fallback; documents store metadata with files on the uploads volume.

---

## How to use this file

1. Read the linked doc for the area before changing code (start with `docs/DEVELOPMENT.md`,
   `docs/LLD.md`, `docs/ARCHITECTURE.md`, and the feature doc for the module).
2. Prefer one focused PR per item; include tests, migration (if schema changes), docs and
   `CHANGELOG.md` updates. Run `just check` before committing.
3. Do not weaken existing security defaults or break the locked decisions at the end of this
   file.
4. **MCP OAuth and Agent access are built:** `/mcp/` supports OAuth 2.1 (PKCE, scopes,
   consent screen, hashed/revocable tokens, household binding, OAuth/static fallback), and
   Settings → Agent access lists/revokes OAuth grants (individually or all per client) and
   manages hashed/scoped REST agent tokens for domain `/api/v1` endpoints. Dynamic client
   registration is public by design; keep it behind TLS/network controls. The static
   `WT_MCP_AUTH_TOKEN` remains a shared compatibility fallback.

---

## Priority order (suggested; dependencies noted)

Built and no longer backlog: OAuth 2.1 MCP + Settings Agent access UI, REST agent tokens,
self-service password reset, Settings Sessions UI + Settings UX pass, JSON backup/restore +
CSV exports/CSV import for the eight supported modules + Settings Import & export UI, loan
payment removal, month-end snapshots, upcoming obligations, reminders/in-app notifications,
stale valuations, gold-loan interest accrual, recurring monthly investments, the PWA/offline
shell, the full UI/UX responsive + accessibility pass, the History net-worth chart
focus/axis/interactive-tooltip fix (`#26`, `#59`), the Asset Allocation donut interaction
(`#60`) and household invites/multiple logins (`#30`).

Remaining priority:
1. **UI follow-ups** (remaining smoke/follow-ups; browser E2E now built in issue #46; independent of backend changes)
2. **Import/export remaining** (original Excel workbook importer blocked on a real example;
   CSV import for `business_transactions`, `investment_transactions`, `snapshots`,
   `custom_views`)
3. **Auth/security follow-ups** (TOTP 2FA deferred; forced rotation for legacy weak
   passwords; per-account lockout notifications; repository settings for Dependabot
   alerts/security updates and optional Code Scanning)
4. **Asset-depth & loan gaps** (units/NAV, bank/cash ledgers, partial disposals;
   owner-split editing, real-estate rate valuation, FD/RD term fields/maturity calculations,
   document attachments and derived per-member investment sub-ledgers are built; per-entry
   historical owner attribution remains unbuilt)
5. **Automation/reminders remaining** (optional retail metal markup/provider; planned
   `get_upcoming_obligations` MCP tool; optional persistent stale flags)
6. **API/MCP hardening + planned MCP tools/resources/prompts**
7. **Monitoring and release housekeeping** (PWA/offline shell and CI browser E2E were built; Lighthouse/real-device checks, ops/monitoring and release housekeeping remain)

OAuth 2.1 for MCP and the Agent access management UI are built; review dynamic client
registration exposure and grant lifecycle before broad public MCP exposure.

---

## 1. UI/UX pass (built)

- [x] Walk every screen at desktop/tablet/mobile widths (at least 1280px, 1024px, 768px,
  390px): Dashboard, Assets, Asset detail, Loans, Loan detail, Insurance, History, Settings,
  Login, Register, NotFound, forms/dialogs. Fix overflow, cramped grids, touch targets and
  inconsistent spacing.
- [x] Re-check against `docs/DESIGN_GUIDE.md`: ledger rows/hairlines/double rules, no cards
  Inter typography, clean blue tokens, bordered cards, colour meanings, right-aligned tabular
  figures, sentence-case labels. No regressions to the insurance grid or mobile tables.
- [x] Audit forms and feedback: labels, validation messages, submit/loading/disabled states,
  success notices, confirmation dialogs, empty states, API error presentation, focus
  management after dialogs/route changes, keyboard navigation, aria labels for charts/meters.
- [x] Add a **Settings → Sessions** UI (the API `GET /auth/sessions`,
  `DELETE /auth/sessions/{id}` already exists) so users can review/revoke devices.
- [x] Improve Settings information architecture if needed (Household, Family members,
  Custom views, Monthly income, Metal rates, Import & export, Sessions, Change password,
  Agent access are built).
- [x] Settings UX pass: section cards, single-row sticky section navigator with responsive
  mobile chips, deep-link offsets, scroll spy, styled accessible file pickers, two-step CSV
  import layout and neutral disabled controls; smoke recorded in `docs/VALIDATION.md`.
- [x] Re-run headless Chromium UI smoke (desktop + 390px, 0 page errors) and record in
  `docs/VALIDATION.md`. Automated Playwright E2E was later added in issue #46 (see §7).
- [x] Check login/register UX copy for password policy and rate-limit feedback; ensure
  legacy short-password users can still sign in and are guided to change it.
- [x] Fix any bugs found without hiding them (add regression notes/tests where possible).
- [x] Review follow-up hardening: overflow-safe deduplicated chart scale, dense-chart nearest-x/roving-tabindex interaction with Escape dismissal, modal stack (Cmd/Ctrl+K guard, Escape/Tab ownership), menu Tab to next/previous tabbable, mobile 16px inputs/40px+ targets, conditional error/notice focus (only after lost focus), combobox/listbox search palette, session-hint recovery without weakening cookies/auth, sign-out focus.
- [x] Fix tracked bug **#59**: History/Dashboard net-worth chart now renders compact INR Y-axis labels with aligned gridlines and hover/focus/touch tooltips for every snapshot (including dense 24-point charts at 390px, single/tiny/negative/huge-value scales, Escape dismissal and roving keyboard focus); regression tests in `apps/web/tests/chart.test.mjs` (`npm run test:chart`, wired into `just ui-test`/CI).
- [x] **Assets filtered XIRR + signed Total gain/loss summary (#71, no migration):** new `GET /api/v1/assets/xirr?status=&group=&search=&owner=&view_id=` returns `{xirr_pct, xirr_asset_count, asset_count, status, group, xirr_applicable}` for the Assets page's exact filter scope, reusing the portfolio XIRR combined cash-flow accumulator (business/investment ledgers, metal lots, dated assets, owner shares, 30-day minimum). Group mapping mirrors `assetGroupForClass`/`defaultAssetClass` including valid `details.asset_class` overrides (invalid ignored); search mirrors name/category label/class label/owner names/status label; owner/view visibility/scaling and counts match `/assets`; default active All matches `/networth` Portfolio XIRR. XIRR is active-only: Sold/Archived/All return `xirr_pct: null`, `xirr_asset_count: 0`, `xirr_applicable: false` with the filtered asset count and show `—` + explicit hint. The redundant Active assets card is replaced by the third card, signed **Total gain / loss** (`Σ(current − invested)` over matching rows with a current value and known cost; unavailable assets and no-buy-price jewellery excluded, with hints such as `Excludes 1 unavailable asset · 1 without a buy price` and `—` when no gain-eligible assets remain; `+₹…` green / `−₹…` red / neutral `₹0`; non-active `—` with active-only hint; empty `—`), with the asset count kept in the PageHead subtitle and pills; XIRR is the fourth card. Frontend fetches XIRR with 250ms search debounce, owner/view bootstrap gating, immediate loading clearing on filter change, stale-response ignoring, and no `/networth` request from Assets; labels are Portfolio XIRR / Filtered XIRR / `<Group> XIRR` with scoped hints/notes. Backend tests in `tests/unit/domain/test_asset_classes.py` (6) and `tests/integration/test_asset_filtered_xirr_api.py` (7) cover groups/overrides (including prototype-key rejection and shared explicit fixture parity from `tests/fixtures/asset_taxonomy.json`), whitespace/Unicode search and owner normalization, bearer read/write-only scopes, single business-ledger query reuse, status/owner/view/coverage/no-flow/empty/business/investment/metal/cash/dated/auth/isolation; frontend helpers in `apps/web/src/assetSummary.ts` with 11 Node tests (`npm run test:summary`, wired into package test, `just ui-test` and CI) and 9 asset-class Node tests. Docs updated (`README`, `API_AND_MCP`, `LLD`, `DESIGN_GUIDE`, `DEVELOPMENT`, `apps/web/README`, `CHANGELOG`, `VALIDATION`).
- [x] **Separate Silver / Gold Coins and Jewellery asset classes (#70):** renamed the `gold` asset class label from Gold & Silver to **Silver / Gold Coins** and added a dedicated **Jewellery** class (default for `jewellery` assets); Dashboard allocation now has separate slices/legend entries/colors and drill-downs; Assets filters now include **Silver / Gold Coins** (`coins`) and **Jewellery** (`jewellery`) pills; explicit `details.asset_class` overrides (`gold`, `jewellery`, etc.) remain honored and move an asset into that class/filter; existing stored `gold` overrides stay compatible (now displayed as Silver / Gold Coins). Pure frontend helper tests in `apps/web/tests/assetClasses.test.mjs` (`npm run test:classes`, wired into `just ui-test`/CI).
- [x] **Asset Allocation donut interactivity (#60):** Dashboard `DonutChart` now highlights the hovered/focused slice with dimmed neighbours and a distinct focus-visible double ring, shows a fixed clamped portal tooltip inside `<main>` with category label, full INR amount, canonical share % and grouped action text (`View assets in Other` for Cash/Other; Silver / Gold Coins and Jewellery have their own filters; class split added in #70), uses concise slice labels + `aria-describedby` instructions (no duplicate tooltip description), supports roving keyboard focus (Arrow/Home/End, Enter/Space, Escape dismissal, hover restore unless dismissed, synthetic click activation), mouse click and touch first-tap select / second-tap open with outside-tap dismissal, pointercancel reset, and resets in a layout effect by slice identity on data changes. Legend rows drive the same highlight/tooltip on hover/focus, keep click navigation, use canonical share labels and are 40px touch targets on mobile (mobile donut 116px; tiny sub-pixel slices rely on legend/keyboard/hover as documented). Pure helpers `apps/web/src/donutChart.ts` and `apps/web/src/donutInteraction.ts` with 23 Node tests across `apps/web/tests/donutChart.test.mjs` and `apps/web/tests/donutInteraction.test.mjs` (`npm run test:donut`, wired into `just ui-test`/CI); headless Chromium verification at 1440px and 390px recorded in `docs/VALIDATION.md`.

**Done when:** all screens pass the responsive/accessibility/design checklist, headless smoke
has 0 page errors, and `docs/VALIDATION.md` records the pass.

---

## 2. Import, export & backup

The database backup scripts (`scripts/backup.sh` / `restore.sh`), application-level JSON
backup/restore, portable per-household full ZIP backup/restore (ledger + images/documents),
CSV exports and CSV import for the core, history and family-member modules are built. The
original Excel sheet importer and CSV import for ledger-entry, snapshot and custom-view
modules remain planned.

- [ ] **Original Excel sheet importer** *(blocked on a real workbook example / sheet layout)*:
  inspect the user's workbook structure and add a sheet-specific importer (household/owners/
  assets/loans/insurance/income/gold/business/investments as applicable). Support preview/
  dry-run, mapping, validation, duplicate handling, and clear row-level errors; write an
  `import.completed` audit event.
- [x] **CSV import** for `assets`, `valuations`, `loans`, `loan_payments`, `insurance`,
  `premiums`, `income` and `owners`: downloadable fully quoted headers-only templates matching
  API schemas/export naming/money conventions, strict UTF-8/header/CSV parsing (BOM, quoted
  commas/newlines, row/column validation errors), reused `WT_IMPORT_MAX_BYTES` body limit +
  5,000-row cap, rolled-back dry-run preview, atomic commit, documented duplicate behavior
  (append for assets/loans/insurance/valuations/loan_payments/premiums, reject duplicate owner
  names including inactive owners, income upsert by month+owner), unique active household
  parent-name resolution for history rows with unknown/ambiguous/cross-household/inactive row
  errors, active-only valuation history that preserves newer current values for backdated rows
  and same-date tie order, per-parent non-decreasing dates for loan payments/prepayments and
  premiums, future-date rejection using the business date, prepayment support through the loan
  service (including `reduce_emi`, fees/mode rules and rejection above outstanding principal),
  historical premium rows not advancing `next_due_on` and closed-policy rejection,
  `import.completed` audit on commit, and Settings UI workflow (no migration). Remaining CSV
  history modules: `business_transactions`, `investment_transactions`, `snapshots`,
  `custom_views`; the Excel sheet importer remains planned.
- [ ] **CSV import for remaining modules** — extend templates/preview/commit and the
  Settings module picker to `business_transactions`, `investment_transactions`, `snapshots`
  and `custom_views`: reuse the existing ledger/snapshot/custom-view service validations,
  household parent resolution, duplicate handling, limits and `import.completed` audit;
  add API/service tests and update `IMPORT_EXPORT.md`/LLD.
- [x] **Portable full household backup & restore (issue #76, no migration):** `GET /api/v1/backup/full` (owner cookie-session download ZIP: `manifest.json` with format/version/timestamp/entries sizes+SHA-256/media index mappings + `backup.json` + referenced `uploads/` images and `uploads/documents/` files, excluding secrets/other households/global rates), `GET /api/v1/backup/full/config`, `GET /api/v1/backup/full/status`, and `POST /api/v1/restore/full` (owner cookie+CSRF multipart, exact `REPLACE` + current password re-verification, shared rate limit, uses shared #30 owner role gate, replace-only atomic validate/stage/restore with zip-slip/zip-bomb/checksum/content/size limits and DB+file rollback); JSON/CSV export-import and host backup scripts remain distinct; Settings UI card separated from JSON-only/CSV cards with configured limits, progress, destructive warning, typed confirmation/password validation and reload; `docs/IMPORT_EXPORT.md`, `SECURITY.md`, `LLD.md`, `API_AND_MCP.md`, `CONFIGURATION.md`, `DEPLOYMENT.md`, `.env.example`, Node + integration/rollback tests. Review hardening (pre-body auth/rate-limit gate with manual capped form parse + parser-400/semantic-422 docs, EOCD/Zip64 + central-directory stream scan validating record headers/counts and rejecting actual>declared/high-max/malformed/truncated/trailing bytes before ZipFile plus literal 65,535-entry EOCD acceptance and valid Zip64 acceptance, `WT_IMPORT_MAX_BYTES` metadata/manifest caps, auth/metadata read transactions ended before body/worker work with no pooled connection idle-in-transaction (worker `in_transaction()==False` assertions), worker-thread offload without DB session sharing, all-commit-exceptions-ambiguous bounded-retry probe/preserve-with-unconfirmed-audit (including DBAPI do_commit post-commit failure; never using session transaction state as rollback proof; generic non-full JSON import unconfirmed error), global orphan count warnings/status endpoint + symlinked uploads base + UI hidden-iframe direct same-origin download with two-stage same-origin framing headers (`SAMEORIGIN` + CSP `frame-ancestors 'self'` only on `/api/v1/backup/full` success/errors; DENY/none elsewhere, including middleware 500s) and in-page error parsing, OpenAPI multipart schema/error responses, build-time content/read validation, low-ratio stored-entry round trip, iterative JSON max-64 depth guard enforced at build/preflight/restore, extra-path error messages, doc uploaded_by/created_at assertions) added with 35 full-backup backend tests / 5 full-backup Node tests; after rebasing onto main (#30/#44/#80/#83/#88/#89/#91/#92/#103/#104/#105/#107) the combined suite is **776 backend + 116 Node tests** (main 739 + branch 37 backend; 116 Node = main 111 + 5 full-backup) with OpenAPI snapshot/generated TS regenerated and `check:api` clean; suite defines 18 Playwright E2E tests with real-server header checks. Local Chromium E2E passed 18/18 with system Chromium 159.0.8154.58 (including main #30 invite specs, the issue #76 desktop full-backup and 390px mobile full-backup specs).
- [x] **REST endpoints** (from `docs/LLD.md` §7):
  - [x] `GET /api/v1/export` — full versioned JSON household export (household, owners,
    assets + valuations/disposals/ledgers, loans + schedules/payments, insurance/premiums,
    income, custom views, snapshots, reduced activity summaries; excludes auth/session/tokens
    and global metal rates).
  - [x] `GET /api/v1/export/{module}.csv` — per-module CSV exports (paise integers, ISO dates,
    formula-injection guarded, JSON-encoded nested fields).
  - [x] `GET /api/v1/import/{module}/template.csv` — headers-only quoted CSV import templates.
  - [x] `POST /api/v1/import/{module}.csv?dry_run=true|false` — CSV preview (dry-run) and
    all-or-nothing commit for assets, valuations, loans, loan_payments, insurance, premiums,
    income and owners.
  - [x] `POST /api/v1/import?mode=merge|replace&confirm=replace` — JSON restore/import with
    validation; merge is additive/safe, replace requires explicit `confirm=replace` and runs
    atomically.
- [x] **Import/Export UI** in Settings: download JSON backup, CSV module export, upload JSON
  import with merge/replace selection and typed `replace` confirmation, plus CSV import for
  eight modules (module select/hints, template download, preview counts/errors/warnings,
  confirm import, busy/error/success states); issue #76 adds a distinct full backup card
  (download ZIP with images/documents, restore `.zip` with destructive warning, exact
  `REPLACE` + current password, progress/error/success and reload, owner-only); links to
  backup docs.
- [x] Tests: JSON round-trip, merge/replace, invalid files/atomic replace, locked snapshots,
  formula-injection guard, tenant isolation, audit events; CSV templates/preview vs commit,
  row errors, atomic rollback (including prepayment schedule/EMI rollback), owner/parent
  scoping (same parent names in two households), duplicate/ambiguous/cross-household/inactive
  parent errors, owner duplicate rejection against inactive owners, valuation order/tie/
  sold-archived guards, future/out-of-order payment/prepayment/premium guards, reduce_emi and
  over-outstanding prepayment, closed-policy and historical/normal-advance premium behavior,
  CSRF/tenant isolation, size/row/field limits and edge cases; documented in
  `docs/IMPORT_EXPORT.md` and linked in `docs/README.md`; endpoint catalogue updated.

**Done when:** a user can migrate their existing sheet via a tested path and can download a
portable JSON/full/CSV backup and restore it safely. JSON backup/restore, portable full
backup/restore with images/documents, CSV exports and CSV import for
assets/valuations/loans/loan_payments/insurance/premiums/income/owners are built; the
original Excel sheet importer (awaiting a workbook example) and CSV import for
business/investment transactions, snapshots and custom views remain.

---

## 3. Auth, OAuth & security follow-ups

- [x] **OAuth 2.1 for MCP** (`oauth_clients`, `oauth_auth_codes`, `oauth_tokens` migration
  `3c9f2a7b1d4e`):
  - [x] Protected Resource Metadata (`/.well-known/oauth-protected-resource` + `/mcp`
    aliases) with canonical `/mcp/` resource, authorization server, scopes and documentation;
    authorization-server metadata at `/.well-known/oauth-authorization-server` (and
    `/.well-known/openid-configuration`).
  - [x] Dynamic public client registration (`POST /oauth/register`) with strict redirect URI
    validation (HTTPS or loopback HTTP, no fragments/credentials/wildcards), least-privilege
    default `wealth:read`, no client secrets.
  - [x] Authorization-code flow with mandatory **PKCE S256**, exact redirect URI validation,
    logged-in consent screen (`/oauth/consent` SPA backed by CSRF-protected
    `GET/POST /api/v1/oauth/consent`), single-use 10-minute hashed codes, token endpoint
    (`POST /oauth/token`) with code exchange and refresh rotation (reuse revokes family).
  - [x] Hashed opaque access/refresh tokens (SHA-256 at rest, no plaintext logging), TTLs
    `WT_ACCESS_TOKEN_TTL_MIN=30` and `WT_REFRESH_TOKEN_TTL_DAYS=30`, canonical resource
    audience, scopes, user/household binding, revocation (`POST /oauth/revoke`,
    `GET /api/v1/oauth/tokens`, `DELETE /api/v1/oauth/tokens/{id}` and
    `DELETE /api/v1/oauth/clients/{client_id}/tokens`).
  - [x] MCP resource server: accepts OAuth access tokens alongside optional static
    `WT_MCP_AUTH_TOKEN` fallback (`WT_MCP_ENABLED=false` disables all); 401
    `WWW-Authenticate` with `resource_metadata`/`scope`/`invalid_token`; 403
    `insufficient_scope`; `tools/list` filtered and per-call scope enforcement for
    `wealth:read`/`wealth:write`; OAuth tools bound to token household and mismatched
    `household_id` rejected, cross-household assets/loans denied.
  - [x] Review hardening: OAuth-only production allowed with explicit https
    `WT_PUBLIC_BASE_URL`; static fallback optional if configured (>=32 chars); duplicate
    query/form/JSON parameters rejected and consent UI submits validated details; logged-out
    authorize -> login/register `next` safe flow fixed; per-IP OAuth rate limits, 64 KiB body
    caps and opportunistic expired code/token cleanup; auth-code replay and refresh rotation
    revoke token families/previous access; RFC 7009 client_id nuance documented/tested;
    MCP auth context fail-closed, unknown tools require write, resources scoped, non-ASCII
    bearer rejected; OAuth MCP writes audit with client actor and source=agent.
  - [x] Settings **Agent access** management UI: lists OAuth grants grouped by client
    (client name/id, scopes, created/last-used/expires/revoked status), revokes individual
    grant families or all tokens for a client with inline confirmation/busy/error/success,
    and manages REST agent tokens with one-time plaintext reveal. OAuth list includes
    `revoked`/`expired`/`active` flags; all tokens for a client revoke via
    `DELETE /api/v1/oauth/clients/{client_id}/tokens` with `oauth.client_tokens_revoked`
    audit; also invalidates pending auth codes and counts them. Static `WT_MCP_AUTH_TOKEN` remains documented fallback until retired.
  - [x] Migration + comprehensive tests (PKCE, redirects, hashing, expiry, refresh
    rotation/reuse, revocation, scopes, challenges, cross-household denial, static fallback,
    migration upgrade/downgrade/create); docs updated (`SECURITY.md`, `API_AND_MCP.md`,
    `LLD.md`, `CONFIGURATION.md`, `VALIDATION.md`, `CHANGELOG.md`).
- [x] **REST agent tokens** (`agent_tokens` table already existed; `created_by_user_id` creator FK/backfill was later added in `f4b1c9d2e7a3` for deactivation/demotion revocation and bearer creator checks):
  - [x] `GET/POST /api/v1/agent-tokens`, `DELETE /api/v1/agent-tokens/{id}` (cookie + CSRF,
    household-scoped): trimmed/validated names, trimmed/deduped `wealth:read`/`wealth:write`
    scopes defaulting to least-privilege read, SHA-256-only storage with `wt_agent_`
    plaintext returned once, soft revoke/idempotent, 404 cross-household, audit
    `agent.token_created`/`agent.token_revoked`.
  - [x] Bearer auth on domain `/api/v1` endpoints (`Authorization: Bearer wt_agent_...`):
    fixed read scope on safe methods, write scope on unsafe methods; malformed/duplicate
    headers 401 `invalid_request`, invalid/non-ASCII/oversized/wrong-prefix/revoked tokens
    401 `invalid_token` (format rejected before DB lookup, constant-time hash compare),
    403 insufficient_scope; CSRF-exempt bearer ignores any session cookie while the Origin
    allowlist still applies; token household is authoritative with cross-household 404;
    `last_used_at` stamped atomically only after auth + scope pass (unchanged on 401/403);
    writes audit with `source=agent` and token-name actor; cookie-only auth/OAuth/agent-token
    management/import-export reject bearer. MCP keeps OAuth/static only. Settings UI +
    tests/docs cover lifecycle, scopes, tenant isolation, CSRF and audit.
- [x] **User invites / multiple logins per household** (issue #30, migration
  `f4b1c9d2e7a3`, 16 revisions / 27 tables; review fixes included): owner-created
  single-use hashed invites (`WT_INVITE_TTL_HOURS`, default 168 h) returned once as a
  fragment accept link (`/accept-invite#token=…`, never in request lines/logs/Referer) and
  optionally emailed with graceful skipped/failed status; uniform 409 conflict detail for
  existing accounts (any household) or pending invites; public `POST /auth/accept-invite`
  (Origin-checked, CSRF-exempt, IP rate-limited) creates an active user in the inviting
  household with the invited email/role, marks the invite accepted under a row lock and
  auto-signs in with normal cookies/CSRF; list/conditional-revoke pending invites under
  household lock; owner user admin (list, role owner/member, deactivate/reactivate with
  session + OAuth grant/code + pending reset-token + creator-owned agent-token revocation,
  revoke sessions, last-active-owner and self-deactivation guards) serialized with household
  and user `FOR UPDATE` locks; REST agent tokens record `created_by_user_id` (backfilled,
  legacy NULL accepted) and bearer auth re-checks creator active/owner; login/OAuth/password-
  reset issuance and deactivation/revocation lock user rows consistently (password reset uses
  user -> token order and rechecks active); owner-email audit actors for
  household/owner/view/metal/invite/user actions; owner-only enforcement for household PATCH,
  owners create/update, custom views writes, metal override/refresh, agent-token management,
  JSON/CSV export/import and users/invites (members keep ledger modules, templates,
  self-service password/sessions/OAuth; GET household/owners/views/latest rates remain);
  audit events without tokens/passwords, JSON export redacts only exact household login-email
  actors (preserving @-containing token names and other households' emails); Settings →
  Members & access owner UI (auth refresh after self-demotion) + read-only member note +
  `/accept-invite` page with fragment-preferred/legacy-query-fallback token scrubbing,
  no-referrer/no-store; tests cover locks/compile, roles/tenant boundaries/CSRF/bearer policy/
  last-owner/self-deactivation/deactivation/reset-token/agent-token revocation/invite
  lifecycle/email fragment/export redaction/rate limits/migration + DDL/offline SQL; docs
  updated (including accurate reset-query vs invite-fragment access-log notes).
- [x] **Password reset / forgot password** using the email settings: migration
  `9f4c2a7b1e5d` adds hashed single-use `password_reset_tokens` with expiry/used/revoked
  timestamps (stale rows purged opportunistically); `POST /api/v1/auth/password-reset/request`
  is enumeration-safe (known/unknown/inactive identical status/body), rate-limited per
  IP+email, commits token + pending audit before responding and sends the email/updates audit
  status in `BackgroundTasks` (crash may leave `pending`; timing difference from the small DB
  write is not claimed normalized). It creates no token when email is unconfigured or no
  trusted origin exists (audited skipped); reset links use `WT_PUBLIC_BASE_URL` (production)
  or a strict loopback-only dev fallback. `POST /api/v1/auth/password-reset/confirm` enforces
  the 12–128 policy/strength checks, rejects invalid/expired/reused tokens with a generic
  error, revokes all user sessions, other unused reset tokens, OAuth/MCP access+refresh tokens
  and pending OAuth codes, clears cookies, is CSRF-token exempt but Origin-checked, and is
  rate-limited per IP; normal change-password also revokes OAuth grants/pending codes.
  Validation 422 responses strip `input`/`ctx` globally so passwords/tokens are never echoed.
  SPA adds `/forgot-password` and `/reset-password` (policy guidance, generic success,
  invalid/expired state, safe `next` preservation, link back to sign in), captures the token
  in state and strips it from URL/history via `history.replaceState`, with `Referrer-Policy:
  no-referrer` on `/reset-password`. Audit `auth.password_reset_requested`/
  `auth.password_reset_completed` record no actor email, tokens or bodies. Tests use mocked
  email transports/senders only. Forced rotation for legacy weak passwords remains a possible
  follow-up.
- [ ] **TOTP 2FA + recovery codes** *(deferred)*: enrollment, verification at login,
  disable/regenerate, audit and UI in Settings.
- [x] **Session-management UI** (Settings → Sessions): lists current/active/revoked/expired
  sessions with created/expiry timestamps, IP and user-agent; marks the current device and
  revokes other active sessions with busy/error/success states. Keeps API integration.
- [x] **Shared rate-limit store** for multi-worker deployments: `WT_RATE_LIMIT_REDIS_URL`
  selects a Redis/Redis-compatible async store (single atomic sliding-window Lua script per
  attempt using Redis server `TIME` — worker clock skew cannot affect limits; namespaced
  keys with SHA-256 client identities; TTL cleanup; single-key Lua is Cluster-safe while
  namespace `clear()` is test/admin-only and not Cluster-safe) used by login, password-reset
  request/confirm, OAuth register/token/consent/revoke and the general API/agent limiter;
  blank uses the bounded in-process single-worker fallback (per-key cap 100,000 covering the
  largest configured limiter limit, global timestamp/key caps, LRU eviction). Configured
  stores are built/pinged eagerly at startup and by
  `/health`; construction/config/invalid-URL failures are masked (`SecretStr`; rejected
  query/fragment/non-numeric DB path) and fail closed with generic HTTP 503 (logs exclude
  URL/credentials/client keys). Post-success login/reset-confirm key resets are best-effort
  so a reset failure does not turn a successful action into 503. `WT_RATE_LIMIT_REDIS_PREFIX`,
  `WT_RATE_LIMIT_REDIS_TIMEOUT_SECONDS`, `WT_API_RATE_LIMIT_MAX_REQUESTS` (default 600,
  0–10,000; 0 disables both IP and verified-token buckets with no general-limiter store
  calls) and `WT_API_RATE_LIMIT_WINDOW_SECONDS` (default 60) are documented; MCP OAuth
  `last_used_at` updates only after the verified-token bucket allows the request. Compose
  adds an ephemeral private `redis:7-alpine` (`--maxmemory 64mb --maxmemory-policy
  allkeys-lru`, no volume/port) and development Compose binds Redis to `127.0.0.1`; the
  bundled Compose Redis still starts/waits for health when the URL is blank or external
  (documented as unused/harmless; remove it and the dependency if managing Redis yourself). General
  limiting always applies a pre-auth normalized client-IP bucket to all `/api/*` and
  `/mcp/*` paths (including dedicated/trailing-slash routes) and adds a per-verified-token
  bucket after auth; unvalidated/rotating Authorization headers never select a bucket or
  create keys. Tests use `fakeredis[lua]` with faked Redis server `TIME` (no live Redis),
  covering sliding windows, TTL, hashed key isolation, concurrent multi-worker atomicity,
  shared auth/reset/OAuth/API/MCP limits, reset success across workers, best-effort reset
  failure, LRU/timestamp bounds, IPv4/IPv6 normalization/isolation, max=0 disable, health/
  startup 503, config validation/masking and fail-closed 503s. No migration/table added
  (head remains `c4a7e2f1d9b3`, 14 revisions).
- [ ] Optional per-account lockout + notification on top of the shared store (deferred;
  current login limiter is keyed by client IP + email and does not send lockout notices).
- [x] **Dependency/security scanning in CI** (implemented; GitHub Actions runs on `main` at
  `fe9cc1c` completed successfully — [CI run 51946338422](https://github.com/aravindmyd/networth-tracker/actions/runs/51946338422),
  [Security run 51946338459](https://github.com/aravindmyd/networth-tracker/actions/runs/51946338459),
  [Publish Docker image run 51946338370](https://github.com/aravindmyd/networth-tracker/actions/runs/51946338370)):
  weekly Dependabot config for `uv` (root), npm (`/apps/web`), Docker (`/`) and GitHub
  Actions (`/`) with `chore(deps)` prefixes; `.github/workflows/security.yml` runs
  `pip-audit` on locked runtime+dev requirements (markers evaluated for runner OS),
  `npm audit --audit-level=high`, builds the image without pushing, generates an SPDX SBOM,
  scans OS/libs with Trivy (`HIGH,CRITICAL`, `ignore-unfixed`,
  `limit-severities-for-sarif: true`), and stores SARIF as a `trivy-sarif` artifact when
  Trivy produces it plus the `sbom-spdx` artifact. The Security run's gated Trivy step
  passed with zero HIGH/CRITICAL findings at the gated severity; known lower-severity
  MEDIUM/LOW findings (`pip 25.0.1`, `rsa 0.9.10` in the bundled `uv` binary) remain below
  the gate and are not included in the gated SARIF. Security workflow actions are pinned to
  verified commit SHAs; documented in `docs/SECURITY.md` and `docs/DEVELOPMENT.md`.
  - [ ] **Code Scanning ingestion (opt-in, currently disabled)**: SARIF upload runs only
    when repository variable `ENABLE_CODE_SCANNING == 'true'` and Code Scanning/GitHub
    Advanced Security is enabled for the private repo. It is currently unset, so no Code
    Scanning alerts are uploaded yet.
  - [ ] **Dependabot repository settings**: the four-ecosystem config is committed, but
    Dependabot alerts and security updates must be enabled in GitHub repository settings
    and verified/merged once available. Code Scanning and Dependabot remain honest gaps
    until enabled on the repository.
- [ ] Production monitoring notes (structured logs/request ids, error tracking, backup/job
  alerts); no secrets in logs/repo.
- [x] Review CSRF/Origin/SameSite behavior after invites/OAuth and document decisions in
  `docs/SECURITY.md` (accept-invite is CSRF-token exempt but Origin-checked like login/reset;
  owner admin routes require cookie + CSRF; bearer is rejected on cookie-only admin routes).

**Done when:** MCP can be safely exposed to trusted remote agents via OAuth 2.1 with scoped,
revocable, household-bound tokens, and family members can each have their own login.

---

## 4. Asset-depth gaps

These are acknowledged gaps in the current model/UI (see `docs/LLD.md` roadmap and
`docs/VALIDATION.md`).

- [ ] **Stocks & mutual funds: units + NAV** (currently only rupee ledger; no quantity/NAV
  tracking). Add quantity/unit fields and transactions or valuation inputs; compute value as
  units × NAV where appropriate while keeping the existing rupee ledger working/backfilled.
- [x] **FD/RD fields and maturity calculations** (issue #33, no migration): details JSON stores principal (FD) or monthly installment (RD), annual rate, start/tenure/maturity date, compounding and payout frequencies; pure `domain/deposits.py` validates terms (Decimal half-up, ACT/365, calendar add_months) and computes maturity value, today's accrued/current value and invested amount (FD principal; RD paid installments), with RD annuity-style installment accrual, FD cumulative/simple/periodic payout rules, legacy manual fallback, merge PATCH + explicit-null clearing/return to manual (freezes today's effective values), server-authoritative create/update (divergent current 400), sold/archived handling (sold locks category, disposal on-date cost basis), read-time accrual in net worth/owner+custom views/snapshots/XIRR (active+archived)/JSON+CSV exports, reminder exemption for term deposits while legacy gets reminders, far-future calendar overflow validation, JSON/CSV import validation/recompute, MCP serializer/list ordering, shared Python-generated vectors consumed by Node, Add/Edit conditional fields with shared BigInt preview (periodic overflow cap) + category-switch retention + Asset detail summary panel/progress, 38 domain + 8 integration + 1 reminder + 10 Node tests and headless Chromium 73/73 checks (axe 0).
- [ ] **Bank account transaction tracking / cash ledger** (opening balance, transactions,
  reconciliation; current Bank/Cash assets are balances only).
- [x] **Real estate current rate per sq.ft.** (built without a migration in `assets.details` JSON): optional `area_sqft` + `rate_paise_per_sqft` (positive integer paise) make `current_value_paise = round_half_up(area × rate)` authoritative server-side on create/update; `current_value_paise` omitted/0 or exact match is accepted on both create/PATCH, divergent values and manual valuations are rejected while rate-driven, future `valuation_on` is rejected for rate-driven create/update (including switching from another category with a stored future date), and legacy assets without a rate keep manual current values/valuations. Real-estate `PATCH details` merges supplied keys with explicit `null` clearing (area-only edits preserve rate/cost fields; clearing rate returns to manual with history retained); category switches into real estate re-validate stored details (malformed rate fields reject) and recompute from stored details. Optional dated `rate_history` (`{on, rate_paise_per_sqft, note?}`) is validated/normalized (≤500 entries, unique non-future dates sorted by server, notes ≤200 chars, area ≤10,000,000 with ≤6 decimals, rate 1–1,000,000,000 paise, computed value ≤9e15 paise) and automatically seeded/upserted on create/rate/date change; same-date replaces and preserves notes, area/metadata edits preserve history, and the 500-entry cap rejects over-cap explicit payloads or automatic appends without partial writes (UI stops trimming). Rate/area/date changes append `asset_valuations` (`source="rate"`) and audit `asset.updated` + `asset.valued` for active **and archived** assets; sold rate-driven assets stay `current_value_paise = 0`, reject `details`/`current_value_paise`/`valuation_on` PATCH keys including explicit null (metadata-only edits allowed via API and SPA sold Edit form), and export/import preserves/requires 0. Asset PATCH uses PostgreSQL `SELECT ... FOR UPDATE` (compiled lock test only; no live PG). UI: Add/Edit rate input with read-only exact computed current value/live hint and explicit-null clearing; Asset detail shows area/current rate/rate valuation plus a Property rate panel (rate/date/note, live preview, validation/busy states, same-date note preservation, date reset after save, cap error) and newest-first Rate history; sold assets have metadata-only Edit with locked fields hidden/explained; legacy assets keep the manual valuation form and area-less properties show guidance. JSON/CSV export/import/templates carry rate/history details with sold/legacy compatibility (older backups with no rate fields preserve raw details/manual values; CSV rows stay strictly validated through the asset service). Covered by 33 domain unit tests + 19 integration tests + 10 `npm run test:realestate` Node tests and headless Chromium 60/60 checks at 1440/390px (axe 0). Follow-ups still open: automatic market-rate lookup/benchmarking, per-rate historical asset snapshots beyond the valuation rows appended on change, deleting/editing arbitrary older rate-history rows in the UI (the detail panel adds/corrects a dated entry; removal at cap requires API/import replacement).
- [ ] **Partial disposals (quantity-aware)**: `assets.quantity_total` / `quantity_unit`
  (planned schema), disposal quantity/proportional cost basis/realized gain, UI and ledger
  updates; keep current full-disposal path working; migration/backfill.
- [x] **Edit multi-owner split percentages** on existing assets (issue #37, no migration):
  validated `owner_allocations` on asset create/PATCH, asset CSV import and new
  `GET/PATCH /api/v1/assets/{id}/owners` (canonical household owners, positive whole-number
  integer percentages 1–100 totaling 100, max 100 rows, `{}` = explicit Unassigned; reject
  duplicates/unknown/cross-household/zero/negative/out-of-range/wrong totals; floats/strings/
  bools 422); single↔multi↔Unassigned conversions; existing active or inactive household owners accepted (UI restricts new rows to active); archived/
  sold metadata edit allowed while remaining excluded from active net worth; audit
  `asset.owners_updated` with before/after and actor/source; immediate net-worth/owner-filter/
  custom-view/list recalculation with historical snapshots untouched; JSON export/import
  preserves stored allocations; UI detail ownership summary + focused edit ownership editor
  with add/remove rows, live total feedback, client/server errors, keyboard/focus and 390px
  layout; review hardening adds no-op/combined audit tests, row lock, Unicode casefold +
  ambiguity detection, sold/business metadata-only coverage, explicit JSON bypass docs and CSV
  duplicate rule coverage; single-lot metal ownership-only audit normalization covered; tests
  and docs updated (13 new integration tests, 466 total after #64).
- [x] **Document attachments** for assets/loans/insurance (issue #38, migration `d2e8f4a1c6b9`): private PDF/JPEG/PNG/WebP/UTF-8 text files under `WT_UPLOADS_DIR/documents/` (UUID names, `0700`/`0600`) with metadata in `entity_documents` (household + exactly-one-entity/content-type/size CHECKs, FKs/indexes, unique filename), authenticated household-scoped list/upload/download/delete routes for `/assets/{id}`, `/loans/{id}` and `/insurance-policies/{id}` plus three-field `/documents/config`, content/magic/declared-MIME validation (plain-text controls/BOM/streaming rules), streamed private staging with per-file/aggregate batch caps (`WT_UPLOAD_MAX_DOCUMENTS_PER_ENTITY`, `WT_UPLOAD_MAX_DOCUMENT_BYTES`, `WT_UPLOAD_MAX_DOCUMENT_BATCH_BYTES`), sanitized attachment names and `Content-Disposition: attachment`/nosniff/no-store headers, preflight + multipart/request-body cap middleware, CSRF/cookie + bearer read/write scopes, audit events, parent-row locks (including policy delete and replace import), entity delete/replace-import file cleanup, JSON metadata export/import skip policy, uploads archive backup/restore + orphan cleanup coverage, reusable `DocumentsPanel` on Asset/Loan detail and Insurance policy sheet (cancellation, retry, focus restoration), migration/tests/docs.
- [x] **Per-member investment sub-ledgers** (issue #39, no migration): derived on read from
  `investment_transactions` + current validated `owner_allocations` via
  `GET /api/v1/assets/{id}/investment-ledger` (alias `/member-ledgers`, optional case-insensitive
  `?owner=`); historical flows scaled by current shares (same semantics as owner-filter
  net worth; ownership edits rescale on read while household/snapshots stay unchanged),
  deterministic largest-remainder penny allocation with capped redemptions/losses, cost basis
  apportioned by member cost, exact reconciliation for 100% splits, explicit Unassigned /
  inactive owner / archived / zero-history / legacy partial or over-100 states, member XIRR
  using scaled dated flows with `xirr_cash_flow_count`/`xirr_covered`, household totals and
  reconciliation block; AssetDetail **By family member** tabs/stats/read-only statement with
  keyboard arrow/Home/End semantics, loading/error/empty states and 1440/1280/1024/768/390
  responsive layout; JSON/CSV export formats unchanged (derived on read); unit/API/service and
  `npm run test:ledger` Node helper tests + headless Chromium axe/overflow checks.
- [ ] **Per-entry investment owner attribution** (remaining follow-up): historical member
  sub-ledgers apply the current split retrospectively because entries have no owner column or
  ownership history; per-entry attribution would need a schema migration and product rules.
- [ ] Expose investment ledger / member sub-ledger read endpoints via MCP tools/resources.
- [ ] Category-specific asset forms/valuations for any remaining categories after the above;
  update `OWNER_FILTER`/`CUSTOM_VIEWS`/`BUSINESS_LEDGER`/`INVESTMENT_LEDGER` docs as needed.
- [ ] If you add metric/quantity columns, keep money integer paise, use `Numeric` for rates/
  units, add Alembic migration tested on PostgreSQL + SQLite, and update exports/imports.

**Loan follow-ups:**

- [x] **Remove latest loan payment** (`DELETE /loans/{id}/payments/{payment_id}` + Payments
  table Remove action): latest payment only on active loans, recalculated balances/schedule,
  gold-loan replay, regular-loan prepayment rejection, audit `loan.payment_removed`; terms
  unlock after all payments are removed when no prepayment remains.
- [x] **Loan payment editing / prepayment reversal follow-ups**: edit or remove any recorded
  payment/prepayment on an active loan (`PATCH`/`DELETE /loans/{id}/payments/{payment_id}` +
  `/loans/{id}/prepayments/{payment_id}` aliases); deterministic history replay from base terms
  with per-prepayment recast snapshots and `split_explicit` persistence/backfill (migration
  `b6d1f4a9c8e2` backfills historical custom splits for non-gold no-prepayment loans and import
  infers old backups), shared 1200-month tenure cap, schema/EMI/tenure/balances/downstream allocations recalculated for recasts,
  partial/extra, bullet and gold simple-interest payments; explicit principal/interest splits
  persist across unrelated edits/deletes (PATCH override marks explicit; amount-only change
  clears marker), note ≤500/mode ≤40 validation, import base/snapshot sanity checks with
  fallback, legacy `has_legacy_prepayment` flag + 400 guard; audit
  `loan.payment_updated`/`loan.payment_removed`/`loan.prepayment_reversed`; Payments table
  Edit/Remove UI with confirmation, eligibility/locked controls, busy/error/notice states,
  focus restoration and gold-accurate copy; JSON export/import preserves snapshots/splits;
  API/service/migration/UI-smoke coverage and docs.

**Done when:** the listed categories have accurate tracking and valuation, partial disposals
work with correct cost basis, owner splits are safely editable (attachments remain planned), and
loan payment corrections/prepayment reversals are deterministic.

---

## 5. Automation, jobs & reminders

Daily metal-rate refresh, month-end auto snapshots, daily reminders/notifications, upcoming obligations, stale-valuation alerts and recurring monthly investments are built. Remaining jobs/settings:

- [x] **Month-end auto snapshots** (last day ~23:55 IST): compute net worth + lines, upsert
  auto snapshot, skip locked months; tested via the scheduler and history service.
- [x] **Reminder emails + in-app notifications**: daily `send_reminders` job at 08:00 IST
  records in-app notifications (surfaced by `GET /api/v1/notifications`, header bell and
  `/notifications` page) and an optional Resend-compatible `httpx` digest using
  `WT_EMAIL_FROM`/`WT_EMAIL_API_URL`/`WT_EMAIL_API_KEY`.
  - EMIs 3 days before due; insurance premiums and loan/gold-loan maturities 30/7/1 days
    before; monthly valuation reminders for active non-business assets plus stale-valuation
    alerts using `WT_STALE_VALUATION_DAYS`.
  - Deduplicated per entity/period in `activity_events` (`reminder.<kind>` + `after_json`
    `dedupe_key`, no migration); EMI catch-up for days 0–2 and overdue using the stable 3-day
    key; descriptive `reminders.run` audit summary; per-household row lock (`FOR UPDATE` on
    PostgreSQL) around detection/write/send/commit plus savepoint isolation; failed email
    deliveries retry on later runs without duplicate in-app notifications; notifications are
    reconciled/filtered when obligations resolve; system reminder events hidden from the normal
    activity feed; serialized/logged safely without keys or bodies (`SecretStr` API key);
    graceful skip (no HTTP) when unconfigured; tests mock `httpx` transport only.
- [x] **`GET /api/v1/upcoming`** and **Dashboard "Coming up"** section for upcoming EMIs,
  premiums and loan/gold-loan maturities (read-only, overdue included, default 60-day window;
  scheduled reminders/notifications are built above).
- [x] **Automatic recurring monthly investment** for NPS/EPF/stocks/MF (issue #25): daily
  09:00 IST `monthly_investments` scheduler job creates one current-month `investment` entry
  per active ledger asset with `monthly_investment_paise > 0` (note `"Monthly investment"`),
  idempotent per asset/business month (Asia/Kolkata) using the existing ledger row and an
  `activity_events` dedupe marker plus immutable creation fingerprint (no migration, so
  SQLite rowid reuse after deleting an auto row stays `manual`). Respects manual one-click
  entries and unrelated-note contributions remain extra; missed days within the month catch
  up dated on the run day, missed closed months are skipped (no backfill); note edits away
  from `"Monthly investment"` or removal of an auto entry skip the rest of that month while
  amount/date-only edits stay recorded/auto; removing a manual one-click entry returns to
  pending and the next run may auto-create; archived/sold/non-ledger/unset skipped;
  per-household PostgreSQL `FOR UPDATE` lock, per-asset savepoint isolation (SQLite explicit
  outer transaction), household commit-failure rollback with committed-only run counts,
  `asset.investment` system/scheduler audit. `GET /assets/{id}/investment` exposes
  `monthly_plan` (`status`, `source`, recorded details) and the Investment account UI shows
  Pending/Recorded/Auto-recorded/Paused/Skipped states while preserving the one-click
  confirmation flow. Details in `docs/INVESTMENT_LEDGER.md` §5.1.
- [x] **Gold-loan interest auto-calculation**: simple interest (actual days / 365) accrues on
  the outstanding principal, payments clear accrued interest first, and remaining total
  includes interest accrued to date. Closure amount input remains manual.
- [x] **Stale valuation tracking** (`WT_STALE_VALUATION_DAYS`, default 45, bounds 1–3650):
  active assets with a known `valuation_on` older than the threshold expose
  `valuation_age_days`/`valuation_stale` on asset list/detail responses and an amber
  "Valuation stale · N days old · Last valued on <date>" badge + actionable hint on Assets
  and Asset detail. Recording a valuation or correcting the current value refreshes the
  date; sold/archived and ledger-only business assets are excluded, investment accounts use
  their latest value-update date, and metals use the applied rate's fetched date in IST
  with metadata-only edits leaving staleness intact. Staleness is computed on read (no
  migration/DB flag column); the daily reminder job sends monthly stale-valuation
  notifications using the same rule. Persistent stale flags remain unimplemented.
- [x] Configurable GoodReturns city (`WT_METAL_GOODRETURNS_CITY`, default `chennai`;
  validated/normalised slug derives gold/silver URLs unless explicit
  `WT_METAL_GOODRETURNS_GOLD_URL`/`WT_METAL_GOODRETURNS_SILVER_URL` override them); source
  label reflects the city; docs/tests updated.
- [ ] Optional: configurable retail markup/duty calculator (`WT_METAL_MARKUP_PCT` not added)
  or other retail metal providers (`WT_METAL_PROVIDER` currently supports `goodreturns` and
  `spot`); document and add tests if added.
- [x] Document job/reminder/OAuth/email/reset/stale settings in `docs/CONFIGURATION.md`,
  `.env.example`, Compose pass-through and `LLD.md` §4/§11 (`WT_EMAIL_*`,
  `WT_PASSWORD_RESET_*`, `WT_OAUTH_*`, `WT_ACCESS_TOKEN_TTL_MIN`,
  `WT_REFRESH_TOKEN_TTL_DAYS`, `WT_PUBLIC_BASE_URL`, `WT_STALE_VALUATION_DAYS`,
  `WT_METAL_GOODRETURNS_CITY`, `WT_METAL_SCHEDULER_ENABLED` as the master switch for all
  APScheduler jobs: metal refresh, snapshots, reminders and monthly investments);
  `WT_METAL_RATE_BASE_URL`/`WT_METAL_RATE_API_KEY` remain reserved/unwired and production
  guardrails cover secrets.
- [x] Add `GET /upcoming` to the endpoint catalogue (`docs/LLD.md` §7.2 and
  `docs/API_AND_MCP.md`).
- [ ] Add the planned `get_upcoming_obligations` MCP tool (not implemented; see §6.2).

**Done when:** jobs are idempotent, tested without real network/email, and visible in the UI
(upcoming list, header bell/notifications page, monthly-plan state and triggers/alerts as
designed).

---

## 6. API/MCP hardening and planned tools

### 6.1 REST API hardening (planned in `docs/LLD.md` §7)

- [ ] Consistent error envelope: `{"error": {"code": "...", "message": "...", "details": {...},
  "request_id": "..."}}` with 400/401/403/404/409/422/429/500; include request id/logging.
- [ ] `Idempotency-Key` support on unsafe requests with storage table (planned
  `idempotency_keys`) and replay detection.
- [ ] Cursor pagination (`?limit=&cursor=` → `{"items": [...], "next_cursor": ...}`) and
  date/actor/search filters where useful; update UI clients/tests.
- [x] Agent token endpoints (`GET/POST /agent-tokens`, `DELETE /agent-tokens/{id}`) and
  scoped bearer authentication on domain REST endpoints (Settings → Agent access; built,
  no migration).
- [x] General API/agent request rate limiting on `/api/v1` and `/mcp/`: conservative
  configurable limit (default 600 requests / 60 s, max 10,000, `0` disables) always keyed
  pre-auth by normalized client IP (IPv4/IPv6) for all API/MCP paths, including dedicated
  login/reset/OAuth routes; valid agent/OAuth/static credentials also get a per-token bucket
  only after verification (arbitrary Authorization headers never create keys/bypass limits).
  Backed by the same shared Redis (server `TIME`, bounded Compose Redis) / bounded
  in-process store; dedicated login/reset/OAuth limits stay stricter. Agent bearer auth has
  scope enforcement and atomic last-used stamping; per-account lockout notifications remain
  planned.
- [x] OpenAPI-generated TypeScript contracts + CI sync check (issue #44, no migration):
  committed `apps/web/openapi.json` snapshot + `apps/web/src/generated/api.ts`
  (`swagger-typescript-api` 13.15.0 data contracts; `npm run generate:api` / `check:api` /
  `check:api:types`), pytest snapshot check, Node contract/alias tests, frontend CI
  generated-TS drift check + backend CI snapshot check; `api.ts` keeps runtime wrapper,
  explicit dict-returning OAuth types/UI unions only.
- [ ] Typed MCP output schemas + structured content/error contract for every tool, with
  `isError: true` actionable errors and audit events (`source=agent`, `actor=client_name`).

### 6.2 MCP tools/resources/prompts planned but NOT implemented

**Currently implemented MCP tools (13):**
`get_net_worth`, `list_assets`, `get_asset`, `list_loans`, `get_loan`, `list_transactions`,
`create_asset`, `record_valuation`, `dispose_asset`, `create_loan`, `record_loan_payment`,
`record_prepayment`, `close_loan`.
**Currently implemented resources:** `wealth://household/summary`,
`wealth://assets/{asset_id}`, `wealth://loans/{loan_id}`.

**Planned tools (documented in `docs/LLD.md` §8.1, not yet implemented):**

- [ ] `get_net_worth_history` — historical net-worth/snapshot series
- [ ] `get_upcoming_obligations` — upcoming EMIs/premiums/expiries (`GET /upcoming` and reminders are built; MCP tool not implemented)
- [ ] `list_insurance_policies` — list policies (read)
- [ ] `create_insurance_policy` — create policy (write)
- [ ] `record_premium_payment` — record premium payment (write)
- [ ] `update_monthly_income` — set/update monthly take-home income (write)

**Planned resources (not implemented):**

- [ ] `wealth://networth/history`
- [ ] `wealth://insurance/{policy_id}`
- [ ] `wealth://activity/recent`

**Planned prompts (none implemented):**

- [ ] `monthly_net_worth_review`
- [ ] `loan_payment_plan`
- [ ] `insurance_renewal_review`

**Feature-parity coverage gaps to add when implementing MCP hardening (not yet listed as
locked tool names — propose names in the PR/LLD):**

- [ ] Business capital-account ledger: read statement/summary and controlled add/edit/remove
  transactions (mirroring service validations and audit).
- [ ] Investment ledger (NPS/EPF/stocks/MF): read statement and controlled
  investment/redemption/value-update operations; maybe record the monthly plan contribution.
- [ ] Insurance/income/owners/custom views parity (read at minimum; writes where safe and
  scoped). Keep hard deletes/import/user-token management out of MCP unless explicitly
  designed.
- [x] OAuth token household binding replaces trusted `household_id` for OAuth MCP calls
  (mismatch rejected; cross-household assets/loans denied); static fallback retains legacy
  `household_id` compatibility. Remaining: keep `idempotency_key` on write tools and add
  scopes for planned tools.

**MCP acceptance criteria:** each new tool/resource has a typed schema, tests (success,
validation, scope/permission, cross-household denial, audit), appears in the LLD catalogue,
and does not trust client-provided household ids for OAuth calls (static fallback is legacy only).

### 6.3 Other endpoints/settings status

| Endpoint / item | Where documented | Status |
|---|---|---|
| `GET/POST /api/v1/agent-tokens`, `DELETE /api/v1/agent-tokens/{id}` | LLD §7.2 | built (hashed scoped bearer tokens; Settings → Agent access; existing `agent_tokens` table extended with `created_by_user_id` FK/index by `f4b1c9d2e7a3`, no new table) |
| `GET /api/v1/export`, `GET /api/v1/export/{module}.csv`, `POST /api/v1/import`, `GET /api/v1/import/{module}/template.csv`, `POST /api/v1/import/{module}.csv` | LLD §7.2 | built for assets/valuations/loans/loan_payments/insurance/premiums/income/owners (see Import/Export); Excel sheet importer and CSV import for business/investment transactions, snapshots and custom views planned |
| `GET /api/v1/upcoming` | LLD §7.2 | built (Dashboard "Coming up" consumes it; read-only, no email sending) |
| `GET /api/v1/notifications` + reminder job | LLD §7.2/§11 | built (in-app notifications + optional email digest; deduped in `activity_events`) |
| OAuth metadata/endpoints + consent UI + token list/revoke API | LLD §5.3/§8/§9 | built (see OAuth); Settings → Agent access lists/revokes grants incl. all per client and manages REST agent tokens |
| `WT_ACCESS_TOKEN_TTL_MIN`, `WT_REFRESH_TOKEN_TTL_DAYS`, `WT_PUBLIC_BASE_URL` | LLD §4 | built and enforced |
| `WT_STALE_VALUATION_DAYS` | CONFIGURATION, LLD §4/§6.12 | built (computed on read; no DB flag; daily reminder job creates in-app stale alerts) |
| `WT_EMAIL_FROM`/`_API_URL`/`_API_KEY`, `WT_MCP_READ_SCOPE`/`WT_MCP_WRITE_SCOPE` | `.env.example`, CONFIGURATION | built/enforced (reminder email SecretStr config + OAuth scopes) |
| `WT_METAL_RATE_BASE_URL`/`_API_KEY` | `.env.example`, CONFIGURATION | configured/reserved but not wired/enforced |
| Reminder emails, scheduled stale/valuation notifications | LLD §11 | built for reminders/in-app + optional email; persistent stale flags remain unimplemented (staleness computed on read) |

---

## 7. PWA, automated E2E, ops & release housekeeping

- [x] **PWA/offline shell support** (issue #45, no migration): `apps/web/public/manifest.webmanifest`
  (name/short_name/description/`start_url`/`scope` `./`/standalone/background+theme colors/icons),
  branded SVG + PNG icons (192/512 any, 512 maskable, 180 apple-touch, 32 favicon), `index.html`
  manifest/apple/meta links with Vite `%BASE_URL%` paths, and production-only service worker
  (`apps/web/public/sw.js` registered from `main.tsx` with `BASE_URL` scope and
  `updateViaCache: 'none'`; Vite dev stays uncontrolled). `npm run build` runs
  `apps/web/scripts/stamp-service-worker.mjs`, replacing `__WT_BUILD_VERSION__` in `dist/sw.js`
  with a 16-hex content hash of the built dist (including the SW template) so each changed build
  yields new SW bytes and `wealth-tracker-shell-<hash>`/`wealth-tracker-assets-<hash>` caches.
  Request URLs are canonicalized app-relative (subpath `BASE_URL` scope stripped, percent-decoded
  and dot-normalized, encoded separators/control chars rejected) before exclusions: `/api`,
  `/mcp`, `/oauth`, `/.well-known`, `/health`, docs/OpenAPI, `sw.js`, non-GET, `Range`,
  `Authorization`, cross-origin and outside-scope requests are never intercepted. Cacheability
  respects `Cache-Control: no-store`/`private` and comma-list `Vary: *`/`Cookie`/`Authorization`
  (`Set-Cookie` check is defense-in-depth only; backend headers authoritative). Precache caches
  validated shell HTML + extracted same-origin JS/CSS/icon/manifest + `offline.html` (skips HTML/
  non-allowlisted URLs) and prunes stale hashed assets in the new cache. Navigations are
  network-first and update only normalized root shell URL (`/index.html` -> `/`) for validated
  shell HTML (`#root` + module script), never offline/error/sensitive routes (`/login`,
  `/register`, `/forgot-password`, `/reset-password`, `/oauth/consent`); offline falls back to
  cached shell -> `offline.html` -> minimal no-store 503. Cache-first static handling is
  allowlisted to `/assets/*`, `/icons/*`, `/manifest.webmanifest` (network-first) and
  `/offline.html`; all other same-origin GETs stay network-only. First install uses
  `skipWaiting()` + activate cleanup/`clients.claim()`; updates precache new caches but wait for
  old clients to close before activation/deleting old caches. Backend (`main.register_spa_routes`)
  gives `Cache-Control: no-cache` to shell/offline/manifest/SW, `application/manifest+json`,
  SW `Service-Worker-Allowed: /`; API/MCP/auth/health and sensitive SPA routes are forced
  `no-store`, `/mcp` 307 redirects get security headers + `no-store`, and fallback never shadows
  `/api`/`/mcp`. Offline banner (`OfflineNotice`) + auth boot-error screen + `offline.html`.
  Tests: Python static/header/fallback/no-store/sensitive/route-order/MCP-redirect + sdist/public/
  scripts/stamp checks; Node SW policy tests (14); manual headless Chromium smoke (12 checks)
  recorded in `docs/VALIDATION.md`. Limitations: authenticated ledger data is never cached and
  writes need network; Lighthouse/real-device install validation remains open (browser E2E is
  now built in issue #46 below).
- [x] **Automated browser E2E in CI** (issue #46, no migration): `@playwright/test` devDependency +
  lockfile, `apps/web/playwright.config.ts` (`setup` registration, desktop `chromium` 1440x1000,
  `mobile-chromium` 390x844; `Asia/Kolkata`, one worker, CI retries 1, trace
  `retain-on-failure`, screenshot `only-on-failure`, video off, service workers blocked,
  external requests aborted, optional `PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH`), and
  `apps/web/e2e/` specs covering registration/login/wrong password/logout/forgot+reset
  validation/change password + new-password sign-in, real-estate assets (add/edit/property
  rate/net-worth/archive/restore/search/XIRR), loans (schedule/mark EMI paid/prepayment),
  insurance (create/mark premium paid/next due), business ledger (profit/reinvestment/
  withdrawal/member capital), investment account (contribution/value update/redemption/member
  sub-ledger/monthly plan), family member/owner filter/custom view/income/metal override,
  REST `/health`/`/docs`/OpenAPI/login/agent-token lifecycle (read scope + 403 + revoke), MCP
  Streamable HTTP initialize/tools/list/tools/call with temporary static token, keyboard
  skip-link/search-palette Escape, and 390px mobile bottom-nav/cards/dialogs/no-overflow.
  `apps/web/scripts/run-e2e.mjs` builds the SPA (or `WT_E2E_SKIP_BUILD=1`), starts uvicorn from a
  temp directory with `PYTHONPATH=src` (repo `.env` never loaded) on a free loopback port with
  temp SQLite DB/uploads, `WT_AUTO_CREATE_TABLES=true`, `WT_METAL_SCHEDULER_ENABLED=false`,
  blank email key, random test secrets/static MCP token and without live
  Postgres/GoodReturns/network/email, waits for `/health`, runs Playwright with inherited `WT_*`
  vars removed, tracks/kills child process trees on exit/signals and cleans up temp files;
  `npm run test:e2e` and `just e2e` wrap it. E2E TS is typechecked by `tsconfig.e2e.json` via
  `npm run typecheck`/CI; tests collect page errors, console errors and same-origin 5xx via a
  shared diagnostics wrapper for fixtures and fresh contexts; auth state and reports are
  gitignored and excluded from the sdist (packaging assertion). `.github/workflows/ci.yml`
  adds the `e2e` job (Python 3.12, Node 22, `uv sync --frozen --extra dev`, `npm ci`,
  `npm run build`, pinned actions, `npx playwright install --with-deps chromium`,
  `npm run test:e2e`, 20-minute timeout) and uploads `playwright-report`/`test-results` as
  `playwright-e2e-artifacts` on failure (`if: ${{ !cancelled() && failure() }}`). Validation:
  **14 passed** locally with system Chromium 159 (`npm run test:e2e` including build and
  skip-build variants; retry-safety verified with `--repeat-each=2`; sdist exclusion verified
  by building the sdist); see `docs/VALIDATION.md`. Limitations: no live
  PostgreSQL/GoodReturns/email, forgot/reset tests are client-side validation only, MCP OAuth
  consent UI flow remains covered by Python integration tests (E2E uses static token), mobile
  is emulated 390px not physical, Windows paths are handled but POSIX is the validated path,
  and CI browser install/GitHub Actions run was not executed in the sandbox.
- [ ] **Observability/ops**: structured logs with request id, readiness/DB health check,
  error tracking hook, alerts for failed backups/jobs, Docker image health/release workflow.
- [ ] **Deployment validation**: CI currently builds the Docker image; add a Compose smoke
  test (e.g. spin up app+db+Caddy or app+db with healthcheck) where feasible; verify
  restore-from-backup procedure; document PostgreSQL major-upgrade path.
- [x] **Docker Hub publishing setup** (issue #58/#80/#83): public Docker Hub repository
  `aravindmdy/wealth-tracker` created automatically on first publish; `DOCKERHUB_USERNAME`
  (repository variable or secret) and `DOCKERHUB_TOKEN` (repository secret) configured;
  workflow publishes `main` + `sha-*` from default branch and stable `X.Y.Z`/`X.Y`/`latest`
  (+ `sha-*`) on release tags (prereleases add only exact version + `sha-*`, never
  `latest`/`X.Y`), and syncs the repository description from `docs/DOCKERHUB.md` /
  `docs/DOCKERHUB_SHORT_DESCRIPTION.txt`. Remaining maintainer action: create annotated
  `v0.1.0` release tag and verify version tags/pull-count badges (pushes to `main` no longer
  move `latest`; it stays on the last default-branch image until the first stable release tag);
  live metadata sync/badge data are not verified in the development sandbox.
- [ ] **GitHub repository settings & release housekeeping** (maintainer action outside
  code): enable Dependabot alerts and security updates, optionally enable Code Scanning/
  GitHub Advanced Security and set repository variable `ENABLE_CODE_SCANNING=true`, verify
  private vulnerability reporting/security advisories and branch protection, topics/
  description, release tags + attach wheel/sdist, maybe README screenshots/demo.
- [ ] **Public hosting/staging** smoke once a target environment is chosen; review public
  dynamic client registration exposure and review Agent access grants before broad MCP exposure.
- [ ] Consider a lightweight UI/UX follow-up after E2E (component tests, visual regression)
  if the project grows.

---

## Locked decisions & constraints (keep these)

- **Money:** integer paise everywhere (`BigInteger`/JSON integers); never floats; use
  `Decimal`/`Numeric` for rates, percentages, weights, units; Indian rupee formatting.
- **Locale/domain:** built for Indian households — `Asia/Kolkata`, INR, NSE-style
  NPS/EPF/stocks/MF, gold/silver retail rates, business capital accounts.
- **Single source of truth:** REST API, UI and MCP are adapters over `services/` + `domain/`.
  Money math/rules belong in pure `domain/`; transactions + `activity_events` audit in
  services. No raw SQL with user input.
- **Tenant isolation:** REST household comes from authenticated user; never trust
  client-supplied `household_id` for REST. OAuth MCP calls are bound to the token household
  (mismatched `household_id` rejected; cross-household assets/loans denied); the static
  `WT_MCP_AUTH_TOKEN` fallback keeps legacy explicit `household_id` compatibility.
- **Passwords/transport:** passwords are sent once over HTTPS JSON and hashed server-side
  with Argon2id; **do not** add client-side password hashing. Keep production HTTPS/secure
  cookies/CSP guardrails fail-closed. Legacy short passwords must still be able to sign in;
  new/changed passwords follow the 12–128 char policy.
- **MCP auth:** OAuth 2.1 is the primary path (PKCE, scopes, consent, hashed/revocable
  household-bound tokens); static `WT_MCP_AUTH_TOKEN` is an optional shared legacy fallback
  (if set, production requires ≥32 chars; leave blank for OAuth-only or set
  `WT_MCP_ENABLED=false`). Production requires an explicit HTTPS `WT_PUBLIC_BASE_URL`.
  `/mcp` redirects 307 to `/mcp/`; clients should use the trailing slash. REST agent tokens
  (`wt_agent_`, hashed, scoped `wealth:read`/`wealth:write`, household-bound) are separate
  and authenticate domain `/api/v1` endpoints only; management is cookie + CSRF.
- **UI design system:** `docs/DESIGN_GUIDE.md` — clean blue Inter theme (white canvas,
  `#2F6FBD` primary, bordered cards, colour meanings, mobile-first). Do not add a UI
  kit/state library without agreement.
- **Data safety:** avoid hard deletes where history matters; use archive/restore/close/sale
  and explicit corrections; keep `activity_events`; never commit `.env`, databases,
  certificates, backups or secrets.
- **Deployment:** Compose stack is production-oriented (`WT_ENVIRONMENT=production` in app,
  Postgres, Caddy HTTPS); `docker-compose.development.yml` is local Postgres only. `.env` generated by
  `scripts/bootstrap.sh`; do not deploy example defaults. App runs as non-root in Docker.
- **Migrations:** Alembic only in production (`WT_AUTO_CREATE_TABLES=false`); new schema
  changes need a migration compatible with PostgreSQL and SQLite tests; don't edit applied
  revisions. Existing head: `f4b1c9d2e7a3`.
- **Quality gates:** `just check` = ruff + mypy (strict checks on domain) + pytest + SPA
  build/typecheck. Add tests for behavior/security changes; update docs (`LLD.md`,
  `CONFIGURATION.md`, feature docs, `VALIDATION.md`, `CHANGELOG.md`) when relevant.
- **Dependencies:** use `uv` (`uv.lock`) for Python and `npm` (`apps/web/package-lock.json`)
  for frontend; update locks with dependency changes.

---

## Gotchas discovered so far (save time)

- `WT_ENVIRONMENT=production` forces `Secure` cookies and HTTPS redirect: logging in over
  plain `http://<lan-ip>` fails by design. Compose serves HTTPS via Caddy; for LAN hostnames
  set `WT_TLS_INTERNAL=1` (internal CA) and trust `root.crt`.
- `WT_FORCE_HTTPS` can be blank in `.env`; a validator maps blank to `None` (production
  default true). `WT_SESSION_COOKIE_SAMESITE` is a `Literal["lax","strict","none"]`.
- Dev Vite proxies `/api` and `/mcp` with `changeOrigin`; backend allows localhost/127.0.0.1
  Vite origins in development plus `WT_ALLOWED_ORIGINS` (needed for custom dev origins).
  Non-browser clients without `Origin` rely on cookie+CSRF or MCP bearer.
- Rate limiting falls back to a bounded in-process single-worker store (LRU + per-key/global
  timestamp caps) when `WT_RATE_LIMIT_REDIS_URL` is blank. Configure it (Compose does by
  default unless explicitly blank) for multiple workers/instances; Redis Lua uses server
  `TIME` (worker clocks do not matter), startup pings the store, `/health` and rate-limited
  endpoints fail closed with HTTP 503 when it is unavailable. The local
  `docker-compose.development.yml` provides loopback-only Redis on `127.0.0.1:6379`.
- `main.py` registers the SPA fallback at import time only if a build exists
  (`WT_STATIC_DIR` > wheel `wealthtracker/static` > repo `apps/web/dist`).
- Hatch build hook (`hatch_build.py`) builds the SPA and bundles static + migrations into the
  wheel; `WT_SKIP_WEB_BUILD=1` is used by the Dockerfile after the web stage. Sdist uses an
  explicit include/exclude list (don't let `node_modules`/`dist` back in).
- mypy uses explicit per-module flags for `wealthtracker.domain.*` instead of `strict = true`
  in overrides (mypy 2.5 in this repo treats a meta `strict` override oddly and reports global
  strict errors). Keep `just typecheck` passing.
- Docker/Compose is unavailable in some dev sandboxes; validate YAML/scripts and rely on the
  CI Docker job or a real Docker host for end-to-end container checks.
- GitHub remote push may require maintainer access from outside the sandbox; repository URLs
  in `pyproject.toml`/badges assume `aravindmyd/networth-tracker` — update if renamed.
- PWA shell exists (`apps/web/public/`: manifest, `sw.js` template, `offline.html`, icons;
  `apps/web/scripts/stamp-service-worker.mjs` stamps the build hash into `dist/sw.js`). Service
  worker registers only in production builds (`import.meta.env.PROD`), so Vite dev/HMR stays
  uncontrolled. Never add authenticated API data to SW caches; SW canonicalizes app-relative paths
  and excludes `/api`, `/mcp`, `/oauth`, `/.well-known`, `/health`, docs/OpenAPI, `sw.js`,
  cross-origin/non-GET/range/auth requests and `no-store`/`private`/`Vary: *|Cookie|Authorization`
  responses (`Set-Cookie` check is defense-in-depth only). Static shell/offline/manifest/SW use
  `Cache-Control: no-cache` except sensitive SPA routes (`/login`, `/register`, `/forgot-password`,
  `/reset-password`, `/oauth/consent`) which stay forced `no-store`; API/MCP/auth/health too.
  Updates wait for old clients to close before activating/deleting old caches; first install takes
  over immediately.

---

## Definition of done for TODO items

- [ ] Behavior implemented with validation/error handling matching existing patterns.
- [ ] Tests added/updated (domain unit where pure math; integration for API/services/security;
      SQLite-compatible; no real network/email in tests).
- [ ] Migration added/reviewed if schema changes (PostgreSQL + SQLite).
- [ ] Docs updated (`docs/LLD.md`, feature/config/deployment docs, `.env.example`,
      `docs/VALIDATION.md`, `CHANGELOG.md`, `docs/README.md` index if new doc).
- [ ] `just check` passes; UI smoke/E2E for UI changes; packaging/Docker checks if deployment
      changed.
- [ ] Security impact reviewed (auth, scopes, tenant isolation, money math, production
      fail-closed defaults); no secrets or personal data committed.
