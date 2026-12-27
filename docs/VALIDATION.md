# Validation Guide

How to build, run and verify each milestone. Keep this file updated as features land.

## Automated checks

```sh
just check       # ruff + mypy + pytest + OpenAPI/type sync + SPA tests/build
just lint        # ruff check .
just typecheck   # mypy src
just test        # pytest -q  → currently 776 passed
just test-cov    # coverage report
just package     # wheel + sdist (bundles SPA + migrations)
just ui-check-api  # Node-only: generated API types match committed openapi.json
just ui-generate-api  # regenerate OpenAPI snapshot + generated TypeScript from FastAPI
just e2e         # Playwright browser E2E against built single-port app (temp SQLite)
```

Current combined baseline (verified 2026-12-27 after issues #64/#70/#37/#35/#39/#71/#33/#46/#31/#38/#44/#83/#30/#76 plus #80/#88/#89/#91/#92/#103/#104/#105/#107 and review fixes): **776 passed** (`pytest -q`), `ruff check
src tests` clean, `mypy src` clean (83 source files), `uv lock --check` clean, OpenAPI snapshot/generated TypeScript checks clean, `npm run typecheck` clean (app + E2E TS), `npm run build`
clean (only the existing chunk-size advisory), `git diff --check` clean, `npm run
test:navigation` passes (4 Node tests), `npm run test:sw` passes (14 Node tests), `npm run
test:chart` passes (12 Node tests), `npm run test:donut` passes (23 Node tests),
`npm run test:realestate` passes (10 Node tests), `npm run test:classes` passes (9 Node tests),
`npm run test:ledger` passes (6 Node tests), `npm run test:summary` passes (11 Node tests),
`npm run test:deposits` passes (10 Node tests), `npm run test:api` passes (5 Node tests),
`npm run test:invite` passes (7 Node tests), `npm run test:fullbackup` passes (5 Node tests) —
**116 Node tests total** — and `npm run check:api` passes. The Playwright suite defines
**18 browser E2E specs** and passed **18/18 locally** with system Chromium 159.0.8154.58 on
Alpine Linux (`PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH=/usr/bin/chromium`,
`WT_E2E_SKIP_BUILD=1 npm --prefix apps/web run test:e2e`; 16 main specs including #30
invite-flow/mobile + 2 #76 full-backup specs), and remains configured for CI's `e2e` job. Reminder
email tests use mocked `httpx` transports only; no real network or email delivery is attempted
in tests. Shared rate-limit tests use in-memory `fakeredis[lua]` with a faked Redis server
`TIME` clock only: no live Redis server is started or contacted. Integration tests run against SQLite; the
per-household `SELECT ... FOR UPDATE` concurrency guarantee is verified by compiled PostgreSQL
SQL and dedupe reruns, not by a multi-worker PostgreSQL race test. Latest migration head is
`f4b1c9d2e7a3` (16 revisions; 27 application tables; issue #30 adds household_invites and `agent_tokens.created_by_user_id`; issues #44, #76, #80, #83, #88, #89, #91, #92, #103, #104, #105 and #107 add no migration). See the validation sections below for exact
feature checks run.

The feature sections below are **historical branch checkpoints** recorded on the branch that
added each feature; they were based on different baselines, so their test counts are not
cumulative or contradictory. The current combined baseline is **776 passed** (plus 4
navigation, 14 SW, 12 chart, 23 donut, 10 real-estate, 9 asset-class, 6 member-ledger,
11 asset-summary, 10 deposit, 5 API-contract, 7 invite and 5 full-backup Node tests = 116
Node tests; 18 Playwright browser E2E specs, all 18 passed locally with system Chromium
159.0.8154.58).

### Generated OpenAPI TypeScript contracts validation (2026-12-27, issue #44, no migration)

Actual local results after adding the committed FastAPI OpenAPI snapshot, generated
TypeScript contracts, sync checks and contract tests (no backend application/schema/migration
changes; Alembic head remains `d2e8f4a1c6b9`, 15 revisions; generator devDependency and
lockfile updated):

- **Approach/tooling:** added `swagger-typescript-api` 13.15.0 as an `apps/web` devDependency
  (`^13.15.0`; lockfile updated; `npm ci` installs cleanly with 0 vulnerabilities). It runs
  programmatically with `generateClient: false`, `generateRouteTypes: false`,
  `enumStyle: 'union'`, `sortTypes: true`, emits data contracts only, and has no
  `peerDependencies`; it pins `typescript` `^6.0.3` as a regular nested dependency used for
  generation, while the app keeps TypeScript `~7.1.2` and Node engine `>=22.12`.
  `openapi-typescript` 7.13.0 was installed/tested first but fails at CLI startup under
  TypeScript 7.1.2 (`ts.factory` is undefined); it was removed before committing.
- **Artifacts/scripts:** root `scripts/export_openapi.py` (imports `wealthtracker.main:app`
  in an isolated temp cwd with `WT_*` removed and bytecode disabled; canonical
  `indent=2`/`sort_keys=True` JSON; reads `newline=""` and writes `newline="\n"` so CRLF
  drift fails; `--check` mode) writes/checks `apps/web/openapi.json` (286,470 bytes);
  `apps/web/scripts/generate-api.mjs` selects `WT_PYTHON`/`.venv/bin/python`/`python3`,
  runs the exporter for `--write`/`--check`, supports optional `--schema`/`--output` for
  temp-copy checks, then generates/checks `apps/web/src/generated/api.ts` (45,906 bytes;
  auto-generated header only, no `@ts-nocheck`/`eslint-disable`). New npm scripts:
  `generate:api`, `check:api`, `check:api:types`, `test:api`; `Justfile` recipes
  `ui-generate-api`/`ui-check-api`; `pyproject.toml` sdist includes `/apps/web/openapi.json`.
  `apps/web/src/api.ts` keeps runtime helpers unchanged in behavior and aliases generated
  interfaces (`RequiredFields`/`ReplaceField`/`OptionalField` plus nested aliases); review
  fixes restored required policy category / optional enum policy update aliases without
  null (per prior contract) and narrowed `details`/`collateral` dictionaries to
  `Record<string, unknown>`. `apps/web/tests/types/apiContract.ts` (included by `tsconfig.json`)
  is a compile-time guard that rejects missing/arbitrary/null policy enums and asserts
  dictionary values are not `any`; only the three dict-returning OAuth response shapes and
  UI-only unions/filters remain explicit.
- **Determinism and drift checks:** two consecutive `generate:api` runs produced
  byte-identical `openapi.json` and `src/generated/api.ts` (same SHA-256 before/after:
  `26b5225735ba886aac15bc8243a3d65381a3a5a107d52253e6b565596dcd2c4e` and
  `49307e36fc03e1fb27343f86b654f2ea445b41bc14c74ca41c9554b12e70acda`). `npm run check:api`
  and `npm run check:api:types` both exited 0 on clean files. Automated failure-mode tests
  (all passing) cover temp generated-TS drift (`apps/web/tests/apiClient.test.mjs`: clean
  temp copy exit 0, appended drift exit nonzero), mutated temp snapshot schema (generator
  exits nonzero with stale TS), isolated snapshot check under custom ambient
  `WT_APP_NAME`/cwd `.env` (exit 0), stale/CRLF snapshot copies (exit nonzero), and a
  copied temp backend with an extra route (exit nonzero). `check:api`/`check:api:types`
  also fail on direct stale-file edits and restore to the exact hashes via regeneration.
- **Backend checks:** `.venv/bin/ruff check src tests` and `ruff check .` clean;
  `.venv/bin/mypy src` clean (81 source files); `.venv/bin/pytest -q` — **671 passed**
  (668 baseline + 3 snapshot/isolation/failure-mode tests in
  `tests/unit/test_openapi_schema.py`);
  `uv lock --check` clean; `alembic heads` = `d2e8f4a1c6b9 (head)`, 15 revisions unchanged;
  `git diff --check` clean.
- **Frontend checks (sandbox: Node v26.15.1, npm 12.2.3):** `npm ci` (129 packages,
  0 vulnerabilities); `npm run check:api` clean; `npm run typecheck` clean (app + E2E TS +
  `tests/types/apiContract.ts` compile guards); `npm run build` clean (only existing >500 kB
  chunk-size advisory, SW stamped `3d784935f92d665b`); all Node suites passed: navigation 4,
  SW 14, chart 12, donut 23, real-estate 10, asset-class 9, ledger 6, summary 11, deposits 10,
  API contract 5 (`npm run test:api`) = **104 Node tests**.
- **Not rerun/limitations:** Playwright browser E2E and browser UI smoke were not rerun in
  this branch (generated types are type-only/erased; `api.ts` runtime request behavior is
  unchanged apart from type annotations/`satisfies` expressions). Wrapper path/method strings
  are not compile-time validated against OpenAPI operations, and the dict-returning OAuth
  token/consent-details responses are not in `components.schemas` so their interfaces remain
  explicit. CI workflows were updated but not executed in this sandbox.
### Household invites and member roles validation (2026-12-27, issue #30, migration `f4b1c9d2e7a3`; review fixes included)

Actual results after implementing family member invites, multiple logins per household,
owner/member authorization, member administration and review hardening:

- **Migration/schema:** new single head `f4b1c9d2e7a3` (down_revision `d2e8f4a1c6b9`, 16
  revisions total) adds `household_invites` (27 application tables) with household/inviter/
  accepted-user FKs, normalized email, role CHECK `ck_household_invites_role` (`owner`/
  `member`), unique SHA-256 `token_hash`, indexed `expires_at`/`household_id`/`email`/
  `invited_by_user_id`/`accepted_user_id`, accepted/revoked timestamps and server-default
  `created_at`; the same revision adds nullable indexed `agent_tokens.created_by_user_id` FK
  to `users`, backfilling existing rows to the household's first active owner where
  available (households without an active owner keep legacy NULL creators). Batch-table
  downgrade removes the agent-token column/FK/index and the invite table cleanly.
  `tests/integration/test_family_invites_migration.py` verifies fresh upgrade/downgrade/
  re-upgrade, existing household/user/token preservation and active-owner backfill (including
  an inactive owner and no-owner household NULL legacy case), required columns/indexes/FKs/
  check constraints, role CHECK and duplicate-token rejection, PostgreSQL/SQLite model DDL
  compilation (including `agent_tokens.created_by_user_id`, `TIMESTAMP WITH TIME ZONE`, unique
  index), PostgreSQL offline SQL upgrade/downgrade compilation and `SELECT ... FOR UPDATE`
  lock compilation. Existing migration tests were chained to the new head.
  `.venv/bin/alembic heads` reports one head `f4b1c9d2e7a3`; `Base.metadata.tables` has 27
  tables.
- **Backend implementation:** `services/invites.py` (SHA-256-only single-use invite tokens,
  expiring hashed tokens, household-row `FOR UPDATE` lock before duplicate checks, uniform
  409 detail for pending-invite/existing-account conflicts across households, one-time
  `accept_path`/`accept_url` using the **URL fragment** `/accept-invite#token=…` so tokens
  never reach request lines/proxy logs/Referer, optional `services/email.py` delivery with
  sent/skipped/failed audit status and no token/password in logs/audit, conditional
  pending-only revoke UPDATE returning the row id so accept/revoke cannot both commit, public
  accept under `SELECT ... FOR UPDATE` creating the active invited user and marking the
  invite accepted atomically with normal auto-login cookies/CSRF, generic invalid/expired/
  revoked/used 400 and duplicate-account 409 handling), `services/accounts.py` (shared
  session creation, household-user listing, household-row + user-row locked role/active
  mutations, last-active-owner protection, self-deactivation rejection (400), deactivation
  revoking sessions + OAuth grants/codes + pending password-reset tokens + creator-owned REST
  agent tokens, demotion revoking creator-owned tokens, revoke-sessions also revoking pending
  reset tokens and returning `password_reset_tokens_revoked`; normal password change also
  revokes pending reset tokens), `services/agent_tokens.py` (records `created_by_user_id` with
  creator row lock; bearer auth rejects tokens whose recorded creator is inactive or no
  longer an owner; legacy NULL creators remain valid), `services/password_reset.py` (request
  locks the user row by email before active check/token issue; confirm locks user -> token
  under `FOR UPDATE`, rechecks active/used/revoked/expiry before consuming; stale-token
  purge stays before locks), `api/routes/auth.py`/`oauth.py`
  (login + OAuth consent/auth-code exchange/refresh lock the user row before credential
  issuance), `api/deps.py` `get_current_owner`/`require_owner`, owner-only enforcement on
  household PATCH, owners create/update, views writes, metal override/refresh, agent-token
  management, JSON/CSV export/import and users/invites while keeping members on shared
  financial routes/self-service/templates/read endpoints and bearer tokens on domain routes,
  owner-email audit actors for household/owner/view/metal refresh/override and user/invite
  admin actions, no household audit for scheduled/global metal refresh, JSON export redaction
  of exact household login-email activity actors only (token/agent names containing `@` and
  other households' emails preserved), new CSRF exemption + `no-store`/`no-referrer` handling for
  `/accept-invite`, rate-limit limiters/settings (`WT_INVITE_*`), audit events without
  secrets.
- **Frontend implementation:** Settings → Members & access owner section (invite form with
  role, one-time link card with copy/dismiss, household users with role/active/last-login,
  accessible inline confirmations for role change/deactivate/reactivate/revoke sessions,
  pending invites + revoke; member read-only note and no admin controls in Family members/
  Custom views/Metal rates/Import & export/Agent access; AuthContext refreshes after
  self-demotion so owner-only UI disappears immediately), public `/accept-invite#token=…`
  page (prefers fragment token, falls back to legacy `?token=` for pre-fix unmerged links,
  scrubs both from URL/history, name/password/confirm validation, loading/error/409/invalid
  states, auto-login redirect, no-referrer/no-store), Login/Register copy and service worker
  sensitive-path update, `inviteEmailSummary` distinguishes `not_configured` from
  `no_public_base_url`; pure helpers tested by `npm run test:invite` (7 Node tests). `npm --prefix apps/web run typecheck` and
  `build` pass (only the existing chunk-size advisory); all 11 Node suites pass (111 tests total,
  including 5 API-contract and 7 invite tests).
- **Backend tests:** `tests/integration/test_family_members.py` (15 tests) covers invite
  creation/fragment link/hash/audit/log hygiene, email sent/failed/skipped states, accept
  auto-login and single-use/policy/409-race handling, admin role/last-owner/deactivation
  OAuth+session+reset-token+agent-token revocation/reactivate/revoke-sessions/tenant 404s,
  member 403 admin matrix vs financial creation, bearer domain access vs cookie-only admin
  401, CSRF/Origin/accept rate limits, `/accept-invite` no-referrer/no-store, owner-email
  audit actors for household/owner/view/metal actions and global-refresh no-audit, pending
  reset token invalidation after deactivate/reactivate/revoke-sessions/change-password,
  creator tracking/revocation/rejection on demote/deactivate plus legacy NULL token
  compatibility, self-deactivation rejection/self-demotion role change, exact-household-email
  JSON export redaction preserving `ops@nightly` token/agent names/non-email actors/other
  household emails, and PostgreSQL compile checks for household/user/email `FOR UPDATE` locks
  and conditional invite revoke plus OAuth code/refresh revocation behavior.
  `tests/integration/test_password_reset.py` adds a focused user-row lock spy/SQL-compile/
  inactive-recheck regression for request and confirm; `tests/unit/test_config.py` adds invite
  settings defaults/bounds/env coverage. Combined `pytest -q` result after rebasing onto origin/main (#44/#80/#83): **699 passed**; `ruff
  check src tests` clean; `mypy src` clean (82 source files); `uv lock --check` clean;
  `git diff --check` clean.
- **Browser E2E:** added `apps/web/e2e/members.spec.ts` (2 specs: owner invite → copied
  fragment link → fresh-context accept auto-login → member read-only Settings/ledger access
  → owner deactivation invalidates session → pending invite revoke; and 390px members section
  no horizontal overflow); `apps/web/e2e/auth.spec.ts` also validates legacy query-token accept
  page fallback with client-side mismatch validation. `npm run typecheck` (including
  `tsconfig.e2e.json`) passes; the
  #30 branch checkpoint reported 16 specs and the browser run was not executed due to
  absent Chromium; on the final combined branch (after #76 rebase) the full 18-spec suite
  including both invite specs passed **18/18 locally** with system Chromium 159.0.8154.58,
  and CI `e2e` also runs the full suite when Chromium is installed.
- **Concurrency/limitations:** no live PostgreSQL server or SMTP/Resend provider was used
  locally (the final combined branch’s Playwright 18/18 run used system Chromium 159.0.8154.58). PostgreSQL row-lock guarantees (`household` lock for owner-set
  mutations/invite creation, `user` lock for login/OAuth issuance/revocation, conditional
  invite revoke/used-code/refresh updates) are verified by compiled PostgreSQL SQL and
  behavior tests; SQLite ignores `FOR UPDATE` and serializes writes at the database level, so
  no multi-worker PostgreSQL race test was executed. Password-reset request/confirm lock the
  user row (`user -> token` order) with inactive recheck; docs now state default uvicorn
  access logs include query strings (reset links use `?token=`) while invite fragments never
  reach the server; export redaction matches only exact household login emails. Existing users joined via invites do
  not automatically add a financial `owners` row (family-member labels remain separately
  managed); `household_invites` rows are retained for audit/status rather than purged; legacy
  REST agent tokens with NULL creator continue to work (documented compatibility).

### Full household backup/restore UI validation (2026-12-27, issue #76 + review hardening round 3, rebased onto main, no branch migration)

Actual local results after adding portable full household backup/restore ZIP with images and
documents, the third review hardening round, and rebasing onto main (#30 household invites/roles
+migration, #44 OpenAPI TS contracts, #80 Docker Hub namespace, #83 Docker Hub metadata/tag
scheme, #88/#103 forwarded-allow-ips, #89/#107 access-log redaction, #91/#104 global streaming
body-size limit, #92/#105 upload body-cap path bypass) (this branch adds no schema/migration
change; combined Alembic head `f4b1c9d2e7a3`, 16 revisions, 27 application tables):

- **Backend checks:** `.venv/bin/ruff check src tests` clean; `.venv/bin/mypy src` clean
  (**83 source files**, up from main’s 82 because `services/full_backup.py` was added);
  `.venv/bin/pytest -q` -> **776 passed** combined suite (739 main baseline + 37 full-backup
  tests: **35 tests** in `tests/integration/test_full_backup_api.py`, the production framing/CSP
  test in `tests/integration/test_security.py`, and the normal JSON import commit-failure test
  in `tests/integration/test_export_import_api.py`); `uv lock --check` clean; `git diff --check`
  clean; `.venv/bin/alembic heads` -> `f4b1c9d2e7a3 (head)` (16 revisions, from main #30).
- **Pre-body auth/rate-limit regression:** direct ASGI receive-counter tests verify anonymous
  (401), non-owner member (403), rate-limited (429) and invalid non-multipart (400) restore
  requests never call `receive()`/read the body; only authenticated owner-limited requests
  reach manual `request.form(max_files=1, max_fields=3)` parsing with upload cleanup in
  `finally`. Existing wrong-password/rate-limit/reset tests still pass; parser-level form
  errors return sanitized 400 while missing/duplicate/unknown semantic field errors return
  sanitized 422 (documented consistently).
- **Transaction boundary regression:** new test overrides the request `get_session` dependency
  with a tracked session and captures `session.in_transaction()` inside monkeypatched
  preflight, ZIP-build, archive-validation and media-install worker functions, asserting it is
  **False** during all worker execution. Routes capture household/actor/email/password-hash
  primitives then end auth read transactions; build/preflight/orphan reads end their read
  transactions before worker offload; restore validation/staging/install runs with no open
  transaction and `import_payload` starts a fresh transaction only for replace/audit DB work
  (media plan must already be installed).
- **Conservative ambiguous commit/probe hardening:** fresh-session commit probe retries with
  bounded wait (4 attempts / 50ms sleep between attempts); delayed-visibility test makes the
  first probe miss then detects committed rows on retry, returns 200 and keeps new files.
  Commit exceptions are now treated as ambiguous without using `session.in_transaction()` as a
  discriminator: if probes never positively confirm committed, newly installed files are
  preserved for reconciliation, the response is 400, and failed audit summary is `Full
  household backup restore outcome unconfirmed; manual verification is needed before
  retrying` (not `no changes were saved`). New DBAPI-layer test monkeypatches
  `SQLiteDialect_aiosqlite.do_commit` (via `DefaultDialect.do_commit`) to perform a real
  commit then raise while the fresh-session probe always reports no rows; committed restored
  rows remain with their preserved files (no dangling rows), response is 400 and audit is
  unconfirmed. Existing commit-failure and rollback-failure tests were adjusted to expect
  preserved new files (plus old files/old DB state) instead of deletion; file-install failure
  before commit still cleans newly installed files; cancellation tests still pass.
- **Non-full JSON import commit ambiguity:** new `/api/v1/import` commit-exception test
  asserts generic 400 `Import completion could not be confirmed; verify data before retrying`
  with no full-backup/file/reconciliation wording and unchanged household data after rollback.
- **Archive/resource hardening coverage:** EOCD entry-count override (10,001 > 10,000), Zip64
  metadata declaring 20,000,000 entries, and an oversized central-directory archive are
  rejected 413 before `ZipFile`/`infolist()`; **new 65,535-entry boundary test** writes a
  Python `zipfile` archive whose EOCD count is literal `0xFFFF` with no Zip64 locator, proves
  the pre-scan accepts exactly 65,535 entries with `WT_FULL_BACKUP_MAX_FILES=70000` and
  rejects with 65,534, and routes it through the restore API to prove it passes metadata
  pre-scan (rejected only later as unexpected archive entries, never invalid Zip64 metadata).
  **New central-directory stream-scan tests** craft declared 10,000 entries with 50,000
  actual central-directory records and assert 400 with no `ZipFile` construction at both
  default and `WT_FULL_BACKUP_MAX_FILES=100000`; malformed signature, overlong/truncated
  record length and trailing-byte archives are also rejected pre-ZipFile; a valid transformed
  Zip64 archive is accepted and restores 200. `backup.json` is capped by
  `WT_IMPORT_MAX_BYTES` on both build and restore (413 at small test cap); manifest cap
  boundary + schema 422 + deeply nested manifest/backup JSON (iterative depth pre-scan → 400,
  no C-stack crash/500); **deep stored-ledger build test** stores nested `details` depth 500,
  asserts preflight `ready=false` with the max-64 issue and download 400 before archive
  creation (without Pydantic serialization error/500), then resets data and confirms normal
  download/restore round trip; low compression-ratio `1` round trip with all `ZIP_STORED`
  entries; stored source
  validation rejects same-size invalid image/document content (415) and wraps unreadable
  sources as clear 400 (never 500); globally unreferenced live upload files are reported as a
  count (config/status/manifest warning/download header) without paths or bytes and omitted
  from archives, including when `WT_UPLOADS_DIR` itself is a symlink; extra restore entries
  name the offending path. **New OpenAPI test** asserts `/api/v1/restore/full` documents
  required multipart fields (`file` binary, `confirmation` enum `REPLACE`, `password`) and
  400/401/403/413/415/422/429 responses without reintroducing FastAPI `File`/`Form`
  parameters. **OpenAPI contract integration:** `scripts/export_openapi.py` +
  `npm --prefix apps/web run generate:api` regenerated `apps/web/openapi.json` and
  `apps/web/src/generated/api.ts` from the current FastAPI app, including
  `/api/v1/backup/full`, `/api/v1/backup/full/config`, `/api/v1/backup/full/status` and
  `/api/v1/restore/full` (multipart request schema + error responses); `api.ts` aliases
  generated `FullBackupConfig`/`FullBackupStatus` contracts, `apiContract.ts` compile-time
  guards cover their required fields, `apiClient.test.mjs` asserts the new snapshot paths/
  schemas/aliases, and `npm --prefix apps/web run check:api` passes.
- **Framing/CSP headers:** real-app test asserts `/api/v1/backup/full` responses carry
  `X-Frame-Options: SAMEORIGIN` for anonymous 401, authenticated 200 success, route 413 and
  middleware-caught 500 while `/api/v1/backup/full/config`, `/api/v1/networth` and
  `/api/v1/restore/full` errors remain `DENY`. Production middleware test asserts default CSP
  changes only `frame-ancestors 'none'` → `'self'` on the download path (all other directives
  preserved), custom existing CSP's other directives preserved, 400/413/500 responses on the
  path get `SAMEORIGIN`/`frame-ancestors 'self'`, and other paths' success/403/500 remain
  `DENY`/`frame-ancestors 'none'`.
- **Atomicity/cancellation/thread coverage:** ambiguous commit (commit persisted then raised)
  preserves new files and succeeds; false-negative probe preserves new files for committed
  rows; DBAPI do_commit post-commit failure preserves files with unconfirmed outcome/audit;
  commit-failure and rollback-failure preserve newly installed files with unconfirmed 400;
  unverifiable probe preserves new files while old DB/files stay intact; cancellation during
  upload spooling removes temp files; cancellation during install cleans new files;
  cancellation after a committed commit preserves committed files; worker-thread offload
  checks confirm ZIP build/validation/install run off the event loop thread; file-install
  failure before commit still deletes installed files and leaves old state; document
  `uploaded_by`/`created_at` metadata preservation asserted.
- **Node checks:** `npm --prefix apps/web run test:fullbackup` -> **5 passed** (size format,
  configured limit summary, orphan warning copy, restore validation, post-preflight iframe
  download-error parsing); `npm --prefix apps/web run test:api` -> **5 passed** (OpenAPI
  snapshot paths/schemas/multipart contract, generated fields/aliases, drift checks);
  `npm --prefix apps/web run test:invite` -> **7 passed**; `npm --prefix apps/web test` -> all
  suites pass (**116 Node tests** total: 4 navigation, 14 SW, 12 chart, 23 donut, 10
  real-estate, 9 asset-class, 6 member-ledger, 11 asset-summary, 10 deposit, 5 API-contract,
  7 invite, 5 full-backup).
- **Frontend check:** `npm --prefix apps/web run typecheck` (app + E2E TS) clean;
  `npm --prefix apps/web run check:api` clean (snapshot & generated TS current);
  `npm --prefix apps/web run build` clean (existing >500 kB chunk-size advisory only, SW
  stamped). UI download preflights `/api/v1/backup/full/status`, then triggers a direct
  same-origin `<a href="/api/v1/backup/full">` download targeting a hidden same-origin iframe
  (browser streams ZIP to disk; no JS Blob full-memory buffering and no main-page navigation
  to raw JSON on post-preflight failure); the iframe load handler parses JSON detail/plain
  text error bodies into an in-page `role="alert"` error notice. UI shows orphan warnings/
  notices; JSON/CSV blob downloads are unchanged. No browser-driven visual/axe run was
  possible locally.
- **Playwright E2E status:** combined suite defines **18 tests** (16 main specs including
  #30 invite-flow/mobile + this branch’s `apps/web/e2e/full-backup.spec.ts` desktop
  preflight/direct download event, real-server `SAMEORIGIN` download path vs `DENY` sibling
  header assertions, simulated post-preflight iframe failure alert with URL staying on
  Settings, destructive empty/lowercase confirmation validation and focus, wrong password
  400, mutate/restore/reload notice, restored image/document API+UI rendering, and the 390px
  mobile no-overflow full-backup-card test in `apps/web/e2e/mobile.spec.ts`). The combined
  suite **passed 18/18 locally** with system Chromium 159.0.8154.58 on Alpine Linux
  (`PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH=/usr/bin/chromium`, `WT_E2E_SKIP_BUILD=1
  npm --prefix apps/web run test:e2e`), and is configured for CI’s `e2e` job.
- **Caveats/limitations:** integration tests run on SQLite; live PostgreSQL ambiguous-
  connection/row-lock behavior was simulated in tests (delayed/retrying fresh-session probe
  logic) but not exercised against a real PostgreSQL server. Thread-pool concurrency, disk I/O
  and large archive hashing/copying remain resource-intensive (bounded by configured limits
  and the anyio worker pool); server temp files are cleaned and request/DB transactions are
  closed before worker work. Direct browser downloads use a hidden same-origin iframe; the
  server permits framing only on `/api/v1/backup/full` (`SAMEORIGIN` + CSP
  `frame-ancestors 'self'`), and network-level failures after a successful attachment response
  still rely on the browser download UI. Full backup is per-household only and intentionally
  excludes credentials/sessions/tokens/global metal rates; host `scripts/backup.sh`/
  `restore.sh` remain required for whole-instance disaster recovery.

### Browser E2E in CI validation (2026-12-27, issue #46 + review hardening, no migration)

Actual local results after adding the Playwright browser E2E suite and its review fixes (no
backend application, schema or migration changes; `@playwright/test` 1.66.1 + `@types/node`
devDependencies and lockfile only):

- **Suite/files:** `apps/web/playwright.config.ts`, `apps/web/tsconfig.e2e.json`,
  `apps/web/e2e/{support,auth.setup,auth,a11y,api-mcp,assets,business,change-password,insurance,investment,loans,mobile,settings}.ts`,
  `apps/web/scripts/run-e2e.mjs`; `npm run test:e2e` / `typecheck` / `typecheck:e2e` in
  `apps/web/package.json`; `just e2e`; new `.github/workflows/ci.yml` `e2e` job (Python 3.12 +
  Node 22, `uv sync --frozen --extra dev`, `npm ci`, `npm run build`,
  `npx playwright install --with-deps chromium`, `WT_E2E_SKIP_BUILD=1 npm run test:e2e`,
  20-minute timeout). The frontend CI job also runs `npm run typecheck` (app + E2E TS). The
  new e2e job pins all actions to the same verified commit SHAs as `security.yml` (`checkout`
  v4, `setup-uv` v6, `setup-python` v5, `setup-node` v7.2.0, `upload-artifact` v7.0.2) and
  uploads `playwright-report`/`test-results` as `playwright-e2e-artifacts` on
  `${{ !cancelled() && failure() }}` (`if-no-files-found: ignore`, 14-day retention).
  `apps/web/e2e/.auth`, `playwright-report`, `test-results` and `blob-report` are gitignored
  (web + root) and explicitly excluded from the sdist while E2E sources/config/`tsconfig.e2e.json`
  are included; a packaging assertion in `test_packaging.py` guards this.
- **Test-server isolation and cleanup:** `scripts/run-e2e.mjs` clears inherited `WT_*`
  variables, builds the SPA (unless `WT_E2E_SKIP_BUILD=1`), allocates a free loopback port,
  creates a temp directory and runs uvicorn with `cwd` = that temp directory and
  `PYTHONPATH=<repo>/src` so a developer `.env` in the repo root is never loaded. It sets
  `WT_ENVIRONMENT=development`, temp SQLite (`sqlite+aiosqlite:///...`, Windows path
  normalization), `WT_AUTO_CREATE_TABLES=true`, temp `WT_UPLOADS_DIR`,
  `WT_METAL_SCHEDULER_ENABLED=false`, blank `WT_EMAIL_API_KEY`, random `WT_SECRET_KEY` and a
  temporary `WT_MCP_AUTH_TOKEN`, waits for `/health`, and fails fast on missing
  `WT_E2E_PYTHON` paths or spawn/early-exit errors. The Playwright child env contains no
  inherited `WT_*` vars (only `WT_E2E_BASE_URL`, `WT_E2E_MCP_TOKEN`, optional
  `WT_E2E_CHROMIUM_EXECUTABLE_PATH`). Build/uvicorn/Playwright child trees are tracked and
  terminated (POSIX process groups; `taskkill /T /F` on Windows) on normal exit or
  SIGINT/SIGTERM before removing the temp directory; cleanup is idempotent. Windows `.cmd`
  shims spawn via shell and SQLite paths are normalized, though POSIX is the validated path.
  Playwright blocks service workers, aborts all non-test-origin requests (Google Fonts
  fallback), uses `Asia/Kolkata`, one worker, `retries: 1` in CI (`0` locally), trace
  `retain-on-failure`, screenshot `only-on-failure`, and video off.
- **Diagnostics/assertions:** shared `attachPageDiagnostics`/`openFreshPage` wrappers collect
  uncaught `pageerror`, unexpected console errors (blocked external/font noise and deliberate
  4xx API validation/resource responses filtered) and unexpected same-origin 5xx responses,
  failing the test and attaching diagnostics; fresh contexts in change-password/mobile use
  the same wrapper. Settings coverage is retry-safe: per-owner income is asserted through the
  specific owner inputs + API (no global-total assertion), the member filter is verified
  after reload, a second unassigned asset proves owner/view exclusion, and combined-view
  Dashboard net worth is compared with `GET /networth?view_id=...`. Assets coverage creates a
  second cash asset and verifies it is excluded by search and Real Estate filter, nonmatching
  search shows the empty state, and the UI Filtered/group XIRR card + totals match the API
  XIRR response. `forgot/reset` coverage is client-side validation only (no reset request or
  email is sent; backend reset flows remain covered by Python integration tests).
- **Coverage (14 tests):** registration/first household setup and saved session; public auth
  validation (client-side forgot/reset pages), wrong-password error, UI login/logout and
  protected-route redirect; change password then old-password rejection/new-password login
  and restore; real-estate asset add with owner share, property-rate update, edit, net-worth
  delta, archive/restore, second-asset search/filter exclusion, empty search and UI/API XIRR
  checks; loan create, 12-row schedule, mark EMI paid (11 rows + Payments), prepayment and
  payment API check; insurance create, premium paid and next-due advance (2090 → 2091);
  business create + opening capital, profit with reinvested/taken-out split, withdrawal,
  statement and member capital account; stocks investment create, contribution, value update,
  redemption, member sub-ledger panel/API reconciliation and monthly plan; settings family
  member add, persisted owner filter + unassigned-asset exclusion, combined custom view with
  Dashboard-vs-API net worth, per-owner income and metal override; REST `/health`, `/docs`,
  `/openapi.json`, login API, Agent access UI token create/bearer call/read-only 403/revoke/401,
  MCP 401 unauthenticated, static-token initialize/tools/list (13 tools)/tools/call; keyboard
  skip-link and search-palette Escape; 390px login no-overflow plus mobile dashboard, bottom
  nav, mobile asset/loan cards, action-menu Escape/focus, More dialog Escape/focus and asset
  detail overflow.
- **Local commands/results (sandbox: Node v26.15.1, npm 12.2.3, Playwright 1.66.1,
  `/usr/bin/chromium` 159.0.8154.58; temp DB/uploads under `/tmp` and removed):**
  - `PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH=/usr/bin/chromium npm run test:e2e` (default build +
    server + tests) — **14 passed** (latest Playwright run 46.3s; SPA built, SW stamped).
  - `WT_E2E_SKIP_BUILD=1 PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH=/usr/bin/chromium npm run test:e2e`
    — **14 passed** (runs measured 33.7s and 52.3s depending on host load).
  - `WT_E2E_SKIP_BUILD=1 ... npm run test:e2e -- --grep "manage family members" --repeat-each=2`
    — **3 passed** (setup + settings test twice against the same server, 13.0s), verifying
    retry-safe income/filter/view assertions.
  - Hostile environment isolation check: with a temporary repo `.env`
    (`WT_MCP_ENABLED=false`, `WT_SESSION_COOKIE_SAMESITE=strict`, `WT_EMAIL_API_KEY=...`) and
    exported `WT_MCP_ENABLED=false WT_ALLOWED_ORIGINS=http://evil.example`, a targeted
    `--grep "health, OpenAPI"` run still passed **2/2** (13.4s), confirming .env/`WT_*`
    isolation; the temp `.env` was removed.
  - Failure-path check: missing `WT_E2E_PYTHON=/definitely/missing/python` failed fast before
    server start; `WT_E2E_PYTHON=/bin/false` exited early and cleaned up its temp dir (no
    `/tmp/wealthtracker-e2e-*` leftovers).
  - Actual sdist check (`WT_SKIP_WEB_BUILD=1 uv build --sdist --out-dir /tmp/...`) with dummy
    `e2e/.auth/state.json`, `playwright-report/index.html` and `test-results/trace.zip` present:
    tarball contained `e2e/*.ts`, `playwright.config.ts` and `tsconfig.e2e.json`, and **no**
    `e2e/.auth`, `playwright-report` or `test-results` entries; temporary files removed.
- **Caveats/limitations:** no live PostgreSQL, GoodReturns/network, email delivery or live
  browser install was exercised; forgot/reset coverage is client-side UI validation only (no
  reset API request/email sent); MCP is smoke-tested with the development static token (OAuth
  consent code flow is covered by existing Python integration tests, not a browser journey);
  mobile is a headless 390x844 emulated viewport with touch, not a physical device; Windows
  portability code is guarded but not validated locally; traces/screenshots are captured on
  failure and uploaded by CI, not committed; CI's Playwright-managed Chromium download/install
  step and the GitHub Actions run itself were not executed in this sandbox (local run used
  system Chromium via env override).

### Shared rate-limit store validation (2026-12-27, issue #31, no migration; follow-up review fixes included)

Actual results after replacing the in-process-only limiters with the shared-store abstraction,
hardening the general API/MCP limiter, bounding memory and adding startup/health checks (no
schema change; Alembic head remains `c4a7e2f1d9b3`, 14 revision files, 25 application tables):

- **Backend checks:** `.venv/bin/ruff check src tests` clean; `.venv/bin/mypy src` clean (79
  source files); `.venv/bin/pytest -q` — **650 passed** (597 baseline + 53 new tests: 18 unit
  tests in `tests/unit/test_rate_limit.py`, 21 config cases in `tests/unit/test_config.py`
  incl. parametrized URL/prefix/bounds cases, and 14 integration tests in
  `tests/integration/test_rate_limit_shared.py`); `git diff --check` clean; `uv lock --check`
  clean; Alembic `heads` = `c4a7e2f1d9b3 (head)`, 14 revision files, no migration/table added.
  `redis==8.2.1` runtime and `fakeredis==2.42.0`/`lupa==2.9` dev/test dependencies locked in
  `uv.lock`; Docker Compose YAML parses with `app`, `db`, `redis`, `caddy` services (Redis
  `--maxmemory 64mb --maxmemory-policy allkeys-lru`, no volume/host port; blank env value
  selects fallback via `${WT_RATE_LIMIT_REDIS_URL-redis://...}`) and development Compose has
  `postgres`, `redis` bound to `127.0.0.1:6379`.
- **Shared-store unit coverage:** in-memory and Redis-backed sliding-window allow/limit,
  `remaining`, `reset_after` and `retry_after` at deterministic times; window expiry/pruning;
  reset and clear; namespace (limiter) and key isolation; bounded in-memory per-key/global
  timestamps, key caps and active-key-protecting LRU eviction (expired buckets pruned first);
  Redis key format (`prefix:limiter:sha256` without raw IP/email), TTL (`PTTL` set), lazy
  stale-member pruning and `ZCARD`; `peek` does not record; **Redis server `TIME`** driving
  window arithmetic while a skewed worker/app clock is ignored; `limit<=0` short-circuits
  without any Redis eval; per-key cap 100,000 covers the max configured limiter limit
  (10,001 requests at a 100,000 limit allowed); two separate Redis
  client/store instances sharing one `FakeServer` with `asyncio.gather` of 40 concurrent hits
  allowing exactly 5 (no check-then-record race); generic fail-closed
  `RateLimitUnavailableError` for connection/timeout/reset/clear/ping/build failures with no
  secret, URL credentials or email in exceptions or captured logs; factory selection,
  startup initialize/ping, close/aclose reset and health ping behavior.
- **Config coverage:** `WT_RATE_LIMIT_REDIS_URL` defaults blank, accepts `redis://`/`rediss://`
  with optional numeric DB path 0–65535, rejects query/fragment/non-numeric/overflow path/
  invalid scheme/host/port/whitespace, is a `SecretStr` masked in repr/str/model_dump/JSON and
  hides input values in validation errors; prefix normalization/validation; timeout/API-limit
  bounds (API max 0–10,000) and new bounds for `WT_AUTH_MAX_LOGIN_ATTEMPTS`/
  `WT_AUTH_LOGIN_WINDOW_SECONDS`; env reading and blank resets.
- **Integration coverage (fake shared Redis, no live server):** login limit persists across
  two worker store instances (4 failed on worker A + 1 on worker B -> 6th blocked 429/300s
  `Retry-After`); successful login and password-reset confirm clear the shared key across
  worker stores (verified by subsequent fresh attempt budgets); password-reset request and
  confirm plus OAuth register/token/consent/revoke limits shared across worker stores with
  existing messages/errors and 429 headers; post-success login/reset-confirm reset failures
  are logged best-effort and still return 200 (verified new password works); general
  pre-auth limiter keys only by normalized client IP — rotating arbitrary `Authorization`
  headers across requests still hit the same 429 bucket and create only one `api` Redis key
  (no header/token keys); valid agent bearer tokens add one `api-token` key only after
  database verification and can be blocked by that verified-token bucket while another token
  has its own bucket; `/mcp/` and dedicated/trailing-slash paths are covered pre-auth;
  `WT_API_RATE_LIMIT_MAX_REQUESTS=0` disables the general limiter completely (no IP or
  verified-token keys/store calls; verified agent, OAuth and static MCP tokens still work
  against a configured-but-failing store without 503); IPv4 and IPv6
  (normalized/compressed forms) buckets are isolated and `/mcp/` path included; MCP OAuth
  `last_used_at` remains unset when the verified-token bucket rejects with 429 or a store
  failure 503;
  configured-store outage returns fail-closed 503 with generic detail + `Retry-After: 1` for
  middleware API, `/health` (`status: unavailable`), login, password-reset request/confirm and
  OAuth JSON `temporarily_unavailable` for `/oauth/register`, preserving security/no-store
  headers with no secret/URL/email in bodies or logs; lifespan calls eager store
  initialization and close.
- **Frontend/build checks:** `npm --prefix apps/web run typecheck` clean; `npm --prefix
  apps/web run build` passed (only the existing >500 kB chunk-size advisory; SW stamped
  `0ec6ee8816b146ff`); Node suites passed: navigation 4, SW 14, chart 12, donut 23,
  real-estate 10, asset-class 9, ledger 6, summary 11, deposits 10. No frontend code changed.
- **Caveats/limitations:** no live Redis server or real multi-process deployment was available
  in the sandbox; Redis `TIME`, atomicity and cross-worker sharing are verified with
  `fakeredis[lua]` + a faked server clock and two clients/stores sharing one fake server, not a
  live Redis/OS-process race test (optional real-Redis CI service not added). The in-process
  fallback remains single-worker only (bounded and documented; Compose wires Redis by default
  unless explicitly blanked). Redis Lua operations touch one key (Cluster-safe), but
  namespace-wide `clear()` uses SCAN + multi-key DELETE and is not Cluster-safe (test/admin
  only). Compose Redis memory is capped at 64 MiB with `allkeys-lru`; the app does not enforce
  a separate Redis keyspace count cap beyond bounded in-memory fallback, hashed identity keys,
  pre-auth IP limiting and removal of untrusted-header buckets. General API/agent default
  (600 requests/60 s) is covered by targeted tests but not a prolonged production soak;
  per-account lockout + notification remains a documented follow-up. Config validation now
  hides input values for all `Settings` validation errors (`hide_input_in_errors=True`),
  strengthening secret masking.

### Document attachments validation (2026-12-27, issue #38, migration `d2e8f4a1c6b9`)

Actual results after adding private entity document attachments for assets, loans and insurance
policies:

- **Migration/schema:** new revision `d2e8f4a1c6b9` (down_revision `c4a7e2f1d9b3`, 15 revisions
  total) adds `entity_documents` (26 application tables) with household/asset/loan/policy FKs,
  indexes, unique filename and named CHECK constraints `ck_entity_documents_one_entity`,
  `ck_entity_documents_content_type` (allowlisted MIME types) and
  `ck_entity_documents_size_positive` (`size_bytes > 0`); earlier migrations untouched.
  `tests/integration/test_entity_documents_migration.py` verifies fresh
  upgrade/downgrade/re-upgrade, existing household/asset/loan/policy preservation, CHECK/unique/FK/
  index behavior (including rejected zero/multiple entity refs, disallowed content_type and
  zero/negative size), PostgreSQL/SQLite model DDL compile and PostgreSQL offline migration SQL
  (`command.upgrade(..., "c4a7e2f1d9b3:d2e8f4a1c6b9", sql=True)`) asserting all three CHECK names;
  existing OAuth, password-reset, jewellery and loan-recast migration tests updated to the new
  head (migration suite 17 passed). No live PostgreSQL server was run in this sandbox.
- **Service/API/security:** `tests/integration/test_entity_documents_api.py` covers three-field
  config defaults and env overrides (including `WT_UPLOAD_MAX_DOCUMENT_BATCH_BYTES` bounds);
  upload/list/download/delete for assets (including archived and sold), loans (including closed)
  and policies; PDF/JPEG/PNG/WebP/plain-text allowlist; SVG/HTML/JS/archive/active-text/NUL/DEL/
  C1/control/whitespace/BOM-only/invalid UTF-8/split-chunk/streaming-late-control rejection;
  declared/content mismatch; per-file/count/aggregate batch limits; declared and streamed
  request-body 413 caps before multipart parsing; malformed multipart and exceeding max_files/
  max_fields 400s; preflight on a full entity; private 0700 staging cleanup; filename
  sanitization and attachment headers/content bytes including RFC 5987 non-ASCII disposition;
  missing/corrupt DB filename and corrupt stored content_type defensive 404s; missing-file delete
  cleanup; upload rollback when auditing fails; collision preserving a pre-existing sentinel
  file; orphan document cleanup and `cleanup-uploads` CLI; CSRF (including DELETE without token),
  unauthenticated, cross-household and cross-entity 404s; bearer read/write scope enforcement and
  agent audit/uploaded_by; deleted loan/policy document cleanup; policy lock statement PostgreSQL
  compile (`FOR UPDATE`); failed policy deletion and failed replace import preserving DB metadata
  and stored files; JSON metadata export/import validation, merge skip and replace file cleanup.
  `tests/integration/test_uploads_archive.py` verifies `documents/` is included in the backup
  archive and safely restored alongside images with private permissions, and updates the
  backup-script test.
- **Frontend:** `npm --prefix apps/web run typecheck` clean; `npm --prefix apps/web run build`
  clean (existing chunk-size advisory only); all Node suites pass (navigation 4, SW 14, chart 12,
  donut 23, real-estate 10, asset-class 9, member-ledger 6, asset-summary 11, deposits 10).
  Headless Chromium with the built SPA and a temp SQLite/uploads directory verified **101/101**
  checks at 1440×1000 and 390×844 across asset detail, loan detail and the Insurance policy
  Documents sheet: empty/loading states, client-side type error, server-side active-markup 415
  error, upload/list/download (byte-exact)/inline-confirm delete with heading focus restoration,
  notices, sheet Escape close, retryable load error showing Loading documents… then recovering,
  no horizontal overflow, axe 0 violations at both widths and 0 page errors/0 unexpected console
  errors (the intentional server-rejection 415 network log was filtered).
- **Full checks:** `.venv/bin/ruff check src tests` clean; `.venv/bin/mypy src` clean (81 files);
  `.venv/bin/pytest -q` — **615 passed**; Node suites all pass; `git diff --check` clean.
  **Caveats:** no live PostgreSQL run (DDL/offline SQL compile + SQLite tests only); PDFs are
  validated by magic bytes and served only as attachments (no deep PDF sanitisation); DOCX/XLSX/
  archives are intentionally not supported; backup/restore scripts are exercised via fake-docker
  helper tests rather than a live Docker stack. Uploads stream per file to staged `0700` files
  with a configurable effective batch cap (max 256 MiB + 1 MiB overhead); no whole-batch memory
  buffer is kept.

### Assets filtered XIRR and signed Total gain / loss validation (2026-12-26, issue #71, no migration; review fixes included)

Actual results after adding filtered Assets XIRR (`GET /api/v1/assets/xirr`) and replacing the
Active assets card with signed Total gain / loss, including the review fixes:

- **Review fixes covered in this branch:**
  - No-buy-price available jewellery (`category === 'jewellery' && invested_paise <= 0`) is
    excluded from `gainLossPaise`/gain-eligible count (matching the table row `—` and detail
    "Add a buy price to track gain or loss") while still contributing its live value to
    `totalValuePaise` and 0 to `totalInvestedPaise`; `AssetSummary` tracks
    `gainEligibleCount`/`unknownCostCount`, the hint reports `Excludes N without a buy price`
    (combined with unavailable exclusions using ` · `), and the card shows `—` neutral when no
    gain-eligible assets remain. Other zero-cost categories keep the existing row behaviour.
  - Owner-key normalization is shared between `GET /assets` and `GET /assets/xirr`:
    whitespace-only `owner` means no owner filter and padded names are trimmed; plain
    whitespace `search` is ignored.
  - Business ledgers loaded for member/view visibility are passed into the cash-flow
    accumulator; scoped business XIRR is verified by a SQLAlchemy statement-count test to
    query `business_transactions` once. Group/search stay in Python because class overrides
    and label search text depend on JSON metadata/label maps (status is filtered in SQL).
  - Frontend `labels.ts` uses `Object.hasOwn` for class/category/status/label lookups, so
    prototype-key strings (`constructor`, `toString`, `__proto__`, `hasOwnProperty`) are not
    valid overrides or label matches, matching Python own-key checks and fallback labels.
  - Shared `tests/fixtures/asset_taxonomy.json` pins class/group/category labels, status
    labels, default classes and class/category→group mappings; both Python and Node tests
    assert against the same fixture to catch cross-language drift.
  - Documentation card order corrected (Total assets, Total invested, Total gain / loss,
    XIRR) and gain wording updated for unknown-cost jewellery exclusion.
- **Backend checks:** `ruff check src tests` clean; `mypy src` clean (**78 source files**);
  `pytest -q` — **531 passed** (518 baseline + 6 unit tests in new
  `tests/unit/domain/test_asset_classes.py` + 7 integration tests in new
  `tests/integration/test_asset_filtered_xirr_api.py`). Alembic head unchanged
  `c4a7e2f1d9b3` with 14 revision files; no migration or table changes. `git diff --check`
  clean. Integration coverage includes: every filter group and class override (coins vs
  jewellery, cross-category overrides, invalid/prototype-key overrides ignored), search
  across name/category label/class label/owner names/status label with trim/case folding,
  whitespace-only search, Unicode owner-name search (`Élodie`/`élodie`/`ÉLODIE`) and
  whitespace/padded owner normalization matching `/assets`, status policy for
  active/sold/archived/all (asset_count from filtered list visibility, xirr null/false, owner
  scope combined with non-active statuses), owner and custom-view scoping (share scaling,
  business selected-member flows/capital, single business-ledger query count, unassigned
  exclusion, owner+view 400, case-insensitive member lookup), bearer `wealth:read` 200 vs
  write-only 403 `insufficient_scope`, coverage counts and no-flow/short-history/empty sets,
  business/investment/metal/cash/dated assets, bank without a purchase date, invalid
  group/status 422, logout 401 and cross-household isolation. Default active/all/no-search
  asserted equal to `/networth` `portfolio_xirr_pct` and counts; group XIRRs asserted against
  combined dated cash flows computed with `domain.returns.xirr` (not per-asset averages).
  Unit tests also cover prototype-key rejection and shared taxonomy fixture parity.
- **Frontend checks:** `npm --prefix apps/web run typecheck` clean; `npm --prefix apps/web run
  build` passed (only the existing >500 kB chunk-size advisory; SW stamped); `npm --prefix
  apps/web test` passed all suites: navigation 4, SW 14, chart 12, donut 23, real-estate 10,
  asset-class **9** and asset-summary **11**. Asset-class tests add prototype-key/own-label
  checks and shared fixture parity; summary tests cover filter/search fields (including
  whitespace and prototype-key override), summary totals excluding unavailable assets,
  no-buy-price jewellery exclusion from gain with `Excludes 1 without a buy price`/combined
  hints and `—` when no gain-eligible assets remain, signed `+₹`/`−₹`/`₹0` gain card,
  non-active/empty hints, dynamic Portfolio/Filtered/group XIRR labels, scoped hints/notes,
  loading/error/no-flow clearing stale values.
- **Headless Chromium (built SPA served single-port by FastAPI with a temp SQLite DB; seed:
  8 active assets — Home, Gold coin, Gold chain, available Gift chain without a buy price
  (5 g gold 22K, invested ₹0, live value ₹30,000), unavailable Platinum ring (no platinum
  rate), Index stocks, Bank FD, Savings account without a purchase date — plus a sold plot
  and an archived laptop; external Google Fonts aborted; script/screenshots/DB stayed under
  `/tmp/opencode`):** verified at 1440×1000 and 390×844:
  - Default `/assets`: 4 cards in order Total assets `₹3,72,500`, Total invested
    `₹2,70,000`, Total gain / loss `+₹72,500` (green, hint `Excludes 1 unavailable asset · 1
    without a buy price`), Portfolio XIRR `3.5%` (hint `Weighted across 5 of 8 assets`,
    matching `/networth` portfolio XIRR); header `8 active assets`; note `Portfolio XIRR is
    money-weighted ... across 5 of 8 active assets`; filter pills `Real Estate (1)`,
    `Silver / Gold Coins (1)`, `Jewellery (3)`.
  - Real Estate pill: label `Real Estate XIRR` (`4.1%`, different from household `3.5%`),
    hint `Weighted across 1 of 1 asset`, note `across 1 of 1 Real Estate assets`, totals
    `₹1,50,000` / `₹1,00,000` / `+₹50,000`, table only Home, header `1 active asset`.
  - Silver / Gold Coins pill: `Silver / Gold Coins XIRR` (`8.4%`), only Gold coin, totals
    `₹60,000`, gain `+₹20,000`, note `across 1 of 1 Silver / Gold Coins assets`.
  - Jewellery pill: `Jewellery XIRR` (`3.7%`), hint `Weighted across 1 of 3 assets`, table
    shows Gold chain, Gift chain, Platinum ring `Unavailable`; Gift chain's Gain / loss cell
    is `—`; totals `₹90,000` / `₹50,000` / gain `+₹10,000` (Gift chain excluded from gain)
    with hint `Excludes 1 unavailable asset · 1 without a buy price`; note `across 1 of 3
    Jewellery assets`.
  - Search `gift` (no-buy-price jewellery only): `Filtered XIRR` `—` hint `Add purchase dates
    or contribution history`, totals `₹30,000` / `₹0`, gain `—` neutral hint `Excludes 1
    without a buy price`, header `1 active asset`, note `across 0 of 1 matching active
    assets`.
  - Search `gold` in All: label `Filtered XIRR` (`5.9%`), 2 rows, hint `Weighted across 2 of
    2 assets`, totals `₹1,20,000` / `₹90,000` / `+₹30,000`, header `2 active assets`, note
    `across 2 of 2 matching active assets`. Search `stocks` with a 700 ms delayed XIRR
    response: card immediately showed `—` / `Updating XIRR…` (not the previous gold value),
    then updated to `-4.4%` red with gain `−₹10,000` red; Equity pill likewise red loss card.
  - Empty search `zzzz-no-match`: empty state `No assets match your search`, XIRR `—` hint
    `No matching assets` neutral, gain `—` hint `No matching assets`, header `0 active
    assets`.
  - Sold status: `1 sold asset`, XIRR `—` hint `XIRR is shown for active assets only`, gain
    `—` hint `Shown for active assets only`, note `Select Active`. All statuses: `10 assets
    shown` (8 active + sold + archived), same active-only `—` policy for XIRR and gain.
  - 390px: summary layout computed as **1 column** (4 stacked cards, all within 0–390),
    horizontal overflow `0`; gain card still shows `+₹72,500` with the combined exclusion
    hint; `/assets?category=coins` also overflow `0`. Axe (wcag2a/aa, wcag21a/aa,
    best-practice) 0 violations after a 250 ms settle on desktop default, desktop Real Estate
    filtered and mobile default; **0 page errors**, 0 app console errors.
- **Caveats/limitations:** headless Chromium only (no live screen reader, physical mobile
  device, Firefox/Safari or live PostgreSQL); axe is automated only and was run after the
  pill transition settled (an earlier immediate run after clicking a pill transiently flagged
  the in-transition active pill contrast); the Playwright smoke script and screenshots are
  temporary artifacts under `/tmp/opencode`, not committed automated browser E2E; no live
  network/email or migration was involved.

### FD/RD fields and maturity calculations validation (2026-12-26, issue #33, no migration; review hardening included)

Actual results after adding FD/RD deposit terms, maturity/accrual calculations, category forms
and detail summary in existing `assets.details` JSON (migration head remains
`c4a7e2f1d9b3`, 14 revisions; no new table/column/migration):

- **Automated checks:** `.venv/bin/ruff check src tests` clean; `.venv/bin/mypy src` clean
  (78 source files); `.venv/bin/pytest -q` → **584 passed** (537 baseline after #39 + 38 domain unit +
  8 deposit integration + 1 reminder test); `npm --prefix apps/web run typecheck` clean;
  `npm --prefix apps/web run build` passed (existing chunk-size advisory only; SW stamped);
  `npm run test:navigation` 4, `test:sw` 14, `test:chart` 12, `test:donut` 23,
  `test:realestate` 10, `test:classes` 7 and `test:deposits` **10 passed**; `git diff --check`
  clean; Alembic `heads` = `c4a7e2f1d9b3 (head)`, 14 revision files.
- **Domain implementation (`domain/deposits.py`):** FD `principal_paise` or RD
  `monthly_installment_paise` (>0, ≤9×10^15 integer paise), `annual_rate_pct` 0–100 up to 4
  decimals (plain non-negative decimal strings only; canonical string `.5`→`0.5`, scientific
  notation/underscores rejected), `start_on` non-future ISO date (valid years 0001–0099 and
  far-future calendar overflow converted to `DepositValidationError`, never raw ValueError),
  `tenure_months` 1–600 with `maturity_on = add_months(start_on, tenure_months)` (month-end
  clamping; supplied `maturity_on` accepted only as matching whole-month offset, otherwise
  tenure derived), `compounding_frequency` `simple|annual|half_yearly|quarterly` default
  `|monthly`, `payout_frequency` `cumulative` default/`periodic` (FD only, requires simple;
  RD only cumulative). Decimal 50-digit math, ACT/365 elapsed years, sums rounded once
  half-up to paise and capped at maturity value after maturity; maturity value / periodic
  interest ≤9×10^15 paise. Formulas: FD cumulative/simple `principal × factor(days)`;
  periodic FD current/maturity payout = principal with paid-out simple interest excluded and
  `total_interest_paise` reported; RD installment sum over due dates `start_on + i months`,
  paid installments counted through today, `invested_paise = paid × installment`,
  `total_committed_paise = installment × tenure_months`. `deposit_cash_flows` supplies dated
  cash flows for XIRR (FD principal outflow + current/maturity terminal, periodic includes
  interest; RD negative installments on due dates + terminal current/maturity).
  `tests/unit/domain/test_deposits.py` (38 tests): canonicalization/preserved unrelated keys,
  maturity-only derivation and month-end clamp, defaults/periodic rules, amount/rate/tenure/
  date bounds and wrong-kind/required fields, legacy/blank mode, FD worked values for all
  five compounding modes (simple/annual 112000, half-yearly 112360, quarterly 112551, monthly
  112683 on 100000 @12% 1 year), mid-term accrued 106073 and progress/status, before-start
  and post-maturity cap, periodic payout, ACT/365 leap-year 366-day value 110029 and 29
  Feb→28 Feb 110000, half-up 100→101 paise boundary, zero rate, RD quarterly maturity
  6232004/mid 3043711 (6 installments)/before-start 0/simple 6228411, cash flows, overflow
  rejection, rate parser parity (`.5`→`0.5`, `1e1`/`+7.5`/`1_0`/`7.` rejected), low years
  0001–0099 + leap-year clamping, far-future calendar overflow (tenure and maturity-only),
  and the shared Python-generated fixture check.
- **Shared fixture / cross-check:** `tests/fixtures/deposit_vectors.json` contains **588 valid
  vectors** (FD cumulative/simple across principal/rate/start/tenure/compounding/as-of;
  periodic FD including overflow cases; RD across installment/rate/start/tenure/compounding
  before/mid/maturity) and **14 invalid/overflow vectors** generated from the Python Decimal
  formulas; `test_shared_frontend_deposit_vectors_match_domain` checks Python normalization/
  projections against it, and `apps/web/tests/deposits.test.mjs` consumes the same file and
  asserts exact `deepEqual` summaries + `null` for invalid/overflow cases + safe integers.
- **Service/API (`services/assets.py`, `services/networth.py`, `services/reminders.py`,
  `schemas.py`, MCP):** server-authoritative create/update (divergent `current_value_paise`
  400; derived `invested_paise` and `acquired_on=start_on`; stored values refreshed;
  `valuation_on=None` never stale); `AssetOut.deposit_summary` typed output; merge PATCH with
  explicit-null clearing, opposite FD/RD key auto-drop, stale maturity recompute, partial-clear
  400, full clear to manual mode **freezing today's effective current/invested (unless explicit
  manual replacements are supplied)** and setting `valuation_on=today`, category round-trips
  with malformed-stored-details rejection and divergent-value rejection, archived updates,
  sold zero/summary-sold + revaluation-key rejection + **category-change lock** while metadata
  edits allowed, term-deposit manual valuation rejection, **RD disposal cost basis uses
  effective invested as of the disposal `on` date**, read-time `effective_asset_values` (no
  GET side effects; test directly checks stale stored columns remain untouched after GET,
  then metadata PATCH refreshes them) used by `present_asset`, unfiltered/filtered asset lists
  (owner/custom-view scaled values, invested and summary paise), net-worth household SQL +
  selected-owner paths, active **and archived** XIRR (sold returns none; deposit flows used
  instead of stale stored columns) and portfolio XIRR, disposal and JSON/CSV exports; MCP
  `_asset_dict` returns effective values and `deposit_summary` and `_present_assets` sorts
  `list_assets` by effective current value. Term-driven FD/RD are excluded from monthly
  valuation/stale reminders in `_candidate_for_asset`; `_event_is_unresolved` returns false
  for persisted valuation events on term-driven deposits (converting a manual asset resolves
  its existing reminder) while legacy manual FD/RD still get reminders.
  `tests/integration/test_deposit_api.py` (8 integration tests): create FD/RD with
  domain-matched summaries, divergent/matching values, maturity-date-only, invalid cases,
  legacy manual valuations, accrued net worth totals/lines, owner + custom-view shares,
  snapshot balances, archive/restore, sold deposit disposal/rejections/metadata, merge/clear/
  switch/archived updates, malformed stored switch, stale-stored clear-to-manual freeze +
  explicit replacement override, archived XIRR/list/XIRR + portfolio XIRR + sold none, RD
  backdated disposal cost basis, far-future overflow on create/PATCH/JSON/CSV, low-year
  create, sold category-change lock, MCP list ordering helper, JSON export/import active
  stale-value recompute + legacy preservation + invalid-rate rejection + sold zero
  requirement + sold round-trip, CSV template/export/import good row + preview/commit row/
  column errors + atomic failure, MCP serializer.
  `tests/integration/test_reminders_service.py` adds
  `test_term_driven_deposits_skip_valuation_reminders_and_resolve_existing` covering term
  FD excluded, legacy FD/RD reminded, and persisted valuation event resolution after
  conversion.
