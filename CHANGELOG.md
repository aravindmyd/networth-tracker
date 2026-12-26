# Changelog

All notable changes to Wealth Tracker are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and versions use
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- **Jewellery inventory with live metal valuation (issue #64, migration `c4a7e2f1d9b3`)**: adds a new `jewellery` asset category inside Assets (with a Jewellery Assets filter pill, detail/form fields, owner allocations, archive/restore, audit, net worth, allocation chart class `gold` by default with existing `details.asset_class` override, and month-end/history snapshots). Details store `metal_type` (`gold`/`silver`/`platinum`), `quality` (gold `22K`/`24K`/`18K` default `22K`, silver `999`/`925`/`800`, platinum `950`/`999`/`900`), `weight_gms` (>0, net precious-metal weight excluding stones/other materials) with optional buy price (`invested_paise`), purchase date (`acquired_on`) and notes. Current value is server-computed as weight × today's per-gram rate for the metal/quality and is never manually editable; manual current-value PATCH and manual valuations are rejected. Missing rates (e.g. no platinum rate) return `current_value_available=false` + `valuation_message`, keep `current_value_paise=0`/no valuation date, are excluded from net worth/snapshots/owner-share totals (never falling back to buy price), and do not create misleading manual "valuation due" reminders; adding a rate revalues them. Metal domain now derives silver `800` (`silver999 × 800/999`) and platinum `950`/`900` (`platinum999 × purity/999`), adds a `metal_rates.platinum999_per_gram` column and Settings/API override field, and fetches an optional GoodReturns platinum page via `WT_METAL_GOODRETURNS_PLATINUM_URL` (derived from `WT_METAL_GOODRETURNS_CITY`, blank falls back; unavailable/unparseable platinum is tolerated while gold/silver refresh and leaves platinum explicitly unavailable; spot provider does not supply platinum). Asset images: new `asset_images` metadata table and authenticated household-scoped `GET/POST /api/v1/assets/{id}/images`, `GET /api/v1/assets/{id}/images/{image_id}/content`, `DELETE /api/v1/assets/{id}/images/{image_id}` endpoints; JPEG/PNG/WebP only (magic-byte validation, SVG rejected), max 5 images × 5 MiB each (`WT_UPLOAD_MAX_IMAGES_PER_ASSET`, `WT_UPLOAD_MAX_IMAGE_BYTES`), UUID filenames under `WT_UPLOADS_DIR` (default `data/uploads`), safe `Content-Type`/`X-Content-Type-Options: nosniff`/private no-store headers, path-traversal and tenant isolation guards, CSRF/cookie + bearer `wealth:read`/`wealth:write` support, audit events `asset.image_uploaded`/`asset.image_removed`, delete removes stored file, replace import removes old image files and orphan cleanup utility. Frontend adds conditional metal/quality fields, live value/gain preview and unavailable state, detail gallery with multi-upload progress/errors/limits/preview/delete, and Settings platinum override. JSON export includes image metadata (no binaries; imports validate and skip metadata with `skipped.asset_images`), CSV assets round-trip jewellery details, Docker Compose adds `wealthtracker_uploads` at `/data/uploads` with `WT_UPLOADS_DIR`, and `scripts/backup.sh`/`restore.sh` back up/restore uploads alongside Postgres. Docs/config updated (`METAL_RATES`, `CONFIGURATION`, `LLD`, `API_AND_MCP`, `IMPORT_EXPORT`, `DESIGN_GUIDE`, `DEPLOYMENT`, `SECURITY`, `.env.example`, `TODO`, `VALIDATION`). Migration chains from `b6d1f4a9c8e2` with batch table ops for SQLite; tests cover domain purities, APIs/validation/valuation/missing rates/net worth/snapshots/reminders, images validation/limits/tenant/CSRF/bearer/traversal/serve/delete/orphan cleanup, JSON/CSV export/import, provider parsing/tolerance, migration up/down/re-upgrade/data preservation and PostgreSQL/SQLite DDL compile. **Review hardening:** archive→restore always recomputes jewellery from the latest rate (including unavailable state when rates are missing); partial jewellery `details` PATCHes merge over existing values preserving metal/quality/asset_class (explicit `asset_class: null` clears overrides); `weight_gms` is stored as a canonical decimal string; owner/custom-view filtered lists carry `current_value_available`/`valuation_message` and aggregates exclude unavailable/negative values; manual metal-rate overrides reject blank/non-numeric/non-positive/over-2-decimal values with HTTP 400 and valuation guards non-positive rates; GoodReturns platinum parsing accepts only explicit 999-platinum-per-gram context and rejects ambiguous/950-only/per-10g/unlabeled-table pages while tolerating fetch exceptions; sold jewellery imports and metadata/details edits stay at value 0/no valuation date (never resurrected); uploads-restore rollback removes only newly moved entries and preserves untouched old files; disposal of jewellery without a buy price is rejected; upload POST bodies are capped at `max_images × max_image_bytes + 1 MiB` before multipart parsing, capacity/ownership preflight runs before reading the body, multipart files/fields are bounded, uploads lock the asset row with unique `(asset_id, sort_order)`, directories/files use `0700`/`0600`, and startup rejects a file-valued `WT_UPLOADS_DIR`; `GET /api/v1/uploads/config` exposes limits to the SPA; MCP asset serialization includes availability/discovery metadata and `create_asset` accepts `acquired_on`; backups briefly quiesce the app for a consistent DB+uploads snapshot and restores validate/stage/swap archives safely via `wealth-tracker uploads-restore` (plus `cleanup-uploads` CLI for orphans). Tests: **453 backend tests**.

- **Docker Hub publishing and pull-count/version badges (no migration, issue #58; follow-up to GHCR workflow #48)**: `.github/workflows/publish.yml` keeps the GHCR job independent and adds a least-privilege Docker Hub job publishing `aravindmyd/wealth-tracker` (`latest` on `main`; semver `X.Y.Z`/`X.Y` and `sha-*` tags on `v*`; OCI labels plus `org.opencontainers.image.version` manifest annotations; `linux/amd64`) using repository secrets `DOCKERHUB_USERNAME`/`DOCKERHUB_TOKEN` mapped only to a credential gate step and the login step via step-level env (no job-level credentials; no secrets in `if:` or logs). The gate writes an `enabled` output and a skip notice/summary; all login/metadata/push steps are guarded by `steps.gate.outputs.enabled == 'true'` and the job stays green when either secret is absent, so main builds and GHCR are unaffected. Both GHCR and Docker Hub metadata steps set `flavor: latest=false` so `latest` comes only from explicit default-branch raw tags and `v*` tags never retag `latest`; publish runs use `cancel-in-progress: false` and 30-minute job timeouts. `docker-compose.yml` now pulls `aravindmyd/wealth-tracker` from Docker Hub by default via `WT_IMAGE` + `WT_VERSION` (`WT_IMAGE=ghcr.io/aravindmyd/networth-tracker` preserves GHCR; `docker-compose.build.yml` still builds `wealth-tracker:local` from source, required on arm64 while images are `linux/amd64` only). The Docker Hub default is pullable only after maintainer repository/secrets setup and the first publish; until then use GHCR or source builds (the installer falls back to GHCR then source and logs/updates `WT_IMAGE` only if the GHCR fallback succeeds). `install.sh` writes `WT_IMAGE`/`WT_VERSION` defaults into new `.env` files; `.env.example`, `scripts/bootstrap.sh`, `Justfile` comment and deployment/configuration/architecture docs updated with availability/platform caveats and `WT_VERSION=0.1.0` format. README adds `docker pull aravindmyd/wealth-tracker:latest` (after first publish), a Docker Hub repository link, dynamic pull-count/version badges (no popularity claims) and maintainer setup steps (create public repo, push-scoped token, add secrets). Tests parse workflow/Compose YAML (tags/flavor/secret gating), check defaults, installer fallbacks, shell syntax, docs caveats and unit-test installer `.env` helpers; live publishing/secrets/pull-count data remain unverified until the maintainer creates the repository and adds the secrets.

- **Loan payment editing and prepayment reversal (issue #29, migration `b6d1f4a9c8e2`)**: extends payment correction beyond the latest payment on an active loan. New `PATCH /api/v1/loans/{loan_id}/payments/{payment_id}` (and `/prepayments/{payment_id}` alias) edits date, amount, note (≤500), mode (≤40) and permitted parts/fees, while existing `DELETE` now removes any earlier/later payment or reverses a regular-loan prepayment; both require the normal CSRF session or a `wealth:write` bearer agent token. Migration adds `loans.base_tenure_months`/`base_emi_paise` (original base terms, set at creation and refreshed by zero-payment term edits; existing rows backfilled best-effort), nullable `loan_payments.recast_snapshot` JSON none-as-null capturing each regular prepayment's pre-recast EMI/tenure/balances/remaining schedule, and `loan_payments.split_explicit` Boolean default false (manual split marker; model server defaults aligned, downgrade uses batch table ops for SQLite portability). The migration also backfills historical explicit splits for non-gold, no-prepayment loans by replaying auto-split rules and marking rows whose stored principal/interest differ from the auto split (auto rows stay auto, bullet/opening-paid rows handled, prepayment loans skipped, gold ignored, invalid legacy splits marked explicit and surfaced as conflicts on later replay); older JSON backups missing `split_explicit` use equivalent inference on import (prepayment-loan missing regular markers are conservatively marked explicit). Explicit principal/interest splits are validated (sum equals amount, principal ≤ outstanding) and persisted so unrelated edits/deletes preserve them when valid; PATCH split overrides mark explicit, amount-only edits clear the marker and auto-derive a fresh split. `PATCH /loans/{id}` now returns the presented `LoanOut` (consistent `has_legacy_prepayment`), loan create/update/import share a 1200-month tenure cap, and quick Mark EMI paid still clamps after earlier overpayments instead of enforcing the explicit-split outstanding check. Edits/removals validate active status, positive amounts, date ordering/future (gold also pledge start), split constraints, prepayment mode and no over-outstanding prepayment (rejecting conflicting explicit splits instead of silently discarding them); regular history replays deterministically from base terms through auto exact/partial/extra EMI splits, explicit splits, and reduce-tenure/reduce-EMI recasts (refreshing downstream allocations, snapshots, schedule, tenure and balances), bullet prepayments replay principal, and gold payments replay simple interest through the corrected date. Legacy non-gold prepayments lacking a snapshot return HTTP 400 `DomainError` and are surfaced via `LoanOut.has_legacy_prepayment`; latest regular removal keeps the old baseline fallback. Import validates base tenure/EMI and recast snapshot structure/version/schedule lines (rejecting corrupt payloads), falls back for older backups missing base fields, and `_base_regular_state` falls back to current tenure when schedule rows exist. CSV export/import format is unchanged; re-importing exported `loan_payments` CSV supplies splits for every regular row, so those rows import as explicit (documented; leave split columns blank for auto replay). Audit actions `loan.payment_updated`, `loan.payment_removed` and `loan.prepayment_reversed`; `PaymentOut` exposes `split_explicit`. Loan detail Payments table exposes Edit and Remove on every active-loan row (closed/legacy eligibility notes and disabled controls with tooltips covering prepayment and non-latest regular cases), with a focus-managed edit panel (date/amount/recast mode/payment mode/note maxLength, busy/cancel/error states), prepayment-aware remove confirmation (gold copy mentions accrued interest/balance rather than recast), success notices and focus restoration to edited row trigger or removal notice; JSON export/import preserves base terms, recast snapshots and explicit splits. Tests cover service/API edit/delete, earlier payments, partial/extra, explicit split persistence/validation/conflicts and historical migration/import inference, opening-paid loans, shared tenure cap boundary, Mark EMI paid overpayment clamp, note/fee edits and 422 length limits, reduce-tenure/EMI recasts, full prepayment reversal, bullet, gold replay, direct bearer scope + audit actor/source, CSRF/tenant isolation, legacy flag/guards + PATCH consistency, import validation/fallbacks, migration upgrade/batch downgrade/data preservation/historical split backfill replay/PostgreSQL+SQLite DDL compile, and export/import round-trip (416 backend tests).
- **PWA/offline shell support (no migration, issue #45)**: added `apps/web/public/manifest.webmanifest` (name, short_name, description, relative `start_url`/`scope`, standalone display, background/theme colors, 192/512/maskable icons) with branded SVG + PNG icons (192/512 any, 512 maskable, 180 apple-touch, 32 favicon) and manifest/apple/meta link tags in `index.html` using Vite `%BASE_URL%` paths. Added a production-only, plain-JS service worker (`apps/web/public/sw.js`, registered from `main.tsx` with `BASE_URL` scope and `updateViaCache: 'none'`; Vite dev/HMR stays uncontrolled). `npm run build` runs `apps/web/scripts/stamp-service-worker.mjs`, replacing `__WT_BUILD_VERSION__` in `dist/sw.js` with a 16-hex content hash of the built dist (including the SW template), so every changed build produces new worker bytes and versioned `wealth-tracker-shell-<hash>`/`wealth-tracker-assets-<hash>` caches (no manual version bump). Requests are canonicalized to app-relative paths (subpath `BASE_URL` scope stripped, percent-decoded/dot-normalized, encoded separators and control characters rejected) before exclusions: `/api`, `/mcp`, `/oauth`, `/.well-known`, `/health`, OpenAPI/docs, `sw.js`, non-GET, `Range`, `Authorization`, cross-origin and outside-scope requests are never intercepted. Install precaches only validated shell HTML + extracted same-origin JS/CSS/icon/manifest URLs plus `offline.html` (skipping HTML/non-allowlisted URLs) and prunes stale hashed assets in the new version cache. Response caching respects `Cache-Control: no-store`/`private` and comma-separated `Vary` tokens `*`/`Cookie`/`Authorization` (`Set-Cookie` is checked only as defense-in-depth; browsers hide it from SW `Response.headers` and backend `no-store` remains authoritative). Navigations are network-first and update only normalized root shell URL (`/index.html` maps to `/`) for actual shell HTML (`#root` + module script), never `offline.html`, error/non-shell HTML or sensitive routes (`/login`, `/register`, `/forgot-password`, `/reset-password`, `/oauth/consent`); offline falls back to cached shell -> `offline.html` -> minimal no-store 503. Cache-first static handling is allowlisted to `/assets/*`, `/icons/*`, `/manifest.webmanifest` (network-first) and `/offline.html`; all other same-origin GETs stay network-only. First install uses `skipWaiting()` + activate cleanup/`clients.claim()`; updates precache new versioned caches but wait for old clients to close before activation/deleting old `wealth-tracker-*` caches. Added global offline banner (`OfflineNotice`, driven by browser offline/online and API reachability) and a standalone `offline.html` fallback. Backend static serving (`main.register_spa_routes`) sends `Cache-Control: no-cache` for `index.html`/`offline.html`/`manifest.webmanifest`/`sw.js`, `application/manifest+json` for the manifest and `Service-Worker-Allowed: /` for the SW, while `/api`, `/mcp`, `/oauth`, `/.well-known/oauth-*`, `/health` and sensitive SPA routes (`/login`, `/register`, `/forgot-password`, `/reset-password`, `/oauth/consent`) stay forced `no-store`; `/mcp` 307 redirects now receive common security headers + `no-store`, and the SPA fallback never shadows `/api`/`/mcp`. Added Python static/header/sensitive-route/route-order/MCP-redirect/sdist tests, Node SW policy tests (`npm run test:sw` uses `node --test` on Node 22.12+ and is wired into `just ui-test`/CI), wheel/sdist checks for all icons and the stamped SW, and headless Chromium smoke validation. Limitation: offline mode covers only the shell/static UI/notice; no authenticated data or write queue, and automated browser E2E in CI/Lighthouse remain planned.

- **Agent access UI + REST agent tokens (no migration)**: Settings → Agent access now lists
the MCP endpoint and REST base, groups OAuth grants by registered client with token kind,
scopes, created/last-used/expires/revoked status and per-token or per-client revocation
(including pending authorization-code invalidation and `oauth.client_tokens_revoked` audit),
and manages household-bound REST agent tokens (`GET/POST /api/v1/agent-tokens`,
`DELETE /api/v1/agent-tokens/{id}`) with validated/deduped `wealth:read`/`wealth:write`
scopes (least-privilege read default), one-time plaintext reveal, SHA-256-only storage and
soft revoke. Domain `/api/v1` endpoints accept `Authorization: Bearer wt_agent_...` with
CSRF-exempt bearer auth (Origin still enforced), authoritative token household, atomic
`last_used_at` updates only after auth + scope pass, 401 `invalid_request`/`invalid_token`,
403 `insufficient_scope` and `source=agent` audit with the token name as actor; cookie-only
auth/OAuth/agent-token management and import/export endpoints reject bearer headers, and
MCP `/mcp/` continues to accept OAuth 2.1/static tokens only. Tests cover lifecycle,
scopes, tenant isolation, CSRF/bearer behavior, audit attribution and OAuth revoke-all.
- **Password reset / forgot password with email delivery** (migration `9f4c2a7b1e5d` adds `password_reset_tokens` with a unique SHA-256 `token_hash`, user/household foreign keys, `expires_at`, `used_at`, `revoked_at`, `created_at`): public `POST /api/v1/auth/password-reset/request` accepts an email and always returns the same generic status/body for known, unknown and inactive accounts; unknown/inactive requests create nothing, while deliverable active requests commit a pending 256-bit single-use hashed token + audit event before responding and send the email/update audit status in an async `BackgroundTasks` job (no provider wait on the request path; a crash may leave the audit `pending`; response timing is not claimed to be perfectly equalized). Requests are rate-limited per IP+email. Request links target `/reset-password?token=…` on `WT_PUBLIC_BASE_URL` (mandatory https in production), with a **loopback-only** development fallback (`localhost`, `127.0.0.1`, `::1` with valid port; arbitrary/malformed Host headers are rejected). If `WT_EMAIL_API_KEY` is blank or no trusted origin exists, no token is created and the `auth.password_reset_requested` audit event records `email_status: skipped`/`email_detail`; audit rows store no actor email, token, recipient or body. `POST /api/v1/auth/password-reset/confirm` validates expiry/single-use under a row lock, enforces the existing 12–128 character policy/strength checks, updates the Argon2id hash, marks the token used, revokes every active session for the user, all unrevoked OAuth/MCP access and refresh tokens, pending OAuth authorization codes, and other unused reset tokens; it clears auth cookies, returns a generic invalid/expired error for unknown/used/expired tokens, and is rate-limited per IP. Normal change-password also revokes OAuth/MCP tokens and pending codes. Expired/used/revoked reset tokens are purged opportunistically. Both reset endpoints are CSRF-token exempt like login/register but still Origin-checked; validation 422 responses strip `input`/`ctx` so passwords/tokens are never echoed on any endpoint. SPA adds a "Forgot password?" link on Login, `/forgot-password` (email form, generic success state, loading/error, safe `next` preservation) and `/reset-password` (new password + confirmation with policy guidance, invalid/expired state, success link back to sign in); the reset page captures the token in state and strips it from the URL/history via `history.replaceState`, and `/reset-password` responses use `Referrer-Policy: no-referrer`. Audit actions `auth.password_reset_requested`/`auth.password_reset_completed`. Tests use mocked email transports/senders only; includes migration upgrade/downgrade and PostgreSQL/SQLite DDL compile checks.
- **Recurring monthly investments for NPS/EPF/stocks/mutual funds**: daily `monthly_investments` APScheduler job at 09:00 IST automates the existing `monthly_investment_paise` plan for active ledger assets (fixed contribution dated the run day, note `"Monthly investment"`, full ledger replay/sync). Idempotent per asset/month in Asia/Kolkata: respects existing manual one-click entries and prior auto-run `activity_events` markers, catches up within the current month, skips fully missed closed months (no backfill), resumes next month, and skips archived/sold/non-ledger/unset assets. Exact edit semantics: amount/date-only edits to an auto entry stay recorded/auto with no duplicate; editing its note away from `"Monthly investment"` or removing an auto entry leaves that month `skipped` (not recreated until next month); editing a manual entry's note away from `"Monthly investment"` or removing it returns the month to `pending` so the next run can auto-create it. Auto entries audit `asset.investment` with `source="system"`, `actor="scheduler"` and structured `after_json` dedupe keys plus an immutable creation fingerprint (SQLite rowid reuse after deletion stays `manual`). Households use a `FOR UPDATE` lock on PostgreSQL with per-asset savepoints, SQLite-safe outer transaction before savepoints, household commit-failure rollback, and committed-only run summary counts. `GET /api/v1/assets/{id}/investment` adds a derived `monthly_plan` object (`amount_paise`, `month`, `status` unset/inactive/pending/recorded/skipped, `source` auto/manual, recorded transaction/amount/date); the Investment account UI shows Pending/Recorded/Auto-recorded/Paused/Skipped state, gates the confirmation box to pending active plans, and preserves the existing one-click **Invest ₹X for <Month>** flow. **No database migration**; no network/email side effects.
- **Reminder emails + in-app notifications**: daily `send_reminders` scheduler job at 08:00 IST records per-period-deduplicated reminders as `activity_events` (no migration) for loan EMIs (3 days before, with catch-up on days 0–2 and once when overdue using a stable 3-day key), insurance premiums and loan/gold-loan maturities 30/7/1 days before, monthly valuation reminders for active non-business assets, and stale-valuation alerts using `WT_STALE_VALUATION_DAYS`. Notifications are exposed via authenticated, household-scoped `GET /api/v1/notifications` (reconciled against current state so resolved obligations are hidden) and surfaced in a header bell popover plus a responsive `/notifications` page (empty/loading/error states); system reminder rows are excluded from the normal `/activity` feed. Optional Resend-compatible `httpx` email digests use a `SecretStr` `WT_EMAIL_API_KEY` (masked in repr/model_dump/logs), `WT_EMAIL_FROM`/`WT_EMAIL_API_URL` with startup validation, timeout handling, graceful skip when unconfigured, and retry of failed deliveries on later runs without duplicate in-app notifications. Per-household `SELECT ... FOR UPDATE` locking, savepoint-based subsystem failure isolation, descriptive `reminders.run` audits, and mocked-transport tests only (no live email delivery).
- **CSV import for history and reference modules**: extends the existing CSV template/preview/commit flow and Settings UI to `owners`, `valuations`, `loan_payments` and `premiums` (eight modules total). Templates follow export column names and integer-paise/ISO-date conventions; history rows resolve a unique active parent in the current household via `asset_name`, `loan_name` or `policy_name` and reject unknown, cross-household, inactive or ambiguous duplicate names with row/column errors. `owners` appends new family members (active true/false) and rejects duplicate names including inactive owners. Valuations always append history but update the asset's current value/date only when at least as new as the stored valuation (same-date last write wins); business/investment-ledger and sold/archived assets are rejected. Loan payments/prepayments and premiums reject future dates (`<= business today`), require non-decreasing dates per parent, reject regular-loan prepayments above outstanding principal (gold-loan prepayments are capped at principal + accrued interest), and support `reduce_emi` recast via CSV; premiums require active policies and historical/backdated rows do not advance `next_due_on`. All rows run through existing services inside the rolled-back preview or single atomic commit, with one `import.completed` audit event on commit and no per-row audit writes. Includes comprehensive API/service tests for templates, validation, ordering, rollback, duplicates, prepayments, CSRF/tenant isolation and limits; no database migration.
- **OAuth 2.1 for MCP with scopes, consent and household binding** (migration
  `3c9f2a7b1d4e` adds `oauth_clients`, `oauth_auth_codes`, `oauth_tokens`):
  Protected Resource Metadata at `/.well-known/oauth-protected-resource` (plus `/mcp` path
  aliases) and authorization-server metadata at `/.well-known/oauth-authorization-server`
  (and `/.well-known/openid-configuration`); dynamic public client registration at
  `POST /oauth/register` with strict redirect URI validation; authorization-code flow at
  `GET /oauth/authorize` with mandatory PKCE S256, a signed-in consent screen at
  `/oauth/consent` backed by CSRF-protected `/api/v1/oauth/consent`, single-use hashed
  codes, token exchange + refresh rotation at `POST /oauth/token`, and family revocation via
  `POST /oauth/revoke`, `GET /api/v1/oauth/tokens`, and `DELETE /api/v1/oauth/tokens/{id}`.
  Access and refresh tokens are opaque random values stored only as SHA-256 hashes with
  configurable TTLs (`WT_ACCESS_TOKEN_TTL_MIN=30`, `WT_REFRESH_TOKEN_TTL_DAYS=30`), canonical
  `/mcp/` audience and user/household binding. MCP accepts OAuth access tokens alongside the
  interim static `WT_MCP_AUTH_TOKEN` fallback (`WT_MCP_ENABLED=false` disables all); 401
  `WWW-Authenticate` includes `resource_metadata` and `scope`, `403` reports
  `insufficient_scope`, `tools/list` is filtered by `wealth:read`/`wealth:write`, and OAuth
  tool calls ignore/reject mismatched `household_id` and deny cross-household assets/loans.
  Added `WT_PUBLIC_BASE_URL` for canonical metadata/audience behind proxies. Tests cover
  PKCE/redirects/code reuse/expiry, token hashing/TTLs, refresh rotation/reuse, revocation,
  scopes, challenges, cross-household denial, static fallback, migration upgrade/downgrade.

- **OAuth 2.1 review hardening**: production allows OAuth-only MCP when `WT_PUBLIC_BASE_URL`
  is an explicit canonical https origin (Host-header poisoning guard; `WT_MCP_AUTH_TOKEN` is
  an optional static fallback that must be >=32 chars when set); dynamic registration/token/
  consent/revoke endpoints enforce per-IP rate limits (`WT_OAUTH_*`) and 64 KiB body caps
  (`WT_OAUTH_MAX_BODY_BYTES`), reject duplicate query/form/JSON parameters and opportunistically
  purge expired codes/tokens. Authorization-code replay and refresh rotation revoke token
  families/previous access tokens; consent UI submits validated details fields; logged-out
  `/oauth/authorize` completes via safe `next` login/register navigation (open-redirect
  hardening) and `/oauth/consent` is a real SPA route. MCP auth defaults fail closed (unknown
  tools require write, minor non-ASCII bearer header handling), resource calls enforce scopes
  for read/write/other-household tokens, and MCP write services propagate `source=agent` plus
  OAuth client actor into activity audit markers. Installer/bootstrap/Compose generate/pass
  `WT_PUBLIC_BASE_URL` and OAuth settings; installer-created `.env` now includes it.
- **Loan payment correction**: remove the most recently recorded payment from an active loan via the Payments table on loan detail (confirmation panel) or `DELETE /api/v1/loans/{loan_id}/payments/{payment_id}`. Balances are recalculated from the remaining payment history so accidental EMIs/partial payments can be undone, including when they settled the loan; schedules are preserved, regular-loan prepayments are rejected (they recast the schedule and cannot be safely reversed), gold-loan payments replay accrued interest, and removals write a `loan.payment_removed` audit event. Removing all payments (when no prepayment remains) unlocks term editing again.
- **Upcoming obligations API and Dashboard "Coming up"**: authenticated `GET /api/v1/upcoming?days=60` (1–365 days, household timezone) returns a typed, date-sorted list of unpaid active loan EMIs (including overdue), active insurance premiums at `next_due_on` and active loan/gold-loan maturities; the Dashboard adds a responsive grouped Coming up card with links, INR amounts and loading/empty/error states. Scheduled reminder emails/notifications are covered by the reminder entry above; the planned MCP tool remains unimplemented.
- **Stale valuation tracking**: `WT_STALE_VALUATION_DAYS` (default 45; 1–3650) adds
  `valuation_age_days` and `valuation_stale` to asset list/detail API responses for active
  assets whose known `valuation_on` is older than the threshold, with an amber
  "Valuation stale · N days old · Last valued on <date>" badge and actionable hint on Assets
  and Asset detail. Recording a valuation or editing the current value refreshes the
  valuation date; sold/archived assets and ledger-only business assets never flag,
  investment accounts use their latest value-update date, and metal revaluations use the
  applied rate's fetched date in IST while metadata-only edits preserve staleness.
  Staleness is computed on read with no schema migration or DB flag; the daily reminder job
  creates in-app stale-valuation alerts using the same rule. Asset/investment defaults and
  future-date checks now use the shared `Asia/Kolkata` business date (`tzdata` made explicit).
- **CSV import for main modules**: Settings → Import & export and REST endpoints for `assets`, `loans`, `insurance` and `income` — downloadable fully quoted headers-only templates (`GET /api/v1/import/{module}/template.csv`), rollback-only dry-run preview reporting counts plus row/column errors and warnings, and atomic commit (`POST /api/v1/import/{module}.csv?dry_run=false`) with strict UTF-8/BOM/header/CSV parsing, owner validation, existing `WT_IMPORT_MAX_BYTES` body cap, 5,000-row limit, documented duplicate behavior (append vs income upsert) and an `import.completed` audit event. Existing JSON import/export and CSV exports are unchanged.
- **Settings → Sessions**: list current, active, revoked and expired sessions with created/expiry timestamps (IST), IP and user-agent, mark the current device, and revoke other active sessions after inline confirmation with busy/success/error feedback.
- **Settings section navigator**: compact in-page anchor chips for every Settings section with consistent ids (`#household`, `#owners`, `#views`, `#income`, `#metal-rates`, `#import-export`, `#sessions`, `#change-password`, `#agent`), preserving existing deep links on desktop and mobile.
- **Settings UX polish**: Settings sections sit in consistent bordered cards with a single-row sticky section navigator on desktop (horizontally scrollable chip row on mobile), active-section highlighting, accessible contrast and properly offset deep links. Import/export actions use a clear primary/secondary hierarchy and a styled accessible file picker (no native browser input) with mobile wrapping and focus restoration; CSV import is laid out as two steps (module/template, then upload/preview/import) with tightened copy. Disabled `.btn`/`.btn-quiet`/`.btn-outline`/`.btn-danger` controls use the neutral disabled style.
- **Import & export**: Settings section and REST endpoints for full versioned JSON household backup/restore (`GET /api/v1/export`, `POST /api/v1/import` with additive merge or confirmed atomic replace) and per-module CSV exports (`GET /api/v1/export/{module}.csv`). Excludes auth/session/agent secrets, guards CSV formula injection, validates before writing, records `import.completed`, and documents formats/merge vs replace in `docs/IMPORT_EXPORT.md`.
- **Gold-loan interest accrual**: payments clear simple interest accrued on the outstanding
  principal for the days since the last payment (actual/365) before reducing principal;
  remaining total includes interest accrued to date, and lower principal is used thereafter.
- **Automatic month-end snapshots**: a scheduler job at 23:55 IST on the last day of each
  month saves an automatic snapshot for every household (locked months are skipped).
- **High-level asset classes** for allocation charts: Business, Equity, Real Estate, Debt
  (EPF, NPS, FD, RD), Gold & Silver, Cash and Other, with a per-asset override and new FD/RD
  asset categories.
- **FD & RD asset categories** for fixed and recurring deposits.
- **Portfolio XIRR** on the Dashboard and Assets summary cards: a money-weighted XIRR built
  from the combined dated cash flows of all assets with purchase/opening dates or
  contribution history, with coverage counts for excluded assets.
- **Opening-date guidance for XIRR**: acquisition/first-contribution dates are required for
  new investment assets, and XIRR is hidden until at least 30 days of dated history exists
  to avoid absurd one-day annualised returns (important for EPF/NPS balances accumulated
  over years). Adding an EPF/NPS balance with today’s date starts “tracking from today”;
  monthly contributions and value updates build XIRR from that point.
- **Gold & silver purchase lots**: record each monthly/coin/jewellery purchase with date,
  grams and amount paid. Total grams, invested cost, current metal value and XIRR update from
  the lots; lots can be added or removed from the asset page.
- **One-line home-lab installer**: `install.sh` checks Docker, prompts for defaults or custom
  settings (install dir, domain, ports, timezone, MCP), generates secrets, writes `.env`
  (mode 600), pulls or builds the image, starts the stack and prints the URL, MCP token and
  management commands.
- **Published Docker image**: `.github/workflows/publish.yml` builds and pushes
  `ghcr.io/aravindmyd/networth-tracker` (`latest`, version tags and commit SHA) to GHCR.
- **Simpler home-lab Compose**: `docker-compose.yml` uses the published image, Postgres and a
  Caddy reverse-proxy command (HTTPS on `8443` by default, no bind mount or Caddyfile needed);
  `docker-compose.build.yml` adds a local build override; `docker-compose.development.yml`
  replaces the old development compose file.
- **README & docs refresh**: screenshots, feature list, three quick-start options (installer,
  manual Compose, existing proxy/custom domain), and a standalone
  [`docs/MCP_SERVER.md`](docs/MCP_SERVER.md). Home-lab guide and configuration reference
  updated for the new defaults.

### Fixed

- **Full UI/UX responsive & accessibility pass (issue #26)**: ran the built SPA with seeded representative data in headless Chromium across 1440/1280/1024/768/390px and fixed issues found: contrast tokens deepened for WCAG AA (primary/muted/positive/negative while keeping the blue Inter theme), mobile gold-lot table overflow, keyboard-focusable labelled scroll regions for wide tables, empty table-header labels, missing `<main>` landmarks on auth/NotFound/OAuth pages, shared modal stack so only the top dialog handles Escape/Tab (Cmd/Ctrl+K is ignored while a modal/action menu is open), focus trapping/restoration in dialogs and the search palette, keyboard navigation for action/account menus with Tab/Shift+Tab moving to the next/previous tabbable after closing, skip-to-content + route-change focus and scroll reset, conditional error/success focus only when a busy submit drops focus to `<body>` (live roles still announce status), one-time agent-token autofocus, mobile More → Search, 16px mobile inputs/owner/search fields and 40px+ primary touch targets, sentence-case actions/headings/labels, combobox/listbox search palette semantics with `aria-activedescendant` and active-option scrolling, robust readable session hint (CSRF sync, 401/logout cleanup, protected-route recovery) with no public-page `/auth/me` 401 noise, and sign-out focus on the login heading. Existing Settings, Agent Access, Import/Export, insurance grid and mobile card layouts preserved.
- **Net-worth chart axis and interactive tooltips (issue #26)**: `NetWorthChart` on Dashboard and History now shows compact INR Y-axis tick labels with aligned hairline gridlines and a responsive left margin. The scale deduplicates labels by widening the tick step inside the padded data range (with a safe single-tick fallback for huge/non-finite/near-MAX inputs) so narrow ₹1 ranges and the 10k compact-unit boundary stay meaningful instead of collapsing/distorting, and negative/zero/single-value ranges are handled. Snapshot markers are selected by nearest-x pointer/touch hit testing (no overlapping hit circles even with 20+ points), keyboard users get one roving tab stop with Arrow/Home/End navigation, points have `aria-label` without a duplicate native `<title>`, and hover/focus/touch shows a `role="tooltip"` with formatted month + full amount that respects Escape dismissal and stays above the sticky header without blocking pointer events. Reduced-motion safe; verified in headless Chromium at desktop/390px (including 24-snapshot dense History) and adds `apps/web/tests/chart.test.mjs` (`npm run test:chart`, 12 tests).
- **Asset allocation donut interaction (issue #60)**: Dashboard's `DonutChart` is now interactive. Hovering or focusing a slice highlights it (dimmed neighbours, wider active stroke) with a distinct focus-visible double ring (primary-dark outer + white gap), and shows a rich tooltip with category label, full INR amount, share percentage and a grouped action such as `View assets in Other →` (Gold & Silver, Cash and Other map honestly to the Assets Other filter). Tooltips use a fixed portal inside `<main>`, clamp inside the viewport, flip below near the sticky header using the measured header bottom, choose the roomier side if both sides are blocked, stay above the header via z-index and are never clipped by cards or the viewport. Keyboard users get one roving tab stop with Arrow/Home/End navigation, concise slice labels plus `aria-describedby` instructions (no duplicated tooltip description), Escape dismissal without moving focus, hover-preview that restores keyboard focus on pointer leave unless dismissed, and synthetic/assistive-tech click activation (detail `0`/zero coords). Mouse and Enter/Space open `/assets?category=...`; touch first tap selects/reveals, a second tap on the same slice opens it, centre or any outside tap clears the tooltip and stale double-tap state, and `pointercancel` resets pending touch state. The legend rows also drive the same slice highlight/tooltip on hover/focus while preserving click navigation, get 40px mobile rows, and share canonical formatted percentages with the tooltip. Data changes reset interaction in a layout effect by slice identity (restoring roving focus if the chart had focus and truncating stale refs). Includes pure helpers in `apps/web/src/donutChart.ts` and `apps/web/src/donutInteraction.ts` with 23 Node tests (`npm run test:donut`, wired into `just ui-test` and CI) covering geometry/hit-testing/placement/fallback plus first/second tap (including A→B→B focus movement inside the chart), outside dismissal, pointercancel, Escape/hover-vs-focus, keyboard roving, synthetic activation after touch state and default action-label resolution; only Dashboard consumes `DonutChart`. Verified in headless Chromium at 1440px and 390px touch (35/35 main + 14/14 edge checks: focus ring, hover/focus/keyboard/Escape, synthetic click (including immediately after touch), outside/outside-touch, double-tap and A→B→B touch switching, pointercancel, legend proxy, grouped Other mapping, larger mobile donut/tiny-slice measurement, long labels, axe 0 violations, 0 console/page errors); see `docs/VALIDATION.md`.
- **Loan GET deadlock**: loan list/detail responses now compute live gold-loan accrual
  without mutating ORM rows, so concurrent Dashboard requests no longer autoflush competing
  `UPDATE loans` statements (which could deadlock on PostgreSQL). Write paths still persist
  the refreshed balances.
- **Real-estate XIRR hidden by legacy valuation date**: older assets whose `valuation_on`
  defaulted to `acquired_on` now treat the latest value as of today when the valuation date
  is missing or too close to acquisition, so XIRR appears once a valid acquired date exists.

### Changed

- **Sign-in UX copy**: login, register and change-password guidance explains the 12–128 character policy; the login page notes that older shorter passwords still work and guides weak ones to Settings → Change password; HTTP 429 rate-limit errors include the `Retry-After` wait time.
- **Dashboard** compares Net Worth, Total Assets, Total Liabilities and Total Invested with
  the previous month-end snapshot, and groups asset allocation by high-level asset class.
- **Assets** now shows Gain/Loss in rupees and XIRR instead of a misleading gain percentage;
  the Assets table also shows each asset's high-level class.
- **Loans** shows Remaining Total as the headline figure with Outstanding Principal below it;
  gold-loan payment dialogs explain interest-first allocation. The loans table now includes a
  **Last Payment / Closed** column (last payment date for active loans, closing date for
  closed loans), with equivalent dates on mobile cards.
- **UI refresh**: white canvas, `#387ED1` primary, Inter typography, bordered cards and a
  responsive 220px sidebar / 56px header shell with mobile bottom navigation.
- **Dashboard, Assets, Loans and Insurance** redesigned with summary cards, filter pills,
  searchable tables, mobile cards and kebab action menus.
- **Loans**: the row action is now a **Record Payment** dropdown with Mark as Paid, Record
  Partial Payment, Add Payment with Date and View Payment History.
- **Businesses**: dedicated `/businesses` list and `/businesses/:id` workspace with Overview,
  Transactions, Profit History and Members tabs.
- Partial loan payments now split principal and interest in proportion to the amount paid;
  payment/premium activity summaries format amounts as rupees.

### Security

- **Dependency and supply-chain scanning**: weekly Dependabot updates for Python (`uv`),
  npm (`apps/web`), Docker and GitHub Actions with `chore(deps)` commit prefixes; a new
  `.github/workflows/security.yml` runs `pip-audit` against exported `uv.lock` dependencies
  and `npm audit --audit-level=high` for the SPA, builds the Docker image without pushing,
  generates an SPDX SBOM, and scans runtime OS/library packages with Trivy (`HIGH,CRITICAL`,
  `ignore-unfixed`, `limit-severities-for-sarif` so SARIF/gating ignore lower severities).
  SARIF is stored as a `trivy-sarif` artifact whenever Trivy produces it, alongside the
  `sbom-spdx` artifact; GitHub Code Scanning ingestion is opt-in via repository variable
  `ENABLE_CODE_SCANNING=true` (currently disabled; requires Code Scanning/GitHub Advanced
  Security enabled for the private repo; `actions: read` + `security-events: write` are
  granted on the container job for when it is enabled). Actions are pinned to verified
  commit SHAs with version comments. GitHub Actions runs on `main` at `fe9cc1c` completed
  successfully: [CI run 51946338422](https://github.com/aravindmyd/networth-tracker/actions/runs/51946338422),
  [Security run 51946338459](https://github.com/aravindmyd/networth-tracker/actions/runs/51946338459)
  and [Publish Docker image run 51946338370](https://github.com/aravindmyd/networth-tracker/actions/runs/51946338370).
  The Security run's gated Trivy step passed with zero HIGH/CRITICAL findings at the gated
  severity; known lower-severity MEDIUM/LOW findings (`pip 25.0.1`, `rsa 0.9.10` in the
  bundled `uv` binary) remain below the gate and are not included in gated SARIF. Code
  Scanning upload is opt-in via repository variable `ENABLE_CODE_SCANNING=true` and remains
  disabled (the private repository does not have Code Scanning/GitHub Advanced Security
  enabled), so no Code Scanning alerts are uploaded; Dependabot alerts and security updates
  also need enabling in the repository's GitHub settings. Documented in
  [`docs/SECURITY.md`](docs/SECURITY.md) and [`docs/DEVELOPMENT.md`](docs/DEVELOPMENT.md).

## [0.1.0] - 2026-12-25

First public-ready milestone: a self-hostable household net-worth ledger with REST API, MCP
server, and Docker Compose deployment.

### Added

- **Household net worth**: dashboard, asset/loan/insurance/income tracking, owners and
  per-owner shares, global household/member/custom-view filter, monthly snapshots and
  activity history.
- **Assets**: categories incl. real estate, gold/silver by weight + purity, bank/cash split,
  valuations, archive/restore, edit, sale recording, owner allocations, type filters and
  dashboard drill-down.
- **Loans**: EMI schedule generation, payment recording, prepayments (reduce tenure or EMI),
  closing, edit terms before first payment, progress, quick "Mark EMI paid", loan type/owner
  filters, and gold loans with pledge/maturity dates and interest rate.
- **Business capital-account ledger**: investments, profit split (reinvested/taken out),
  capital withdrawals, per-member capital accounts, XIRR/simple return, statements with
  filters, edit/remove entries.
- **Investment accounts** for NPS, EPF, stocks and mutual funds: contributions, redemptions
  with proportional cost basis, value updates, returns/XIRR, and an optional monthly
  investment plan with one-click contributions.
- **Insurance & income**: policies per owner with premium payments; monthly take-home income
  per family member.
- **Metal rates**: GoodReturns Chennai retail rates (24K/22K/18K gold, silver 999) refreshed
  daily at 10:00 IST, optional spot provider, manual override, automatic revaluation.
- **REST API** under `/api/v1` with OpenAPI docs, validation, audit events and household
  isolation.
- **MCP server** at `/mcp/` (Streamable HTTP, official Python SDK v2) with read/write tools
  and resources for trusted AI assistants, behind an interim bearer-token gate.
- **CLI & packaging**: `wealth-tracker serve|migrate`; wheel/sdist bundle the built SPA and
  migrations; multi-stage Docker image runs as non-root with healthcheck and entrypoint
  migrations.
- **Home-lab deployment**: `docker-compose.yml` (app + PostgreSQL + Caddy HTTPS), Caddyfiles for
  automatic and internal-CA TLS, `scripts/bootstrap.sh`, `scripts/backup.sh`,
  `scripts/restore.sh`.
- **Documentation & community**: README, architecture, deployment, configuration,
  development, API/MCP, security, validation, contributing, code of conduct, changelog,
  GitHub Actions CI, issue/PR templates.

### Security

- Explicit Argon2id parameters, password policy (12–128 chars, common/name/email checks) for
  new/changed passwords, rehash on login, dummy-hash timing equalisation, `SecretStr` auth
  payloads.
- Login failed-attempt throttling with `Retry-After`.
- Session cookies `HttpOnly`/`SameSite=Lax`/`Secure` in production; logout clears with
  matching attributes; password change revokes other sessions; change-password UI.
- CSRF constant-time comparison + Origin validation on unsafe API requests.
- Security middleware: HTTPS redirect, HSTS, strict CSP in production, security headers,
  `Cache-Control: no-store`.
- Production startup guardrails for `WT_SECRET_KEY`, `WT_AUTO_CREATE_TABLES` and
  `WT_MCP_AUTH_TOKEN`; production fails closed.
- Interim MCP bearer-token gate with disable switch and dev-only unauthenticated fallback.

### Known limitations (as of 0.1.0; see Unreleased above for features added since)

- MCP OAuth 2.1, user invites/multiple logins, password reset, session-management UI and
  TOTP 2FA are planned.
- Partial disposals, units/NAV tracking for stocks/MF, RD/FD fields, real-estate per-sq.ft.
  rates, import/export, automated month-end snapshots, reminder emails, PWA offline support
  and browser E2E in CI are not implemented yet. See [`docs/LLD.md`](docs/LLD.md) roadmap.
