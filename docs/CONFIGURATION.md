# Configuration reference

Wealth Tracker reads settings from environment variables prefixed `WT_` or from a `.env`
file in the current working directory (`.env` values are overridden by real environment
variables). Start from [`.env.example`](../.env.example):

- Local development: `just setup` copies `.env.example` to `.env`.
- Docker Compose / home lab: `./install.sh` (interactive, recommended) or
  `./scripts/bootstrap.sh` copies `.env.example` to `.env` with fresh random secrets.
  `docker-compose.yml` passes the application settings explicitly to the app container.

Never commit `.env`. Do not deploy the example values (`change-me-*`, `wealth` DB password)
to production; production startup refuses insecure values.

## Application settings (`WT_*`)

### Core

| Variable | Default | Description |
|---|---|---|
| `WT_APP_NAME` | `Wealth Tracker` | Shown in FastAPI metadata and `/health`. |
| `WT_ENVIRONMENT` | `development` | `development` or `production`. Production turns on HTTPS redirect, HSTS, strict CSP, forced `Secure` cookies and startup guardrails. |
| `WT_STATIC_DIR` | empty | Optional path to a built SPA directory containing `index.html`. When empty the bundled wheel build (`wealthtracker/static`) or checkout build (`apps/web/dist`) is used automatically. |

### Observability & operations

| Variable | Default | Description |
|---|---|---|
| `WT_LOG_FORMAT` | `text` | Structured logging format: `text` emits one key=value line per log record (including `request_id`, `event`, `method`, `path`, `status`, `duration_ms` for access lines); `json` emits one JSON object per line. Case-insensitive; blank/`None` resets to `text`; any other value fails startup validation. Request headers, cookies, bodies, passwords, tokens and query strings are never logged; sensitive query parameters remain redacted via `AccessLogRedactionFilter`, and HTTP-client INFO loggers are quieted. |
| `WT_LOG_LEVEL` | `INFO` | Root/application log level: `DEBUG`, `INFO`, `WARNING`, `ERROR` or `CRITICAL` (case-insensitive; blank resets to `INFO`; other values fail startup validation). Access logs are emitted at `INFO`. |
| `WT_READINESS_TIMEOUT_SECONDS` | `3` | Overall deadline (0.1–10 s; tightened from 30) for the concurrent `GET /ready` probes: DB `SELECT 1` and configured shared rate-limit store ping run concurrently and share this one deadline, so the total probe never exceeds it. `/ready` returns `200` with `checks.database`/`checks.rate_limit_store` = `ok`, or `503` with `not_ready` and `unavailable` entries (never secrets/exception text). `/health` remains liveness with existing semantics (pings configured shared store; in-memory fallback always ok). Client cancellation while awaiting probes cancels and awaits both inner tasks (no orphaned DB/store probes). Compose/Dockerfile healthchecks add a 2s urllib margin (max 12s) within a 15s health timeout. |
| `WT_ERROR_TRACKING_DSN` | empty | Optional Sentry-compatible DSN `https://PUBLIC_KEY[:SECRET]@host[:port]/PROJECT_ID` (no query/fragment; numeric project id; IPv6 hosts bracketed when building the store endpoint). Plain `http://` is allowed only for explicit loopback (`localhost`, `127.0.0.0/8`, `::1`). Rejects link-local/metadata/unspecified/multicast/reserved IP literals (`169.254.0.0/16`, `fe80::/10`, `fd00:ec2::254`, etc.), all IPv4-mapped IPv6 forms (including mapped loopback/metadata), known cloud-metadata hostnames, legacy numeric IPv4 hostnames (hex `0xa9fea9fe`/`0x7f000001`, leading-zero octal `0177.0.0.1`, single integer `2130706433`, shortened `127.1`, mixed numeric labels), and malformed/trailing-dot/numeric-obfuscated hosts; HTTPS private LAN targets are allowed. Stored as `SecretStr`/masked and never logged; blank disables. Sentry events are minimal and contain only safe request metadata + exception class (never body/headers/query/exception message). |
| `WT_ERROR_TRACKING_WEBHOOK_URL` | empty | Optional generic JSON webhook for unhandled error reports (`event: unhandled_error` with app/environment/timestamp/request_id/method/path/status/error_type only; query stripped). Same HTTPS-except-loopback and special-target/IP/hostname validation as the DSN (including IPv4-mapped/legacy numeric rejection), plus credentials (userinfo) are rejected and backslashes/whitespace/control chars/empty hosts fail validation. `@` in path/query (e.g. `/hooks/@team`) is allowed; userinfo is not. Stored as `SecretStr`/masked; blank disables. Both DSN and webhook are attempted sequentially under one shared deadline if both are set. |
| `WT_ERROR_TRACKING_TIMEOUT_SECONDS` | `2` | One overall deadline (0.1–10 s) shared across DSN and webhook delivery, not a per-target timeout: if the first target consumes the deadline the second is not started, and delivery never exceeds this value. The 500 error response is delayed at most by this error-path deadline (tracking is not queued in the background). Failures/timeouts/non-2xx are swallowed and logged only as an exception class/status; they never fail the request or include the URL/secrets. |
| `WT_ALERT_WEBHOOK_URL` | empty | Optional generic JSON webhook for operational alerts on failed scheduler jobs (`job_failed`, job/error class only) and failed `scripts/backup.sh`/`scripts/restore.sh` runs (`backup_failed`/`restore_failed` safe summary). Same HTTPS-except-loopback + special-target/IP/hostname validation (IPv4-mapped/legacy numeric/metadata rejected; `@` allowed only in path/query, no userinfo) and no credentials; stored as `SecretStr`/masked; blank disables. Compose passes it to the app; host `scripts/alert.sh` uses strict anchored URL parsing (exact `localhost`/`127.0.0.1`/`[::1]` loopback only with optional port/path, never prefix matching, empty host/malformed/trailing-colon empty port rejected; prefers Python `ipaddress`, which validates IPv4/IPv6 literals, with a strict POSIX-shell fallback if Python is absent: fallback supports IPv4/hostnames and only bracket `[::1]` IPv6, rejects other IPv6 literals, and enforces the same 2048-char URL / 253-char host / 63-char label limits) and reads URL/timeout from the process environment or `.env` (last assignment; optional `export`, single/double quotes, unquoted inline ` # comment`, CRLF; no expansion/multiline), never prints it, passes it via a private mode-600 curl config file (not process args), and JSON-escapes payload fields. |
| `WT_ALERT_WEBHOOK_TIMEOUT_SECONDS` | `2` | App scheduler alert timeout (0.1–10 s, validated). Host `backup.sh`/`restore.sh` read the process environment first, then `.env`, then default `5`; values must be numeric `> 0` and `<= 30` (0/negative/non-numeric/too-large are rejected with a warning and fall back to 5, never `curl --max-time 0`). Alerts are best-effort and never mask failure status. |