- **Frontend:** `apps/web/src/deposits.ts` implements BigInt fixed-point (40 decimal digits,
  ln/exp series) mirroring server Decimal formulas, rate/tenure/date parsing (year 0001–0099
  supported via `setUTCFullYear`; overflow returns null), calendar `addDepositMonths`,
  half-up paise rounding, value/interest caps and `computeDepositSummary`; Node tests
  `apps/web/tests/deposits.test.mjs` (10 tests) cover parsing bounds/parity, month-end clamp,
  FD all compounding modes + mid-term/progress/cap, periodic payout + total-interest overflow
  cap, leap-year/rounding boundary, RD quarterly/simple/mid/before-start/overflow, invalid/
  legacy null, maturity-only derivation, and the shared 588/14 Python-generated vectors.
  `DepositFields` renders conditional Add/Edit fields (terms toggle, FD/RD amount, rate,
  start, tenure, compounding, payout, read-only maturity date/current value/maturity value)
  + live preview hint; manual legacy FD/RD keeps invested/current/acquired fields and
  valuation form; Edit unchecking terms prefills manual values and sends explicit null clear
  keys; Edit switching category away retains stored deposit details and switching back
  prefills terms and recomputes (matching API behavior); Asset detail shows
  `Fixed/Recurring deposit summary` panel (status, progressbar, principal/installment, rate,
  start/maturity, tenure, compounding/payout, RD installments/total committed, maturity
  value, current accrued value, interest) and hides manual valuation for term deposits.
- **Headless Chromium (actual, built SPA served single-port by FastAPI with fresh temp SQLite;
  73/73 checks passed, 0 page errors, 0 app console errors, axe-core 0 violations):**
  seeded term FD/RD + legacy manual FD + Switch FD; dashboard Debt allocation; Assets list
  values; Add FD invalid rate alert and computed read-only maturity date/current/maturity
  preview + create; periodic FD payout locks simple compounding; Add RD fixed cumulative
  payout + installments preview + create; manual FD toggle hides deposit fields/reveals
  invested+current and creates without summary; FD detail headline/current summary panel/
  progressbar/no valuation form/disposal form; RD detail summary panel/installments progress;
  legacy detail manual value/valuation form/no deposit panel; Edit term FD prefilled fields,
  live rate change preview/save updates server summary/value, unchecking terms prefills
  current and converts to manual mode hiding the panel; legacy Edit unchecked by default,
  enabling terms shows deposit fields, Cancel preserves legacy; category switch FD→Other
  retains stored deposit terms/clears summary and switching back prefills terms/recomputes
  summary; horizontal overflow checks at 1440/1280/1024/768/390 on RD detail, legacy detail
  and FD/RD Add forms (plus RD Edit 390); 390px deposit inputs computed 16px font and toggle
  ≥40px; axe checks on RD detail/Edit 1440/390, legacy detail/Edit 1440/390, FD Add 1440 and
  RD Add 390 all 0 violations. Temp script/DB/logs stayed under `/tmp/opencode` (not
  committed).
- **Limitations/caveats:** headless Chromium only (no live screen reader/physical mobile,
  Firefox/Safari); axe automated only; no live PostgreSQL run (no migration/schema change);
  FD/RD compound with ACT/365 fractional exponents (not exact quarterly-period calendar
  counts; documented convention); values accrue by calendar day and are computed on read
  (stored columns refresh on create/update, not on GET); historical month-end snapshots are
  not recalculated retroactively; periodic FD models paid-out interest as excluded from
  current value and approximates its XIRR terminal interest timing at the terminal date rather
  than exact payout intervals; RD uses month-anniversary installment dates (not bank holiday
  calendars).

### Asset class split — Silver / Gold Coins + Jewellery validation (2026-12-26, issue #70, no migration)

Actual results after renaming the `gold` asset class label from Gold & Silver to **Silver / Gold
Coins**, adding a separate **Jewellery** class (default for `jewellery` assets), and adding a
**Silver / Gold Coins** Assets filter pill alongside **Jewellery**:

- **Automated checks:** `npm --prefix apps/web run typecheck` clean; `npm run build` passed
  (existing chunk-size advisory only; SW stamped); new `apps/web/tests/assetClasses.test.mjs`
  (`npm run test:classes`, wired into `just ui-test` and CI) — **7 passed** covering class
  labels, defaults (`gold`/`silver` → `gold`; `jewellery` → `jewellery`), valid/invalid
  `details.asset_class` overrides, class→group and category→group mappings, filter group
  labels/`isAssetGroup`, and drill-down action labels. Existing Node suites still pass
  (navigation 4, SW 14, chart 12, donut 23, real-estate 10); backend untouched (`pytest -q`
  baseline **518 passed**, migrations 14 revisions/head `c4a7e2f1d9b3`, mypy 77 files);
  `git diff --check` clean.
- **Headless Chromium (built SPA served single-port by FastAPI with temp SQLite; seeded gold
  coin, jewellery and cash assets after a metal-rate override; external Google Fonts aborted):**
  Dashboard Asset Allocation legend showed separate **Silver / Gold Coins** (`6.1%`) and
  **Jewellery** (`93.4%`) slices plus **Cash** (`0.5%`, `View assets in Other`), with no
  "Gold & Silver" label; donut slice aria-labels and legend rows pointed to distinct
  `/assets?category=coins` and `/assets?category=jewellery` drill-downs; `/assets?category=coins`
  showed only the gold coin with `Silver / Gold Coins (1)` and `Jewellery (1)` filter pills;
  `/assets?category=jewellery` showed only the gold chain; the Add asset **Asset class (for
  charts)** dropdown listed **Silver / Gold Coins** and **Jewellery** (no "Gold & Silver");
  opening Add asset from the **Silver / Gold Coins**, **Jewellery** and **Other** filters
  prefilled category **Gold**, **Jewellery** and **Other** respectively (helper unit test covers
  every group including All → Real estate);
  390px Dashboard had no horizontal overflow and still rendered both labels; **0 page errors**
  (expected external-font `ERR_FAILED` network messages excluded; no application console errors).
- **Limitations:** headless Chromium only; no live screen reader/physical device; backend
  allocation classes remain frontend-derived (`details.asset_class` is JSON metadata), so no
  backend tests/migration were needed. Existing explicit `gold` overrides stay valid and now
  display as Silver / Gold Coins.

### Per-member investment sub-ledgers validation (2026-12-26, issue #39, no migration)

Actual results after adding derived per-member investment sub-ledgers over the existing
`investment_transactions` ledger + current `owner_allocations` (no table/column/index/migration;
Alembic head unchanged `c4a7e2f1d9b3`, 14 revisions / 25 tables):

- **Implementation:** pure domain helpers in `domain/investments.py` (`parse_member_shares`,
  `allocate_by_shares`, `summarize_member_investments`, `xirr_with_coverage`), read-only
  service `services/investments.py::get_investment_member_ledgers`, schemas
  `InvestmentMemberLedgersOut`/`InvestmentMemberLedgerOut`/`InvestmentLedgerTotalsOut`/
  `InvestmentLedgerReconciliationOut`, and `GET /api/v1/assets/{id}/investment-ledger` (alias
  `/investment-ledger/member-ledgers`, optional case-insensitive `?owner=`). Existing
  `GET /assets/{id}/investment` response and JSON/CSV export schemas are unchanged; member
  breakdowns are recomputed on read. `AssetDetail.tsx` adds the **By family member** panel
  (roving-tabindex tabs with arrow/Home/End keys, member stats/tally, read-only statement,
  loading/error/unassigned/inactive/partial/empty states); pure helpers in
  `src/investmentLedger.ts`; styles in `theme.css`; `npm run test:ledger` wired into
  `package.json`, `Justfile` and `.github/workflows/ci.yml`. Docs updated (`INVESTMENT_LEDGER`,
  `API_AND_MCP`, `LLD`, `DESIGN_GUIDE`, `TODO`, `DEVELOPMENT`, this file, `CHANGELOG`).
- **Automated checks run in the worktree:**
  - `.venv/bin/ruff check src tests` — all checks passed.
  - `.venv/bin/mypy src` — success, no issues found in **77 source files**.
  - `.venv/bin/pytest -q` — **537 passed** (518 baseline + 12 new domain tests + 7 new
    integration tests; existing investment-ledger/owner/export/import suites unchanged).
  - `npm --prefix apps/web run typecheck` — clean.
  - `npm --prefix apps/web run build` — passed (only the existing >500 kB chunk-size advisory;
    SW stamped `6b78d85565c30a50`).
  - `npm --prefix apps/web run test:navigation` — 4 passed; `test:sw` — 14 passed; `test:chart`
    — 12 passed; `test:donut` — 23 passed; `test:realestate` — 10 passed; `test:classes` — 7
    passed; new `test:ledger` — **6 passed** (`resolveMemberLedger`, `pruneSelectedMember`,
    `nextMemberTabIndex`, `ownershipNotice` incl. fractional/fallback cases,
    `xirrCoverageCaption` incl. `(false, 3)` plural).
  - `git diff --check` — clean; `alembic heads` — `c4a7e2f1d9b3 (head)`; no files added/changed
    under `migrations/` (14 revision files, 25 application tables).
- **Review fixes (Important 1–2, Minor 3–6):**
  - Legacy partial (`total_share < 100%`) redemption cost removal is now scaled by the same
    ownership factor (`round_half_up(cost_removed × total_share ÷ 100)`) before member cost
    apportionment, fixing distorted member invested/realised balances (e.g. `{"A":10}` with
    100 contribution / 40 redemption at no gain now gives A contribution 10, redemption 4,
    invested 6, value 6, realised 0; 50/25 gives 50/25/30/15 and realised 0).
  - Reconciliation/member share percentages use a precision-preserving formatter instead of
    1-decimal rounding: validated values stay one-decimal (`"100.0%"`), fractional legacy
    splits report `"99.99%"` with `"0.01%"` unallocated or `"100.05%"` over-allocated, and
    tiny non-zero shares/remainders are not collapsed to `0.0%`/`100.0%`; frontend
    `ownershipNotice` also defensively avoids "0.0% is unallocated"/"100.0% (above 100%)" and
    is tested with fractional inputs.
  - Member tabs now all reference one stable existing `investment-member-panel` IDREF (no
    dangling `aria-controls` for inactive tabs); `selectedMember` is pruned when its owner is
    removed so re-adding that owner later cannot resurrect the old selection; roving-tab
    keyboard logic is extracted to `nextMemberTabIndex` with Node tests.
  - Added unit coverage for partial/fractional redemption cost basis, embedded-loss redemption
    (cost removed > redemption / negative realised gain), negative member XIRR, seven-owner
    larger rounding sequences, and fractional formatting plus integration tests for
    fractional partial (`99.99%`/`0.01%`) and over (`100.05%`) imports; docs corrected
    (value-update wording now notes rounded 0-paise deltas for tiny holders and partial cost
    scaling).
- **New tests:**
  - `tests/unit/domain/test_investments.py` — 12 new tests: 50/50 member statement
    reconciliation + XIRR/coverage, 33/33/34 three-owner largest-remainder rounding with no
    drift and cost-basis reconciliation, capped redemption preventing a negative member
    balance in an Alabama-paradox-style rounding case, loss/value-update allocation with no
    negative balances, value-update-only null simple return/XIRR + unassigned/empty members,
    deterministic alphabetical penny ties and legacy partial/fractional/over-100 allocations,
    partial and fractional partial redemption cost-basis scaling, fractional `format_share_pct`
    boundaries, embedded-loss redemption/negative realised gain, negative member XIRR, and
    seven-owner larger rounding sequences.
  - `tests/integration/test_investment_member_ledgers_api.py` — 7 tests: 60/40 split
    reconciliation/household equality/member values/cost basis/realised gain/XIRR coverage/
    statement rows/alias/`?owner=` case-insensitive filter/ownership rescale to 50/50/
    Unassigned clearing keeping household unchanged; three-owner rounding + inactive owner
    flag/filter + archived asset readability; gift value-update-only + empty budget + unassigned
    + full redemption zero-value histories; non-ledger 400/missing 404/unauthenticated 401/
    cross-household 404/bearer `wealth:read` 200/write-only 403/malformed bearer 401; JSON
    backup + CSV `investment_transactions` header contract and export→replace-import
    round-trip deriving identical member ledgers; legacy partial (85%, `reconciles: false`,
    residual unallocated) and over-100 (120%, normalised `reconciles: true`) JSON imports;
    fractional partial (`33.33×3` = `99.99%` / `0.01%`) and fractional over (`33.35×3` =
    `100.05%`) share formatting and member share percentages.
- **Headless Chromium** (built SPA served single-port by FastAPI on temp SQLite; seeded
  60/40 NPS ₹1,20,000 value with 4 entries, Unassigned stocks ₹25,000, inactive-owner EPF
  ₹5,500, empty-history EPF, fractional-partial `33.33×3` and fractional-over `33.35×3`
  assets, and metal-rate override; Chromium at `/usr/bin/chromium`, Playwright-core, external
  non-app request errors filtered): **44/44 checks passed** —
  - 60/40 NPS showed two tabs `Aravindh 60.0%` / `Jothika 40.0%` and household ledger still
    visible (`₹1,20,000`); Aravindh panel showed share value `₹72,000`, invested/remaining cost
    `₹60,000` (`₹90,000` contributed), total gain `₹18,000`, simple return `20.0%`, XIRR `23.4%`
    with `4 dated flows`, tally `₹36,000` redeemed/`₹6,000` realised, and a 4-row newest-first
    statement starting `15/10/2026 Redemption … −₹36,000`; clicking Jothika showed `₹48,000`
    share value, `₹40,000` invested, `₹60,000` contributed, `₹24,000` redeemed, `₹4,000`
    realised and `₹12,000` gain.
  - Keyboard `ArrowLeft`/`ArrowRight`/`Home`/`End` changed the selected tab and moved focus
    with roving `tabindex`/`aria-selected` semantics.
  - Inactive owner asset showed `Maya 100.0%`, `Inactive` badge, `inactive owner` meta, `₹5,500`
    value and `₹5,000` invested; Unassigned asset showed the explicit unassigned message, zero
    member tabs and the household `₹25,000` unchanged; empty-history asset showed Jothika's
    empty-transaction state and `no dated cash flows` XIRR caption.
  - Widths 1440/1280/1024/768/390 on both allocated and unassigned views had no document/body
    horizontal overflow (`scrollWidth == innerWidth`) and the panel stayed within the viewport;
    390px member tabs were 40px-high touch targets.
  - axe-core (`wcag2a`, `wcag2aa`, `wcag21a`, `wcag21aa`, `best-practice`) reported **0
    violations** at 1440px for allocated/unassigned/inactive-owner views and at 390px for
    allocated/unassigned views; **0 page errors**, **0 application console errors**.
  - An ownership change made externally via `PATCH /assets/1/owners` to 50/50 reflected after
    page reload: tabs showed 50.0% each with `₹60,000` value, `₹50,000` invested and `₹75,000`
    contributed.
  - All member tabs referenced the single existing `investment-member-panel` IDREF (no
    dangling `aria-controls`, one active tabpanel); fractional-partial asset showed
    `Partial ownership`, `Ownership shares total 99.99%; 0.01% is unallocated.` and `33.33%`
    member shares; fractional-over asset showed `Over-allocated`,
    `Ownership shares total 100.05% (above 100%).` and `33.35%` shares.
  - Removing the selected Jothika owner through the Edit asset ownership editor fell back to
    Aravindh (the remaining member); re-adding Jothika at 50/50 left Aravindh selected rather
    than resurrecting the stale Jothika selection.
- **Caveats:** headless Chromium only (no live screen reader/physical mobile); SQLite test
  database only (no live PostgreSQL run — no SQL/schema changes in this feature); per-member
  sub-ledgers use the current ownership split retrospectively (no per-entry owner column or
  historical ownership snapshots), so changing a split rescales historical member flows while
  household totals/monthly snapshots stay as recorded; legacy JSON-imported partial/over-100
  allocations follow the documented rules; XIRR inherits existing `domain/returns.py`
  solution/rounding behaviour; MCP tools do not expose these read endpoints yet.

### Real-estate current rate per sq.ft. valuation validation (2026-12-26, issue #35, no migration; review fixes included)

Actual results after adding area × current-rate valuation and dated rate history in existing
`assets.details` JSON and applying the review fixes below (migration head unchanged
`c4a7e2f1d9b3`, 14 revisions; no new migration, columns or tables by this branch):

- **Implementation (post-review):**
  - `domain/real_estate.py` validates/normalizes `details.area_sqft` (finite Decimal > 0,
    ≤ 10,000,000, at most 6 decimals, canonical int/float) and `details.rate_paise_per_sqft`
    (positive integer paise 1–1,000,000,000; rate requires area); computes
    `current_value_paise = round_half_up(area × rate)` with Decimal/paise precision and caps
    computed value at 9,000,000,000,000,000 paise (JS-safe). Optional `rate_history` requires
    a list of `{on, rate_paise_per_sqft, note?}` objects (≤500 unique non-future ISO dates,
    notes ≤200 chars, unknown keys rejected; input order flexible, normalized ascending).
    `upsert_rate_history` replaces same-date entries preserving an existing note unless a new
    note is supplied. Other details keys are preserved.
  - `services/assets.py`: rate-driven real estate is server-authoritative on create/update;
    `current_value_paise` omitted/0 or exact computed value accepted on both create and PATCH
    (divergent manual value 400), future `valuation_on` rejected for rate-driven create/PATCH
    (legacy no-rate future dates still allowed). Real-estate `PATCH details` **merges**
    supplied keys into stored details with explicit `null` clearing (area-only edits preserve
    rate/cost fields; clearing rate returns to manual mode with history retained), and
    switching a category into `real_estate` with details omitted re-validates stored details
    (malformed stored fields raise 400 instead of being swallowed), rejects a stored future
    `valuation_on` when the resulting value is rate-driven, and otherwise recomputes,
    rejecting divergent values. Rate/area/explicit valuation-date changes update
    `valuation_on`, append `asset_valuations` (`source="rate"`, note `Area … sq.ft ×
    …/sq.ft`) and audit `asset.updated` + `asset.valued` for active **and archived** assets;
    sold rate-driven assets skip recomputation/valuation/rate audits, keep
    `current_value_paise=0`, and reject PATCH keys `details`/`current_value_paise`/
    `valuation_on` including explicit `null` while metadata PATCH remains allowed. Removing
    rate returns to manual valuation (history retained). The 500-entry history cap rejects
    over-cap explicit payloads and automatic appends without partial writes. `update_asset`
    reads the asset with `SELECT ... FOR UPDATE` (`_asset_for_update_query`; SQLite ignores
    it, PostgreSQL SQL compile verified, no live PG run). `record_valuation` rejects
    rate-driven real estate; net worth, owner-share lists, XIRR, stale age, disposal and
    snapshots read the stored derived value unchanged.
  - `services/export_import.py`: JSON import validates/normalizes real-estate details and
    computed values only when rate/rate-history fields are present; active/archived assets
    require `current_value_paise == computed`, sold rate-driven assets require and preserve
    `current_value_paise == 0` (no override), and older backups without rate fields preserve
    raw legacy details (including invalid/over-precision/zero area) with manual values. CSV
    export/templates/import carry `details` JSON; CSV rows go through `create_asset`, so
    strict area/rate validation and rate computation always apply (row/column errors for
    rate-without-area, >500/duplicate/future history, or divergent current values).
  - Frontend: `src/realEstate.ts` exact BigInt half-up helpers and `canUpsertRateHistory`;
    `upsertRateHistory` preserves same-date notes when a blank note is submitted and no
    longer silently trims at 500 (panel shows a role=alert cap error). Add/Edit real-estate
    forms add "Current rate (₹ per sq.ft)"; current value becomes read-only with live exact
    preview when a rate is entered. Edit sends explicit nulls for cleared area/rate/asset
    class (matching merge semantics) and preserves existing rate history. Asset detail summary
    shows Area, Current rate and Rate valuation; Property rate panel sends rate/history
    updates, sends `valuation_on` when rate or date changes (same-rate/new-date updates
    valuation/audit consistently), resets date to today after save, and renders newest-first
    Rate history. Sold assets show a metadata-only Edit form (name/owner/acquired date/notes)
    with locked value/property fields hidden and an explanatory notice; it PATCHes only
    allowlisted metadata. Legacy assets keep manual valuation; area-less properties show
    guidance. Theme read-only background uses `var(--surface-soft)`.