Request id contract (`X-Request-ID`): owned solely by `request_context.py` (issue #28) and
shared by `errors.py` envelopes and #47 structured logs. Incoming values are accepted only when
a single safe 1–128 char `[A-Za-z0-9._:-]` value (trimmed); missing/duplicate/unsafe values get
a generated `req_<32hex>` id. Every response (including redirects/errors) echoes the id in one
header; it is available via `request.state.request_id` / the single contextvar
(`request_context.get_request_id()`, re-exported by `observability`) and appears in structured
access/error logs. REST error bodies repeat it as `error.request_id`, and cross-module tests
(`tests/integration/test_request_id_correlation.py`) assert
`error.request_id == X-Request-ID == access-log request_id` across REST/OAuth/MCP/health and
error/rate-limit/CSRF/body-limit paths. `RequestObservabilityMiddleware` is a thin #47 subclass
of #28's `RequestContextMiddleware` that only adds the access-log line (no second ContextVar or
header injector). See [`OPERATIONS.md`](OPERATIONS.md#structured-logging-and-request-ids) for
payloads, examples and the shared architecture.

### Assets & valuations

| Variable | Default | Description |
|---|---|---|
| `WT_STALE_VALUATION_DAYS` | `45` | Active assets with a known `valuation_on` older than this many days expose `valuation_stale: true` and `valuation_age_days` in asset list/detail responses (1–3650; blank, non-integer or out-of-range values fail startup validation). Computed on read relative to today in `Asia/Kolkata`; exactly this many days is still fresh. Missing valuation dates, sold/archived assets and ledger-only business assets never flag stale; investment accounts use their latest value-update date, and metals/jewellery use the applied rate's fetched date. Live-priced jewellery with no available rate shows `current_value_available: false` and does not create a manual "valuation due" reminder. No DB flag is used; the daily reminder job creates monthly stale-valuation in-app notifications using the same rule. |
| `WT_UPLOADS_DIR` | `data/uploads` | Directory for uploaded files (random UUID names, directory mode `0700`, files `0600`). Asset images live at its root (metadata in `asset_images`); entity documents live under `documents/` (metadata in `entity_documents`). Blank resets to the default. Startup fails if this path exists and is a file (not a directory). Docker Compose sets `/data/uploads` backed by the `wealthtracker_uploads` named volume. Not included in JSON exports; back up this directory/volume separately (`scripts/backup.sh` archives the whole tree including `documents/`; restore validates/stages/swaps it safely). |
| `WT_UPLOAD_MAX_IMAGES_PER_ASSET` | `5` | Maximum images per asset (1–50). Uploads exceeding the limit are rejected atomically; upload request body cap is `max_images × max_image_bytes + 1 MiB`. Server limits are exposed to the SPA via `GET /api/v1/uploads/config`. |
| `WT_UPLOAD_MAX_IMAGE_BYTES` | `5242880` | Maximum bytes per uploaded image (1 KiB–50 MiB; default 5 MiB). Only JPEG, PNG and WebP magic-byte-validated content is accepted; SVG/HTML are rejected. |
| `WT_UPLOAD_MAX_DOCUMENTS_PER_ENTITY` | `10` | Maximum documents per asset, loan or insurance policy (1–100). Multi-file uploads exceeding the cap are rejected atomically with 400. The effective upload batch cap is `min(max_documents × max_document_bytes, WT_UPLOAD_MAX_DOCUMENT_BATCH_BYTES)`; request bodies are capped at that batch + 1 MiB multipart overhead (413 before parsing). Exposed via `GET /api/v1/documents/config`. |
| `WT_UPLOAD_MAX_DOCUMENT_BYTES` | `10485760` | Maximum bytes per document (1 KiB–100 MiB; default 10 MiB). Only PDF, JPEG, PNG, WebP and UTF-8 plain-text content is accepted, validated by magic bytes/content and matching declared `Content-Type`; plain text must be non-empty, valid UTF-8 without NUL/C0/DEL/C1 control characters or leading HTML/SVG/script/XML markup; HTML/SVG/JS/archives/executables and active markup are rejected (415). Files stream to private staging and are validated incrementally from disk. |
| `WT_UPLOAD_MAX_DOCUMENT_BATCH_BYTES` | `104857600` | Aggregate raw-file byte cap for one document upload batch (1 KiB–256 MiB; default 100 MiB). Effective cap is `min(max_documents × max_document_bytes, this)`; enforced while streaming files to staging and by the body-limit middleware, so the configured request cap can never exceed 256 MiB + 1 MiB overhead. Exposed via `GET /api/v1/documents/config`. |
| `WT_FULL_BACKUP_MAX_BYTES` | `536870912` | Maximum portable full household backup ZIP size in bytes for both download output and restore upload (1 KiB–4 GiB; default 512 MiB). Restore request-body middleware cap is this value + 1 MiB multipart overhead; the uploaded ZIP itself is also checked against the exact archive limit (HTTP 413). Exposed via `GET /api/v1/backup/full/config`. |
| `WT_FULL_BACKUP_MAX_UNCOMPRESSED_BYTES` | `1073741824` | Maximum total uncompressed bytes in a full backup ZIP (manifest + backup JSON + media; 1 KiB–8 GiB; default 1 GiB). Declared header totals and actual streamed/decompressed bytes are counted; over-limit returns 413 before any live mutation. |
| `WT_FULL_BACKUP_MAX_FILES` | `10000` | Maximum ZIP entries in a full backup including `manifest.json` and `backup.json` (2–100000; default 10,000). Download creation and restore reject over-limit archives with 413. |
| `WT_FULL_BACKUP_MAX_COMPRESSION_RATIO` | `100` | Maximum allowed uncompressed:compressed ratio per ZIP entry and archive-wide for full backup restore zip-bomb protection (1–1000; default 100:1). Exceeding it returns 413 before manifest/backup parsing. Server-created full backups store every entry uncompressed (`ZIP_STORED`, ratio 1.0) so they always restore under any configured ratio (including `1`). |

Full backup EOCD/Zip64 metadata and the central-directory records are stream-scanned before `ZipFile` (headers/bounds validated, actual record count vs declared and `WT_FULL_BACKUP_MAX_FILES`, malformed/truncated/trailing data rejected; `64 KiB + 2048 bytes × entries` allowance; literal legacy EOCD `0xFFFF` = 65,535 entries is accepted and checked against `WT_FULL_BACKUP_MAX_FILES`; valid Zip64 passes); `manifest.json` is capped by `min(WT_FULL_BACKUP_MAX_BYTES, WT_FULL_BACKUP_MAX_UNCOMPRESSED_BYTES, 64 KiB + 1024 bytes × WT_FULL_BACKUP_MAX_FILES)`; `backup.json` is capped by `WT_IMPORT_MAX_BYTES`; and the same max-64 JSON nesting limit is enforced on build/preflight and restore. `WT_UPLOADS_DIR` itself may be a symlink (resolved like upload services, including orphan counting). `GET /api/v1/backup/full/config` and `/backup/full/status` expose limits, preflight issues/readiness and a global count of unreferenced (orphan) upload files for the Settings UI.

`tzdata` is a runtime dependency so `ZoneInfo("Asia/Kolkata")` works in slim images without OS tzdata packages.

### Database

| Variable | Default | Description |
|---|---|---|
| `WT_DATABASE_URL` | `sqlite+aiosqlite:///./wealthtracker.db` | SQLAlchemy async URL. Local dev/Compose use `postgresql+asyncpg://user:password@host:5432/db`; SQLite is a fallback for quick experiments and tests. `/ready` probes the database with `SELECT 1` (bounded by `WT_READINESS_TIMEOUT_SECONDS`). |
| `WT_AUTO_CREATE_TABLES` | `true` | Create tables from metadata at startup. For SQLite experiments only; **must be `false`** in production and with PostgreSQL (Alembic owns the schema). |

### Auth & security

See [`SECURITY.md`](SECURITY.md) for the full model and rationale.

| Variable | Default | Description |
|---|---|---|
| `WT_SECRET_KEY` | `change-me` | Session/OAuth signing key placeholder. Production requires a random value of at least 32 characters (not the default). Generate with `openssl rand -hex 32`, `install.sh` or `scripts/bootstrap.sh`. |
| `WT_SESSION_COOKIE_SECURE` | `false` | Adds `Secure` to auth cookies. Forced `true` whenever `WT_ENVIRONMENT=production`. |
| `WT_SESSION_COOKIE_SAMESITE` | `lax` | `SameSite` attribute for both auth cookies: `lax` (default), `strict`, or `none`. Use `none` only with HTTPS/Secure. |
| `WT_SESSION_TTL_DAYS` | `14` | Web session lifetime (days). |
| `WT_FORCE_HTTPS` | blank | Redirect plain HTTP to HTTPS and emit HSTS. Blank means `true` in production and `false` in development. Override with `true`/`false`. |
| `WT_ALLOWED_ORIGINS` | empty | Comma-separated extra browser origins allowed for unsafe `/api/v1/*` requests. Same-origin requests always pass; development also allows the local Vite origins (`localhost`/`127.0.0.1` ports 5173 and 4173). |
| `WT_IMPORT_MAX_BYTES` | `10485760` | Maximum JSON/CSV import request body size in bytes (10 MiB default). Oversized POSTs to `/api/v1/import` and `/api/v1/import/{module}.csv` return HTTP 413 before parsing. Also caps full-backup `backup.json` metadata bytes before reading/parsing it on build and restore (over-limit HTTP 413), avoiding multi-gigabyte JSON memory use. |
| `WT_AUTH_MAX_LOGIN_ATTEMPTS` | `5` | Failed sign-in attempts allowed per client IP + email within the window before HTTP 429 (1–10,000). |
| `WT_AUTH_LOGIN_WINDOW_SECONDS` | `300` | Sliding window (seconds) for failed-login throttling (1–86,400). Uses the shared Redis store when `WT_RATE_LIMIT_REDIS_URL` is set; otherwise bounded in-process single-worker fallback. |
| `WT_PASSWORD_RESET_TTL_MIN` | `30` | Password-reset token lifetime in minutes (1–1440). Tokens are single-use, stored only as SHA-256 hashes, and invalidated after a successful reset. |
| `WT_PASSWORD_RESET_REQUEST_MAX_REQUESTS` | `5` | Reset-request attempts allowed per client IP + email within the reset window before HTTP 429 + `Retry-After` (uniform for known/unknown/inactive emails). |
| `WT_PASSWORD_RESET_CONFIRM_MAX_ATTEMPTS` | `10` | Reset-confirm attempts allowed per client IP within the reset window before HTTP 429 + `Retry-After`. |
| `WT_PASSWORD_RESET_RATE_LIMIT_WINDOW_SECONDS` | `900` | Sliding window (seconds) for password-reset request/confirm throttling. Uses the shared Redis store when configured; otherwise bounded in-process single-worker fallback. |
| `WT_INVITE_TTL_HOURS` | `168` | Household invite token lifetime in hours (1–720; default 7 days). Invite tokens are single-use, stored only as SHA-256 hashes, and returned once to the inviting owner as an accept path/URL (plus emailed when configured). |
| `WT_INVITE_CREATE_MAX_REQUESTS` | `30` | Invite-creation attempts allowed per owner user within the invite window before HTTP 429 + `Retry-After` (1–10,000). |
| `WT_INVITE_ACCEPT_MAX_ATTEMPTS` | `10` | Invite-accept attempts allowed per client IP within the invite window before HTTP 429 + `Retry-After` (1–10,000). |
| `WT_INVITE_RATE_LIMIT_WINDOW_SECONDS` | `900` | Sliding window (seconds) for invite create/accept throttling. Uses the shared Redis store when configured; otherwise bounded in-process single-worker fallback. |
| `WT_RATE_LIMIT_REDIS_URL` | empty | Shared rate-limit store URL (`redis://` or `rediss://`, e.g. `redis://:password@redis.internal:6379/0`; optional numeric DB path 0–65535; query parameters and fragments rejected). Blank uses the bounded in-process single-worker fallback (limits reset on restart and are not shared). URL credentials are stored as a `SecretStr`/masked and never logged; invalid schemes/hosts/ports/paths/whitespace/query/fragments fail startup validation. The store is built/pinged at startup and by `/health` and `/ready` (fail-closed 503 if down). Docker Compose defaults to `redis://redis:6379/0` for its private Redis service unless `WT_RATE_LIMIT_REDIS_URL` is set (explicitly blank selects fallback). |
| `WT_RATE_LIMIT_REDIS_PREFIX` | `wealthtracker:ratelimit` | Key namespace prefix for shared-store keys (1–100 chars of letters, digits, `.`, `_`, `:`, `-`; trailing `:` stripped). Keys are prefixed by limiter name + SHA-256 digest of the client identity and expire via TTL. Lua operations use one key (Cluster safe); namespace-wide clear uses SCAN + multi-key DELETE (tests/admin only, not Cluster safe). |
| `WT_RATE_LIMIT_REDIS_TIMEOUT_SECONDS` | `2` | Connect/read/script/ping timeout seconds for the shared store (0.1–30). |
| `WT_API_RATE_LIMIT_MAX_REQUESTS` | `600` | General `/api/v1` + `/mcp/` request limit per window (0–10,000; `0` disables this general limiter; dedicated login/reset/OAuth limits still apply). Always enforced pre-auth per normalized client IP (IPv4/IPv6) for all API/MCP paths including dedicated/trailing-slash variants, plus a per-verified-credential bucket after authentication (arbitrary Authorization headers never create a bucket). Returns 429 + `Retry-After`. |
| `WT_API_RATE_LIMIT_WINDOW_SECONDS` | `60` | General API/agent rate-limit window seconds (1–3600). |

Password policy (fixed in code): new/changed passwords must be 8–20 characters, not
padded with whitespace, have at least 5 distinct characters, not be common, and not contain
the user's name or email local part. Existing shorter or longer passwords can still sign in
until they are changed or reset. The same policy applies to passwords set through the
password-reset confirm endpoint.

Password reset is public on the API (`POST /api/v1/auth/password-reset/request` and
`/confirm`); cross-site `Origin` headers are still rejected, while the double-submit CSRF
token is not required (like login/register). Request/confirm lock the user row alongside
deactivation/revocation (PostgreSQL row lock; SQLite serializes writes). Emailed reset links
use a query token and may appear in access logs; they use `WT_PUBLIC_BASE_URL`
when configured (mandatory in production); without it, development falls back **only** to
loopback request origins (`localhost`, `127.0.0.1`, `::1` with a valid port), and all other
Hosts are rejected (skipped request, no token). Request responses are identical for known,
unknown and inactive emails; for deliverable active accounts, token/pending-audit insertion
is committed first and the email provider call + audit status update run in an async
background task after the response (a crash may leave the event `pending`). Confirmations
revoke every active session, other outstanding reset tokens, all OAuth/MCP tokens and
pending OAuth authorization codes for the user; normal password change also revokes OAuth
grants. Validation 422 errors strip `input`/`ctx` so secrets are never echoed.

### Household members & invites

Each household can have multiple users with roles `owner` or `member`. Owners retain all
capabilities; members share the household ledger and day-to-day financial modules but cannot
manage household settings, family-member labels, custom views, metal-rate overrides/refresh,
agent tokens, imports/exports or other users/invites. Self-service password, sessions and
personal MCP OAuth grants remain available to every user.

Owners create invites via `POST /api/v1/household/invites` (email + `role` default
`member`, allowed `owner`/`member`). The response returns a one-time fragment link
`accept_path`/`accept_url` (`/accept-invite#token=…`, using a trusted public/loopback origin
when available) so home-lab deployments without email can copy the link without sending the
token in HTTP request lines or proxy logs; only the SHA-256 token hash is stored. When
`WT_EMAIL_API_KEY` and a trusted base origin are configured, the same link is emailed via the
existing Resend-compatible client (`email_status` reports `sent`/`skipped`/`failed`; all
failures are graceful). Invite accept (`POST /api/v1/auth/accept-invite`) is public,
Origin-checked and CSRF-token exempt (like login/register), rate-limited per client IP,
enforces the password policy, creates an active user in the inviting household with the
invited email/role and auto-signs them in with normal cookies/CSRF. Used, revoked, expired or
unknown tokens return the same generic 400 error; existing account emails (any household) and
duplicate pending invites return the same 409 detail. Owners can list/revoke pending invites
(conditional pending-only revoke) and manage users (`GET /api/v1/household/users`, `PATCH
.../{id}` for role/active, `POST .../{id}/revoke-sessions`). The last active owner cannot be
demoted or deactivated and an owner cannot deactivate their own account; deactivation revokes
all sessions, OAuth grants/tokens, pending password-reset tokens and REST agent tokens
created by that user. Invite/user/household/owner/view/metal admin mutations carry the owner
email as audit actor; scheduled/global metal refresh has no household actor/audit, and JSON
backups redact email actors. See [`SECURITY.md`](SECURITY.md) for the full permission matrix
and locking/threat notes.

### Metal rates

Default provider uses Indian retail rates published on GoodReturns for the configured city
(`chennai` by default). See [`METAL_RATES.md`](METAL_RATES.md).

| Variable | Default | Description |
|---|---|---|
| `WT_METAL_PROVIDER` | `goodreturns` | `goodreturns` (Indian retail, indicative; excludes GST/TCS/making charges) or `spot` (international spot × USD/INR; excludes Indian duty/premiums). |
| `WT_METAL_SPOT_MARKUP_PCT` | `0` | Optional percentage markup (0 to 200) applied to `spot` provider rates for import duty, GST, or retail premium. Ignored for `goodreturns`. |
| `WT_METAL_GOODRETURNS_CITY` | `chennai` | GoodReturns city slug (e.g. `chennai`, `mumbai`, `new-delhi`). Lowercased; whitespace/underscores become hyphens; repeated hyphens collapse and leading/trailing hyphens are stripped; only ASCII letters, digits and single hyphens are accepted (blank resets to `chennai`). Derives the gold/silver/platinum URLs unless explicitly overridden. |
| `WT_METAL_GOODRETURNS_GOLD_URL` | derived from city (`https://www.goodreturns.in/gold-rates/{city}.html`) | Optional explicit page for 24K/22K/18K per-gram rates. Takes precedence over the city-derived URL. The stored `MetalRate.source` label follows this URL (no trailing whitespace; surrounding whitespace is trimmed). |
| `WT_METAL_GOODRETURNS_SILVER_URL` | derived from city (`https://www.goodreturns.in/silver-rates/{city}.html`) | Optional explicit page for silver 999 per-gram rate. Takes precedence over the city-derived URL; a silver-only override does not change the `MetalRate.source` label, which follows the gold URL. |
| `WT_METAL_GOODRETURNS_PLATINUM_URL` | derived from city (`https://www.goodreturns.in/platinum-rate-in-{city}.html`) | Optional explicit page for the platinum 999 per-gram rate (950/900 derive from it). Platinum is optional: a non-200/unparseable/missing page leaves `platinum999_per_gram` null while gold/silver still refresh, and platinum jewellery shows an unavailable state instead of a guessed value. Manual override (Settings or `PUT /api/v1/metal-rates/override` with `platinum999_per_gram`) always works. The spot provider does not provide platinum. |
| `WT_METAL_RATE_BASE_URL` | empty | Optional base URL for a custom spot rate endpoint (reserved). |
| `WT_METAL_RATE_API_KEY` | empty | Optional API key for custom spot endpoints (reserved). |
| `WT_METAL_RATE_GOLD_URL` | `https://api.gold-api.com/price/XAU` | Spot provider gold endpoint. |
| `WT_METAL_RATE_SILVER_URL` | `https://api.gold-api.com/price/XAG` | Spot provider silver endpoint. |
| `WT_METAL_RATE_FX_URL` | `https://open.er-api.com/v6/latest/USD` | Spot provider USD/INR endpoint. |
| `WT_METAL_RATE_REFRESH_HOUR` | `10` | Daily refresh hour in `Asia/Kolkata` (0–23). |
| `WT_METAL_SCHEDULER_ENABLED` | `true` | Master switch for the in-process APScheduler: daily metal-rate refresh at `WT_METAL_RATE_REFRESH_HOUR` IST (default 10:00), month-end snapshots at 23:55 IST on the last day, daily reminders/in-app notifications at 08:00 IST and recurring monthly investments at 09:00 IST. Set `false` when offline: manual refresh/override and in-app upcoming views still work, but all four APScheduler jobs pause (metal refresh, snapshots, reminders, monthly investments). |

The stored `MetalRate.source` label follows the gold URL: GoodReturns hosts are shown as
`goodreturns.in <City>` (e.g. `goodreturns.in Mumbai`, `goodreturns.in New Delhi`), while a
non-GoodReturns gold URL override uses its hostname (e.g. `rates.example.test`).

**Upgrade note (legacy `.env` files):** older `.env` files copied from the previous
`.env.example` may contain explicit
`WT_METAL_GOODRETURNS_GOLD_URL=https://www.goodreturns.in/gold-rates/chennai.html` and
`WT_METAL_GOODRETURNS_SILVER_URL=https://www.goodreturns.in/silver-rates/chennai.html`.
Because explicit URL overrides take precedence, setting `WT_METAL_GOODRETURNS_CITY=mumbai`
alone will still fetch Chennai. Delete or blank both legacy URL lines, restart the app, click
**Refresh live rates now**, and confirm the `Source:` label in Settings shows
`goodreturns.in Mumbai` (or the intended city).

### Email delivery (optional)

Outbound email (reminder digests and password-reset links) is optional and uses a
Resend-compatible JSON API through `httpx` (10 s timeout). Leave `WT_EMAIL_API_KEY` blank to
skip delivery gracefully: no network call is made, password-reset requests still return
the same generic success response but create no reset token (audited as `email skipped` /
`not_configured` with no secrets), and in-app reminder notifications still work. Never
commit `.env` or log the API key/message body.

| Variable | Default | Description |
|---|---|---|
| `WT_EMAIL_FROM` | `wealth@example.com` | Sender for reminder digest and password-reset emails. Accepts a plain address or `Name <address>`; blank/whitespace resets to the default; invalid values fail startup validation. |
| `WT_EMAIL_API_URL` | `https://api.resend.com/emails` | Resend-compatible `POST` endpoint (`http`/`https`). Blank resets to the default; invalid URLs fail startup validation. |
| `WT_EMAIL_API_KEY` | empty | Provider API key stored as a `SecretStr`, trimmed and sent as `Authorization: Bearer …` only to the provider. Blank disables outbound email (in-app notifications remain enabled). Masked in `Settings` repr/`model_dump()` and never logged. |

The daily reminder job sends one plain-text digest per household for new or previously
failed-but-unresolved reminders to the household's active user emails; provider failure
records `email failed` and failed deliveries retry on later runs without duplicating in-app
notifications. If email is unconfigured the in-app `reminders.run` audit entry records
`email skipped` and notifications stay available at `GET /api/v1/notifications` (reconciled
against current state so resolved reminders are hidden). Password-reset requests send one
plain-text email asynchronously in a background task with a single-use link to
`/reset-password?token=…` built from `WT_PUBLIC_BASE_URL` (or a loopback-only dev fallback);
provider failure is recorded as a safe error code on the `auth.password_reset_requested`
audit event without affecting the generic API response. If email or a trusted base URL is
unavailable, no token is created and the audit event records `email_status: skipped` with
`email_detail`.

### MCP

| Variable | Default | Description |
|---|---|---|
| `WT_MCP_ENABLED` | `true` | Mount `/mcp/`. Set `false` to return 404 and disable both OAuth and static-token access. |
| `WT_MCP_AUTH_TOKEN` | empty | Optional legacy shared Bearer token fallback. When set, `/mcp/` accepts this static bearer token (constant-time compare) alongside OAuth 2.1 access tokens. Leave empty for OAuth-only MCP (allowed in production). If set in production it must be ≥32 characters; development with an empty token allows local unauthenticated use. |
| `WT_MCP_READ_SCOPE` | `wealth:read` | OAuth 2.1 read scope: required for read tools/resources, filters `tools/list`, and is advertised in Protected Resource Metadata. |
| `WT_MCP_WRITE_SCOPE` | `wealth:write` | OAuth 2.1 write scope: required per write tool call, filters `tools/list`, and is advertised in metadata. |
| `WT_PUBLIC_BASE_URL` | empty | Required in production: explicit canonical public **https** origin (for example `https://wealth.example.com`) for OAuth issuer, endpoints, Protected Resource Metadata, token audience and password-reset email links. In development blank derives from the request origin for OAuth, while password-reset links accept only loopback fallback origins (`localhost`, `127.0.0.1`, `::1` with a valid port); production refuses startup without it, and non-loopback http is rejected by validation. Must be an origin without path/query/fragment/credentials/whitespace, with a valid port (1–65535). |
| `WT_ACCESS_TOKEN_TTL_MIN` | `30` | OAuth 2.1 access token lifetime in minutes (1–1440). |
| `WT_REFRESH_TOKEN_TTL_DAYS` | `30` | OAuth 2.1 refresh token lifetime in days (1–3650). |
| `WT_OAUTH_MAX_BODY_BYTES` | `65536` | Maximum POST body size for `/oauth/register`, `/oauth/token`, `/oauth/revoke` and `/api/v1/oauth/consent` (256–1 MiB; oversized requests return 413). |
| `WT_OAUTH_RATE_LIMIT_WINDOW_SECONDS` | `60` | Per-client-IP sliding window for OAuth abuse controls (1–3600; shared Redis store when configured, otherwise in-process fallback). |
| `WT_OAUTH_REGISTER_MAX_REQUESTS` | `60` | Dynamic registration requests allowed per IP per window (HTTP 429 + `Retry-After`). |
| `WT_OAUTH_TOKEN_MAX_REQUESTS` | `300` | Token and revocation requests allowed per IP per window. |
| `WT_OAUTH_CONSENT_MAX_REQUESTS` | `60` | Consent decision requests allowed per IP per window. |

OAuth 2.1 endpoints: `/.well-known/oauth-protected-resource` (and the `/mcp`
path-specific alias), `/.well-known/oauth-authorization-server`,
`POST /oauth/register` (public dynamic clients with validated redirect URIs),
`GET /oauth/authorize` (redirects to the browser consent screen), `POST /oauth/token`
(authorization code + mandatory PKCE S256 and refresh rotation) and `POST /oauth/revoke`.
Access and refresh tokens are opaque random values stored only as SHA-256 hashes, with
scopes, canonical `/mcp/` audience, expiry and household/user binding. Browser consent and
token listing/revocation use cookie + CSRF protected `/api/v1/oauth/...` endpoints.
Repeated query/form parameters are rejected; expired codes/tokens are purged opportunistically
on token issuance/consent/revocation; OAuth write tools record `source=agent` with the OAuth
client name as actor. Login, password-reset, OAuth and general API/agent limits all use the
same store: configure `WT_RATE_LIMIT_REDIS_URL` for multi-worker deployments (shared atomic
sliding windows using Redis server `TIME`, so worker clock skew does not affect limits), or
leave it blank for the bounded in-process single-worker fallback (per-key cap 100,000
covering the largest configured limiter limit, global 100,000 timestamps / 50,000 keys +
LRU eviction). When a configured shared store is unavailable/invalid, startup fails closed;
runtime outages return HTTP 503 and `/health` reports 503 with a generic message (never
leaking the URL/credentials); logs include only the operation and exception class.
`WT_API_RATE_LIMIT_MAX_REQUESTS=0` disables the general limiter completely (pre-auth IP and
verified-token buckets, with no general-limiter store calls). The bundled Compose stack
includes a private `redis:7-alpine` service with `--maxmemory 64mb --maxmemory-policy
allkeys-lru` and wires `WT_RATE_LIMIT_REDIS_URL` unless overridden (explicit blank selects
fallback; the bundled Redis still starts/waits for health but is unused). Successful
login/reset-confirm clear their key best-effort after the action commits. Worker clocks must
not matter for windows; keep the Redis server clock NTP-synchronized.

## Docker Compose variables

These are read by `docker-compose.yml` for interpolation (Compose also reads `.env`
automatically). They are not needed by a bare Python process.

| Variable | Default | Description |
|---|---|---|
| `TZ` | `Asia/Kolkata` | Container timezone for logs and shells. App scheduling always uses Asia/Kolkata. |
| `POSTGRES_USER` | `wealth` | Database role used by both `db` and the app URL. |
| `POSTGRES_PASSWORD` | generated | Database password. Required by Compose; generated by `install.sh` or `scripts/bootstrap.sh`. |
| `POSTGRES_DB` | `wealthtracker` | Database name. |
| `WT_DOMAIN` | `localhost` | Site hostname Caddy serves (no scheme). `localhost` and IPs use Caddy's internal CA; a public domain gets automatic Let's Encrypt. |
| `WT_HTTPS_PORT` | `8443` | Host port mapped to Caddy HTTPS (use `443` for public ACME domains). |
| `WT_APP_PORT` | `8000` | Loopback-only raw app port (`127.0.0.1:$WT_APP_PORT`). Useful for debugging or an external reverse proxy; not for browser login over plain HTTP. |
| `WT_TLS_INTERNAL` | empty | Set `1` to force Caddy's internal CA for private/LAN hostnames (auto for localhost and IPs). |
| `WT_IMAGE` | `aravindmdy/wealth-tracker` | Container image repository (without tag) pulled by `docker-compose.yml`. Defaults to the public Docker Hub image (or set `ghcr.io/aravindmyd/networth-tracker` for the GHCR mirror); if registry access fails, use `docker-compose.build.yml` to build locally. |
| `WT_VERSION` | `latest` | Image tag appended to `WT_IMAGE`. `latest` is the latest stable release (moves only on stable `vX.Y.Z` tags); `X.Y.Z` is an exact release version; `X.Y` is the latest stable patch line; `main` tracks the default branch (development); `sha-*` pins a commit. Prerelease `vX.Y.Z-*` tags publish their exact semver version plus `sha-*` and never move `latest` or `X.Y`; re-running an older release tag can move `latest`/`X.Y` back, so pin exact versions or avoid rerunning old tags. Pin `WT_VERSION=0.1.0` with no leading `v`. `flavor: latest=false` on both metadata steps prevents `v*` tags from auto-moving `latest`. |

`docker-compose.yml` hard-codes the secure production environment for the app service
(`WT_ENVIRONMENT=production`, `WT_AUTO_CREATE_TABLES=false`, `WT_FORCE_HTTPS=true`,
`WT_SESSION_COOKIE_SECURE=true`, `WT_RUN_MIGRATIONS=true`) while defaulting
`FORWARDED_ALLOW_IPS` to `127.0.0.1,172.16.0.0/12` (overridable via `.env`) and
passing through the settings listed in the file (`WT_APP_NAME`, `WT_LOG_FORMAT`,
`WT_LOG_LEVEL`, `WT_READINESS_TIMEOUT_SECONDS`, `WT_ERROR_TRACKING_*`,
`WT_ALERT_WEBHOOK_*`, `WT_SECRET_KEY`, `WT_MCP_*`, metal-rate settings, email reminder
settings, auth throttle settings, `WT_ALLOWED_ORIGINS`, etc.). Both the Compose `app`
healthcheck and the image-level Dockerfile `HEALTHCHECK` call `/ready` over loopback HTTP
with trusted `X-Forwarded-Proto: https` so production HTTPS redirects still apply to
untrusted/plain HTTP requests; health timeouts are 15s with the command using a readiness+2s
urllib margin (max 12s for the allowed 10s readiness maximum).
The app image reference is `${WT_IMAGE:-aravindmdy/wealth-tracker}:${WT_VERSION:-latest}`.
Existing `.env` files that only set `WT_VERSION` now pull from Docker Hub; set
`WT_IMAGE=ghcr.io/aravindmyd/networth-tracker` to keep using GHCR. `.github/workflows/publish.yml`
publishes both registries and syncs the Docker Hub repository description from
`docs/DOCKERHUB.md`; Docker Hub publishing/metadata sync are skipped with a notice until the
`DOCKERHUB_USERNAME` (repository secret or variable) and `DOCKERHUB_TOKEN` (repository
secret) credentials exist, while GHCR publishing is independent.

`docker-compose.build.yml` adds a local `build: .` override for `app` (image
`wealth-tracker:local`); combine it with `-f docker-compose.yml -f docker-compose.build.yml`
to build from source. The local development database lives in `docker-compose.development.yml`.

## Container, scripts and build variables

| Variable | Default | Used by | Description |
|---|---|---|---|
| `WT_RUN_MIGRATIONS` | `false` in image, `true` in Compose | `scripts/docker-entrypoint.sh` | Run `wealth-tracker migrate` before starting the container command. |
| `FORWARDED_ALLOW_IPS` | uvicorn default (`127.0.0.1`); Compose defaults to `127.0.0.1,172.16.0.0/12` | uvicorn inside container | Comma-separated proxy IPs/CIDRs trusted for `X-Forwarded-*`. Never use `*`: a non-wildcard value makes uvicorn walk `X-Forwarded-For` right-to-left instead of trusting client-supplied leftmost entries. Override in `.env` if your Docker network uses another subnet or to pin a single proxy IP. |
| `WT_BACKUP_KEEP_DAYS` | `30` | `scripts/backup.sh` | Delete `backups/wealthtracker-*.sql.gz` older than this many days (`0` disables pruning). |
| `WT_RESTORE_YES` | unset | `scripts/restore.sh` | Set `1` to skip the interactive restore confirmation (for automation). |
| `WT_ALERT_WEBHOOK_URL` | unset | `scripts/backup.sh`, `scripts/restore.sh` | Optional generic JSON failure-alert webhook; also read from the last assignment in `.env` when not in the environment. Strict anchored URL policy (HTTPS except exact loopback HTTP; no userinfo; `@` allowed in path/query; IPv4-mapped/metadata/legacy numeric rejected; empty host/malformed ports rejected). URL is never printed; delivery is best-effort (`curl` via private config). |
| `WT_ALERT_WEBHOOK_TIMEOUT_SECONDS` | `5` (scripts; app default `2`) | backup/restore scripts | Host `curl --max-time` seconds when set in the process environment; app scheduler alerts use the validated application setting (0.1–10, default 2). |
| `ENV_FILE` | `<repo>/.env` | `scripts/bootstrap.sh` | Alternate target path when generating an env file (useful for testing). |
| `WT_SKIP_WEB_BUILD` | unset | `hatch_build.py` | Set `1` to skip building the SPA during a wheel build when `apps/web/dist` is already built (used by the Dockerfile). |

### Compose smoke script variables (`scripts/smoke_compose.sh`)

These are read only by the smoke/validation script (not app settings). See
[`OPERATIONS.md`](OPERATIONS.md#compose-smoke-test-and-restore-validation).

| Variable | Default | Description |
|---|---|---|
| `WT_SMOKE_BASE_URL` | unset | External/staging mode: HTTPS origin URL to probe without Docker (no credentials/whitespace/query/fragment; plain `http://` requires loopback host plus `WT_SMOKE_ALLOW_HTTP=1`). URLs are redacted from script logs. When unset the script runs local Compose mode (requires Docker daemon + Compose v2). |
| `WT_SMOKE_HTTP_URL` | unset | External mode: optional `http://` (no credentials/whitespace/query/fragment) base URL expected to redirect to HTTPS; `https://` input is rejected. |
| `WT_SMOKE_EMAIL` / `WT_SMOKE_PASSWORD` | unset | External mode: optional credentials for login + `GET /api/v1/networth`; use a dedicated test account, never printed. |
| `WT_SMOKE_INSECURE` | unset | Set `1` to allow `-k` (self-signed certificate) in external mode only. |
| `WT_SMOKE_IMAGE` | `wealth-tracker:smoke` | Local mode image to build/use. |
| `WT_SMOKE_SKIP_BUILD` | unset | Set `1` to reuse an existing image instead of `docker build`. |
| `WT_SMOKE_HTTPS_PORT` / `WT_SMOKE_APP_PORT` | random free ports | Local mode host ports (fallback `18443`/`18000` when `python3` is unavailable); must differ. |
| `WT_SMOKE_TIMEOUT` | `180` | Seconds to wait for `/ready` in local mode. |
| `WT_SMOKE_KEEP` | unset | Set `1` in local mode to retain BOTH the running Compose stack/volumes and the temp project directory on exit for debugging; the cleanup output prints the exact `docker compose -p <project> down -v --remove-orphans` teardown command. Without it, cleanup always attempts `down -v --remove-orphans` (including after a partially failed `compose up`) before removing the temp directory; if `down` itself fails, cleanup retains the temp directory and prints the project + path for manual cleanup. Local mode copies `backup.sh`, `restore.sh` and `alert.sh` into the temp scripts directory. External mode always removes its temp dir. |

### Browser E2E test harness variables

These are read only by `apps/web/scripts/run-e2e.mjs` / `apps/web/playwright.config.ts`
(`npm run test:e2e` / `just e2e`). They are **not** application settings and are not needed
in production; the runner clears inherited `WT_*` variables before starting uvicorn and the
Playwright child. The runner only forwards `WT_E2E_BASE_URL`, `WT_E2E_MCP_TOKEN` and (if set)
`WT_E2E_CHROMIUM_EXECUTABLE_PATH` to Playwright; `PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH` is
kept as a non-`WT_` variable.

| Variable | Default | Description |
|---|---|---|
| `WT_E2E_SKIP_BUILD` | unset | Set `1` to reuse an existing `apps/web/dist` instead of running `npm run build` first (CI builds in a separate step). |
| `WT_E2E_PYTHON` | `<repo>/.venv/bin/python` (`Scripts/python.exe` on Windows) | Python interpreter for the temporary uvicorn server; a configured path with separators is validated to exist. The environment must have the project dependencies (`uv sync --extra dev`). |
| `WT_E2E_PORT` | random free loopback port | Optional fixed TCP port (1–65535) for the temporary FastAPI server; invalid values fail fast. |
| `WT_E2E_BASE_URL` | set by runner to `http://127.0.0.1:<port>` (config fallback `http://127.0.0.1:8000`) | Base URL used by Playwright; normally generated by the runner and passed to the Playwright child. |
| `WT_E2E_MCP_TOKEN` | random 32-byte hex token per run | Bearer token configured as temporary `WT_MCP_AUTH_TOKEN` for the MCP E2E smoke; generated automatically and passed only to the test child. Never reuse a production token. |
| `WT_E2E_CHROMIUM_EXECUTABLE_PATH` | unset | Path to a system Chromium executable (for example `/usr/bin/chromium`) when Playwright's downloaded browser is unavailable; forwarded to the Playwright child. `PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH` is also read directly by Playwright config. |

## Precedence

1. Real environment variables (e.g. set by Docker Compose or your shell).
2. Values in `.env` in the process working directory.
3. Code defaults in `src/wealthtracker/config.py`.

In Docker Compose, values under `services.app.environment` take precedence over `.env` for
the app container. For a bare Python process, export variables or run from the directory
containing `.env`.

## Examples

### Local development (PostgreSQL via Compose)

```dotenv
WT_ENVIRONMENT=development
WT_DATABASE_URL=postgresql+asyncpg://wealth:wealth@localhost:5432/wealthtracker
WT_AUTO_CREATE_TABLES=false
WT_SECRET_KEY=change-me-to-a-long-random-string
WT_FORCE_HTTPS=
WT_MCP_ENABLED=true
WT_MCP_AUTH_TOKEN=
```

### Minimal production process behind a TLS proxy

```dotenv
WT_ENVIRONMENT=production
WT_DATABASE_URL=postgresql+asyncpg://wealth:STRONG_PASSWORD@db.example.internal:5432/wealthtracker
WT_AUTO_CREATE_TABLES=false
WT_SECRET_KEY=<output of: openssl rand -hex 32>
WT_FORCE_HTTPS=true
WT_PUBLIC_BASE_URL=https://wealth.example.com
WT_MCP_ENABLED=false
# Multi-worker production: share rate limits across workers (optional for a single process).
WT_RATE_LIMIT_REDIS_URL=redis://:STRONG_REDIS_PASSWORD@redis.example.internal:6379/0
# Structured JSON logs + request ids; optionally enable error tracking and alerts.
WT_LOG_FORMAT=json
WT_LOG_LEVEL=INFO
# WT_ERROR_TRACKING_DSN=https://PUBLIC_KEY@o123.ingest.sentry.io/456
# WT_ERROR_TRACKING_WEBHOOK_URL=https://hooks.example.com/errors
# WT_ALERT_WEBHOOK_URL=https://hooks.example.com/alerts
```

Then run `wealth-tracker migrate` once and `wealth-tracker serve --host 127.0.0.1 --port 8000`
behind a TLS-terminating proxy that sends `X-Forwarded-Proto` (and trust that proxy via
`FORWARDED_ALLOW_IPS`).

### Quick SQLite experiment

```sh
WT_DATABASE_URL=sqlite+aiosqlite:///./wealthtracker.db \
WT_AUTO_CREATE_TABLES=true \
WT_METAL_SCHEDULER_ENABLED=false \
wealth-tracker serve
```

## Production guardrails

With `WT_ENVIRONMENT=production`, startup fails closed (raises a clear error) unless:

- `WT_SECRET_KEY` is set to a non-default value of at least 32 characters;
- `WT_AUTO_CREATE_TABLES=false`;
- `WT_PUBLIC_BASE_URL` is set to the canonical public **https** origin (required so OAuth
  metadata and token audience cannot be poisoned via the Host header);
- if `WT_MCP_ENABLED=true` and `WT_MCP_AUTH_TOKEN` is non-empty, the static fallback token
  has at least 32 non-whitespace characters. Leave it empty for OAuth-only MCP; setting
  `WT_MCP_ENABLED=false` disables all MCP/OAuth access.

Additionally `Secure` cookies and HTTPS redirect are forced on, HSTS is emitted on HTTPS
responses, and a strict `Content-Security-Policy` is sent. See [`SECURITY.md`](SECURITY.md).