- **Automated checks run in the worktree:**
  - `.venv/bin/ruff check src tests` — all checks passed.
  - `.venv/bin/mypy src` — success, no issues found in **77 source files**.
  - `.venv/bin/pytest -q` — **518 passed** (466 baseline after #64/#37 + 33
    `tests/unit/domain/test_real_estate.py` domain tests + 19
    `tests/integration/test_real_estate_rate_api.py` integration tests).
  - `npm --prefix apps/web run typecheck` — passed.
  - `npm --prefix apps/web run build` — passed (stamped SW `17984658c16f65fd`; only existing
    >500 kB chunk-size advisory).
  - `npm --prefix apps/web run test:navigation` — 4 passed; `test:sw` — 14 passed;
    `test:chart` — 12 passed; `test:donut` — 23 passed; `test:realestate` — **10 passed**
    (new `apps/web/tests/realEstate.test.mjs`, wired into `package.json`, `Justfile ui-test`
    and CI frontend job).
  - `git diff --check` — clean; `alembic heads` — `c4a7e2f1d9b3 (head)`, 14 revisions.
- **New/updated coverage (33 unit + 19 integration + 10 Node):**
  - Unit/integration: area/rate normalization, bounds, half-up precision, rate history
    sorting/limiting/duplicates/future/note/unknown-key validation, unknown detail
    preservation; rate-driven create/validation/computed value/preserved costs/seeded history/
    net worth/owner-share scaling/audit; legacy no-rate manual values + valuations; PATCH rate/
    area recomputation, same-date upsert/preserved note when omitted, `source="rate"`
    valuations and audits, manual valuation/divergence/future-date rejection, explicit-null
    rate removal; **sold rate-driven metadata PATCH keeps value 0, rejects details/value/
    valuation PATCHes, and JSON export→import round-trips sold value 0 (nonzero sold import
    rejected)**; future `valuation_on` create/PATCH rejection (and legacy no-rate future
    allowance); **category switch to other and back recomputes from stored details / rejects
    divergence**; **category switch from malformed `other` details to real estate returns
    400 (no swallowed DomainError), and stored future `valuation_on` on `other` is rejected
    when switching into real estate (then corrected with a non-future date)**; **merge PATCH
    area-only, area+rate, null-cleared cost/rate**; **archived rate change appends valuation/
    audit while excluded from net worth**; **history cap 500 rejects automatic append without
    partial write and permits same-date replacement**; **same-date API rate update preserves
    history note and PATCH current_value 0 computes**; **sold metadata edit allows name/
    notes/acquired_on/owner_allocations while details/current_value/valuation keys (including
    explicit null) return 400**; **legacy JSON import with malformed/over-precision/zero area
    and no rate fields preserved**; CSRF 403, agent bearer update/audit, cross-household 404;
    disposal; CSV template/export/import rate details and preview row/column errors + atomic
    rollback; PostgreSQL compiled `SELECT ... FOR UPDATE` lock assertion.
  - Node (`realEstate.test.mjs`): exact BigInt half-up boundaries (0.5 paise → 1,
    0.499999 → 0, 0.000001 sq.ft × rate), six-decimal areas, leading zeros, exact max value
    and overflow rejection, area/rate parsing bounds, rate history sorting/filtering,
    same-date note preservation, chronological append without silent trimming, 500-entry cap
    helper (same-date replacement allowed).
- **Headless Chromium verification (actual):** `playwright-core` 1.66.1 + `/usr/bin/chromium`
  headless against the built SPA served single-port by FastAPI with a fresh seeded SQLite
  household (rate-driven `Lakeview Flat` 1,200.5 sq.ft × ₹5,000/sq.ft with 30-day-old rate
  history, legacy manual `Old Plot` 900 sq.ft; metal rates seeded). All artifacts stayed
  under `/tmp/opencode`; no committed browser E2E test.
  - **60/60 checks passed:** Add form rate-without-area validation error, read-only computed
    current input `4000000` for 1,000 sq.ft × ₹4,000, hint total cost/current value; created
    detail showed ₹40,00,000, 1,000 sq.ft, ₹4,000/sq.ft, Rate valuation and seeded history;
    Edit form loaded ₹4,000 rate, read-only preview ₹45,00,000 at ₹4,500, hint updated,
    saving updated detail and replaced same-day history entry; **clearing rate in Edit made
    current value editable, PATCHed explicit null, returned to manual ₹50,00,000 while
    keeping area/cost fields and Rate history**; seeded detail showed initial equation and
    1-entry history; invalid rate `0` alert left value unchanged; rate panel live preview
    `Area × rate = ₹66,02,750`, update to ₹5,500 saved notice/value and appended second dated
    history entry with note; **second same-date blank-note update succeeded and preserved
    "Broker quote"**; legacy `Old Plot` kept ₹18,00,000/manual valuation form and offered
    first rate with empty history; **sold `Sold Rate Flat` detail showed ₹0/Sold, Edit opened
    a metadata-only form explaining the lock, hid category/rate/current fields, kept name/
    owner/acquired/notes, PATCHed only `{name, acquired_on, notes, owner_allocations}` (no
    details/current_value/valuation_on), kept ₹0 after save/reload and showed no Property
    rate panel; 390px sold edit form had no overflow and axe 0**; 1440px and 390px detail/
    edit/add had no horizontal overflow, mobile rate input 16px font, Update rate button
    40px height; axe WCAG A/AA + best-practice **0 violations** on 1440 rate detail, 1440
    updated rate detail, sold edit (1440/390), 390 rate detail, 390 edit form, 390 add form;
    0 page errors and 0 console errors.
- **Limitations/caveats:** headless Chromium only (no live screen reader, physical mobile
  device, Firefox/Safari); axe is automated only. UI can add/correct a dated rate entry and
  shows a cap error at 500 entries, but removing arbitrary older history rows still requires
  API/import replacement; no automatic market-rate lookup/benchmark feed; historical
  month-end snapshots are not recalculated retroactively; live PostgreSQL was not run
  (no migration/schema change; lock SQL compiled for PostgreSQL and tested, SQLite ignores
  `FOR UPDATE`).

### Jewellery inventory + live metal valuation + asset images validation (2026-12-26, issue #64)

Actual results after adding category `jewellery`, platinum/silver-800 rates, `asset_images` uploads
and migration `c4a7e2f1d9b3`:

- **Automated checks:** `.venv/bin/ruff check src tests` clean; `.venv/bin/mypy src` clean
  (76 source files); `.venv/bin/pytest -q` → **453 passed**; `npm --prefix apps/web run typecheck`
  clean; `npm --prefix apps/web run build` succeeded (only the existing chunk-size advisory);
  `npm --prefix apps/web run test:navigation` (4), `test:sw` (14), `test:chart` (12),
  `test:donut` (23) all pass; `git diff --check` clean.
- **New automated coverage:** `tests/unit/domain/test_metals.py` (gold direct/derived,
  silver 925/800, platinum 999/950/900 derived + missing, jewellery quality mapping/defaults,
  value rounding); `tests/integration/test_jewellery_api.py` (create/quality combos/validation,
  server-computed value + update revalue, manual current value/valuation rejected, missing
  platinum/gold-silver unavailable state and exclusion from net worth/owner share/snapshots,
  re-enable on override, archive/restore, category filter, audit, XIRR, no misleading reminder,
  JSON export/merge, CSV export/import round-trip, unavailable clear/revalue);
  `tests/integration/test_jewellery_rates.py` (platinum GoodReturns parser intro/table/error,
  URL derivation/override, optional platinum fetch tolerance, refresh revalue and clearing);
  `tests/integration/test_asset_images_api.py` (upload/list/serve headers/delete + file removal,
  SVG/HTML/mismatch/empty/too-large/count-limit validation and atomic failures, tenant isolation,
  CSRF/unauthenticated, bearer read/write scope checks, traversal-corrupt DB filename 404, orphan
  cleanup, export metadata without binaries, merge skip count, replace cleanup of rows/files);
  `tests/integration/test_jewellery_migration.py` (fresh upgrade, existing data preservation,
  batch downgrade to `b6d1f4a9c8e2`, re-upgrade, FK/index/unique checks, PostgreSQL/SQLite model
  DDL compile; `asset_images` also enforces unique `(asset_id, sort_order)`). Existing OAuth/password-reset/loan-recast migration tests now target head
  `c4a7e2f1d9b3`; CSV/export/reminders/net-worth suites still pass unchanged. Review-hardening
  tests cover archive→rate change/missing→restore revaluation, partial details PATCH merge +
  explicit asset_class clear, owner/view filtered unavailable flags and aggregate exclusion,
  invalid override values (blank/zero/negative/non-numeric/NaN/Infinity/over-precision),
  weight decimal-string precision/rounding, disposal-without-buy-price rejection, sold-jewellery
  import preserved at 0/no date, strict GoodReturns platinum fixtures (950-only, mixed metal,
  per-10g, ambiguous table) + fetch-exception tolerance, MCP serializer/create_asset signature
  parity, upload body cap (declared + streamed 413), capacity preflight, `0700`/`0600`
  permissions, uploads-dir file startup validation, safe archive restore (traversal/absolute/
  symlink/corrupt rejection + staging swap/rollback/permissions), CLI `uploads-restore` and
  `cleanup-uploads`, and backup/restore script syntax/safe-helper checks.
- **Headless Chromium smoke** (`/usr/bin/chromium`, production SPA build served by FastAPI with
  temp SQLite DB + temp `WT_UPLOADS_DIR`; temp script under `/tmp/opencode` not committed,
  **67 checks passed** after review hardening, 0 page/console errors): Assets Jewellery filter pill + count; dashboard
  Gold & Silver allocation; add-jewellery dependent quality options/defaults (gold 22K/24K/18K
  default 22K; silver 999/925/800 default 999; platinum 950/999/900 default 950), weight hint
  ("excluding stones and other materials"), live value/gain preview, create; detail fields/
  gallery empty state; unsupported file client error (text rejected before upload); two-PNG
  multi-upload with notice/remaining slots/content rendering; preview `Sheet` + Escape focus
  restore; delete + reload persistence; edit prefill + metal change resetting quality + live
  revaluation/loss display; Settings Platinum 999 override; clearing platinum shows detail/list
  "Unavailable" + explanatory message + "Rate unavailable" (no ₹0, no stale badge) and restoring
  ₹2,700 revalues to ₹10,270.27; archive → change rate while archived → Restore recomputes
  the live value (₹11,100 → ₹22,222.22) and persists; dynamic upload limits load from
  `/api/v1/uploads/config`; overflow checks at 1440/1280/1024/768/390 on Assets list,
  detail with gallery, restored detail and edit form; axe-core 0 WCAG A/AA violations at 1440
  and 390 on list, add form, detail/gallery, preview sheet, edit form and restored detail.
  Screenshots stored only under `/tmp/opencode/jewellery-ui/shots`.
- **Migration:** SQLite fresh upgrade/downgrade/re-upgrade + existing data preservation tested;
  PostgreSQL/SQLite model DDL compiled (Numeric(12,2), FK/unique/indexes) and offline
  `alembic upgrade b6d1f4a9c8e2:c4a7e2f1d9b3 --sql` against a PostgreSQL URL generated valid
  static DDL (ALTER TABLE/Numeric, CREATE TABLE asset_images, indexes, unique/fks incl.
  unique `(asset_id, sort_order)`). Live PostgreSQL execution was not run (no PostgreSQL
  service in this sandbox).
- **Caveats / not verified here:** no live GoodReturns platinum page fetch was attempted (network
  provider parsing tested with fixtures; optional platinum failure/unparseable/ambiguity
  tolerance tested and documented); Docker Compose volume mount and `scripts/backup.sh`/
  `restore.sh` runtime flow were validated by YAML/docs/`sh -n` syntax, script content checks,
  and host-temp-dir tests of the Python archive validation/staging/swap helper plus
  fake-`docker` temp-root tests of `scripts/backup.sh`/`restore.sh` (backup stops/dumps/archives/
  restarts in order; restore validates before stopping/changing anything, restores valid
  archives, and leaves uploads/database untouched on tar-slip/corrupt archives), not by running
  real Docker/pg_dump/restore in this sandbox; upload tests use magic-byte payloads while Chromium
  used a real 1×1 PNG; image upload uses XHR progress UI (progressbar verified in code; local
  upload completed too fast to capture an intermediate percentage assertion); concurrent
  upload limit protection is enforced by PostgreSQL row locking + unique `(asset_id, sort_order)`
  but not exercised against live PostgreSQL; HEIC/GIF/PDF attachments, image captions/reordering
  and object storage remain follow-ups. No automated browser E2E was added to CI (smoke script
  was temporary).

### Asset ownership split editing validation (2026-12-26, issue #37)

Actual results after adding edit/correction of owner split percentages on existing assets
(no migration added; Alembic head remains `c4a7e2f1d9b3`, 14 revisions):

- **Implementation:** `PATCH /api/v1/assets/{id}` now validates/canonicalizes
  `owner_allocations`; new `GET/PATCH /api/v1/assets/{id}/owners` endpoints expose the split
  (PATCH accepts wrapped `{ "owner_allocations": {...} }` or a direct owner-name mapping and
  returns `AssetOut`). Shares are whole-number integer percentages: `{}` is an intentional valid
  Unassigned state; non-empty splits require existing household owners (existing active or
  inactive household owners are accepted on create/update, consistent with ledger/CSV
  resolution; UI restricts new rows to active members; names canonicalized via ordered Unicode
  `casefold`, with legacy ambiguous casefold-duplicate owner names rejected by DB-order-
  independent detection), no duplicates, max 100 rows, positive 1–100 shares totaling exactly
  100. Floats/strings/booleans/fractions return 422 via strict integer schemas; semantic errors
  return 400 `DomainError` without mutating state. `POST /assets` and CSV `assets` import apply
  the same rules; JSON export/import intentionally accepts any finite numeric shares 0–100 per
  entry and preserves stored allocations as-is (zero/partial/fractional values from legacy or
  new backups). Ownership changes write `asset.owners_updated` with before/after allocations and
  actor/source: ownership-only changed PATCH writes only it, metadata-only PATCH writes
  `asset.updated`, combined edits write both, and ownership-only no-op/empty PATCH writes none
  (metadata + unchanged ownership writes only `asset.updated`). Update paths lock the asset row
  on PostgreSQL (`SELECT ... FOR UPDATE`; SQLite ignores it and remains last-writer-wins), so
  concurrent edits serialize and audit before/after stays current. Current net-worth/owner-
  filter/custom-view totals and lists recompute on read immediately; historical monthly
  snapshots are untouched; business ledger capital is unaffected; loans/insurance have no split
  allocations. Single↔multi↔Unassigned conversions and archived/sold edit behavior are
  supported (archived/sold remain excluded from active totals; sold cannot be restored). UI adds
  the always-visible ownership summary + **Edit ownership** entry point and a labelled
  Owner/Share row editor with add/remove, auto remaining/100-on-remove-to-single, live total
  feedback, client+server validation, focus handling, Unassigned/Make unassigned and preserved
  single-owner flow; CSV import hint explains split rules.
- **Automated checks:** `ruff check src tests` clean; `mypy src` clean (76 source files);
  `pytest -q` — **466 passed** (453 base after #64 + 13 new tests in
  `tests/integration/test_asset_owner_splits_api.py`); `npm --prefix apps/web run typecheck`
  clean; `npm --prefix apps/web run build` clean (existing chunk-size advisory only);
  `test:navigation` 4 passed, `test:sw` 14 passed, `test:chart` 12 passed, `test:donut` 23
  passed; `git diff --check` clean. No migration added; `alembic` head verified unchanged at
  `c4a7e2f1d9b3` (14 revision files).
- **New tests (`tests/integration/test_asset_owner_splits_api.py`):** net worth/owner-filter/
  custom-view and owner-scoped asset-list recalculation before/after edit (including only-
  `view_id` and only-`owner` asset-list queries with expected scaled values, plus owner+view
  400 conflict); canonicalization and audit summary/before/after/source; single→multi→single→
  Unassigned; no-op ownership-only PATCH (asset and dedicated endpoints) and empty PATCH write
  no audit; metadata-only writes `asset.updated`; combined edit writes both
  `asset.updated` + `asset.owners_updated`; metadata + unchanged ownership writes only
  `asset.updated`; single-lot gold ownership-only no-op/changed/combined and normal metal-lot
  edit/audit regression coverage (caller-supplied fields captured before internal metal details
  normalization); JSON export/import round-trip; validation (total ≠100, zero, negative, >100,
  duplicates incl. case/whitespace, unknown/cross-household, blank/over-long names, >100
  allocations, fractional/string/bool/None shares 422) with unchanged state on failure; create
  validation and explicit `{}` Unassigned asset; CSRF/tenant isolation; existing inactive owner
  accepted on create/update; Unicode casefold matching/uniqueness and legacy ambiguous owner
  rejection (asset allocation and income resolution); archived edit + restore; sold-asset
  ownership metadata edit staying sold/unrestorable and excluded from net worth; business
  `owner_allocations` edit leaving ledger capital/by-owner/net-worth unchanged; direct bearer
  read/write scope (403 read-scope PATCH, 200 write PATCH, agent actor/source); service-level
  normalization/audit/no-op/errors; independent half-up rounding (`101 paise × 50% = 51`) and
  custom view combined totals; PostgreSQL `SELECT ... FOR UPDATE` lock statement compile; CSV
  `assets` template/import rules (zero/partial/bad-total/duplicate-canonical-owner row errors,
  valid canonical split commit); JSON import preserving zero/partial/fractional legacy
  allocations (and strict API rejection of them until corrected).
- **Headless Chromium (`/usr/bin/chromium`, production build served by FastAPI with temp SQLite
  and seeded metal rate, scripts under `/tmp/opencode`):** 1440×900 and 390×844 runs passed
  with **0 page errors, 0 console errors, 0 axe WCAG 2.1 AA violations and no horizontal
  overflow**. Verified: detail ownership summary; Edit ownership opens editor and focuses first
  owner select; 2 initial rows; add/remove third owner; live over-100 feedback; client validation
  blocks save and leaves API at 60/40; save 30/70 updates summary, API and owner net worth
  (Jothika ₹7,00,000, Aravindh ₹3,50,000), and Assets owner filter shows Jothika's share;
  single-owner asset converts to Jothika 100% and clears to Unassigned via the single-row
  option; Cancel restores focus to Edit asset; 390px save 50/50, remove-to-single auto-100 and
  save work; screenshots saved only to `/tmp/opencode/shots/owner-splits-*.png` (not committed).
- **Caveats:** no DB migration or schema change; JSON import intentionally stays compatible with
  stored numeric allocations and can also introduce zero/partial/fractional allocations from new
  backups rather than rejecting them (API/CSV/UI enforce strict positive whole-number 100%
  splits); monthly snapshots remain household-level historical rows (no per-owner snapshot
  rewrite); business `owner_allocations` remains metadata and does not redistribute ledger
  capital; loans/insurance are unchanged; PostgreSQL row-lock SQL is compile-verified but live
  concurrency was not exercised on PostgreSQL (SQLite is single-writer/last-writer-wins);
  automated CI browser E2E is not run in this sandbox.

### Asset allocation donut interaction validation (2026-12-26, issue #60, review hardening included)

Actual results after making the Dashboard allocation `DonutChart` interactive and applying the
review hardening (no backend, migration or unrelated net-worth chart changes; `DonutChart` is
only consumed on Dashboard and its actions reuse the existing Assets `?category=` filters):

- **Implementation:**
  - Hover/focus highlights the active slice (active opacity `1`/stroke `24px`, neighbours
    dimmed to `0.32`) and renders a breakdown tooltip with category label, full Indian-grouped
    INR amount, canonical share % and grouped action text (`View assets in Real Estate`,
    `... in Other`, etc.). Gold & Silver, Cash and Other explicitly map to the Assets **Other**
    group (`?category=other`) and say so in slice aria labels, legend `sr-only` action text and
    tooltip actions. Legend rows drive the same highlight/tooltip on hover/focus while keeping
    normal click navigation, and share the exact formatted percentage with the tooltip
    (computed once from the visible-slice total via `formatDonutShare`; normalize helper does
    not re-divide already-normalized fractions).
  - Keyboard focus shows a distinct high-contrast focus-visible double ring drawn with the
    slice geometry (2px `--primary-dark` outer stroke at width 34 plus a 3px white gap at width
    30) instead of relying on a 2px same-color width bump. One roving tab stop uses
    ArrowLeft/Right/Up/Down + Home/End; Enter/Space and assistive-tech synthetic clicks
    (`detail === 0` or zero/non-finite coordinates) open the active/focused slice's filtered
    Assets list. Concise slice aria labels (`Label: ₹amount, share% share. View assets in X`)
    are associated via `aria-describedby` with an `sr-only` keyboard instruction element; the
    visual tooltip is not referenced a second time, avoiding duplicate announcements.
  - Interaction state is pure (`apps/web/src/donutInteraction.ts`) with separate hover,
    keyboard focus, focus-inside, dismissed and last-touch-tap fields. Pointer leave restores
    the keyboard-focused slice unless Escape dismissed it; pointer hover temporarily previews
    a slice; Escape hides without moving focus; arrows/Enter reopen; blur moving focus between
    sibling slices is ignored so touch switching A→B arms B and the next tap on B activates;
    mouse outside pointerdown clears active state while preserving focus; touch outside
    pointerdown blurs and clears active state plus stale double-tap state; `pointercancel`
    resets the pending touch tap. Pointer type resets after each click so a synthetic click
    after a touch pointerdown still activates the focused slice, and default action labels are
    resolved at render time so prop changes update labels without stale memoized items.
    Data changes reset in a `useLayoutEffect` keyed by slice identity, restore roving focus if
    the chart had focus and the slice still exists, and truncate stale refs.
  - Tooltip is a fixed portal inside `<main>` (not clipped by cards), `pointer-events: none`,
    `z-index: 90` above the `z-index: 40` topbar, with wrapping (`max-width: min(260px,
    100vw - 16px)`, `overflow-wrap: anywhere`). Placement derives the measured topbar bottom
    (+8px gap; pure fallback 56+8px), flips below when above collides with the header and there
    is room, and otherwise selects the side with more available vertical space before clamping
    inside the viewport. No native `<title>`, no unused `data-placement` attribute and no
    non-animating tooltip transition remain. Shared constants drive viewBox size, center,
    radius and start rotation. Mobile donut is larger (124px <=768px, 116px at 390px) and
    legend rows are 40px touch targets.
  - Empty/zero, single full-circle, many tiny (`<0.1%` formatted) and long-label cases are
    handled via pure helpers.
- **Committed tests:** `apps/web/src/donutChart.ts` + `apps/web/src/donutInteraction.ts` with
  **23 Node tests** across `apps/web/tests/donutChart.test.mjs` (10: normalized/fallback shares
  and no re-normalization, shared constants, dash offsets/angles/midpoints, single full
  circle, tiny slices (`<0.1%`), contiguous angle hit-testing for many/zero slices and
  bounds/non-finite points, viewport clamping/flipping, both-sides-blocked roomier-side
  fallback and custom header clearance) and `apps/web/tests/donutInteraction.test.mjs` (13:
  initial/hover/focus/external priority, pointer leave restores focus, Escape dismissal
  persistence + arrow reopen, focus/blur, touch first/second tap + focus between tap/click +
  mouse click, touch A→B→B with intra-chart blur/focus, outside pointerdown touch/mouse focus
  behavior, pointercancel reset, keyboard roving/bounds/activation keys, synthetic activation
  and synthetic click-coordinate detection after touch state, default action-label
  resolution, identity-based data-change reset).
  `npm run test:donut` runs both files and is wired into `apps/web/package.json` (`npm test`),
  `Justfile` `ui-test` and `.github/workflows/ci.yml`.
- **Headless Chromium verification (actual):** `playwright-core` 1.66.1 driving
  `/usr/bin/chromium` (Chromium 159 headless); production `vite build` served single-port by
  FastAPI with a seeded SQLite copy (15 active assets across 7 classes: Real Estate 92.8%,
  Gold & Silver 2.4%, Debt 2.4%, Business 1.3%, Equity 0.8%, Cash 0.2%, Other 0.1%) and a
  fresh disposable SQLite household for empty/single-category states. All scripts and temp
  databases stayed under `/tmp/opencode` (nothing committed).
  - **Main script — 35/35 checks passed:** desktop 1440px: structure (7 segments/legend links,
    1 roving tab stop, 0 native `<title>`), concise slice aria labels + `aria-describedby`
    instructions (and no tooltip id description duplication), all 7 legend hrefs/actions
    mapped correctly (Gold & Silver + Cash → `View assets in Other`, `?category=other`),
    hover on all 7 slices including 0.1% Other with matching tooltip and identical legend share,
    fixed `MAIN` portal/no card clipping/in-viewport, hidden focus ring on hover; legend hover
    (Gold & Silver → Cash) and pointer leave; legend keyboard focus -> tooltip; legend click
    opens `/assets?category=other` with Other (6) listing Wedding Gold/Household Cash/Art
    Collection; keyboard Tab lands on slice with `:focus-visible`, ring opacity `1`, widths
    `34px`/`30px`, strokes `rgb(35, 90, 156)`/`rgb(255, 255, 255)`; Arrow/End/Escape/Arrow/Home
    roving; pointer leave restores keyboard focus (Real Estate) and hover after Escape previews
    Debt then hides on leave, arrows reopen Gold & Silver; outside pointerdown clears tooltip/
    active and preserves focused slice; synthetic click `detail: 0, clientX/Y: 0` on focused
    Gold & Silver opens `/assets?category=other`; mouse click Business opens
    `/assets?category=business`; reduced-motion computed transitions `0s`; long-label stress
    wraps at 260px width inside viewport; axe WCAG 2.0/2.1 A/AA + best-practice **0 violations**
    with focused slice/tooltip/focus ring; 0 console/page errors. 390×844 touch/mobile: 7
    segments/1 tab stop/no horizontal overflow, 116px donut, seven 40px legend rows, measured
    thin arcs (Other 0.32px, Cash 0.54px, Equity 1.99px, Business 3.20px, Debt 6.06px,
    Gold & Silver 6.24px); legend focus proxies tiny Other slice highlight/tooltip with
    matching 0.1% share and action `View assets in Other →`; legend tap opens Assets Other;
    first tap Debt shows tooltip without navigating; outside tap on card subtitle clears
    tooltip/highlight and moves focus to `<main>`; stale double-tap state is cleared (next tap
    on Debt shows tooltip without navigating, following tap opens `/assets?category=debt`);
    `pointercancel` resets pending tap state (next Equity tap stays on Dashboard, following tap
    opens `/assets?category=equity`); touch switch Debt → Business shows the Business tooltip
    without navigating and the next tap on Business opens `/assets?category=business`
    (A→B→B regression); a synthetic click (`detail: 0`, `0,0` coords) immediately after a
    touch tap on Debt still opens `/assets?category=debt`; centre tap clears; near-sticky-header scroll flips the
    Real Estate tooltip below (`segY 137.88`, tooltip top `147.88` > header bottom `54`,
    within viewport, z-index `90` > `40`); long-label stress wraps at 260px inside 390px; axe
    **0 violations** with tooltip open; 0 console/page errors.
  - **Edge script — 14/14 checks passed (re-run after final fixes):** fresh household Dashboard shows the "No active
    assets yet" allocation empty state with no broken donut (axe 0); after adding a single
    `other` asset, the donut renders one full-circle link with no dash array, concise SVG label
    `Asset allocation across 1 asset class, total ₹12,345`, slice aria `Other: ₹12,345, 100.0%
    share. View assets in Other`, instructions association, 2 focus-ring circles, legend share
    `100.0%`/action/href `?category=other`; hover shows 100% tooltip matching legend share and
    fixed `MAIN` portal; legend focus drives the same tooltip; legend click opens Assets Other
    (1) with asset listed (axe 0 on that page); at 390px touch the first tap shows the 100%
    tooltip within the viewport, outside tap clears tooltip/highlight, stale double-tap is
    cleared (next tap shows tooltip, following tap opens filtered Assets); 0 console/page
    errors.
- **Checks run after the review fixes:**
  - `.venv/bin/ruff check src tests` — all checks passed.
  - `.venv/bin/mypy src` — success, no issues found in 73 source files.
  - `.venv/bin/pytest -q` — **383 passed** (no new Python tests).
  - `npm --prefix apps/web run typecheck && npm --prefix apps/web run build` — passed (Vite
    production build, stamped `sw.js`; existing >500 kB chunk-size advisory only).
  - `npm --prefix apps/web run test:navigation` — 4 passed; `npm run test:sw` — 14 passed;
    `npm run test:chart` — 12 passed; `npm run test:donut` — **23 passed**.
  - `git diff --check` — clean.
- **Limitations/caveats:** headless Chromium only (no live screen reader, physical touch
  device, Firefox/Safari or print check); axe is automated only. On mobile 390px the seeded
  tiny arcs remain physically sub-pixel or a few pixels wide (measured above), so direct touch
  targets realistic slices (Debt/Gold & Silver ~6px); tiny slices are accessed through the
  40px legend rows (hover/focus proxy + click navigation), keyboard roving, or exact desktop
  hover. Long-label verification used a CSS stress injection into the live tooltip DOM because
  allocation class labels are a fixed set. Identity-based data-change reset and interaction
  edge states are covered by pure Node tests; the browser script did not mutate data in place
  while a slice was focused. No committed browser E2E suite was added (still tracked in
  `docs/TODO.md` §7).

### Docker Hub publishing & badges validation (2026-12-26, issue #58, follows GHCR workflow #48)

Actual results after adding Docker Hub publishing (`aravindmdy/wealth-tracker`) alongside the
existing GHCR workflow, switching the default Compose image to Docker Hub via `WT_IMAGE`/
`WT_VERSION`, adding installer GHCR/source fallbacks and README Docker Hub badges/setup docs
(no backend or migration changes):

- `ruff check src tests` — all checks passed.
- `mypy src` — success, no issues found in 73 source files.
- `pytest -q` — **388 passed** (383 baseline + 5 new tests in
  `tests/integration/test_docker_publish.py`; `test_packaging.py` and the bootstrap test were
  updated for the new image defaults/override).
- New tests parse `.github/workflows/publish.yml` with PyYAML and assert: independent GHCR and
  Docker Hub jobs (no `needs`), default `contents: read` with `packages: write` only on GHCR,
  30-minute timeout on both jobs, `cancel-in-progress: false` so publishes are not partially
  cancelled, GHCR login/metadata/build retained (`latest` on default branch, semver, `sha`,
  `linux/amd64`), Docker Hub login/push via `docker.io`, `aravindmdy/wealth-tracker` `latest`
  on the default branch plus semver/`major.minor`/`sha-*` tags, `flavor: latest=false` on
  **both** metadata steps (so semver tags never auto-add/retag `latest`), OCI labels and
  `org.opencontainers.image.version` manifest annotation, `linux/amd64`, no job-level
  credential env, Docker Hub secrets referenced only in step-level env on the gate and login
  steps (twice each), no `secrets.*` in any `if:`, gate writing `enabled=true|false` to
  `$GITHUB_OUTPUT` and a skip summary/notice, every subsequent Docker Hub step guarded by
  `steps.gate.outputs.enabled == 'true'`, release-tag action pins and disabled persisted
  checkout credentials. They also parse Compose files for the Docker Hub default reference,
  GHCR/env overrides, local build override and `.env.example` values (including
  `WT_VERSION=0.1.0` without a leading `v` and Docker Hub availability caveat), check
  installer/bootstrap references and accurate GHCR-fallback `.env` update messaging, docs
  availability/platform/Raspberry Pi/source-overlay/`flavor` caveats, and unit-test the
  extracted installer `env_value`/`set_env_value` shell helpers (last value/quotes/missing
  file, replacing existing keys without touching comments/prefix-similar keys, appending
  missing keys, preserving mode `600`). `sh -n` (and `bash -n` where available) syntax is
  checked for installer/boot/backup/restore/entrypoint scripts.
- `pyproject.toml` now declares `pyyaml>=6.0` in the `dev` extra and `uv.lock` was relocked
  (`uv lock`, 73 packages) so `uv sync --frozen --extra dev` in CI provides the YAML parser
  used by tests.
- Workflow/Compose YAML syntax (`yaml.safe_load`), `sh -n install.sh`,
  `sh -n scripts/*.sh`, `npm --prefix apps/web run typecheck`, `npm --prefix apps/web run
  build` (stamped service worker `f082bb790fd2a984`), `npm --prefix apps/web run
  test:navigation` (4), `test:sw` (14), `test:chart` (12) and `git diff --check` — passed;
  only the existing Vite chunk-size advisory printed.
- **Not verified here:** Docker daemon/image build/push, live Docker Hub or GHCR publishing,
  Docker Hub repository existence, repository secrets, tag overwrite behavior, pull-count/
  version badge data (dynamic shields.io metrics) or arm64 execution. The public Docker Hub
  repository `aravindmdy/wealth-tracker` and `DOCKERHUB_USERNAME`/`DOCKERHUB_TOKEN` repository
  secrets must be created by a maintainer; until then the Compose Docker Hub default is not
  pullable (use `WT_IMAGE=ghcr.io/aravindmyd/networth-tracker` or a source build), the Docker
  Hub job is skipped by design with a summary notice, and GHCR/CI continue. Images are
  intentionally `linux/amd64` only (arm64/QEMU is deferred; use `docker-compose.build.yml` on
  arm64 hosts).

### Docker Hub namespace and credential fix validation (2026-12-27, issue #80)

Actual results after correcting the Docker Hub namespace to `aravindmdy/wealth-tracker`
(GitHub/GHCR references unchanged) and allowing `DOCKERHUB_USERNAME` from a repository secret
or variable while keeping `DOCKERHUB_TOKEN` secret-only (no backend runtime or migration
changes):

- `.venv/bin/ruff check src tests` — all checks passed.
- `.venv/bin/mypy src` — success, no issues found in 81 source files.
- `.venv/bin/pytest -q` — **668 passed** (`tests/integration/test_docker_publish.py` and `tests/integration/test_packaging.py` updated for the `aravindmdy/wealth-tracker` namespace and `secrets.DOCKERHUB_USERNAME || vars.DOCKERHUB_USERNAME` expression; focused rerun **13 passed**).
- `git diff --check` — clean. No frontend/API runtime, migration or schema changes; migration head remains `d2e8f4a1c6b9` (15 revisions, 26 application tables). Frontend typecheck/build/Node suites and Playwright E2E were not rerun for this docs/workflow/test-only change in the worktree; the final branch runs them with the rest of the publish verification.
- **Not verified here:** live Docker Hub repository creation/push, repository secret/variable
  values in Actions, or pull-count/version badge data. The workflow still skips cleanly when
  either credential is missing; the maintainer must create the public
  `aravindmdy/wealth-tracker` repository (if Docker Hub does not auto-create it) and provide
  the token secret before the first publish.

### Docker Hub metadata and release tag scheme validation (2026-12-27, issue #83)

Actual results after adding Docker Hub description sync, release-oriented tag rules
(`latest` on stable releases, `main` on default branch, `X.Y.Z`/`X.Y`/`sha-*`) and docs/test
updates (no backend runtime or migration changes):

- `.venv/bin/ruff check src tests scripts/update_dockerhub_metadata.py` — all checks passed.
- `.venv/bin/mypy src` — success, no issues found in 81 source files.
- `.venv/bin/pytest -q` — **677 passed** (671 baseline + 6 new Docker Hub metadata tests in `tests/integration/test_dockerhub_metadata.py`); focused `test_docker_publish.py`, `test_dockerhub_metadata.py`, `test_packaging.py` — **19 passed**.
- `python scripts/update_dockerhub_metadata.py --dry-run` — validated the maintained files (`77-char description`, `4244-char full description`) without network access; `py_compile` passed.
- `git diff --check` — clean. No frontend/API runtime or migration/schema changes (Alembic head unchanged `d2e8f4a1c6b9`, 15 revisions/26 tables). Frontend typecheck/build/Node/E2E were not rerun for this workflow/docs/script change; the Docker Hub publish workflow step and live metadata sync, the annotated `v0.1.0` release tag/version tags and Docker Hub badge data are not verified in this sandbox.

### Loan payment editing / prepayment reversal validation (2026-12-26, issue #29)

Actual results after adding arbitrary payment/prepayment edit + reversal with deterministic
history replay (migration `b6d1f4a9c8e2` adds `loans.base_tenure_months`/`base_emi_paise` and
`loan_payments.recast_snapshot`):
- `ruff check src tests` — all checks passed.
- `mypy src` — success, no issues found in 73 source files.
- `pytest -q` — **416 passed** (final combined baseline after rebasing onto `main`: 383 base +
  28 new loan tests — 24 in `tests/integration/test_loan_payment_editing.py` and 4 in
  `tests/integration/test_loan_recast_migration.py` — plus 5 Docker Hub tests already on `main`;
  existing payment-removal/migration/CSV tests were updated for the new head, capabilities
  and explicit-split marker).
- `npm --prefix apps/web run typecheck` — passed; `npm --prefix apps/web run build` — passed
  (Vite production build; only the existing chunk-size advisory).
- `npm --prefix apps/web run test:navigation` — 4 passed; `test:sw` — 14 passed;
  `test:chart` — 12 passed.
- `git diff --check` — clean.
- Migration checks (`test_loan_recast_migration.py`): fresh `alembic upgrade head`, downgrade
  to `9f4c2a7b1e5d` via batch table operations, re-upgrade, existing loan/payment data
  preservation + base backfill across upgrade/downgrade/re-upgrade on SQLite, historical
  custom-split backfill (non-gold no-prepayment scheduled/bullet marked explicit, auto row
  stays auto, gold/prepayment loans skipped) verified by replay after upgrade, and PostgreSQL/
  SQLite model DDL compilation for the new columns (`recast_snapshot` JSON none-as-null,
  `split_explicit` boolean non-null server default false, non-null base terms with aligned
  server defaults). Live PostgreSQL execution was not run in this sandbox.
- Feature tests cover: edit/delete earlier payments (including opening_paid_instalments > 0),
  partial vs exact vs extra split rules, explicit principal/interest split persistence across
  unrelated edits/deletes and PATCH split overrides (amount-only clears marker; invalid/conflicting
  splits rejected), historical custom-split inference across old backups, shared 1200-month
  tenure cap boundary, Mark EMI paid overpayment clamp, PATCH loan legacy-flag consistency,
  reduce-tenure/reduce-EMI/multiple-prepayment recast snapshots and
  recomputation, full prepayment reversal with a later regular payment, bullet prepayment
  edit/reversal, gold simple-interest replay after earlier edits/removals (interest/principal
  allocations and live remaining total), prepayment date/order/mode/amount/fee/split
  validation, note ≤500/mode ≤40 (422) plus note-only/fee edits and JSON export/import
  round-trip, closed/legacy guards (`has_legacy_prepayment`, HTTP 400), CSRF, HTTP tenant
  isolation (404), direct bearer read/write scope checks on new PATCH/DELETE routes with audit
  actor/source assertions, audit events (`loan.payment_updated`/`loan.payment_removed`/
  `loan.prepayment_reversed`), term-edit base rebuild, import rejected bad base/snapshot/split
  payloads, old-backup fallback, and corrupt-base fallback when schedule rows exist.
- **Headless Chromium smoke** (`/usr/bin/chromium`, production build served by FastAPI with a
  temp SQLite database and temp scripts under `/tmp/opencode`, 26 checks passed): signed in via
  UI, opened a seeded active loan detail; verified eligibility note, Edit/Remove on all 4
  payment rows, Edit heading focus, Escape cancel + focus restoration, prepayment recast-mode
  field, editing ₹1,000 → ₹1,200 (paise 100000 → 120000) with mode `reduce_tenure` →
  `reduce_emi` and note, success notice + updated row text, focus back on the reloaded row's
  Edit trigger, Remove confirmation explaining recast reversal/recalculation, Cancel focus
  restoration, confirm removal leaving 3 rows (Edit/Remove on all), focus on the payment
  notice after reload, closed-loan locked note and no action controls, gold prepayment
  confirmation copy mentioning accrued interest/pledge date (not recast), legacy-loan note
  with disabled ineligible controls and only latest-regular Remove enabled, disabled-remove
  tooltips accurately distinguishing prepayments from non-latest regular payments, no horizontal page
  overflow at 1440px or 390px (detail and edit panel), and 0 page/console errors. The browser
  script is manual temp tooling outside the repo, not CI E2E.
- Caveats: integration/migration tests use SQLite (PostgreSQL DDL compiled only); legacy
  non-gold prepayments recorded before snapshots remain protected from edit/reversal with
  HTTP 400 (`DomainError`) while latest regular-payment removal keeps the old fallback; auto
  splits may be recalculated when an earlier payment/prepayment changes, while explicit
  splits are preserved when valid (invalid/conflicting explicit splits reject with 400).

### Full UI/UX responsive + accessibility pass (2026-12-26, issues #26 and #59, review hardening included)

Actual results after the app-wide UI/UX pass, the History net-worth chart fix and the review follow-up hardening (no backend or migration changes):

- **Seed/build:** production SPA built with Vite and served by FastAPI on one port with a seeded SQLite database (owners including an inactive member, 17 assets across categories with stale/non-stale badges, long name/notes, archived/sold states, business ledger, metal lots and investment accounts; 5 loans including overdue/upcoming/gold/closed; 4 insurance policies; income; custom views; snapshots; activity; 5 reminder notifications; agent tokens; 2 OAuth clients/grants; metal-rate override). Review verification copied the seed database and added 19 historical snapshots (24 total) to exercise dense History charts. A second fresh SQLite instance (empty household + single zero-value snapshot) was used for empty/single-point states.
- **Tooling:** `playwright-core` 1.66.1 driving `/usr/bin/chromium` (Chromium 159) headless; all scripts, screenshots and temp databases stayed under `/tmp/opencode` (nothing committed).
- **Screens and widths walked:** 1440, 1280, 1024, 768 and 390px for Dashboard, Assets, Asset detail (home, business, stocks, gold lots, sold), Loans, Loan detail (active/shop, personal/editable, gold, closed), Insurance, Businesses list/detail, History, Notifications, Settings all 9 sections (`household`, `owners`, `views`, `income`, `metal-rates`, `import-export`, `sessions`, `change-password`, `agent`), Login, Register, Forgot/Reset password (invalid, fake token, validation states), OAuth consent (valid pending request and invalid query), NotFound, and overlays/forms: notifications popover, account menu, command search (desktop/mobile via More), mobile More sheet, action menus, payment dialogs/history sheet, add/edit asset/loan/policy forms, valuation/prepayment/close/remove confirmations, business transaction sheet, CSV/JSON import controls, agent-token secret/revoke confirmations and session confirmation.
- **Issues fixed in the initial pass:**
  - Contrast tokens deepened slightly (`--primary #387ED1 → #2F6FBD`, `--muted #777777 → #666666`, `--positive #15945C → #0F7A48`, `--negative #D14343 → #B83232`, `--primary-dark #235A9C`) to meet WCAG AA on text, buttons, active nav, soft fills and hover states; placeholder, `kbd`, select chevron and logo/favicon colours now follow the muted/primary tokens.
  - Mobile asset-detail gold-lot table overflow (`scrollW=540/390`): added grid-item `min-width: 0` / panel constraints so the table scrolls inside its card instead of widening the page.
  - Wide tables/table cards are now labelled, keyboard-focusable scroll regions; empty action header cells use `sr-only` text instead of empty `aria-label` headers.
  - Auth, NotFound, OAuth consent and loading/error standalone pages now use a `<main>` landmark.
  - `Sheet` dialogs and the search palette trap Tab, close on Escape and restore focus to the trigger; a shared modal stack ensures only the top modal handles Escape/Tab, and Cmd/Ctrl+K is ignored (with `preventDefault`) while a Sheet/dialog or action menu is open and toggles the palette closed when it is open. Sheet fields use `data-autofocus` so the trigger focus is captured before the first field is focused instead of being overwritten by React `autoFocus`.
  - `ActionMenu` and the account menu support Arrow/Home/End/Escape focus the first item, and Tab/Shift+Tab close the menu and move to the next/previous tabbable control after the trigger (not back to the trigger or `<body>`).
  - Route changes focus `main` and reset scroll; a skip link jumps to main content; sign-out moves focus to the Sign in heading on `/login`.
  - Form errors (`role=alert`) and success notices (`role="status"`) are still announced by their live roles, but they only move focus when a busy disabled submit dropped focus to `<body>`; otherwise focus stays on the field/button. Effects key on the string message (not React children identity), and the one-time agent-token secret still focuses/selects the new token.
  - Mobile More sheet now includes Search; topbar search accessible-name mismatch fixed; mobile inputs/selects/search palette field/owner selector use 16px text; primary touch targets (icon/topbar buttons, sheet close, pills, settings-nav links, small buttons, back/card links, `lnk-btn`) are 40px and action-menu items 44px; action header labels and lookups use the primary/muted tokens.
  - Actions, stat labels, table headers and headings normalised to sentence case.
  - Search palette now uses combobox/listbox semantics (`aria-controls`, `aria-activedescendant`, `role="option"`, `aria-selected`, options removed from tab order) and scrolls the active option into view.
  - Session hint robustness: readable CSRF cookie decode is guarded; the session hint uses the CSRF cookie plus a local signed-in flag, syncs the readable CSRF cookie from `/me`/login/register, clears both on logout/reset/401, skips `/auth/me` only on non-protected public/not-found routes when no hint exists, and still probes known protected routes so a valid HttpOnly session recovers when readable hints are missing. No auth/CSRF checks were weakened and the backend remains authoritative.
- **Net-worth chart fix (Dashboard + History):**
  - `niceChartScale` now builds ticks inside a tight padded data range, widens the tick step until compact labels are unique, and falls back to a single safe tick when needed. Regression tests cover ultra-narrow ranges (`[6185579614, 6185579714]` stays within <1000 paise and yields one `₹6.19 Cr` label; `[500000000, 500000100]` stays tight with one `₹50.0 L` label), compact-unit boundary `[950000, 1050000]` (domain stays ~942k–1.058M, no `₹0` label, no 0–2M distortion), narrow `[990000, 1010000]`, single positive/negative values, negative/mixed series, empty/non-finite input, and huge inputs (`±1e308`, `±Number.MAX_VALUE`, near-MAX, `1e-320`, `MAX_SAFE_INTEGER`) without hanging or producing NaN/Infinity. `nearestPointIndex` has unit tests for overlap-free dense selection and edge bounds.
  - `Chart.tsx` no longer renders per-point native `<title>` or overlapping hit circles. Pointer hover/tap uses nearest-x hit testing in SVG coordinates (24 dense points selectable at 390px), markers remain visible for every snapshot, keyboard users get one roving tab stop with ArrowLeft/Right + Home/End navigation, points have accessible `aria-label`s and `aria-describedby` for the active tooltip, and Escape dismisses the tooltip while leaving pointer/focus unchanged. Tooltip placement flips below near the sticky header and has `pointer-events: none`; active state resets only when point data actually changes (not on unrelated parent re-renders).
- **Headless verification (actual):**
  - Final route walk: every screen above at all five widths has no document horizontal overflow; axe WCAG 2.0/2.1 A/AA + best-practice reports **0 violations** at 1440 and 390px steady state on every audited route (including auth/NotFound/OAuth pages at 1440/1024/768/390); **0 page errors and 0 console errors** on the happy-path walk. Intentional negative form tests produce expected 4xx network console lines only (wrong login 401, closed register 409, fake reset/invalid CSV 400), with no JS page errors. Fresh logged-out public/NotFound loads produce no `/auth/me` 401 noise; stale `wt_csrf` cookies clear after the one 401 probe and reloads do not re-probe.
  - Dedicated review browser script (43 checks, all passed): dense History chart structure at 1440/390 (24 points, 1 roving tab stop, 0 native `<title>`, unique labels `₹6.19 Cr`/`₹6.20 Cr`, 0 overflow), pointer hover verified on all 24 points at 390px (tooltip text matches each point's month + full amount), hover Escape dismissal without moving focus, roving Arrow/End/Escape keyboard flow, tooltip placement/pointer-events, axe 0 violations with dense chart + tooltip; single zero snapshot chart at 390px (axis `₹0`, 1 marker, 1 tab stop, tooltip `December 2026 | ₹0`, Escape); empty login validation keeps submit focus while wrong-password server failure moves focus to the error only after focus loss; snapshot success notice focused without being left on body; agent token secret focused/selected; Ctrl+K ignored while payment Sheet open, Escape closes only the Sheet and restores the Record payment trigger; search combobox/listbox semantics, active option/aria-activedescendant updates, scrollIntoView, Tab trap, Escape restore to topbar search, Ctrl+K toggle; ActionMenu Tab/Shift+Tab next/previous tabbable and account menu Tab/Shift+Tab/trigger-Tab flows; mobile 390px computed styles (owner select/search/form input 16px, owner/notif/pill/sheet-close/settings-nav ≥40px, action-menu item 44px); stale cookie clearing, fresh login no 401, valid-session CSRF recovery with hint-only and no-hints-protected variants, sign-out heading focus. All chart-related console/page errors were 0.
  - Empty-state instance at 1440/390: Dashboard, Assets, Loans, Insurance, Businesses, History (single zero snapshot), Notifications, all Settings sections, missing asset/loan/business 404 states and NotFound have 0 axe violations and zero page overflow.
- **Checks run after the review fixes (final rebased branch with docs sync + PWA merged into the baseline):**
  - `ruff check src tests` — all checks passed.
  - `mypy src` — success, no issues found in 73 source files.
  - `pytest -q` — **383 passed** (378 UI-branch baseline plus 5 PWA static/packaging tests already on `main`; this pass adds no Python tests).
  - `npm run typecheck && npm run build` — passed (Vite production build with stamped SW; existing >500 kB chunk-size advisory only).
  - `npm run test:navigation` — 4 passed; `npm run test:sw` — 14 passed; `npm run test:chart` — **12 passed**.
  - `git diff --check` — clean.
- **Limitations:** validation used headless Chromium only (no live screen reader, physical touch device, Firefox/Safari or print check); the clipboard auto-copy button and browser-download flows were exercised for presence/state only, not OS clipboard/file-save delivery; OAuth consent approve redirects to a test callback and was not navigated through in the browser (consent details/error pages and API flow are covered); destructive confirmations were opened/cancelled or tested on disposable seed data. The dense 24-point chart used uniform snapshot values from the disposable seed database; diverse-value dense charts are covered by the pure scale tests. No committed automated browser E2E suite was added (still tracked separately in `docs/TODO.md` §7).


### PWA/offline shell validation (2026-12-26, issue #45, review fixes included)

Actual results after adding and hardening the installable PWA shell (web manifest/icons,
production service worker with build-stamped caches, subpath-safe canonical exclusions,
static allowlist, sensitive-route no-store, safe update flow, offline fallback/notice; no
database migration):
- `ruff check src tests` — all checks passed.
- `mypy src` — success, no issues found in 73 source files.
- `pytest -q` — **383 passed** (378 baseline + 5 new tests: 4 in
  `tests/integration/test_pwa_static.py`, 1 in `tests/integration/test_packaging.py`).
- `npm run typecheck && npm run build` — passed (Vite copied `manifest.webmanifest`, `sw.js`,
  `offline.html` and `icons/` into `dist/`, replaced `%BASE_URL%` with `/`, and
  `scripts/stamp-service-worker.mjs` stamped the SW; only the existing chunk-size advisory).
- Build-hash check: an unchanged rebuild reproduced the same stamped `CACHE_VERSION`
  (`c7f32b17c8b04db0`); temporarily appending a newline to `public/offline.html` produced a
  different stamped version (`6b4f0813caa6ce53`) and new cache names; restoring it reproduced
  the original version. No manual `CACHE_VERSION` edit is needed.
- `npm run test:navigation` — 4 passed; `npm run test:sw` (`node --test`, no TS stripping) —
  **14 passed** covering: app-relative canonicalization for root and `/app/` subpath scopes
  (percent-decoding, dot-segment normalization, rejection of encoded separators/control chars/
  malformed escapes/double-encoding); API/MCP/OAuth/well-known/health/docs/OpenAPI/`sw.js`
  exclusions plus encoded-path attacks on root and subpath; static allowlist (`/assets/`,
  `/icons/`, manifest, offline; default network for all other GETs); `no-store`/`private`/
  comma-list `Vary` (`Accept-Encoding, *`, `Cookie`, `Authorization`)/opaque cacheability
  (Set-Cookie tested as defense-in-depth only); extraction skipping HTML/non-allowlisted/other
  links; precache + stale hashed-asset prune + HTML-response rejection; first install
  `skipWaiting` vs update waiting for old clients + activate cleanup/claim; cache-first static
  vs network-first manifest; network-first navigation updating only the normalized root shell
  URL (never `offline.html`, maintenance/non-shell HTML or sensitive routes `/reset-password`/
  `/login`); offline shell → `offline.html` → minimal 503 fallback; subpath-scope precache/
  routing/offline navigation; unrelated cache preservation.
- Python static tests cover manifest/sw/offline headers (`Cache-Control: no-cache`,
  `application/manifest+json`, `Service-Worker-Allowed: /`), sensitive SPA routes staying
  `no-store` (`/login`, `/register`, `/forgot-password`, `/reset-password?token=...` with
  `Referrer-Policy: no-referrer`, `/oauth/consent`) while normal shell routes use `no-cache`,
  explicit admin routes registered before the fallback (`/health`,
  `/.well-known/oauth-protected-resource`) returning JSON + `no-store`, the real `main.app`
  `/health` and OAuth metadata no-store, `/api`/`/mcp/` 404 + forced `no-store`, `/mcp` 307
  redirect with common security headers + `no-store`, traversal containment, production CSP
  on static responses/redirects, and PWA public/sdist/scripts/stamp metadata.
- Packaging: `WT_SKIP_WEB_BUILD=1 uv build --sdist` and `WT_SKIP_WEB_BUILD=1 uv build --wheel`
  passed; wheel contains `wealthtracker/static/{index.html,manifest.webmanifest,sw.js,offline.html}`,
  SVG/PNG 192/512/maskable/apple-touch/favicon icons and a stamped `sw.js` (no
  `__WT_BUILD_VERSION__` placeholder); sdist contains `apps/web/public/...` and
  `apps/web/scripts/stamp-service-worker.mjs`. The full sdist→wheel `uv build` (which runs
  `npm ci`/`npm run build` in CI's Node job) was not re-run locally; CI package verification
  also asserts the stamped SW and all icon assets.
- **Headless Chromium smoke** (Playwright-core 1.x + `/usr/bin/chromium` 159.0.8154.58) against
  the built SPA served single-port by FastAPI/uvicorn with SQLite, external fonts aborted:
  **12 checks passed, 0 page errors** — SW registered/activated/controlled `/login`, reload
  stayed controlled with the two stamped `wealth-tracker-{shell,assets}-<hash>` caches and
  matching version; manifest fetched with `application/manifest+json`/`no-cache`, parsed
  (`name`, `short_name`, `display=standalone`, relative `start_url`/`scope`, colors) and all 4
  icons returned 200 with matching PNG dimensions (192/512/512 maskable + SVG); Chromium
  `Page.getAppManifest` reported 0 manifest errors and `Page.getInstallabilityErrors` only
  `in-incognito` (automation context); unauthenticated `/api/v1/networth` returned 401 with
  `no-store`; cache inspection showed only the versioned shell/assets caches (11 entries) with
  no `/api`, `/mcp`, `/health` or user data; `/reset-password?token=smoke-secret` returned 200
  with `no-store` and was not cached; a real registered session then fetched `/api/v1/networth`
  200 with `no-store` and still nothing API/user-specific entered caches; offline navigation to
  `/assets` loaded the cached shell (JS/CSS from cache), rendered the offline banner and clear
  retry screen; after deleting only the shell cache, offline navigation to `/history` loaded
  cached `offline.html`; online `/login` loaded without caching sensitive HTML and `/assets`
  restored the cached shell. Note Playwright's offline emulation left `navigator.onLine` true,
  so the banner was verified through the API reachability event path; real-browser offline
  events are handled by the same component.
- `git diff --check` — clean.
- Limitations/caveats: no Lighthouse report or real HTTPS/device install test was run; offline
  mode covers only the shell/static UI/notice (no authenticated data cache or write queue;
  writes require network); update activation waits for old tabs/clients to close (no forced
  skip or update toast); the browser smoke is a manual script outside the repo, not CI E2E.

### Historical branch checkpoint — Password reset validation (2026-12-26, review hardening included)

Actual results on the password-reset branch (migration `9f4c2a7b1e5d`; branch checkpoint
**351 passed**; not the combined baseline):
- `ruff check src tests` — all checks passed.
- `mypy src` — success, no issues found in 71 source files.
- `pytest -q` — **351 passed** (319 baseline + 32 new password-reset/migration/unit tests).
- `npm run typecheck && npm run build` — passed (Vite production build succeeded; only the
  existing chunk-size advisory was printed).
- `npm run test:navigation` — 4 Node tests passed (reset routes rejected as `next` targets,
  reset-token query stripping helper covered, backend-path detection).
- `git diff --check` — clean.
- Migration tests: fresh `alembic upgrade head`, downgrade to `3c9f2a7b1d4e`, re-upgrade,
  populated pre-upgrade data preservation on SQLite, model DDL/index compilation for
  PostgreSQL and SQLite, and PostgreSQL `SELECT ... FOR UPDATE` compile check for confirm.
  Live PostgreSQL execution was not run in this sandbox.
- Review hardening covered by tests: global 422 sanitization strips `input`/`ctx` (no
  password/token echo on reset/register/login validation failures); background email task
  leaves committed token + `pending` audit before delivery and updates status after mocked
  success/failure; unconfigured email and `no_public_base_url` create no token and audit
  skipped with reason; configured `WT_PUBLIC_BASE_URL` wins over spoofed Host and only
  loopback dev fallback is accepted (arbitrary/malformed Host rejected); reset and normal
  change-password revoke OAuth/MCP access+refresh tokens and delete pending auth codes;
  stale reset rows are purged; `/reset-password` sends `Referrer-Policy: no-referrer`.
- No live email delivery or browser E2E smoke was performed; reset email delivery is covered
  with mocked senders/transports, and the SPA pages were typechecked/built only (token URL
  scrubbing is covered via the navigation helper test, not a live browser).

### Historical branch checkpoint — Recurring monthly investments validation (2026-12-26)

Actual results on the recurring-investments branch (issue #25; daily monthly-investment
scheduler, `monthly_plan` API state, Investment account UI state/notes; branch checkpoint
**338 passed**; no database migration and no new Alembic revision):
- `ruff check src tests` — all checks passed.
- `mypy src` — success, no issues found in 70 source files.
- `pytest -q` — **338 passed**, including `tests/integration/test_monthly_investments.py` for
  fixed-date Asia/Kolkata month boundaries, idempotent reruns, manual one-click respect,
  unrelated-note investments not suppressing the plan, catch-up within the current month
  (including after a same-month value update) and skipped missed closed months, note-edit
  skip / amount-edit auto retention / auto-removal skip then next-month resume, manual
  one-click removal returning to pending then auto-created, SQLite rowid-reuse manual
  replacement source=`manual` regression, unset/zero/non-ledger/archived/sold skips,
  multiple households/assets with post-flush per-asset savepoint rollback, household
  commit-failure rollback with committed-only run summary counts, redemption replay
  interaction, `asset.investment` system/scheduler audit fingerprints, API `monthly_plan`
  states (`pending`/`recorded` manual and auto/`skipped`/`unset`/`inactive`), PostgreSQL
  `FOR UPDATE` lock SQL, and non-raising scheduler wrapper. The existing scheduler
  registration test (`tests/integration/test_metals_service.py::
  test_background_jobs_are_scheduled_in_kolkata_time`) asserts `monthly_investments` at
  09:00 IST while existing job ids/times are unchanged.
- `npm run typecheck && npm run build` — passed (Vite production build succeeded; only the
  existing chunk-size advisory was printed).
- `npm run test:navigation` — 3 navigation tests passed.
- `git diff --check` — clean.
- SQLite integration tests only; PostgreSQL row-lock behavior is verified by compiled SQL and
  dedupe reruns, not a live multi-worker race. No network/email calls. No manual browser/headless
  UI smoke was performed for this change; the AssetDetail UI was typechecked and included in
  the production build.

### Historical branch checkpoint — CSV history/reference import validation (2026-12-26)

Actual results on the CSV history branch after extending CSV import to `owners`,
`valuations`, `loan_payments` and `premiums` (branch checkpoint **279 passed**; the combined
Batch 1 suite at that point was 319 passed; not the current combined baseline; no database
migration):
- `ruff check src tests` — all checks passed.
- `mypy src` — success, no issues found in 63 source files.
- `pytest -q` — **279 passed**, including new API/service tests for quoted templates/headers,
  dry-run rollback with no persistence/audit,
  atomic commit and rollback (including prepayment schedule/EMI rollback), unique active
  household parent-name resolution (unknown/ambiguous/cross-household, same names in two
  households), owner duplicate rejection including inactive owners, valuation
  order/backdated/existing-newer/same-date tie behavior and sold/archived rejection,
  future/out-of-order loan payments, prepayments and premiums, `reduce_emi` and
  over-outstanding prepayment rejection, closed-policy rejection, historical premiums not
  advancing `next_due_on`, monthly/quarterly normal advancement, malformed/limit edge cases,
  CSRF/Origin checks and tenant isolation.
- `npm run typecheck && npm run build` — passed (Vite production build succeeded; only the
  existing chunk-size advisory was printed).
- `git diff --check` — clean.
- No manual browser/mobile UI smoke was performed for this change; the Settings module picker
  and hints were typechecked and included in the production build.

### Historical branch checkpoint — Agent access + REST agent tokens validation (2026-12-26)

Actual results on the agent-access branch after adding Settings → Agent access, OAuth grant
listing/revoke-all and REST agent-token lifecycle/bearer auth (branch checkpoint **327
passed**; no database migration; existing `agent_tokens` table):
- `ruff check src tests` — all checks passed.
- `mypy src` — success, no issues found in 72 source files.
- `pytest -q` — **327 passed**, including:
  - `tests/integration/test_agent_tokens.py`: agent-token create/list/revoke lifecycle;
    trimmed/validated names and trimmed/deduped scopes; default least-privilege `wealth:read`;
    invalid/empty scopes and blank/control/long names rejected 400; cookie POST/DELETE
    require CSRF; plaintext `wt_agent_...` returned once from create and absent from DB
    (SHA-256 hash only), list, and audit events; idempotent soft revoke, cross-household 404,
    and `agent.token_created` / `agent.token_revoked` audit with actor email/source web and
    no secrets.
  - Bearer behavior: read token works on safe GET `/networth` without cookies/CSRF and gets
    403 `insufficient_scope` on unsafe POST `/assets`; write-only token gets 403 on GET but
    creates assets without CSRF; read+write token works for both; client-supplied
    `household_id` is ignored/overridden; malformed/missing/duplicate headers (including
    non-Bearer schemes and whitespace in credentials) return 401 `invalid_request`;
    non-ASCII, oversized, wrong-prefix, unknown and revoked tokens return 401 `invalid_token`
    (format/prefix rejected before the DB hash lookup); a valid bearer header ignores a
    present session cookie (including no-CSRF POST) while an invalid bearer header does not
    fall back to the cookie. `last_used_at` is NOT changed by 401/403 failures (verified with
    seeded timestamps across insufficient scope, invalid formats and revoked tokens) and IS
    stamped atomically after successful in-scope read/write calls; bearer writes audit
    `source="agent"` with token-name actor; cross-household tokens list/read only their own
    household; bearer requests are rejected 401 on all cookie-only endpoint families (auth
    /me, sessions, logout, password; OAuth consent/tokens/clients; agent-token management;
    JSON/CSV export/import) even when a valid cookie is also present; management endpoints
    remain cookie + CSRF.
  - `tests/integration/test_oauth_mcp.py` also covers the expanded OAuth token listing fields
    (`client_name`/`client_id`/scopes/created/last-used/expires/revoked/expired/active, no
    hashes) with seeded expired/revoked rows, CSRF-protected
    `DELETE /api/v1/oauth/clients/{client_id}/tokens` revoking all of the user's grant
    families for one client (with `revoked_grants`/`revoked_codes` counts) while other
    clients/users stay active, pending unused authorization-code invalidation (including
    when only a pending code exists and after cross-user/household seeding), audit
    `oauth.client_tokens_revoked`, unknown client 404, and revoked access/refresh failures.
- `npm run typecheck && npm run build` — passed (Vite production build succeeded; existing
  chunk-size advisory only). `npm run test:navigation` — 3 passed.
- `git diff --check` — clean.
- **Manual browser/mobile smoke:** not performed for this change (no headless Chromium or
  Playwright is available in this sandbox). The new Settings Agent access component is
  typechecked and included in the production build; field states, confirmation panels,
  focus handling and responsive CSS were implemented following existing Settings/Sessions
  patterns. Browser verification at desktop and 390px remains recommended.

## Local run

```sh
just install     # Python deps
just infra       # Postgres via docker-compose.development.yml
just migrate     # Alembic
just ui-install  # npm ci in apps/web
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
  -d '{"household_name":"Our household","name":"Aravindh","email":"you@example.com","password":"WealthLedger#2026"}'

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

# 3c. Investment account (NPS, EPF, stocks, mutual funds): opening investment + opening value,
#     a monthly contribution, a value update and a partial redemption, then read the statement.
curl -s -b /tmp/wt.cookies -X POST http://localhost:8000/api/v1/assets \
  -H 'Content-Type: application/json' -H "X-CSRF-Token: $CSRF" \
  -d '{"category":"nps","name":"NPS Tier 1","invested_paise":5000000,"current_value_paise":6000000,"acquired_on":"2026-01-05","owner_allocations":{"Aravindh":100}}'
curl -s -b /tmp/wt.cookies -X POST http://localhost:8000/api/v1/assets/2/investment-transactions \
  -H 'Content-Type: application/json' -H "X-CSRF-Token: $CSRF" \
  -d '{"kind":"investment","amount_paise":1000000,"on":"2026-02-05","note":"Monthly SIP"}'
curl -s -b /tmp/wt.cookies -X POST http://localhost:8000/api/v1/assets/2/investment-transactions \
  -H 'Content-Type: application/json' -H "X-CSRF-Token: $CSRF" \
  -d '{"kind":"value_update","amount_paise":8000000,"on":"2026-06-30","note":"Annual statement"}'
curl -s -b /tmp/wt.cookies -X POST http://localhost:8000/api/v1/assets/2/investment-transactions \
  -H 'Content-Type: application/json' -H "X-CSRF-Token: $CSRF" \
  -d '{"kind":"redemption","amount_paise":2000000,"on":"2026-10-15","note":"Partial withdrawal"}'
curl -s -b /tmp/wt.cookies http://localhost:8000/api/v1/assets/2/investment

# 3d. Owner-filtered lists (global selector in the UI calls these with ?owner=<member>).
curl -s -b /tmp/wt.cookies 'http://localhost:8000/api/v1/assets?owner=Aravindh'
curl -s -b /tmp/wt.cookies 'http://localhost:8000/api/v1/loans?status=all&owner=Aravindh'
curl -s -b /tmp/wt.cookies 'http://localhost:8000/api/v1/insurance-policies?status=all&owner=Aravindh'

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
  -d '{"name":"Tata AIA Life","category":"life","owner":"Aravindh","premium_paise":5261200,"frequency":"annual","next_due_on":"2027-01-10"}'
curl -s -b /tmp/wt.cookies -X POST http://localhost:8000/api/v1/history/snapshots \
  -H 'Content-Type: application/json' -H "X-CSRF-Token: $CSRF" -d '{"month":"2026-12"}'
curl -s -b /tmp/wt.cookies http://localhost:8000/api/v1/activity
curl -s -b /tmp/wt.cookies -X PUT http://localhost:8000/api/v1/metal-rates/override \
  -H 'Content-Type: application/json' -H "X-CSRF-Token: $CSRF" -d '{"gold24k_per_gram":"13750.00"}'
```

Reminder notifications (recorded by the daily 08:00 IST `send_reminders` job; empty until the
job runs or test events are seeded). With `WT_EMAIL_API_KEY` blank the job still records these
in-app notifications and skips email:

```sh
curl -s -b /tmp/wt.cookies http://localhost:8000/api/v1/notifications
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
  (`/login`, `/register`, `/forgot-password`, `/reset-password`, `/oauth/consent`, `/assets`,
  `/loans`, `/loans/:id`, `/insurance`, `/businesses`, `/businesses/:id`, `/history`,
  `/notifications`, `/settings`).
  Vite's `/assets/*.js|css` files are served directly; the client route `/assets` still resolves
  to `index.html`. Verified with an ASGI smoke test and a live Vite-preview + uvicorn run.
- Through the Vite preview proxy: register → CSRF cookie → create asset → networth returned 200.
- An `ErrorBoundary` wraps the app so a screen-level render error shows a reload message instead of a blank page.
- Historical headless Chromium smoke (Playwright + system Chromium) was run on both Vite dev
  and FastAPI single-port builds for the screen set existing at that checkpoint: register →
  dashboard, login → dashboard, Dashboard, Assets, Asset detail, Loans, Loan detail,
  Insurance, History and Settings (including Change password), with empty and seeded data
  and **0 page errors**. This was a manual smoke check, not yet wired into CI and not
  repeated for later screens: dedicated browser smoke for `/notifications` and Settings →
  Agent access management remains unrecorded (covered by typecheck/build and API/service
  tests only). PWA/offline support is built on its own branch (see the PWA validation
  section above); automated browser E2E and the remaining full UI/UX pass are not merged
  into this docs-sync baseline and remain planned.
- **Reminder notifications UI**: header bell popover and `/notifications` page (links, loading/empty/error states, responsive list styling) are covered by `npm run typecheck` and `npm run build`; a dedicated headless-browser smoke pass has not been recorded yet.
- **Settings UX smoke** (headless Chromium, 1440 / 1280 / 1024 / 768 / 390 / 360 / 320px, plus
  1920×1080 bottom-nav check): section cards and single-row sticky nav render with zero horizontal
  overflow; nav height is 56px and clicking/deep-linking Import & export lands at 132px desktop
  (76px mobile) below the sticky header/nav with the matching chip active; scroll spy honours
  clicked Change password/Agent access at page bottom and scrolls the active mobile chip into view.
  Styled file pickers accept long filenames and clear with focus restored to the input; CSV grid
  stacks at ≤1024px and the picker wraps cleanly down to 320px; CSV preview renders row counts and
  enables `Import 1 row` with h4 heading hierarchy; disabled primary buttons use the neutral
  disabled style. No uncaught page errors (normal pre-login 401/404 resource responses only).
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
- **Global owner filter + investment ledger UI smoke** (headless Chromium, 1280px and 390px, 0 page errors):
  - Global Household/Aravindh/Jothika bar visible on Dashboard, Assets, Loans, Insurance, History and
    Settings; selecting Jothika persists across navigation and full page reload; selecting Aravindh then
    opening Loans shows only his loan; new loan/policy forms default to the selected member; policy owner
    edit: Jothika health → Unassigned removes it from Jothika's Insurance list. Insurance owner field on
    add/edit; Assets list Aravindh = OTK Shop ₹1,00,000, NPS ₹50,000, EPF ₹40,000, Aravindh bike ₹30,000
    (no Jothika assets); Jothika list = Jothika jewellery ₹50,000, OTK Shop ₹50,000, Index ETF ₹36,000.
  - Clicking OTK Shop in Aravindh- or Jothika-filtered Assets or in the Dashboard Businesses list opens the
    shared business page showing full capital ₹1,50,000 and both members' entries; Dashboard Jothika
    balance sheet shows Business ₹50,000, Stocks ₹36,000, Other ₹50,000, total assets ₹1,36,000; History
    shows the household-level note under a member filter.
  - Investment categories list: Business, Real estate, NPS, EPF, Stocks, Mutual funds, Gold, Silver, Bank
    and cash, Other (no retirement). NPS creation with opening ₹50,000 + current ₹60,000; EPF opening
    ₹40,000 with blank current → value ₹40,000 and one ledger row; stocks opening ₹30,000/current ₹36,000
    shows opening investment + value update. NPS: monthly investment ₹10,000 → value ₹70,000/16.7%; value
    update ₹80,000 → value ₹80,000/33.3%; redemption ₹20,000 → invested ₹45,000, value ₹60,000, realised
    gain ₹5,000, "Unrealised gain ₹15,000 on remaining cost"; type/month filters and clear; invalid edit
    (value update to ₹10,000) and over-redemption (₹70,000) show server errors; valid redemption edit to
    ₹30,000 → invested ₹37,500, value ₹50,000, realised gain ₹7,500. No valuation/sale forms on investment
    assets. Full model: `docs/INVESTMENT_LEDGER.md`; owner filter: `docs/OWNER_FILTER.md`.
- **Metal-rate provider change**: live fetch from GoodReturns Chennai verified on 25 Dec 2026 —
  `gold24k_per_gram=12726.00`, `gold22k_per_gram=11665.00`, `gold18k_per_gram=9545.00`,
  `silver999_per_gram=165.00` (matches the Chennai gold/silver pages, source `goodreturns.in Chennai`);
  spot provider still available via `WT_METAL_PROVIDER=spot` (`gold-api.com spot × USD/INR`).
  See `docs/METAL_RATES.md`. Existing stored spot rates remain until "Refresh live rates now" or the
  10:00 IST job runs.
- **Progress / business text / gold loan / cash UI smoke** (headless Chromium, desktop + 390px mobile, 0 page
  errors):
  - Add asset category list: Business, Real estate, NPS, EPF, Stocks, Mutual funds, Gold, Silver, Bank, Cash,
    Other (no "Bank and cash"). Cash form shows only "Cash balance (₹)" (no current value/acquired date); Bank
    ₹25,000 and Cash ₹5,000 created; Household Dashboard balance sheet shows Bank ₹25,000 and Cash ₹5,000 as
    separate lines, total assets ₹30,000.
  - Business page has no long intro/add-form paragraph or bottom note; heading "Business capital account",
    statement caption includes "shared by all members", form still works.
  - Loans list after creating a 12-month loan with 3 EMIs already paid shows "24%" next to the progress bar,
    meter `title`/`aria-label` = "24% repaid", row meta includes "24% repaid" (visible on mobile where the
    progress column is hidden).
  - Gold loan form: selecting Gold shows Start date (pledging, default today), Closing date (auto +11 months,
    editable), Annual interest rate (enabled), Loan/account ID and Gross weight; no tenure/EMI/first-EMI/opening
    paid fields. Start 15/03/2026 auto-filled closing 15/02/2027; created with rate 11.5%, no EMI, no schedule.
    List row shows from 15/03/2026, closes 15/02/2027, 11.5% p.a., 0% repaid. Detail shows Interest rate 11.5%
    p.a., Start date 15/03/2026, Closing date 15/02/2027, collateral and gold schedule note. Editing start to
    01/04/2026 auto-set closing 01/03/2027 and rate to 12%; closing with Closed on 10/03/2027 showed Status
    Closed, Closed on 10/03/2027, Start/Closing date intact.
- **Type filters / filtered totals UI smoke** (headless Chromium, desktop + 390px mobile, 0 page errors): seeded
  real estate (Flat ₹60,000 + Shared plot ₹40,000, shared 50/50), gold, cash, bank, business and personal/shop/gold
  loans. Assets type selector has All types + all 11 categories; Real estate filter shows 2 rows, subtitle
  "Real estate · 2 active assets", stats total value ₹1,00,000 / invested ₹80,000 / 2 active assets, URL
  `?category=real_estate`; NPS shows "No active assets in NPS" with ₹0 stats; Jothika owner + Real estate shows
  only Shared plot with ₹20,000 value (50%), ₹15,000 invested, subtitle "Jothika's share". Dashboard balance-sheet
  rows are links (Real estate → filtered Assets page); Dashboard liabilities list Personal (2), Shop (1), Gold (1)
  with values; clicking Personal loans opens `/loans?type=personal` showing Car loan + Jothika personal and the
  same remaining total (₹13,698.14); switching type to Shop/Gold shows only that type with matching stats; All
  types shows 4 loans. Screens tested at 390px width.
- **Custom views UI smoke** (headless Chromium, desktop + 390px mobile, 0 page errors): Manage views link ->
  Settings → Custom views; name without members validation; created "Me + Spouse" (Aravindh + Jothika) via
  checkbox form and the tab appeared in the global Viewing bar without reload. Selected view Dashboard: subtitle
  "Showing Me + Spouse: Aravindh + Jothika combined"; assets ₹25,000, liabilities ₹3,000, net worth ₹22,000,
  invested ₹22,700, income ₹80,000; balance sheet Business ₹16,000 (64%), Real estate ₹6,000 (24%), Stocks
  ₹2,000 (8%), Mutual funds ₹1,000 (4%) with Joint gold/cash excluded; loan types Personal (1) ₹1,000 + Shop (1)
  ₹2,000; Businesses row "Me + Spouse combined capital" ₹16,000 and opening it still shows the shared business
  page with ₹19,000 and all members' entries. Assets under view: OTK Shop ₹16,000, Shared plot ₹6,000, A stocks
  ₹2,000, J MF ₹1,000 (stats ₹25,000 / ₹22,700 / 4); Real estate filter → Shared plot ₹6,000 / invested ₹5,400.
  Loans under view: J shop + A personal, remaining ₹3,000; Personal filter → A personal ₹1,000. Insurance under
  view: A policy + J policy. Edited view to "Spouse" (Jothika only): selector tab updated, Dashboard ₹9,000
  assets / ₹2,000 liabilities / ₹7,000 net worth / ₹30,000 income; persisted after reload. Removed view: tab gone,
  selection fell back to Household (assets ₹32,600, net worth ₹28,850). Full example: `docs/CUSTOM_VIEWS.md`.
- **Quick EMI paid / monthly investment UI smoke** (headless Chromium, desktop + 390px mobile, 0 page errors):
  - Loan list: active scheduled Car loan row shows "Mark EMI paid" in the action column; gold loan row has no
    action. Clicking opens "Mark EMI paid?" confirmation showing the next EMI (₹340.02 for Car loan); Cancel
    records nothing; Confirm records payment matching schedule item 1 principal/interest, notice shown, row progress
    changes from 0% to 33% repaid. Loan detail header shows "Mark EMI paid"; confirmation shows "EMI #2 due
    05/02/2027 … Principal ₹333.32, interest ₹6.70"; confirming records EMI 2, then EMI 3; after the final EMI the
    button disappears and "All scheduled instalments have been recorded" is shown; 3 payments, outstanding and
    remaining total 0. Gold loan detail has no Mark EMI paid button.
  - NPS: Monthly investment block starts with "Set amount"; set ₹2,000 → "₹2,000 per month" and "Invest ₹2,000 for
    December 2026"; clicking shows confirmation "Record ₹2,000 as an investment in NPS Tier 1 dated today
    (25/12/2026)?"; confirm posts an investment row "25/12/2026 Investment Monthly investment +₹2,000" (total
    ₹12,000); block shows "Recorded for December 2026: ₹2,000 on 25/12/2026." and hides the invest button. Change
    amount to ₹2,500 → still recorded for December with ₹2,000; state persists after reload. EPF shows the same
    block and can set ₹1,500.
- **Loan payment correction UI smoke** (headless Chromium 1440px, 0 page errors): seeded an active
  Kotak-style personal loan with `opening_paid_instalments=57` and two recorded EMI payments
  (matching the accidental-payment case). Loan detail showed only schedule row #60, a **Remove**
  action only on the latest payment row, and the existing terms-locked note (historical
  latest-only flow later replaced by the issue #29 edit/reversal flow above). Clicking Remove showed
  the inline “Remove this payment?” panel with amount/date and recalculation explanation; confirming
  showed the notice “Payment of ₹1,491.64 on 02/12/2026 removed. Loan balance and schedule updated.”,
  expanded the payment schedule from 1 to 2 pending rows, and left Remove on the remaining payment.
  Automated API/service tests cover removing both payments and restoring all 3 pending rows.
- **Insurance layout regression fix**: `.policy-cols` rows used named grid areas (`main`/`premium`/`due`/`action`)
  without a desktop `grid-template-areas`, collapsing/overlapping policy rows. Added
  `grid-template-areas: 'main premium due action'`, narrowed the premium/due columns, and moved the stacked layout
  breakpoint to 1180px. Verified with seeded policies at 1280px (4-column), 1024px (stacked 3-row) and 390px
  mobile with bounding-box overlap checks: no child overlaps or collapsed widths in any row; Mark premium paid
  still advances the due date.
- **Security UI smoke** (headless Chromium, Vite dev proxy, 0 page errors): Register blocks an 11-character
  password client-side, accepts `WealthLedger#2026`; response has `X-Content-Type-Options: nosniff`,
  `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`, `Cache-Control: no-store`;
  session cookie `HttpOnly` + `SameSite=Lax` (Secure off in dev), CSRF cookie readable; Settings → Change
  password rejects mismatch, succeeds with a strong new password (Vite Origin passes the Origin check),
  clears fields, shows notice; sign out, old password rejected, new password signs in and returns to
  `/settings`. See `docs/SECURITY.md` for the transport/password explanation and full control list.
- Regression fixed: empty monthly history crashed <Dashboard> and <History> while computing the chart
  aria-label (`undefined.month`); now guarded, and both screens were re-verified empty and seeded.

## Packaging & home-lab validation (historical checkpoints)

- **Wheel/sdist**: `uv build` (and `just package`) produced
  `wealth_tracker-0.1.0-py3-none-any.whl` and `.tar.gz`; wheel inspected to contain
  `wealthtracker/static/{index.html,manifest.webmanifest,sw.js,offline.html}`, PWA
  icons (SVG/PNG 192/512/maskable/apple-touch/favicon), 12 migrations,
  `cli.py`/`resources.py`, and the `wealth-tracker` console script (stamped `sw.js`, no
  `__WT_BUILD_VERSION__` placeholder). The sdist includes frontend sources, `public/` PWA
  assets, `scripts/stamp-service-worker.mjs`, tests/docs/deploy files and excludes
  `node_modules`, `dist`, `.venv`, `.env` and backups. CI package verification asserts the
  stamped SW and all icon assets.
- **Clean-wheel smoke (historical checkpoint, before OAuth/password-reset migrations)**:
  installed the wheel into a clean Python 3.12 virtualenv; `wealth-tracker migrate` created
  all 20 application tables (+ `alembic_version` at that revision) from the bundled migrations
  on SQLite; `wealth-tracker serve` returned
  `200` for `/`, `/assets` (SPA fallback), `/health` and served the packaged UI; `/mcp` returned `307`
  to `/mcp/`.
- **Bootstrap script**: generated `.env` from `.env.example` with 64-char secret, 36-char DB password,
  64-char MCP token, matching `WT_DATABASE_URL` password and mode `600`; second run leaves the existing
  file untouched. `.env.example` loads cleanly through `Settings(_env_file=...)` (blank
  `WT_FORCE_HTTPS` is treated as unset).
- **Shell scripts**: `sh -n` passes for `scripts/bootstrap.sh`, `backup.sh`, `restore.sh` and
  `docker-entrypoint.sh`. Compose/Caddy files are syntax-checked in CI via Docker build; the full
  Compose stack requires a Docker host and is not run in the development sandbox.
- **CLI migration test** (`tests/integration/test_packaging.py`) validates a fresh SQLite migration
  through `wealth-tracker migrate` in CI.

## Test map

| File | Covers |
|---|---|
| `tests/unit/domain/test_money.py` | paise conversion, half-up rounding |
| `tests/unit/domain/test_formatting.py` | Indian grouping, compact (Cr/L), percent, date |
| `tests/unit/domain/test_amortization.py` | EMI, schedule invariants, due dates, remaining months, recast |
| `tests/unit/domain/test_networth.py` | liability basis (1A), net worth, EMI ratio, surplus |
| `tests/unit/domain/test_disposal.py` | realised gain/loss, proportional cost basis |
| `tests/unit/domain/test_business.py` | XIRR (10% one-year, same-day, no sign change), member balances, business totals, by-owner, monthly profit/return rows |
| `tests/unit/domain/test_investments.py` | investment ledger replay (contribution, value update, partial/full redemption, proportional cost basis + rounding, loss), gain/simple return/XIRR, over-redemption and invalid amount/kind errors |
| `tests/unit/domain/test_real_estate.py` | real-estate area/rate normalization and validation (finite/positive/decimals/bounds/types), integer paise rate and requires-area rule, half-up Decimal value and value cap, rate-history sort/limit/unique/future/note/unknown-key validation, same-date upsert and preservation, unknown detail keys preserved |
| `apps/web/tests/realEstate.test.mjs` | real-estate frontend helpers: area/rate parsing bounds, exact BigInt half-up (0.5 paise, 6-decimal areas, leading zeros), exact max value/overflow, history filtering/sorting, same-date note preservation, chronological append, 500-entry cap replacement rule |
| `tests/integration/test_networth_service.py` | DB aggregation, principal vs remaining-total basis |
| `tests/integration/test_loans_service.py` | create schedule, payment, close; mid-life loans (explicit + auto opening paid), prepayment recast + instalment numbering; edit terms rebuild, lock after payment, opening-paid edit; gold loans: start/closing defaults (+11 months), bullet despite tenure, rate stored, edit dates/rate/principal, invalid closing date, close date |
| `tests/integration/test_loan_payment_removal.py` | payment removal/reversal API/service: recalculated balances and schedule, final-payment/overpayment zero-state restore, reduce-tenure/reduce-emi/multiple-prepayment recasts and full-prepayment reversal, gold-loan replay incl. prepayment-flagged payment, bullet principal baseline, closed/wrong-loan/prepayment-alias rejections, CSRF, HTTP tenant isolation, audit events, unlocking terms after removing all payments |
| `tests/integration/test_loan_payment_editing.py` | payment/prepayment edit + reversal API/service: older payment edit/delete, date-order/future/split/fee/amount/note/mode/prepayment-mode validation, partial/exact/extra split replay, explicit split persistence across replay + PATCH override/amount-clear semantics + invalid/conflicting splits, opening_paid_instalments edit/reversal, shared tenure cap boundary (create/update/import), Mark EMI paid overpayment clamp, prepayment recast snapshots + reduce-tenure/reduce-EMI/edit/reverse recomputation, full prepayment reversal with later regular payment, bullet prepayment edit/delete, gold simple-interest replay after earlier edit/delete, closed/wrong-loan/CSRF/HTTP tenant isolation, direct bearer read/write scope + audit actor/source, term-edit base rebuild, legacy no-snapshot flag/guard + PATCH flag consistency, note/fee-only edits, import base/snapshot/split validation, old-backup fallback and historical custom-split inference (incl. prepayment conservative marker), JSON export/import round-trip, corrupt-base service fallback |
| `tests/integration/test_loan_recast_migration.py` | Alembic loan recast migration `b6d1f4a9c8e2`: fresh upgrade columns, batch downgrade to `9f4c2a7b1e5d`, re-upgrade, existing loan/payment preservation + base-term backfill + default `split_explicit`, historical explicit-split backfill across scheduled/bullet/gold/prepayment rows with post-upgrade replay and downgrade/re-upgrade, PostgreSQL/SQLite model DDL compilation (JSON snapshot, non-null base terms, aligned server defaults) |
| `tests/integration/test_gold_loan_cash_api.py` | Gold loan API: start/closing dates default +11 months, rate, no schedule, edit terms and re-derived closing date, invalid closing/negative rate, close with closing date; separate Bank and Cash asset categories, cash single balance default, old `bank_cash` rejected, net worth lines; asset category filter (incl. owner share, status/empty/unknown) and loan type filter (combine with status/owner, totals) |
| `tests/integration/test_api.py` | auth flow, CSRF, tenant isolation, core API roundtrip, in-progress loan, edit loan details/terms + lock after payment, remove loan (schedule/payments/audit), edit/archive/restore asset |
| `tests/integration/test_asset_owner_splits_api.py` | existing-asset owner-split editing: net worth/owner-filter/custom-view rounding + combined-view asset-list values (view-only/owner-only/conflict), validation (total 100, duplicates, unknown/cross-household, existing inactive owners, zero/negative/>100, blank/long names, >100 rows, strict integer 422), single↔multi↔Unassigned + explicit `{}` create, archived edit/restore, sold ownership edit staying sold, business metadata-only ownership edit leaving ledger capital/net worth unchanged, audit no-op/metadata-only/combined/before-after/actor-source incl. single-lot metal ownership-only no-op/changed and metal-lot edit audit, PostgreSQL row-lock compile, CSRF/tenant isolation, bearer read/write scopes, Unicode casefold/ambiguous legacy owner rejection, JSON export/import round-trip + legacy zero/partial/fractional import bypass, service validation, CSV assets import rules incl. duplicate canonical owner |
| `tests/integration/test_export_import_api.py` | JSON backup round-trip, merge/replace semantics, validation/limits, CSV module exports + formula-injection guard, auth and body limit |
| `tests/integration/test_real_estate_rate_api.py` | area × current-rate create/validation/precision/rate history, computed net worth + owner-share filters, audit; legacy manual real estate valuations; PATCH rate/area recomputation, merge semantics/explicit null clear, history upsert/preserve/note, `source="rate"` valuations and `asset.updated`/`asset.valued`, future-date/manual-valuation/divergence rejection, rate removal; category switch recompute + malformed stored-details rejection + stored future-date rejection/correction; sold rate property metadata-only PATCH (name/notes/acquired/owner allowed; details/value/valuation rejected including explicit null) + export/import value-0 round-trip; archived rate updates append valuation; history cap 500; legacy malformed JSON backup compatibility; PostgreSQL compiled `FOR UPDATE` lock; disposal; CSRF/bearer agent source-audit/cross-household isolation; CSV template/export/import rate details + preview row/column errors and atomic rollback |
| `tests/unit/domain/test_deposits.py` | FD/RD deposit details validation/canonicalization, maturity-date/tenure derivation, month-end clamping, amount/rate/tenure/start bounds, rate parser parity, low-year/far-future calendar bounds, legacy/manual mode, FD compounding worked examples + mid-term/progress/cap/periodic payout/leap-year/half-up, RD quarterly/simple accrual/before-start/maturity, XIRR cash flows, overflow, shared JSON fixture verification |
| `tests/integration/test_deposit_api.py` | FD/RD create/update validation/summary, divergent value rejection, legacy manual fallback, read-time accrual (no GET side effects) in detail/list/net worth/owner+custom view/snapshots/XIRR/portfolio, archive/sold/disposal, clear-to-manual effective freeze, merge+category switch+malformed stored rejection, far-future overflow create/PATCH/import, sold category lock, RD disposal-date cost basis, MCP serializer/order, JSON/CSV export-import (stale active recompute, legacy preservation, sold 0), CSV row/column errors/atomic rollback |
| `tests/integration/test_reminders_service.py` | Reminder windows/dedupe/delivery/isolation plus term-driven FD/RD valuation/stale reminder exemption, legacy FD/RD reminders, and persisted valuation-event resolution after conversion |
| `apps/web/tests/deposits.test.mjs` (`npm run test:deposits`) | BigInt fixed-point FD/RD preview mirroring backend worked examples + shared 588-valid/14-invalid Python-generated fixture (`tests/fixtures/deposit_vectors.json`), periodic interest overflow cap, rate/tenure/date parsing parity (low years, scientific notation), month-end add months, invalid/legacy null handling |
| `tests/integration/test_csv_import_api.py` | CSV templates/preview/commit for `assets`, `valuations`, `loans`, `loan_payments`, `insurance`, `premiums`, `income`, `owners`: quoted templates/auth, strict UTF-8/BOM/CRLF/header/row/field/body limits, dry-run rollback/no audit, atomic rollback (including prepayment schedule/EMI), owner duplicates including inactive owners, unique active parent-name resolution (unknown/ambiguous/cross-household plus same names in two households), valuation order/dates/sold-archived guards, payment/prepayment/premium date/order/future/over-outstanding/status rules, historical vs normal premium advancement, audit counts, CSRF/Origin/tenant isolation |
| `tests/integration/test_modules_api.py` | insurance + premium advance, remove policy; income per family member + household/owner EMI ratio; history/activity; metal-rate override + automatic gold/silver valuation and revalue; business capital-account ledger: investments, profit split (reinvested vs taken out), capital withdrawals, derived asset value, household/owner net worth, XIRR/simple return, by-owner and monthly summaries, edit/remove, validation (over-withdrawal, reinvested > profit, future date, valuation/disposal blocked); real-estate details roundtrip |
| `tests/integration/test_metals_service.py` | GoodReturns city gold/silver page parsing (intro, HTML entities, table fallback, per-kg fallback, derived 22K/18K, unparseable error), env-isolated settings tests, city slug validation/normalisation and URL derivation, blank/whitespace URL override handling, invalid city via env, explicit and legacy Chennai URL override precedence, spot payload parsing, source labels for goodreturns/configured city/custom URL/custom host/silver-only/spot, unknown provider rejection, per-purity rate helpers, live refresh stores non-override rate + revalues assets, scheduler registration/id set and Asia/Kolkata times for 10:00 IST `daily_metal_rate_refresh`, 23:55 `month_end_snapshot`, 08:00 IST `send_reminders` and 09:00 IST `monthly_investments` |
| `tests/integration/test_account_api.py` | household/owners, PATCH + list endpoints, change password, session revoke; owner creation/duplicates + owner-filtered net worth |
| `tests/integration/test_capital_and_owners_api.py` | investment ledger API: NPS opening, contributions, value update, redemption/proportional cost basis, asset sync, net worth, validation, blocked valuation/disposal/PATCH; EPF/stocks/mutual funds opening behaviour, retirement rejected, future date, archived lock; global owner filters for assets (shares + business ledger capital), loans and insurance policies (create/validate/filter/reassign/clear) |
| `tests/integration/test_investment_member_ledgers_api.py` | derived per-member investment sub-ledgers API: 60/40 reconciliation/statement/XIRR coverage/owner filter/ownership-change rescale/Unassigned household preservation, three-owner rounding + inactive owner + archived asset, gift/empty/unassigned/full-redemption states, validation/tenant isolation/bearer scopes, JSON + CSV export/import contract/round-trip, legacy partial/over-allocated JSON imports, fractional partial/over formatting (7 tests) |
| `apps/web/tests/investmentLedger.test.mjs` | member-ledger frontend helpers: selected-member fallback/pruning, roving tab keyboard index wrapping, ownership partial/over-allocated/fractional/mismatch notices and XIRR coverage captions (6 Node tests, `npm run test:ledger`) |
| `tests/integration/test_views_api.py` | custom view CRUD + validation (name/members/duplicate/unknown/remove), owner+view conflict 400 across endpoints, combined net worth (summed shares, business ledger capital, loans, per-owner latest income, asset lines/share %), combined assets with category filter, combined loans with type filter, combined insurance, view update re-derived owner equivalence, removed view 404 |
| `tests/integration/test_convenience_api.py` | Quick mark EMI paid API: scheduled split, outstanding/remaining/payment updates, sequential EMIs, no pending EMI, gold/no schedule and closed loan rejection; monthly investment setting on assets (PATCH/create validation, non-ledger rejected, quick contribution via investment transaction) |
| `tests/integration/test_monthly_investments.py` | Recurring monthly investment scheduler: Asia/Kolkata month boundaries, idempotent reruns, manual one-click respect, unrelated-note contributions, catch-up/missed-month skips, note-edit/removal auto vs manual semantics, SQLite rowid-reuse replacement, savepoint/household rollback counts, audit fingerprints, `monthly_plan` states, non-raising scheduler wrapper and PostgreSQL `FOR UPDATE` SQL |
| `tests/unit/domain/test_reminders.py` | reminder windows (EMI catch-up 0–3 days/overdue stable 3-day window; premiums/maturities exact 30/7/1) and monthly `YYYY-MM` period markers |
| `tests/unit/test_config.py` | stale valuation bounds plus email settings defaults/blank normalization, address/URL validation, environment reading, `SecretStr` masking in repr/`model_dump()`/JSON; rate-limit Redis URL (optional numeric DB path, rejects query/fragment/non-numeric path), prefix/timeout, API-limit and auth login-attempt/window bounds, defaults/env, invalid URLs rejected with masked inputs |
| `tests/unit/test_email_service.py` | mocked-transport Resend payload/headers, unconfigured/no-recipient skip without HTTP, provider/network/timeout failures, secret/body-free logs |
| `tests/integration/test_reminders_service.py` | reminder due-date windows/kinds, per-period dedupe/new windows/months, EMI missed-window catch-up and overdue, resolved-obligation filtering (paid EMI, advanced premium, closed loan/policy, revalued/stale asset), failed-email retry without duplicate notifications and resolved-failure skip, savepoint SQL failure isolation, Postgres `FOR UPDATE` lock statement, unconfigured skip, mocked success/failure delivery, household/entity isolation, scheduler wrapper safety |
| `tests/integration/test_notifications_api.py` | `GET /api/v1/notifications` auth, limit validation, field mapping/order, exclusion of run summaries, tenant isolation, and `/activity` filtering of system reminder rows |
| `tests/integration/test_security.py` | Password policy/validator and SecretStr masking; register/login/change-password policy + legacy short-password login; cookie flags and Secure option; login rate limiting (429 + Retry-After); CSRF token + Origin checks (evil/same-origin/dev Vite, login origin); security headers/no-store; HTTPS redirect + HSTS + CSP middleware; production config guardrails (OAuth-only, explicit https public base, static fallback strength); MCP bearer-token gate wrapper (401 challenges, non-ASCII header, production OAuth-only 401) and actual `/mcp/` |
| `tests/unit/test_rate_limit.py` | In-memory + fake-Redis sliding window allow/limit/remaining/reset/retry-after, expiry/pruning, namespace/key isolation, reset/clear, bounded in-memory per-key/global timestamps + LRU active-key protection, per-key 100,000 cap boundary at 10,001 requests, peek/no-record, hash-only Redis keys, TTL, Redis server `TIME` ignoring skewed worker clocks, Redis limit=0 no-eval short-circuit, concurrent atomic consume across two stores, generic fail-closed timeout/connection/reset/clear/ping/build/lazy-config errors with secret-free logs, store factory selection, startup initialize/ping and close/aclose semantics |
| `tests/integration/test_rate_limit_shared.py` | Fake shared Redis across worker stores for login/password-reset/OAuth register/token/consent/revoke limits (429 + Retry-After), successful login/reset-confirm cross-worker key resets, best-effort post-success reset failure still 200, arbitrary/rotating Authorization headers unable to bypass pre-auth normalized-IP bucket or create keys, verified-only per-token buckets, `/mcp/` + dedicated/trailing-slash pre-auth coverage, `max=0` disabling verified agent/OAuth/static token buckets against healthy and failing stores, MCP OAuth `last_used_at` unchanged on 429/503, IPv4/IPv6 normalization/isolation, startup/lifespan init/close, `/health` 503 and fail-closed 503 responses with no credential/email leakage and security headers intact |
| `tests/integration/test_packaging.py` | `.env.example` loads as valid dev config; blank `WT_FORCE_HTTPS` semantics; SPA static-directory precedence (override > wheel > repo > none); migrations directory resolution; `wealth-tracker migrate` creates schema on SQLite; PWA public assets/manifest/icons/sdist/scripts inclusion, SW placeholder and build-stamp/package script/Node engine checks |
| `tests/integration/test_pwa_static.py` | PWA static serving: manifest `application/manifest+json` + `no-cache`, `sw.js` `no-cache` + `Service-Worker-Allowed: /`, offline page/shell revalidation, sensitive SPA routes (`/login`, `/register`, `/forgot-password`, `/reset-password?token=...` + no-referrer, `/oauth/consent`) forced `no-store` vs normal shell `no-cache`, explicit admin routes before fallback (`/health`, OAuth metadata) + real `main.app` no-store, `/api`/`/mcp/` not shadowed and `no-store`, `/mcp` 307 redirect security headers/no-store, traversal containment, production CSP/security headers on static responses |
| `apps/web/tests/sw.test.mjs` | Service worker policy via Node VM: root/subpath canonical app-relative path normalization + encoded/dot-segment exclusions, API/MCP/OAuth/health/docs/cross-origin/non-GET/range/auth exclusions, allowlisted static-only cache policy, `no-store`/`private`/comma-list `Vary`/opaque cacheability, shell extraction skipping HTML/other links, install precache + prune + HTML rejection, first-install vs update waiting `skipWaiting` semantics, cache-first static vs network-first manifest/navigation validated-shell update (never offline/error/sensitive poisoning) + root-index normalization + offline shell/`offline.html`/503 fallbacks, subpath scope caching, activate old-cache cleanup + claim |
| `tests/integration/test_oauth_mcp.py` | OAuth metadata, dynamic client registration/redirect validation, login/consent/deny, PKCE valid/invalid/expired/reused codes, token hashing/TTLs, refresh rotation/reuse/scope/expiry, revocation/token management (incl. token listing fields and revoke-all-for-client with audit), 401/403 challenges, scope-filtered MCP tool lists/per-call denial, household binding/cross-household denial, resources, static fallback, MCP disable switch |
| `tests/integration/test_agent_tokens.py` | Settings/REST agent-token lifecycle: create/list/revoke, one-time plaintext and SHA-256-at-rest checks, name/scope trim/dedupe/validation and least-privilege default, CSRF on cookie management, bearer read/write scope enforcement, CSRF-exempt bearer (cookie ignored when Authorization present), malformed/duplicate/non-ASCII/oversized/wrong-prefix/revoked 401s, `last_used_at` unchanged on 401/403 and atomic update on success, household isolation/cross-household 404, cookie-only endpoint-family bearer rejection, `source=agent` audit attribution |
| `tests/integration/test_oauth_migration.py` | Alembic OAuth migration `3c9f2a7b1d4e` (now through current head `f4b1c9d2e7a3`): fresh upgrade columns/indexes, downgrade to `0475fd7ba6ba`, re-upgrade, and existing-data upgrade without loss |
| `tests/integration/test_password_reset.py` | Password reset API/security: user-row lock usage/SQL compile and inactive recheck on request/confirm, enumeration-safe known/unknown/inactive request responses, hashed-only token storage (no plaintext token/email in audit/logs; no actor email), pending audit committed before background email and updated after mocked sent/failed/raised delivery, no token + skipped audit when unconfigured or no trusted base URL, loopback dev fallback, configured `WT_PUBLIC_BASE_URL` link ignoring spoofed Host, stale-token purge, 422 responses never echoing passwords/tokens, `/reset-password` no-referrer header, expiry/invalid/reuse rejection, policy/strength/schema validation, single-use confirmation revoking all sessions, other reset tokens, OAuth/MCP access+refresh tokens and pending auth codes, change-password OAuth revocation, legacy short-password login until reset, request/confirm rate limits (429 + Retry-After), CSRF-exempt/Origin-checked reset endpoints |
| `tests/integration/test_password_reset_migration.py` | Alembic password-reset migration `9f4c2a7b1e5d` (updated to current head `f4b1c9d2e7a3`): fresh upgrade columns/indexes/FKs, downgrade to `3c9f2a7b1d4e`, re-upgrade, existing-data preservation, PostgreSQL/SQLite model DDL/index compilation, and PostgreSQL `SELECT ... FOR UPDATE` compile check |
| `tests/integration/test_jewellery_migration.py` | Alembic jewellery migration `c4a7e2f1d9b3`: platinum column + asset_images table, downgrade/re-upgrade with existing data preservation, FK/index/unique checks, PostgreSQL/SQLite model DDL compilation |
| `tests/integration/test_entity_documents_migration.py` | Alembic entity-documents migration `d2e8f4a1c6b9` (chained from `c4a7e2f1d9b3`): fresh upgrade/downgrade/re-upgrade, existing household/asset/loan/policy preservation, CHECK (one-entity/content-type/positive-size)/unique/FK/index checks, PostgreSQL/SQLite model DDL compile and PostgreSQL offline SQL compile |
| `tests/integration/test_family_members.py` | Household invites/roles API + review fixes (15 tests): invite creation returns fragment one-time path/URL + normalized email/role, SHA-256-only storage, expiry, audit/log hygiene, uniform 409 detail pending/existing cross-household, email sent/failed/skipped states, accept auto-login/single-use/policy/409 race, conditional revoke/idempotency/accepted-not-revoked, expiry/invalid tokens, tenant 404s, member financial-route success vs owner-only 403 matrix, bearer domain access vs cookie-only admin 401, CSRF/Origin/accept limits, last-active-owner and self-deactivation guards, deactivation/reactivate/revoke-sessions including OAuth/pending-reset/agent-token revocation, owner-email audit actors incl. metal refresh + global no-audit, creator-tracked agent tokens with demote/deactivate/legacy-NULL/defense checks, self-demotion, exact-household-email export redaction preserving @ token names/other emails, Postgres lock/conditional-revoke SQL compile, OAuth code/refresh revocation, `/accept-invite` no-referrer/no-store |
| `tests/integration/test_family_invites_migration.py` | Alembic migration `f4b1c9d2e7a3` (chained from `d2e8f4a1c6b9`): fresh upgrade/downgrade/re-upgrade, existing household/user/token preservation + `agent_tokens.created_by_user_id` active-owner backfill and legacy NULL, role CHECK/unique token/FK/index/column checks, PostgreSQL/SQLite model DDL compile, PostgreSQL offline SQL upgrade/downgrade compile and `SELECT ... FOR UPDATE` lock compile |
| `apps/web/tests/invite.test.mjs` (`npm run test:invite`) | Invite frontend helpers: owner role check, email validation, trusted absolute vs current-origin invite link resolution, sent/failed/skipped (incl. missing public base URL) email-status copy without tokens, fragment token extraction, legacy query fallback, URL scrubbing both, accept-invite form validation (7 Node tests) |
| `tests/integration/test_entity_documents_api.py` | Entity document attachments: asset/loan/policy upload/list/download/delete, streaming/staging + type/magic/size/count/batch/body-cap/multipart validation, plain-text control/BOM/streaming rules, filename hardening and RFC 5987 attachment headers, tenant/cross-entity/CSRF/bearer scopes, sold/closed attachability, defensive corrupt-metadata 404, audit, entity-delete/replace-import cleanup, failed delete/import preservation, collision O_EXCL safety, policy lock compile, JSON export/import metadata skip, orphan/CLI cleanup, rollback file cleanup and settings bounds |
| `tests/integration/test_uploads_archive.py` | Uploads archive/restore CLI/script checks including `documents/` nested files alongside images, unsafe member rejection, staging swap/rollback and backup inclusion |
| `tests/unit/test_openapi_schema.py` | Exporter subprocess check under ambient `WT_*`/`.env`, plus temp stale/CRLF snapshot and temp backend-mutation failure modes (3 unit tests) |
| `apps/web/tests/apiClient.test.mjs` (`npm run test:api`) | OpenAPI snapshot core paths/schemas, generated TypeScript core fields/header/no `@ts-nocheck`/no `eslint-disable`, `api.ts` generated-alias usage, and temp generated-TS/snapshot drift failure modes (5 Node tests); compile-time request-enum/dictionary guards live in `apps/web/tests/types/apiContract.ts` via `tsconfig.json` |
| `apps/web/tests/assetClasses.test.mjs` | Frontend asset class labels/defaults/overrides, prototype-key rejection/own-key labels, class→Assets-group and category→group mappings, filter group labels/drill-down action labels and shared `tests/fixtures/asset_taxonomy.json` parity with Python (9 Node tests) |
| `apps/web/tests/assetSummary.test.mjs` | Assets client filter/search (incl. whitespace/prototype-key overrides), summary totals excluding unavailable assets, no-buy-price jewellery gain exclusion and hints, signed gain/loss card states, dynamic XIRR labels/hints/notes, loading/error/no-flow stale clearing (11 Node tests) |
| `tests/unit/domain/test_asset_classes.py` | Backend asset class/group/label taxonomy parity with shared fixture, category defaults, class overrides (incl. prototype-key rejection) and search text (6 unit tests) |
| `tests/integration/test_asset_filtered_xirr_api.py` | Filtered `/assets/xirr`: groups/overrides, search label parity, whitespace/Unicode owner/search normalization, status policy, owner/view visibility and scaling, single business-ledger query reuse, bearer read/write scopes, coverage/no-flow/empty, validation/isolation (7 integration tests) |
| `tests/integration/test_jewellery_api.py` / `test_jewellery_rates.py` / `test_asset_images_api.py` | Jewellery validation/live valuation/net worth/allocation/snapshots/reminders/archive/export/CSV, platinum provider parsing/tolerance, image upload/serve/delete validation/limits/tenant/CSRF/bearer/traversal/orphan cleanup/export metadata |
| `tests/unit/test_password_reset_service.py` | Reset base-URL selection/validation (configured public origin, loopback-only dev fallback, non-loopback/malformed rejection, production missing), reset link/email content, mocked Resend payload/headers/log hygiene, unconfigured skip, password payload masking |

DB-backed tests use in-memory SQLite (`aiosqlite` + `StaticPool`) for speed; migration files are validated
separately against SQLite (and will be run against Postgres via `just migrate`). The CLI migration test
also exercises the real Alembic environment via the packaged entry point.

## OAuth 2.1 / MCP validation

Implemented and checked on 2026-12-26 (SQLite in-memory integration tests; no live Postgres or
browser E2E in this sandbox):

- Historical checkpoint at the OAuth milestone: 319 tests passed (`pytest -q`); the issue #30
  branch checkpoint was **699 passed** (mypy 82 source files, 111 Node tests, migration
  `f4b1c9d2e7a3`). The final combined branch baseline (issue #76 rebased onto main) is
  **776 passed**, mypy 83 source files, 116 Node tests, and all 18 Playwright E2E specs passed
  locally with system Chromium 159.0.8154.58.
- `tests/integration/test_oauth_mcp.py` exercises:
  - Protected Resource Metadata and authorization-server metadata (fields, scopes, endpoints,
    canonical `http://test/mcp/` resource, no-store headers).
  - Dynamic public client registration and redirect URI validation (HTTPS/loopback-only,
    fragments, credentials, wildcards, duplicates), least-privilege default scope, grant and
    auth-method restrictions.
  - Unauthenticated `/oauth/authorize` redirect to `/login?next=...`, logged-out
    authorize -> login -> consent -> approve flow, validated consent details submission,
    consent details and approval/denial, missing/plain/expired/mismatched PKCE, redirect
    mismatch, scope escalation and invalid resource rejection.
  - Duplicate query/form/JSON parameters rejected (`invalid_request` / duplicate consent
    detail 400), including client/scope smuggling attempts.
  - OAuth register/token/consent rate limits (429 + `Retry-After`), OAuth/consent body limit
    (413), and opportunistic purge of expired auth codes/tokens on token issuance.
  - Authorization-code exchange, single-use reuse rejection (replay revokes the issued token
    family), expired code rejection, PKCE verifier failure, and at-rest SHA-256 hashing for
    codes/access/refresh tokens (plaintext values absent from `oauth_tokens`/`oauth_auth_codes`).
  - Access/refresh TTLs, refresh rotation (previous access token revoked), old-refresh reuse
    invalidation and family revocation, refresh scope narrowing/broadening, refresh expiry.
  - Standard `/oauth/revoke` (mismatched client no-op 200, unknown token 200, omitted public
    client_id revokes by token possession) and `/api/v1/oauth/tokens` listing/revocation with
    CSRF and ownership checks.
  - MCP OAuth resource server through real Streamable HTTP initialize, `tools/list`,
    `tools/call` and `resources/read`: 401 `WWW-Authenticate` (`resource_metadata`, `scope`,
    `invalid_token`), 403 `insufficient_scope`, scope-filtered tools for read-only, write-only
    and full tokens, per-call and per-resource scope enforcement (including read-only,
    write-only and other-household tokens), unknown-tool write fallback, fail-closed default
    auth context without request auth, token-household binding, mismatched `household_id`
    rejection, cross-household asset/loan/resource denial, agent audit actor/source marker
    (`source=agent`, OAuth client name), static-token fallback compatibility with non-ASCII
    bearer rejection, and `WT_MCP_ENABLED=false` returning 404.
- Production guardrail tests cover OAuth-only production without a static token, required
  explicit https `WT_PUBLIC_BASE_URL` (including malformed whitespace/port/credentials/
  path/query/fragment/wildcard/http values), optional strong static fallback, and MCP
  production missing-auth 401 challenges.
- Frontend safe-next navigation tests (`apps/web/tests/navigation.test.mjs`) cover rejecting
  external/protocol-relative/backslash/control/encoded-control/login/register redirects and
  classifying backend paths for full-page navigation; Login/Register preserve `next`.
- `tests/integration/test_oauth_migration.py` runs Alembic on disposable SQLite databases:
  fresh `upgrade head` creates `oauth_clients`, `oauth_auth_codes`, `oauth_tokens` with
  expected columns/unique indexes; downgrade to `0475fd7ba6ba` removes only the OAuth tables;
  re-upgrade succeeds; upgrading an existing populated database preserves household/user rows.
- Consent UI: `apps/web/src/pages/OAuthConsent.tsx` route `/oauth/consent` is wired into the
  SPA, clears stale details on query changes, uses semantic definition lists and submits the
  validated details fields; `/login?next=...` validates same-origin paths, preserves `next`
  through Register and uses full-page navigation for backend `/oauth/authorize`; `tsc --noEmit`,
  Vite production build and the Node navigation tests pass.
- Migration test assertions cover OAuth table columns/nullability/unique and family indexes,
  foreign-key targets, fresh upgrade/downgrade/re-upgrade, populated pre-upgrade data
  preservation on SQLite, and model DDL compilation for PostgreSQL/SQLite dialects.
- Not run here: a live PostgreSQL migration/upgrade (model DDL compiles for PostgreSQL and the
  migration uses portable SQLAlchemy types; CI/prod Postgres verification remains
  recommended), headless browser E2E of the consent screen, and live testing against
  third-party MCP clients. Dynamic client registration is intentionally unauthenticated
  (RFC 7591); per-IP rate limits/body caps are in-process single-worker, and exposure should be
  reviewed for public deployments.

## Schema migrations

```sh
just migrate                       # alembic upgrade head
just revision "message"            # autogenerate a new revision
```

Current head: `f4b1c9d2e7a3` (16 revisions).

Revisions: `5dfdc3d8af43` initial schema (16 tables) → `dad5483d85d0` auth users and sessions → `dae92ddf9728` loan opening_paid_instalments (server default 0) → `45168e22850f` asset details JSON + business_transactions table → `738e274069ca` income & business_transaction owners (nullable) → `83e80a78197a` business_transactions.reinvested_paise (server default 0) + reset of prior business ledger rows/business asset values (decision 7A) → `5483abce7074` investment_transactions table + insurance_policies.owner (nullable) + retirement→nps mapping + opening ledger backfill for existing nps/epf/stocks/mutual_funds assets → `97500caf4cc6` loans.start_on + loans.maturity_on (nullable) + bank_cash→bank category split (new cash category is API/UI only) → `eb8fdacf889b` custom_views table (household_id, name, members JSON, created_at) → `0475fd7ba6ba` assets.monthly_investment_paise (BigInteger, server default 0) → `3c9f2a7b1d4e` OAuth 2.1 oauth_clients, oauth_auth_codes, oauth_tokens (hashed codes/tokens, scopes, canonical audience, expiry/revocation, household/user binding, family/rotation indexes) → `9f4c2a7b1e5d` password_reset_tokens (unique SHA-256 token_hash, user/household FKs, expires_at, used_at, revoked_at, created_at) → `b6d1f4a9c8e2` loans.base_tenure_months/base_emi_paise (non-null, server default 0 + backfill from current terms) and loan_payments.recast_snapshot (nullable JSON none-as-null) + split_explicit (Boolean non-null server default false), with batch-table downgrade → `c4a7e2f1d9b3` metal_rates.platinum999_per_gram (Numeric(12,2) nullable, batch add/drop) + asset_images metadata table (asset/household FKs, unique UUID filename, unique (asset_id, sort_order), content type/size/order/created_at, indexes) → `d2e8f4a1c6b9` entity_documents metadata table (household + nullable asset/loan/insurance_policy FKs with exactly-one, content-type-allowlist and positive-size CHECKs, unique UUID filename + extension, original_name/content_type/size/uploaded_by/created_at, indexes; documents stored under `WT_UPLOADS_DIR/documents/`) → `f4b1c9d2e7a3` household_invites table (household/inviting-user/accepted-user FKs, normalized email, role CHECK `owner`/`member`, unique SHA-256 token_hash, expiry/accepted/revoked/created timestamps, indexes) + `agent_tokens.created_by_user_id` nullable indexed users FK with active-owner backfill (batch-table downgrade).

Migration `9f4c2a7b1e5d` adds `password_reset_tokens`; verified via `tests/integration/test_password_reset_migration.py` (fresh upgrade/downgrade/re-upgrade, existing-data preservation on SQLite, PostgreSQL/SQLite DDL compile); live PostgreSQL execution remains a deploy/CI check.

Migration `b6d1f4a9c8e2` adds loan recast/base-term columns; verified via `tests/integration/test_loan_recast_migration.py` (fresh upgrade/downgrade/re-upgrade, existing loan/payment preservation + backfill on SQLite, PostgreSQL/SQLite model DDL compile); live PostgreSQL execution remains a deploy/CI check.

Migration `c4a7e2f1d9b3` adds `metal_rates.platinum999_per_gram` and `asset_images`; verified via `tests/integration/test_jewellery_migration.py` (fresh upgrade/downgrade/re-upgrade with existing household/rate/asset data preservation on SQLite, FK/index/unique checks, PostgreSQL/SQLite model DDL compile); live PostgreSQL execution remains a deploy/CI check.

Migration `d2e8f4a1c6b9` adds `entity_documents`; verified via `tests/integration/test_entity_documents_migration.py` (fresh upgrade/downgrade/re-upgrade with existing household/asset/loan/policy data preservation and document row insertion on SQLite, CHECK/unique/FK/index checks, PostgreSQL/SQLite model DDL compile, PostgreSQL offline SQL upgrade/downgrade compile); live PostgreSQL execution remains a deploy/CI check.

Migration `f4b1c9d2e7a3` adds `household_invites` and `agent_tokens.created_by_user_id`; verified via `tests/integration/test_family_invites_migration.py` (fresh upgrade/downgrade/re-upgrade with existing household/user/token preservation and active-owner backfill/legacy-NULL checks on SQLite, invite role-CHECK/duplicate-token checks, required columns/indexes/FKs, PostgreSQL/SQLite model DDL compile, PostgreSQL offline SQL upgrade/downgrade compile and `FOR UPDATE` lock compile); live PostgreSQL execution remains a deploy/CI check.

Migration `83e80a78197a` was verified against SQLite with seeded data: a business asset plus transaction and a gold asset; after upgrade business values are 0 with no rows, gold untouched. Migration `5483abce7074` was verified against SQLite with seeded retirement/stocks/mutual-funds/other assets and an insurance policy: retirement became nps, opening investment/value-update rows replayed to the same invested/current values, the mutual-funds asset with no acquired date got today's date, other assets were untouched, and insurance_policies gained the owner column. Migration `97500caf4cc6` was verified against SQLite with a seeded `bank_cash` asset and gold loan: the asset became `bank`, both loan date columns were added (existing gold loan dates null until edited), other data untouched. Migration `eb8fdacf889b` adds the `custom_views` table (fresh `alembic upgrade head` on SQLite verified). Migration `0475fd7ba6ba` adds `assets.monthly_investment_paise` with server default 0 (verified via fresh `alembic upgrade head` and existing rows default to 0). Migration `3c9f2a7b1d4e` adds the three OAuth 2.1 tables; verified via `tests/integration/test_oauth_migration.py` (fresh upgrade/downgrade/re-upgrade and populated pre-upgrade database preservation on SQLite); PostgreSQL execution remains a deploy/CI check.

## Milestone checklist

- [x] Domain layer + tests
- [x] DB models + initial migration
- [x] Net worth / assets / loans services + API
- [x] MCP server (13 tools + resources) — OAuth 2.1 (metadata, PKCE + consent, scoped hashed/revocable household-bound tokens) plus interim static `WT_MCP_AUTH_TOKEN` fallback and production guardrails
- [x] Auth foundation (register/login/logout/me, CSRF, tenant isolation)
- [x] Account endpoints: household, owners, change password, session list/revoke; Settings → Sessions UI (current/active/revoked/expired sessions, current-device marker, revoke other devices)
- [x] PATCH + list endpoints for assets (valuations), loans (payments), insurance (premiums)
- [x] Insurance, income, history/activity, metal-rate modules + API
- [x] In-progress loans: opening paid instalments (explicit or auto-counted), original instalment numbering, prepayment recast
- [x] Family members (owners): add/deactivate in Settings; **global Household / member selector** in the app shell (persisted per household) filtering Dashboard, Assets, Loans and Insurance; owner-filtered net worth; new asset/loan/policy forms default to the selected member (`docs/OWNER_FILTER.md`)
- [x] Insurance policies carry a validated family-member owner; list/owner filter; reassign/clear owner; shown in list meta
- [x] Owner-scoped Assets list values (non-business owner_allocations share; business ledger capital; detail pages stay full); Dashboard Businesses list links to the shared business page with all members' entries
- [x] Edit loan: metadata always; terms (principal, rate, tenure, EMI, first due, opening paid) until first payment, with schedule rebuild; locked after payment
- [x] Assets: Edit asset (name, category, owner, values, real-estate cost fields, notes) including **multi-owner split percentages** with validated Owner/Share rows, add/remove, live total feedback, audit `asset.owners_updated`, immediate net-worth/owner-filter/custom-view updates and preserved single-owner/Unassigned flow; Remove → Archived (excluded from net worth) + Restore; sold assets only via disposal
- [x] Loans: Remove loan permanently (deletes loan, schedule, payment history; audit `loan.removed`)
- [x] Real estate: optional area (sq.ft), registration charges, brokerage; total cost computed live and stored; shown on detail
- [x] Real estate: area × current rate per sq.ft. valuation (details JSON, no migration), validated derivation/precedence over manual value (future dates rejected rate-driven including stored dates on category switch, malformed stored details rejected, merge PATCH with explicit null clear, category round-trip recompute), dated rate history seeded/upserted preserving notes and rejecting beyond 500 entries, AssetValuation `rate` rows + audit for active/archived, sold assets stay 0 and reject value/detail/valuation keys including explicit null while SPA sold edit is metadata-only, row-locked PATCH, Add/Edit rate inputs with read-only computed value + explicit-null clear, detail Property rate panel/history, manual legacy preservation, JSON/CSV import-export compatibility (sold/legacy backups)
- [x] Business/shops: multiple business assets with a **member capital-account ledger** (`docs/BUSINESS_LEDGER.md`); no manual valuation — business value = investments + reinvested profit − capital withdrawals
- [x] Gold loan: Loan / account ID and Gross weight captured on add/edit and shown in list/detail; **Start date (pledging), Closing date (default start + 11 months, editable) and Annual interest rate** on add/edit; bullet (no EMI schedule) with rate stored; list/detail show dates, rate and (when closed) Closed on; close form has Closed on date
- [x] Loans list progress: visible `%` beside the bar, hover/aria title (`NN% repaid`) on the meter, and `% repaid` in row meta for mobile
- [x] Separate **Bank** and **Cash** asset categories (old Bank and cash split; existing `bank_cash` assets migrate to Bank); Cash has a single "Cash balance" field and separate Dashboard line
- [x] Business detail page text trimmed (no long intro/add-form paragraph or bottom note; shared-page hint in statement caption)
- [x] Type filters and type-level values: Assets category filter (`?category=`, default in Add form) with total value / invested / count stats; Loans type filter (`?type=`, default in Add form) with stats for the selected type, status and owner; empty states per type
- [x] Dashboard type drill-down: balance-sheet category rows link to filtered Assets; liabilities show per-loan-type counts and remaining totals, each linking to filtered Loans
- [x] **Custom views**: Settings → Custom views to create/edit/remove saved member groups (e.g. Me + Spouse); views appear in the global Viewing bar; selecting one filters Dashboard/Assets/Loans/Insurance with combined net worth, asset shares, business capital, loans, policies and income; selection persists and falls back to Household if removed; type/category filters combine (`docs/CUSTOM_VIEWS.md`)
- [x] **Quick Mark EMI paid**: one-click action with confirmation on active scheduled loans in the Loans list and loan detail; records the next unpaid EMI with its scheduled principal/interest split (`POST /loans/{id}/emi-paid`); button disappears after the final EMI; gold/bullet and closed loans excluded
- [x] **Monthly investment plan + daily scheduled recurring monthly investments** for NPS/EPF/stocks/mutual funds: save a fixed monthly amount on the asset (`monthly_investment_paise`), one-click “Invest ₹X for <Month>” with confirmation, recorded state for the current month, change/clear amount; daily 09:00 IST `monthly_investments` job auto-creates one current-month entry with idempotency/audit/no migration and UI Pending/Recorded/Auto-recorded/Paused/Skipped states; regular ledger entries remain available (`docs/INVESTMENT_LEDGER.md` §5.1)
- [x] Security baseline (`docs/SECURITY.md`): Argon2id explicit parameters, SecretStr password fields, 12–128 char password policy for new/changed passwords (legacy short passwords still sign in), rehash-on-login, timing-equalized unknown-user login, login throttling, secure cookie flags (forced in production), CSRF constant-time compare + Origin checks, HTTPS redirect/HSTS/CSP/security headers/no-store, production config guardrails, interim MCP bearer-token gate
- [x] Change-password UI in Settings (current password required, policy enforced, other sessions revoked); Settings UX pass (section cards, sticky section navigator/responsive chips, styled file picker, two-step CSV import layout, neutral disabled controls)
- [x] Business ledger entries: investment, profit (total profit split into reinvested and taken out), capital withdrawal; edit/remove with non-negative member balances enforced; valuation/disposal rejected for business
- [x] Business per family member: every entry carries a family member (or Unassigned); per-member capital balance, invested, profit, reinvested/taken out, withdrawn, XIRR and simple return; owner-filtered net worth uses ledger capital
- [x] Business statement UI: newest-first bank-style statement with running balance, member/type/month filters, member snapshot, monthly profit history (profit and monthly return), "View statement" per member, add/edit forms with live taken-out preview; shared page showing all members' entries
- [x] Business returns: XIRR overall and per member (dated cash flows, terminal capital today), simple return, monthly return = month's profit ÷ opening capital
- [x] Gold/silver assets: weight (g), purity (gold 999/916/750; silver 999/925/800), purchase price → auto current value from latest metal rates; revalued on rate change
- [x] Jewellery inventory with live metal valuation + asset images (issue #64, migration `c4a7e2f1d9b3`): jewellery Assets category/filter, metal/quality/weight/buy price/date/notes/owner/archive, server-computed values with explicit missing-rate unavailable state excluded from net worth/snapshots, platinum provider/override/UI, multi-image upload/gallery/preview/delete with validation/limits/tenant/auth/audit, backups/docs/tests
- [x] Daily metal-rate refresh at 10:00 Asia/Kolkata (APScheduler) from **GoodReturns retail rates for the configured city** (`WT_METAL_GOODRETURNS_CITY`, default `chennai`; explicit gold/silver URL overrides take precedence; Indian duty/premium included; indicative, excluding GST/TCS/making charges) + on-demand "Refresh live rates now"; `WT_METAL_PROVIDER=spot` still available for the old gold-api.com × USD/INR conversion; see `docs/METAL_RATES.md`
- [x] Investment accounts for NPS, EPF, stocks and mutual funds (`docs/INVESTMENT_LEDGER.md`): retirement category removed (existing assets mapped to NPS); monthly investments, redemptions with proportional cost basis + realised gain, value updates; ledger-synced invested/current value; validation (over-redemption, future dates, replay after edit/remove); valuation/disposal/PATCH/category-change blocked
- [x] Investment account UI: stats (account value, invested cost, total gain + simple return, XIRR), newest-first statement with running Invested/Value after, type/month filters, add/edit/remove forms, opening investment/value handling, hiding generic valuation/sale forms
- [x] Monthly income per family member; household total vs per-owner income in the EMI ratio
- [x] Insurance policies: edit and remove (removes premium history, audit `policy.removed`)
- [x] Loan detail: payments table; paid instalments hidden from the remaining schedule
- [x] Loan payment correction: remove or edit any payment/prepayment on active loans with confirmation/edit panel and deterministic balance/schedule/later-allocation replay; regular prepayment recast snapshots + reversal, gold simple-interest replay, bullet prepayments, audit `loan.payment_updated`/`loan.payment_removed`/`loan.prepayment_reversed`, legacy no-snapshot guard, terms unlock after all payments are removed
- [x] Loan payment editing / prepayment reversal follow-ups (older payment corrections and reversing/recasting regular-loan prepayments built in issue #29, migration `b6d1f4a9c8e2`)
- [x] React + Vite SPA (`apps/web`) integrated with the API
- [x] OAuth 2.1 for MCP (metadata, PKCE auth-code flow, consent screen, scopes `wealth:read`/`wealth:write`, hashed/rotating/revocable tokens, household binding, static fallback, token list/revoke API)
- [x] Settings → Agent access UI (OAuth grants list/revoke individual/all per client; REST agent tokens create-once/list/revoke) + REST bearer agent-token authentication (scoped read/write, household-bound, CSRF-exempt bearer, cookie-only management protected)
- [x] Self-service password reset / forgot password (hashed single-use expiring tokens, email delivery via existing Resend-compatible settings, enumeration-safe request, throttling, all-session + OAuth token revocation, SPA `/forgot-password` and `/reset-password`)
- [x] User invites / multiple logins per household (issue #30, migration `f4b1c9d2e7a3`; review fixes included): owner-created hashed single-use expiring invites with fragment one-time accept link + optional email, uniform 409 conflicts, public accept auto-login, owner user/role/invite/session administration under household/user row locks with last-owner/self-deactivation guards, deactivation/demotion revoking sessions/OAuth/reset tokens/creator-owned agent tokens, creator-checked bearer auth, owner-email audit actors, conditional invite revoke, owner-only admin enforcement, Settings → Members & access + `/accept-invite#token=...` pages, audit, tests and migration DDL/offline checks
- [ ] TOTP 2FA + recovery codes *(deferred)*
- [ ] Forced rotation for legacy weak passwords
- [x] Month-end auto snapshots; `GET /api/v1/upcoming` + Dashboard "Coming up"
- [x] Daily reminder job, in-app notifications (header bell + `/notifications`) and optional Resend-compatible email digest (deduped via `activity_events`, no migration; email skipped gracefully when unconfigured; mocked-transport tests only — no live email delivery claimed)
- [x] Recurring monthly investment scheduler job (09:00 IST, `monthly_investments`, no migration; UI monthly-plan states and audit)
- [ ] Optional Indian retail metal-rate provider/markup
- [x] Shared rate-limit store for multi-worker deployments (issue #31, no migration; review fixes included): Redis-compatible atomic sliding-window store via `WT_RATE_LIMIT_REDIS_URL` using Redis server `TIME` (worker clock skew ignored), hashed namespaced keys, TTL, startup ping/`/health` 503, fail-closed 503 on outage, bounded in-process LRU/timestamp-cap fallback when blank (100,000 per-key cap covering max config); best-effort post-success login/reset-confirm reset; all auth/reset/OAuth/MCP call sites migrated; configurable general `/api/v1` + `/mcp/` limit (600/60s max 10,000, `0` disables both pre-auth IP and verified-token buckets with no general-limiter store calls) always pre-auth per normalized IPv4/IPv6 with verified-token buckets only after auth; MCP OAuth `last_used_at` updates only after token-bucket acceptance; config URL/bounds validation + masked secrets; Compose 64 MiB allkeys-lru Redis/blank-env fallback and loopback dev Redis (bundled Redis still starts/waits when blank/external, documented); `.env.example`/docs; `fakeredis[lua]` + faked server `TIME` tests (no live Redis, Cluster caveat documented); per-account lockout/notification deferred
- [ ] API hardening beyond shared-rate limits (error envelope, idempotency, pagination/date filters)
- [x] FD/RD fields and maturity calculations (issue #33, no migration; review hardening): details JSON terms, pure `domain/deposits.py` validation/formulas (Decimal/ACT/365/add_months, FD cumulative/periodic, RD installment accrual, XIRR cash flows, far-future overflow validation), server-authoritative create/update/merge/clear-to-manual effective freeze/category-switch, sold category lock + archived handling, RD disposal-date cost basis, read-time accrual in lists/net worth/owner+custom views/snapshots/XIRR (active/archived)/disposal/export, reminder exemption for term deposits while legacy reminded + persisted event resolution, JSON/CSV import-export, MCP serializer/order, Add/Edit `DepositFields` with shared BigInt preview (periodic overflow cap) + category-switch parity + Asset detail summary/progress panel, shared Python-generated 588/14 vector fixture consumed by Node, legacy manual fallback, 38 domain + 8 deposit integration + 1 reminder + 10 Node tests, headless Chromium 73/73 checks (axe 0)
- [ ] Category-specific asset forms for the rest: stocks/MF units + NAV (rupee ledger built), bank account transaction tracking / cash ledger; per-member investment sub-ledgers
- [x] Edit multi-owner split percentages on existing assets (validated integer percentages totaling 100 or explicit Unassigned; single↔multi conversion; audit; immediate owner-filter/net-worth; `GET/PATCH /assets/{id}/owners` + asset PATCH; UI ownership editor; see ownership split section above)
- [x] Real-estate current rate per sq.ft. valuation + rate history (area × rate computed value, optional dated rate history, Property rate panel; see real-estate section above)
- [ ] Partial disposals (quantity-aware); document attachments
- [x] JSON backup/restore (safe merge or confirmed replace), per-module CSV exports, CSV import for eight modules (`assets`, `valuations`, `loans`, `loan_payments`, `insurance`, `premiums`, `income`, `owners`) and Settings → Import & export UI
- [ ] Remaining import: original Excel workbook importer (blocked on a real workbook example) and CSV import for `business_transactions`, `investment_transactions`, `snapshots`, `custom_views`
- [x] PWA/offline shell support (manifest/icons, production build-stamped service worker with canonical subpath-safe exclusions, allowlisted shell/static caching, safe update flow, sensitive-route no-store, offline fallback + banner; no authenticated data cache; see PWA validation section)
- [x] Automated browser E2E in CI (issue #46: Playwright suite in `apps/web/e2e`, `npm run test:e2e` / `just e2e`, CI `e2e` job with failure report/trace uploads; see the top validation section)
- [x] Open-source packaging & home-lab deployment: MIT license, README/docs/CONTRIBUTING/CODE_OF_CONDUCT/SECURITY/CHANGELOG/CI + issue/PR templates; wheel/sdist bundles SPA + migrations + `wealth-tracker` CLI; multi-stage non-root Dockerfile; `docker-compose.yml` (app + Postgres + Caddy HTTPS; Docker Hub image default via `WT_IMAGE`, GHCR mirror override), `docker-compose.build.yml`, interactive `install.sh` (Docker Hub -> GHCR -> source fallback), Caddyfiles, bootstrap/backup/restore scripts, Docker Hub + GHCR image workflows (Docker Hub skipped cleanly until repository secrets exist; issues #58/#48), README Docker Hub pull quick-start/link/pull-count + version badges and maintainer setup; configuration/deployment/development/API+MCP/architecture docs (`docs/DEPLOYMENT.md`, `docs/DEVELOPMENT.md`, `docs/CONFIGURATION.md`, `docs/API_AND_MCP.md`, `docs/ARCHITECTURE.md`)
