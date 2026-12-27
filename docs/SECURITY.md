# Security

This document records the security model, the hardening implemented so far, how to deploy
securely, and what is still pending (2FA).

## 1. Passwords in sign-in / sign-up requests

The browser sends the password as a string inside the JSON body of `POST /api/v1/auth/login`
and `POST /api/v1/auth/register`. You will see it in browser DevTools on localhost because
local development runs over plain HTTP. That is expected and is not by itself a vulnerability
**provided the connection is HTTPS in any real deployment**:

- **Transport security is TLS/HTTPS.** In production the app redirects HTTP→HTTPS, sends HSTS,
  and marks both auth cookies `Secure`. The bundled Docker Compose stack terminates TLS with
  Caddy (`docker-compose.yml`, `deploy/caddy/`); with another reverse proxy, terminate TLS there and
  ensure uvicorn sees `https` via trusted proxy headers (`--proxy-headers` /
  `FORWARDED_ALLOW_IPS`). See [`DEPLOYMENT.md`](DEPLOYMENT.md).
- **Client-side password hashing is deliberately not used.** Hashing the password in JS would
  just make the hash the replayable credential in the request, does not remove it from DevTools,
  and weakens the server-side password hashing. Passwords are sent once over TLS and immediately
  hashed server-side with **Argon2id** (never stored/logged in plain text).
- **Request models mask secrets.** `RegisterRequest`, `LoginRequest`, `PasswordChange` and
  `PasswordResetConfirm` use Pydantic `SecretStr`, so `repr`/`model_dump` never print the
  password; no code logs request bodies, and an `AccessLogRedactionFilter` on `uvicorn.access`
  redacts sensitive query parameter values (including `token`, `reset_token`, `code`,
  `code_verifier`, `access_token`, `refresh_token`, `id_token`, `client_secret`, `password`,
  `secret`, `api_key`, and `state`) to `[REDACTED]` before access logs are emitted.
  Passwords are never written to the audit/activity log or responses. Password-reset tokens are
  sent in JSON bodies/link query strings over TLS and stored only as SHA-256 hashes.
- **Validation errors never echo secrets:** the app replaces FastAPI's default 422 handler
  with one that strips `input`, `ctx` and `url` from every validation error and returns only
  `type`, `loc` and `msg` in both `error.details` and the legacy `detail` compatibility field.
  Plaintext passwords, reset tokens and other submitted values therefore cannot be reflected
  in 422 response bodies on any endpoint.
- **Limits:** password fields cap at 128 characters to avoid hashing-cost abuse; email caps at
  254; names at 120.
- Local `just dev` is HTTP on localhost; do not expose it on an untrusted network without TLS.

## 2. Implemented controls

### Password storage and policy
- Argon2id via `argon2-cffi`, explicit parameters: time_cost=3, memory_cost=65536 (64 MiB),
  parallelism=4, hash_len=32, salt_len=16 (`auth/passwords.py`).
- New registrations and password changes require: 8–20 characters, no leading/trailing
  whitespace, at least 5 distinct characters, not in a small common-password list, and not
  containing the user's name or email local part (4+ chars). Pydantic enforces length limits
  (422); policy failures return 400 with a user-facing message.
- **Existing accounts with older shorter or longer passwords can still sign in** (login and
  current-password fields keep a 1–128 length check); new policy applies to new registrations,
  password changes, resets and invites.
- Hashes are transparently re-hashed with current parameters on successful login when
  `needs_rehash` is true.
- Unknown-user login verifies against a dummy Argon2id hash so failed-login timing does not
  reveal whether an email exists; wrong password/inactive/unknown all return the same generic
  401 `"Invalid email or password"`.

### Login throttling
- Sliding-window limiter (`auth/rate_limit.py`) keyed by client IP + lowercased email: after
  `WT_AUTH_MAX_LOGIN_ATTEMPTS` (default 5) failed logins within
  `WT_AUTH_LOGIN_WINDOW_SECONDS` (default 300), further attempts get HTTP 429 with
  `Retry-After` — even with the correct password until the window clears. Successful login
  clears the key. Unknown-user attempts consume the same limit (no enumeration advantage).
- **Shared store:** set `WT_RATE_LIMIT_REDIS_URL` (Redis/Redis-compatible, `redis://` or
  `rediss://`, optional numeric DB path 0–65535, no query/fragment; credentials stored as a
  `SecretStr` and never logged) to share counters across multiple workers/instances. The
  store uses one atomic Lua sliding-window operation per attempt (no check-then-record race)
  and takes window timestamps from **Redis `TIME`**, so individual worker/app clock skew
  cannot over-block, prune early or bypass limits — keep the Redis server clock synchronized
  (NTP). Keys are namespaced by prefix + limiter name + SHA-256 digest of the client identity
  with TTL cleanup. `WT_RATE_LIMIT_REDIS_PREFIX` namespaces keys and
  `WT_RATE_LIMIT_REDIS_TIMEOUT_SECONDS` bounds connect/read/script time. Compose caps Redis
  memory (`--maxmemory 64mb --maxmemory-policy allkeys-lru`) to bound keyspace/memory under
  abuse. The single-key Lua operation is Redis Cluster safe; namespace-wide `clear()`
  (SCAN + multi-key DELETE, tests/administration only) is not Cluster-safe.
- **Fallback:** with no Redis URL the limiter uses the thread-safe in-process store bounded by
  per-key timestamps (hard 100,000 cap covering the largest configured limiter limit,
  `WT_OAUTH_TOKEN_MAX_REQUESTS`), global timestamps/key counts (100,000 timestamps / 50,000
  keys across namespaces) and LRU eviction (expired buckets pruned first; active keys moved
  to most-recently-used). It is appropriate for local development/single-worker use only:
  limits reset on restart and are not shared across processes. Production multi-worker
  deployments should configure Redis (the bundled Compose stack sets
  `redis://redis:6379/0` for its private Redis service unless overridden; an explicitly blank
  value selects the fallback). The bundled Compose Redis service still starts/waits for
  health when the URL is blank or external; it is merely unused in that case.
- **Fail closed / health:** a configured store is built and pinged eagerly during app
  startup (startup fails on an unreachable/invalid store) and `/health` pings it, returning
  HTTP 503 when unavailable; health necessarily reports unhealthy if Redis is down. Runtime
  store outages/timeouts return HTTP 503 with a generic message and `Retry-After: 1` instead
  of silently bypassing limits or falling back to per-worker state. Logs record only the
  operation and exception class (never URLs, credentials, keys or emails). Successful login
  and reset-confirm attempts clear their key best-effort after the action commits; a reset
  failure is logged but does not turn a successful action into 503.

### General API/agent rate limiting
- All `/api/v1/*` and `/mcp/*` paths (including dedicated login/reset/OAuth routes and
  trailing-slash variants) get a conservative pre-auth bucket keyed by normalized client IP
  (IPv4/IPv6): `WT_API_RATE_LIMIT_MAX_REQUESTS` (default 600) per
  `WT_API_RATE_LIMIT_WINDOW_SECONDS` (default 60). After authentication, valid agent/OAuth/
  static credentials also get a per-verified-credential bucket (never keyed from an
  unvalidated `Authorization` header), so rotating arbitrary bearer values cannot bypass the
  IP limit or create unbounded Redis keys. Dedicated login/reset/OAuth route limiters apply
  in addition to the pre-auth IP bucket. `0` disables the general limiter completely
  (pre-auth IP and verified-token buckets, with no general-limiter store calls; dedicated
  route limiters remain active). MCP/OAuth token `last_used_at` is updated only after the
  verified-token bucket accepts the request, so rejected 429/503 requests do not mutate the
  token row. Exceeded requests get HTTP 429 + `Retry-After`; shared-store outages fail closed
  with HTTP 503. Per-account lockout/notification remains a future enhancement.

### Password reset
- Public endpoints: `POST /api/v1/auth/password-reset/request` (email) and
  `POST /api/v1/auth/password-reset/confirm` (token + new password).
- **No account enumeration:** the request endpoint always returns the same generic 200
  status and body for known active, unknown, malformed and inactive emails. Unknown/inactive
  emails return immediately without creating token/audit rows. For a deliverable active
  account, the hashed token and a pending audit event are committed before the response,
  then the provider call and audit-status update run in an async background task
  (`BackgroundTasks`) so the HTTP response neither waits for nor exposes email latency. This
  is not a claim of bit-for-bit timing equality (the active path has a small DB write), but
  response status/body are identical and provider latency is off the request path. If the
  process crashes after responding but before the background task finishes, the audit event
  remains `pending` and the token is unusable unless the emailed link was delivered.
  Rate limiting is uniform across all emails.
- **Token storage/cleanup:** a 256-bit `secrets.token_urlsafe(32)` value would be emailed
  (tests use mocked senders/transports only) and is stored only as a SHA-256 hash in
  `password_reset_tokens` (unique hash, user/household binding, expiry, `used_at`,
  `revoked_at`, `created_at`). The plaintext token never appears in the database, logs,
  audit events or API responses. Expired/used/revoked rows are purged opportunistically on
  later request/confirm attempts. Migration `9f4c2a7b1e5d` adds the table (portable
  SQLite/PostgreSQL).
- **Skip when delivery is impossible:** if `WT_EMAIL_API_KEY` is blank or no trusted reset
  base URL exists, the request endpoint still returns the generic success but creates **no**
  token and records an `auth.password_reset_requested` audit event with
  `email_status: skipped` plus `email_detail: not_configured` or `no_public_base_url`.
- **Expiry/single-use:** tokens expire after `WT_PASSWORD_RESET_TTL_MIN` (default 30 min,
  1–1440), are consumed once under a row lock (`SELECT … FOR UPDATE` on PostgreSQL), and
  unknown/expired/used/revoked/inactive-user tokens all return the same generic 400
  `"This password reset link is invalid or has expired."`. Reset request locks the user row
  by email (`SELECT … FOR UPDATE`) before checking active/issuing a token; confirmation locks
  the user row before the token row and rechecks active/used/revoked/expiry under those
  locks (consistent `user -> token` order with lifecycle revocation, which locks household
  then user then credentials). Deactivation/revoke-sessions/password-change lock the same
  user row and revoke pending reset tokens, so issuance/confirmation serializes with
  revocation on PostgreSQL; SQLite ignores `FOR UPDATE` and serializes writes (verified by
  SQL compile/behavior tests, not a live multi-worker PG race test).
- **Confirmation and credential revocation:** new passwords follow the full 8–20 char
  policy plus common/name/email checks; policy errors happen before the token is consumed.
  Success hashes the new password with Argon2id, marks the token used in the same
  transaction as revoking **all** active sessions (forcing re-login), all unrevoked OAuth/MCP
  access and refresh tokens for the user, pending (unused) OAuth authorization codes, and
  the user's other unused reset tokens. It also clears auth cookies in the response and
  records `auth.password_reset_completed` with safe revocation counts. Normal
  `POST /api/v1/auth/password` changes apply the same OAuth-token/pending-code revocation
  (while keeping the current web session signed in).
- **Email delivery:** reuses the Resend-compatible `services/email.py` client and
  `WT_EMAIL_*` settings with a 10 s timeout; transport failures/timeouts are caught in the
  background task and recorded as safe error codes, never crashing the request or leaking
  secrets. A blank key skips as described above. `auth.password_reset_requested` and
  `auth.password_reset_completed` store no actor email, token, email body or recipient data;
  only safe status/error codes and counts. Tests use mocked senders/transports only.
- **Reset URLs:** links target `/reset-password?token=…` on `WT_PUBLIC_BASE_URL` when set
  (mandatory https origin in production, preventing Host-header poisoning); because the
  token is in the query string it can appear in default uvicorn/proxy access logs (invite
  links use fragments instead and never reach server logs). Without it,
  development falls back **only** to loopback request origins (`localhost`, `127.0.0.1`,
  `::1`, with a valid port); non-loopback or malformed Host headers (for example `http://test`
  or trailing-colon hosts) are rejected and result in the skipped/no-token path. Invite links
  use the same trusted-origin rules for `accept_url`/email (the relative `accept_path` is
  always returned to the owner). No redirect target is accepted from either link (no open
  redirect).
- **Browser URL hygiene:** the reset page captures the one-time token in component state
  and immediately strips it from the address bar/history via `history.replaceState`
  (including before submit/error/success). Responses for `/reset-password` send
  `Referrer-Policy: no-referrer` (other pages keep `strict-origin-when-cross-origin`), and
  the page also adds a `no-referrer` meta tag.
- **Throttling:** reset requests are limited per client IP + email
  (`WT_PASSWORD_RESET_REQUEST_MAX_REQUESTS`, default 5) and confirm attempts per client IP
  (`WT_PASSWORD_RESET_CONFIRM_MAX_ATTEMPTS`, default 10) over
  `WT_PASSWORD_RESET_RATE_LIMIT_WINDOW_SECONDS` (default 900); blocked attempts return 429
  with `Retry-After`. It uses the same shared-store/fail-closed behavior as login throttling.
- **CSRF/Origin:** both reset endpoints are exempt from the double-submit CSRF token (like
  login/register, since the caller may be signed out) but still reject cross-site `Origin`
  headers with 403. Frontend pages `/forgot-password` and `/reset-password` show generic
  success/error states and link back to sign-in; password reset cannot be used as an open
  redirect.

### Household invites, roles and member administration
- **Roles and permission matrix:** `users.role` is `owner` or `member` (validated in
  services/schemas; `household_invites.role` is constrained by `ck_household_invites_role`).
  Owners retain all capabilities. Members share the same household ledger and may use
  day-to-day financial modules (net worth, assets, valuations, loans/payments/prepayments,
  insurance/premiums, income, business/investment ledgers, metal-purchase lots, documents,
  history/snapshots, activity/notifications/upcoming, asset images, PDF/CSV import templates)
  and may manage their own password, sessions and MCP OAuth grants. Household administration
  is owner-only and rejected with 403 for member sessions (or 401 `Session authentication
  required` when an agent bearer token is presented on cookie-only routes): `PATCH
  /api/v1/household`; `POST/PATCH /api/v1/owners`; `POST/PATCH/DELETE /api/v1/views`; `PUT
  /api/v1/metal-rates/override` and `POST /api/v1/metal-rates/refresh`; all `/api/v1/agent-tokens`
  management; all JSON/CSV export and import endpoints (`GET /export`, `GET
  /export/{module}.csv`, `POST /import`, `POST /import/{module}.csv`; CSV templates remain
  authenticated for members); and all `/api/v1/household/users` and
  `/api/v1/household/invites` routes. `GET /household`, `GET /owners`, `GET /views` and `GET
  /metal-rates/latest` remain available to members (and scoped bearer tokens on domain
  endpoints). Existing scoped REST bearer agent tokens continue to work on domain endpoints;
  owner/admin routes are session-cookie-only so a leaked agent token cannot manage users,
  tokens, household configuration or backups. Enforcement uses the shared `get_current_owner` /
  `require_owner` dependency in `api/deps.py`.
- **Invite lifecycle:** owners create invites with an email and `role` (`member` default,
  `owner`/`member` allowed). The service locks the household row (`SELECT … FOR UPDATE`), then
  normalizes email, rejects an existing account (any household) or another pending invite with
  the same uniform 409 detail (`"An account or pending invite already exists for this email"`),
  generates a 256-bit `secrets.token_urlsafe(32)` token, stores only its SHA-256 hash in
  `household_invites` with household/inviter/email/role/expiry (`WT_INVITE_TTL_HOURS`, default
  168 h, 1–720), accepted/revoked timestamps and nullable accepted user, and records an
  `invite.created` audit event with only `role` and safe `email_status`/error codes. Plaintext
  tokens and passwords are never stored in logs, audit rows or (for tokens) the database.
  Migration `f4b1c9d2e7a3` adds the table with foreign keys, indexes, unique token hash and a
  CHECK role constraint (SQLite/PostgreSQL compatible). Revocation uses a conditional
  `UPDATE … WHERE accepted_at IS NULL AND revoked_at IS NULL RETURNING id` (plus a fresh
  read) so a concurrent accept and revoke cannot both succeed and an accepted invite can
  never also be marked revoked.
- **One-time link response tradeoff:** because self-hosted home-lab deployments may have no
  email provider, the create-invite response returns the plaintext `accept_path`/`accept_url`
  (`/accept-invite#token=…`, built from the trusted `WT_PUBLIC_BASE_URL` or loopback
  development origin when available) so the owner can copy it once. The token is carried in
  the **URL fragment**, which browsers never send in HTTP request lines, server/proxy access
  logs or `Referer` headers; the SPA reads it client-side and scrubs it from the address bar
  and history. The link is shown only in that response and in the optional email; list
  endpoints return no token/hash. This means a browser/user with access to the owner's create
  response can read the invite token (same trust boundary as the owner session), and owners
  should share the link only with the invitee; a lost link is recovered by revoking the
  pending invite and creating a new one. Only a hash is persisted. (Password-reset links
  remain `/reset-password?token=…` for compatibility; they are protected by single-use
  hashing, `Referrer-Policy: no-referrer`, `Cache-Control: no-store` and frontend URL
  scrubbing, but may still appear in proxy request logs.)
- **Email delivery:** when `WT_EMAIL_API_KEY` is configured and a trusted base origin exists,
  the same accept link is sent via the Resend-compatible `services/email.py` client with a
  10 s timeout; skipped/failed deliveries are caught gracefully and recorded as safe audit
  codes (`not_configured`, `no_public_base_url`, provider/timeout class). Owner response
  still includes the copyable link so invite creation never fails because email is down.
- **Acceptance:** `POST /api/v1/auth/accept-invite` (public, CSRF-token exempt but
  Origin-checked and rate-limited per client IP: `WT_INVITE_ACCEPT_MAX_ATTEMPTS` / window)
  accepts `token`, `name`, and `password`. It validates password policy against the invited
  email/name, looks up the hashed token under `SELECT … FOR UPDATE` (PostgreSQL row lock),
  rejects unknown/expired/revoked/already-accepted tokens with the same generic 400
  `"This invite link is invalid or has expired."`, creates an active user in the inviting
  household with the invited email/role, marks the invite accepted + accepted user, issues a
  normal session/CSRF cookie pair, and commits atomically (auto-login). Duplicate account
  races (or an account created after the invite) return 409 without consuming the invite;
  password-policy errors do not consume the invite. `invite.accepted` audit stores user id/role
  only. The `/accept-invite#token=…` SPA page prefers the fragment token, falls back to a
  legacy `?token=` query only for pre-fix unmerged links, and strips both from the URL/history
  (fragment links remain the generated format), uses
  `Referrer-Policy: no-referrer`, and responses for `/accept-invite` are
  `Cache-Control: no-store` like other sensitive auth pages; fragment links never reach the
  server or access logs, while legacy query links inherit the same server/proxy log caveat as
  password-reset query links.
- **Revocation and administration:** owners list pending (unaccepted, unrevoked, unexpired)
  invites, revoke pending invites (household-scoped; cross-household 404; already accepted
  400; repeated revoke idempotent), list household users without password hashes, change a
  member's role, deactivate/reactivate, and revoke all sessions/OAuth grants for a member.
  Role changes and deactivation are guarded so the last active owner cannot be demoted or
  deactivated (400), and an actor cannot deactivate their own account (400; UI disables the
  control). Owner-set mutations lock the household row (`SELECT … FOR UPDATE` on PostgreSQL)
  before counting other active owners and hold the lock through commit, preventing concurrent
  demote/deactivate requests from leaving zero active owners. Deactivation immediately
  invalidates existing sessions via the active check and explicitly revokes all active
  `user_sessions`, OAuth access/refresh tokens, pending authorization codes, pending
  `password_reset_tokens`, and REST agent tokens created by that user; reactivation allows new
  logins while old revoked sessions/tokens stay invalid. Demoting an owner to member revokes
  REST agent tokens created by them. `POST /api/v1/household/users/{id}/revoke-sessions`
  revokes all active web sessions, OAuth grants/pending codes and pending password-reset tokens
  for that household user (returning counts, including `password_reset_tokens_revoked`).
  Normal password change also revokes the user's pending reset tokens. All admin/invite
  mutations record audit events (`user.role_changed`, `user.deactivated`, `user.reactivated`,
  `user.sessions_revoked`, `invite.created`, `invite.revoked`, `invite.accepted`; household/
  owner/view/metal events carry the owner email as actor, including owner-triggered
  `metal_rate.override`/`metal_rate.refreshed`; scheduled/global metal refresh has no
  household/actor and writes no household audit event) with safe metadata and no secrets.
  JSON exports redact only exact household login-email activity actors (matched case-insensitively/
  trimmed against the household users' emails) so backups do not leak those addresses while
  preserving token/agent names containing `@` and other households' email actors.
- **Credential issuance and revocation concurrency:** login locks the user row (`SELECT …
  FOR UPDATE` by email), OAuth consent/authorization-code exchange/refresh lock the user row
  before issuing codes/tokens, and deactivation/revoke-sessions/password-change lock the same
  user row before revoking credentials. This serializes issuance with revocation on
  PostgreSQL: a session/token/code cannot commit “after” a revocation without being revoked,
  and an issuance that waits behind deactivation sees the fresh inactive/revoked state.
  OAuth code consumption and refresh rotation remain conditional updates. SQLite ignores
  `FOR UPDATE` and serializes writes at the database lock level; the lock guarantees are
  verified by compiled PostgreSQL `FOR UPDATE` statements and behavior tests, not by a live
  multi-worker PostgreSQL race test.
- **Rate limiting:** invite creation is throttled per owner user
  (`WT_INVITE_CREATE_MAX_REQUESTS`, 429 + `Retry-After`), acceptance per client IP
  (`WT_INVITE_ACCEPT_MAX_ATTEMPTS`), both over `WT_INVITE_RATE_LIMIT_WINDOW_SECONDS` and
  using the shared rate-limit store/fail-closed behavior described below. Invite creation
  rejects invalid emails/roles (400/422) and duplicate pending/existing emails (409).

### Sessions and cookies
- Opaque 256-bit random session token (`secrets.token_urlsafe(32)`), only SHA-256 hash stored
  in `user_sessions`; CSRF token 256-bit random stored with the session.
- `wt_session` cookie: `HttpOnly`, `SameSite=Lax`, `Path=/`, `Secure` in production (forced by
  `cookies_secure` when `WT_ENVIRONMENT=production` or `WT_SESSION_COOKIE_SECURE=true`), TTL
  `WT_SESSION_TTL_DAYS` (14). `wt_csrf` is readable by JS for the double-submit header.
- Logout revokes the server-side session and clears both cookies with matching attributes.
- Changing password revokes all other active sessions, all of the user's OAuth/MCP tokens,
  pending OAuth authorization codes and pending password-reset tokens, and keeps the current
  web device signed in.
- Sessions expire server-side; revoked/expired sessions → 401. `/auth/me` returns CSRF token;
  `/auth/sessions` lists and revokes sessions; `DELETE /auth/sessions/{id}` is ownership-checked.
  Multiple users in one household each have their own sessions; deactivating a user or revoking
  their sessions via owner administration invalidates their cookies immediately and revokes
  their OAuth grants/pending codes, pending password-reset tokens, and (on deactivation)
  REST agent tokens created by that user.
- First-run registration closes after the first user (409 thereafter). Additional household
  members join only through owner-issued single-use invites (or are promoted by an owner).

### CSRF and cross-origin protection
- Unsafe `/api/v1/*` requests with a session cookie require `X-CSRF-Token` to equal the
  `wt_csrf` cookie using `hmac.compare_digest` (login, register, `POST /api/v1/auth/accept-invite`
  and the two public password-reset endpoints are token-exempt but still Origin-checked).
- **Origin check:** any unsafe API request that carries an `Origin` header must match the Host
  (http/https) or an allowed origin. Development allows the local Vite origins
  `http://localhost:5173`, `http://127.0.0.1:5173`, `:4173`; add extras with
  `WT_ALLOWED_ORIGINS` (comma-separated). Non-browser clients without `Origin` continue to
  rely on the CSRF token / auth. Cross-site browser requests are rejected 403 `"Origin not
  allowed"`.
- No CORS middleware is installed: the SPA is same-origin. Keep the API same-origin in
  production (or add an explicit allowlist if ever needed).

### HTTPS, headers and caching
- `WT_ENVIRONMENT=production` (or `WT_FORCE_HTTPS=true`) redirects plain HTTP requests to
  `https://` with 307. `Strict-Transport-Security: max-age=31536000; includeSubDomains` is added
  on secure responses. Rely on uvicorn `--proxy-headers` with a trusted proxy at TLS
  termination so `request.url.scheme` is `https`.
- All responses default to: `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`,
  `Referrer-Policy: strict-origin-when-cross-origin` (except `/reset-password` and
  `/accept-invite`, which send `no-referrer` so reset/invite tokens are not leaked via
  Referer), `Permissions-Policy`
  (camera/mic/geo/payment disabled), `Cross-Origin-Opener-Policy: same-origin`,
  `X-Robots-Tag: noindex, nofollow`. **Sole framing exception:** all methods and both success
  and error responses (400/401/403/413/429/500 etc.) on `/api/v1/backup/full` receive
  `X-Frame-Options: SAMEORIGIN` and, in production, the same strict CSP with only
  `frame-ancestors 'self'` (all other directives preserved). This lets the Settings hidden
  same-origin download iframe load and read JSON/text error bodies; every other path
  (`/backup/full/config`, `/status`, `/restore/full`, SPA/API/MCP/staging) remains
  `X-Frame-Options: DENY` / `frame-ancestors 'none'`. The outermost security middleware applies
  these headers to responses generated by exception handlers and body-limit/rate-limit/CSRF
  middleware and converts unhandled exceptions to a generic 500 with the same headers.
- In production, a strict `Content-Security-Policy` is sent: `default-src 'self'; script-src
  'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src 'self'
  https://fonts.gstatic.com; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none';
  base-uri 'self'; form-action 'self'; object-src 'none'` — except `/api/v1/backup/full`,
  where only `frame-ancestors` changes to `'self'` (an existing CSP header's other directives
  are preserved). (In development the CSP is omitted so Vite HMR works.)
- `/api/*`, `/mcp*`, `/oauth*`, `/.well-known/oauth-*`, `/health` and `/ready` are forced
  `Cache-Control: no-store` so authenticated data and auth/API responses are not cached by
  browsers/proxies. Sensitive SPA shell routes (`/login`, `/register`, `/forgot-password`,
  `/reset-password` including `?token=...` and `/accept-invite` (fragment token),
  `/oauth/consent`) are also
  forced `no-store` even
  though the static shell file otherwise uses `Cache-Control: no-cache` (revalidate on every
  use; `sw.js` also sends `Service-Worker-Allowed: /`, manifest is
  `application/manifest+json`); hashed `/assets/*` keep normal caching. `/mcp` 307 redirects
  pass through the common security-header/no-store path too.
- The production-only PWA service worker (`apps/web/public/sw.js`, cache version stamped at
  build time from a dist content hash) caches only allowlisted shell/static assets for offline
  UI availability. It canonicalizes app-relative paths (subpath `BASE_URL`-safe, percent-decoded/
  dot-normalized, rejecting encoded separators/control characters) and never intercepts or
  caches `/api`, `/mcp`, `/oauth`, `/.well-known`, `/health`, `/ready`, OpenAPI/docs, `sw.js`, non-GET,
  `Range`, `Authorization`, cross-origin/outside-scope or arbitrary same-origin GET requests.
  Cache-first is limited to `/assets/*`, `/icons/*`, `/manifest.webmanifest` (network-first)
  and `/offline.html`; all other same-origin GETs stay network-only. It skips responses
  carrying `Cache-Control: no-store`/`private` or `Vary` tokens `*`/`Cookie`/`Authorization`
  (`Set-Cookie` is checked only as defense-in-depth because browsers hide it from SW response
  headers; backend headers are authoritative). Navigations are network-first and update the
  shell cache only for validated shell HTML, never offline/error/sensitive routes. First
  install activates immediately; updates precache new versioned caches but wait for old
  clients to close before activation/old-cache deletion. Authenticated ledger data is never
  cached offline; writes require network. Vite dev does not register the worker.

### Error responses, request IDs and logging
- Every HTTP response carries one `X-Request-ID` header (including REST errors,
  OAuth/MCP/health, redirects, static/SPA responses and successful downloads), owned solely by
  `request_context.py` (`RequestContextMiddleware`: one ContextVar/scope state/header
  injection). An incoming `X-Request-ID` is accepted only when it is a single value of 1–128
  characters from `[A-Za-z0-9._:-]` (surrounding whitespace trimmed); missing, duplicate or
  unsafe values are replaced with a fresh server-generated `req_<32 hex>` ID. REST error
  envelopes repeat the same ID as `error.request_id`, and #47 access/error logs, error tracking
  and the error hook correlate on it (cross-module tests assert
  `error.request_id == X-Request-ID == access-log request_id`). Request IDs are correlation
  identifiers only and are never used for authentication, authorization, rate-limit keys or
  persistence; untrusted values are never reflected unsanitized.
- REST `/api/v1` errors (excluding the OAuth consent flow) return the structured envelope
  `{"error": {"code", "message", "details", "request_id"}, "detail": ...}` (legacy `detail`
  retained for 0.1.x compatibility; `error.details` is typed validation issues or optional
  object extension/null). Stable status/code mappings cover 400 (`domain_error`/`bad_request`),
  401 (`unauthorized`), 403 (`forbidden`), 404 (`not_found`), 405 (`method_not_allowed`,
  preserving `Allow`), 409 (`conflict`), 413 (`payload_too_large`), 415
  (`unsupported_media_type`), 422 (`validation_error`), 429 (`rate_limited` with
  `Retry-After`), 500 (`internal_error`), 502 (`bad_gateway`) and 503
  (`service_unavailable`); details are sanitized validation issues only (`type`/`loc`/`msg`).
  **Every status >=500 uses the fixed generic message `"Internal server error"` and
  `details: null`**, even if an `HTTPException`/`DomainError` carries exception/domain text
  (that text is never echoed or logged). Protocol surfaces are path-aware across middleware,
  body caps, CSRF, rate limits, validation and exception handlers: OAuth (`/oauth/*`, OAuth
  metadata and `/api/v1/oauth/consent` uniformly) returns `{error, error_description}`/
  redirects (no REST envelope; `Allow`/`Retry-After` preserved; 400/403/405/413/415/422
  `invalid_request`, 401 `unauthorized`, 404 `not_found`, 429/503
  `temporarily_unavailable`, 5xx `server_error`), MCP `/mcp*` keeps legacy
  `{"detail": "..."}`/JSON-RPC/`WWW-Authenticate` shapes (never REST envelope), `/health`
  keeps its status body (including 503 `unavailable`), unknown non-SPA `/oauth/*` paths
  return JSON OAuth 404 rather than the SPA shell, and successful static/SPA/CSV/zip/
  streaming responses are not wrapped. All still include `X-Request-ID`.
- **5xx responses never expose internals:** unhandled exceptions and any explicit >=500
  result return only `message: "Internal server error"`, `details: null` and the request ID
  (REST code by status, OAuth `server_error`, MCP `{"detail":"Internal server error"}`) —
  never exception text, tracebacks, SQL, request bodies, query strings or secrets. Error
  logs are structured and server-side: `request_id`, `status`, `code`, safe `path` (no query
  string; spaces/controls/U+2028/U+2029/quotes/`=` percent-encoded and length capped at 256
  to prevent log/line/field injection), safe `method` and, for 5xx, exception class + stack
  frame locations only. Request bodies, query strings, tokens, passwords, emails and
  exception messages are never written by the error logger. `request_context.py`'s
  filter/record factory attaches `request_id` to log records; issue #47's structured logging,
  access log line, `/ready`, error tracking and alert hooks build on this shared context
  without a second ContextVar, middleware or header injector.

### Production configuration guardrails
At startup, `WT_ENVIRONMENT=production` fails closed unless:
- `WT_SECRET_KEY` is set to a non-default value of at least 32 characters;
- `WT_AUTO_CREATE_TABLES=false` (apply migrations with `just migrate`; the Compose entrypoint
  runs `wealth-tracker migrate` on startup);
- `WT_PUBLIC_BASE_URL` is set to the canonical public https origin (required so OAuth
  metadata, token audience and password-reset email links cannot be Host-header poisoned);
- if MCP is enabled and `WT_MCP_AUTH_TOKEN` is set, the static fallback is at least 32
  characters. Leave it empty for OAuth-only MCP or set `WT_MCP_ENABLED=false` (which also
  disables OAuth).
Secure cookies are forced on in production regardless of `WT_SESSION_COOKIE_SECURE`.

### MCP endpoint (OAuth 2.1 + static fallback)
- The endpoint is mounted at `/mcp/`; `/mcp` redirects (307) to `/mcp/`.
- Protected Resource Metadata at `/.well-known/oauth-protected-resource` (with `/mcp`
  path aliases) advertises the canonical `<base>/mcp/` resource, authorization server
  `<base>`, `wealth:read`/`wealth:write` scopes, Bearer header method and documentation.
  Authorization-server metadata at `/.well-known/oauth-authorization-server` advertises
  authorization, token, registration and revocation endpoints, `S256` PKCE and public
  clients (`token_endpoint_auth_method=none`). Production requires explicit
  `WT_PUBLIC_BASE_URL` (https) so metadata and token audience cannot be poisoned via the
  Host header; development derives it from the request origin.
- MCP OAuth clients dynamically register with `POST /oauth/register` (public PKCE clients,
  no client secret). Redirect URIs are validated at registration and matched exactly:
  HTTPS or HTTP only on loopback hosts (`localhost`, `127.0.0.1`, `::1`), 1–10 unique
  entries, no fragments, credentials or wildcards. Grant types are limited to
  `authorization_code` + optional `refresh_token`; scopes must be supported and default to
  least-privilege `wealth:read`. Registration, token, consent and revocation endpoints are
  rate limited per client IP (`WT_OAUTH_*_MAX_REQUESTS` / window, 429 + `Retry-After`) using
  the shared store when configured (in-process fallback otherwise), and capped by
  `WT_OAUTH_MAX_BODY_BYTES` (413).
- Authorization code flow: `GET /oauth/authorize` validates client, exact redirect URI,
  `response_type=code`, mandatory PKCE `S256`, requested scopes and optional canonical
  resource. Repeated query/form/JSON keys are rejected as `invalid_request` to prevent
  parameter-smuggling confusion. Unauthenticated browsers redirect to `/login?next=...`;
  the SPA validates `next` as same-origin, preserves it through Register and performs a
  full-page navigation for backend `/oauth/authorize` paths. Signed-in users land on the
  consent screen `/oauth/consent` (backed by cookie + CSRF protected `GET/POST
  /api/v1/oauth/consent`, which returns validated fields for the decision payload).
  Approving creates a single-use 10-minute authorization code bound to client, user,
  household, redirect URI, scopes, audience and token family; the code itself is stored
  only as a SHA-256 hash. Denial redirects with `error=access_denied`. Replaying an already
  used code revokes the token family issued by the first exchange.
- `POST /oauth/token` exchanges codes (PKCE verifier checked against the stored S256
  challenge, redirect URI/client matched, code consumed atomically) and refreshes tokens.
  Refresh tokens rotate on every use AND the previous access token in the family is revoked;
  reuse of a rotated refresh token revokes the entire token family. Access tokens default
  to 30 minutes (`WT_ACCESS_TOKEN_TTL_MIN`) and refresh tokens to 30 days
  (`WT_REFRESH_TOKEN_TTL_DAYS`). Tokens are opaque random strings stored only as SHA-256
  hashes with kind, family, client, user, household, scopes, canonical `/mcp/` audience,
  expiry, revocation and last-used timestamp; plaintext values appear only in the token
  response and are never logged or stored. Expired auth codes/tokens are purged
  opportunistically on consent/token/revocation operations (no extra migration/job).
- `POST /oauth/revoke` revokes the token family. RFC 7009 public-client nuance: a matching
  `client_id` is required to revoke when provided; a mismatched `client_id` is a 200 no-op,
  while omission of `client_id` still revokes based on possession of the token secret.
  `GET /api/v1/oauth/tokens` lists the signed-in user grants without hashes and
  `DELETE /api/v1/oauth/tokens/{id}` revokes a family (ownership + household checked, CSRF
  protected). `GET /api/v1/oauth/tokens` exposes client name/id, scopes, created/last-used/
  expiry/revoked timestamps and active/revoked/expired flags (never token hashes or plaintext).
  `DELETE /api/v1/oauth/clients/{client_id}/tokens` revokes all of the signed-in user's OAuth
  grant families and unused pending authorization codes for one client (ownership + household
  checked, CSRF protected, audit `oauth.client_tokens_revoked`; succeeds when only pending
  codes exist and returns `{status, revoked_grants, revoked_codes}`). `revoke_family` also
  marks any unused codes in the family as used so revocation cannot leave an exchangeable
  code. Settings → Agent access surfaces these grants and revocations.
- MCP resource server: `Authorization: Bearer wt_at_...` validates hash, expiry, revocation,
  active user, canonical audience (explicit `WT_PUBLIC_BASE_URL` in production; request
  origin in development) and scopes. Missing/invalid/expired/revoked tokens return `401`
  with `WWW-Authenticate: Bearer ... resource_metadata="<base>/.well-known/oauth-protected-resource", scope="wealth:read wealth:write"`
  (invalid tokens add `error="invalid_token"`). Non-ASCII bearer credentials are rejected
  safely (constant-time byte comparison for the static fallback).
- Scopes: read tools/resources require `wealth:read`, write tools require `wealth:write`.
  `tools/list` is filtered to the token grants; a per-call scope denial returns HTTP `403`
  with `WWW-Authenticate: Bearer error="insufficient_scope", scope="<required>"` and an
  `insufficient_scope` JSON error. Unknown tool names require write scope (fail closed);
  missing request auth context denies all tools/resources instead of granting read+write.
  Write-only/read-only tokens cannot call tools or resources outside their scope.
- Household binding and audit: OAuth MCP tool calls always operate on the token household.
  Supplying a different `household_id` returns a tool error, and assets/loans belonging to
  another household are treated as not found (reads, writes and resources). MCP write
  tools record audit events with `source="agent"` and the OAuth client name as actor (the
  UI shows that marker); static fallback writes use `source="agent"` without a client name.
  The interim static token keeps legacy explicit-`household_id` behavior for compatibility.
- Interim static fallback: when `WT_MCP_AUTH_TOKEN` is set, that shared Bearer token is
  accepted (constant-time compare) with full read+write scopes alongside OAuth tokens.
  Production allows OAuth-only MCP with the static token empty; a configured static token
  must be >=32 chars. `WT_MCP_ENABLED=false` disables all MCP/OAuth access (404).
  Development with an empty static token still permits local unauthenticated MCP use;
  production with no bearer token returns 401 OAuth/static challenges instead of 503.
- Dynamic registration is unauthenticated by design (RFC 7591); it is rate limited and body
  capped, but can still create client records. Restrict network exposure or add a proxy
  rate limit/WAF if publicly exposed. Use the shared Redis store (and configure it in Compose)
  when running multiple workers.

### REST agent tokens (Settings → Agent access)
- `agent_tokens` stores SHA-256 hashes plus a nullable `created_by_user_id` FK added by
  migration `f4b1c9d2e7a3` (existing rows backfilled to the household's first active owner
  where available; legacy rows with no active owner stay NULL and remain accepted for
  compatibility). Token creation records the current owner as creator; deactivation or
  demotion to member revokes tokens created by that user, and bearer auth additionally rejects
  any token whose recorded creator exists but is inactive or no longer an owner. Tokens are
  generated with `secrets` (`wt_agent_` + 256-bit random suffix); the plaintext appears only in
  the `POST /api/v1/agent-tokens` response and is never stored, listed, logged or written to
  audit/before/after JSON. Name is trimmed/validated (1–120 chars, no control characters).
- REST agent scopes are fixed to `wealth:read`/`wealth:write` (MCP OAuth scopes remain
  configurable via `WT_MCP_READ_SCOPE`/`WT_MCP_WRITE_SCOPE`); input is trimmed/deduped and
  unsupported values or an explicit empty list return 400. Omitted scopes default to
  least-privilege `wealth:read`.
- Management routes (`GET/POST /api/v1/agent-tokens`, `DELETE /api/v1/agent-tokens/{id}`) are
  session-cookie + CSRF + owner-role only and household-scoped (members receive 403; bearer
  tokens are rejected 401); revoking sets `revoked=true` (soft, idempotent)
  and cross-household token IDs return 404. Create/revoke audit events
  (`agent.token_created` / `agent.token_revoked`, source `web`, actor user email) contain no
  secrets.
- Bearer authentication is accepted on domain `/api/v1` endpoints via
  `Authorization: Bearer wt_agent_...`. Malformed headers (missing/duplicate Authorization,
  non-Bearer scheme or whitespace in the credential) return 401 with
  `WWW-Authenticate: Bearer error="invalid_request"`. Candidate format is checked before any
  DB hash lookup (must be ASCII `wt_agent_` + URL-safe chars, <=512 chars); non-ASCII,
  oversized, wrong-prefix, unknown or revoked tokens return 401
  (`WWW-Authenticate: Bearer error="invalid_token"`). The indexed hash lookup is followed by
  an `hmac.compare_digest` check. `household_id` comes exclusively from the token row
  (client-supplied household IDs are ignored/overridden). Scope is enforced before
  `last_used_at` is touched: read scope on safe methods (`GET`/`HEAD`/`OPTIONS`), write scope
  on unsafe methods (`POST`/`PUT`/`PATCH`/`DELETE`); missing scope returns 403 with
  `WWW-Authenticate: Bearer error="insufficient_scope", scope=...` and does not update
  `last_used_at`. Only then is `last_used_at` stamped atomically with
  `UPDATE ... WHERE id=? AND revoked=false` (and committed); 401/403 requests leave
  `last_used_at` unchanged. Write-only and read-only tokens remain confined to their granted
  operations. Every `/api/*` and `/mcp/*` request is covered pre-auth by the general
  normalized-IP bucket (independent of Authorization headers), and a valid agent/OAuth/static
  credential adds a per-verified-token bucket only after authentication (shared store when
  configured); still restrict hostile-network exposure with TLS/reverse-proxy controls.
- When an `Authorization` header is present the request is authenticated as bearer only; the
  session cookie is ignored and an invalid token cannot fall back to a valid cookie. Bearer
  requests are CSRF-exempt (no ambient cookie credential) but unsafe `/api/v1/*` requests still
  pass the Origin allowlist. Cookie requests keep the CSRF-token requirement unchanged.
- Sensitive cookie-only endpoints (auth/sessions, OAuth consent/token management, agent-token
  management, JSON/CSV export/import) reject requests carrying an `Authorization` header, so an
  agent token cannot mint/revoke tokens, change the password or download backups. MCP `/mcp/`
  keeps OAuth 2.1/static-token authentication and does not accept agent tokens.
- Bearer writes are audited with `source="agent"` and the token name as actor through a
  request-scoped audit context; cookie/web writes remain `source="web"`. Token names are shown
  as agent markers in the activity feed.

### Asset image uploads
- Only JPEG/PNG/WebP content is accepted, validated server-side by magic bytes and matching
  declared `Content-Type` (SVG/HTML/other rejected with 415/400); filenames are never trusted
  for type. Per-file size (`WT_UPLOAD_MAX_IMAGE_BYTES`, default 5 MiB; 413) and per-asset count
  (`WT_UPLOAD_MAX_IMAGES_PER_ASSET`, default 5; 400) are enforced before any file is written,
  and multi-file uploads validate all files before writing. A request-body cap middleware
  (`max_images × max_image_bytes + 1 MiB`) rejects declared or streamed oversize upload bodies
  with 413 before multipart parsing, and asset ownership/capacity is preflighted before the
  body is read; multipart form parsing also caps files/fields.
- Files are stored under `WT_UPLOADS_DIR` with random UUID names + server-derived extensions;
  metadata lives in `asset_images`. Storage paths are built from the DB filename after a strict
  UUID regex + resolved-parent check, so traversal/corrupt DB values return 404 rather than
  reading outside the uploads directory. Files are outside the SPA static root; uploads are
  not executable/public.
- Serving uses the stored image MIME type with `X-Content-Type-Options: nosniff`,
  `Content-Disposition: inline`, and private/no-store cache policy (API middleware also
  enforces no-store). No SVG uploads, so image responses cannot carry active script content.
- Endpoints (`GET/POST /assets/{id}/images`, `GET .../{image_id}/content`,
  `DELETE .../{image_id}`) require authentication and verify asset + image household scope
  (cross-household returns 404). Cookie writes require the normal CSRF/Origin checks; REST
  bearer tokens work with `wealth:read` for GET/list/content and `wealth:write` for
  POST/upload/delete, audited with `source=agent`. Uploads/deletes audit
  `asset.image_uploaded`/`asset.image_removed`. JSON backups contain metadata only; the
  uploads directory/volume must be backed up separately (`scripts/backup.sh`).
- Orphan cleanup deletes only app-named UUID image files with no metadata row; replace import
  removes old image metadata and stored files only after the DB transaction commits.

### Entity document attachments
- Documents can be attached to assets (active, archived or sold; view/attach/download/delete
  while the asset row exists), loans and insurance policies (including closed loans; deleted
  loans/policies and replaced-import rows return 404). Every query verifies the entity and
  document belong to the authenticated household and that the document belongs to the exact
  entity route; cross-household and cross-entity IDs return 404.
- Only PDF, JPEG, PNG, WebP and UTF-8 plain-text content is accepted. Binary types are checked
  by magic bytes and must match the declared MIME type (aliases `image/jpg`/`image/pjpeg`
  normalised); plain text must be non-empty valid UTF-8 without NUL/C0 (except tab/newline/CR/
  form-feed)/DEL/C1 (U+0080–U+009F) control characters and must not start (after leading
  whitespace) with HTML/SVG/script/XML markup. Whitespace-only and BOM-only files are rejected.
  SVG, HTML, JavaScript, archives, executables and unknown types return 415; declared/content
  mismatches return 400; empty files return 400.
- Per-file size (`WT_UPLOAD_MAX_DOCUMENT_BYTES`, default 10 MiB; 413), per-entity count
  (`WT_UPLOAD_MAX_DOCUMENTS_PER_ENTITY`, default 10; 400) and aggregate batch size
  (`WT_UPLOAD_MAX_DOCUMENT_BATCH_BYTES`, default 100 MiB, max 256 MiB; effective cap
  `min(max_documents × max_document_bytes, batch_bytes)`) are enforced atomically. The upload
  route streams each multipart file in chunks to a private `0700` staging directory under
  `WT_UPLOADS_DIR` (files `0600`) without buffering the batch in memory, enforcing per-file and
  aggregate byte caps while streaming; the request-body cap middleware uses the same effective
  batch cap + 1 MiB overhead and rejects declared or streamed oversize POSTs with 413 before
  multipart parsing. Ownership/capacity is preflighted before the body is read, multipart
  files/fields are bounded, and all staged files are validated incrementally from disk
  (magic bytes for binaries; streaming strict UTF-8/control/markup validation for text) before
  any file is copied with `O_EXCL` into `documents/`. Staging is removed on success/failure;
  if validation, flushing/auditing/committing or file creation fails, all newly written final
  files are removed and the transaction rolls back; a pre-existing file at a colliding UUID
  path is never unlinked.
- Documents are stored under `WT_UPLOADS_DIR/documents/` with random UUID names and
  server-derived extensions; the directory is `0700` and files `0600`. Metadata lives in
  `entity_documents` (household + exactly one of `asset_id`/`loan_id`/`insurance_policy_id`
  and `content_type IN (application/pdf, image/jpeg, image/png, image/webp, text/plain)` /
  `size_bytes > 0`, all enforced by named CHECK constraints, plus unique UUID `filename`).
  Storage paths are rebuilt from the DB filename after a strict UUID regex + resolved-parent
  check, so traversal/corrupt DB values return 404 and never read or unlink outside the uploads
  directory. Uploads and entity deletions lock the parent entity row
  (`SELECT … FOR UPDATE` on PostgreSQL; `remove_policy` now locks like `remove_loan`);
  replace-import also locks household asset/loan/policy rows before deleting/collecting files
  so concurrent uploads cannot race deletion.
- Downloads/serving require authentication and return stored `Content-Type`,
  `X-Content-Type-Options: nosniff`, `Content-Disposition: attachment` with a sanitized
  original filename (non-ASCII names use RFC 5987 `filename*=utf-8''…`), and private/no-store
  caching (API middleware also enforces no-store). Stored metadata whose `content_type` is not
  on the allowlist (or `size_bytes <= 0`) is treated defensively as missing and returns 404.
  Nothing is exposed under a public URL or served inline, so active content cannot execute in
  the app origin. Original names are decoded once, reduced to a safe basename, stripped of
  path/control/quote/backslash characters and length-capped before storage.
- Endpoints: `GET/POST /api/v1/assets/{id}/documents`,
  `/loans/{id}/documents` and `/insurance-policies/{id}/documents`, plus
  `/document_id/content` download and `DELETE .../documents/{document_id}`; list returns
  metadata only (`id`, `original_name`, `content_type`, `size_bytes`, `uploaded_by`,
  `created_at`, `url`). Cookie writes use the normal CSRF/Origin checks; REST bearer tokens
  work with `wealth:read` for GET/list/download and `wealth:write` for POST/DELETE (bearer
  audit actor/token name recorded as `uploaded_by` when present). Uploads/deletes audit
  `document.uploaded`/`document.removed` with the entity type/id. Limits are exposed via
  authenticated `GET /api/v1/documents/config`.
- Delete removes the metadata row and stored file after commit (missing files or corrupt DB
  filenames still allow metadata cleanup safely). Permanently removing a loan or policy also
  removes its document rows/files; replace import deletes the household's old document
  metadata/files after the transaction commits. JSON backups include document metadata only
  (no binaries) and import skips it with `skipped.entity_documents`; CSV exports omit
  documents. Retention is explicit: files remain until deleted with the entity, a single
  document delete, or replace import. Orphan cleanup only removes unreferenced app-named UUID
  documents in `documents/`; images and unknown files are untouched. `scripts/backup.sh`
  archives the whole uploads tree (images + documents) and `scripts/restore.sh` validates,
  stages and swaps it safely; both the DB and uploads volume must be backed up together.

### Observability, logging, probes and alert hooks (issue #47)
- **Structured logging / request ids:** `WT_LOG_FORMAT` (`text` key=value or `json`) and
  `WT_LOG_LEVEL` control logging. Request IDs are owned solely by `request_context.py` (#28):
  `X-Request-ID` accepts only a single safe value of 1–128 chars `[A-Za-z0-9._:-]` (trimmed);
  missing/duplicate/unsafe values are replaced by a generated `req_<32hex>` id, one header is
  injected on every response (redirects/errors included), and one ContextVar/scope state feeds
  the error envelope (`errors.py`), access logs and structured error logs.
  `RequestObservabilityMiddleware` is a thin #47 subclass of `RequestContextMiddleware` that
  logs only `request_id`, `method`, `path` (no query string), `status` and `duration_ms` plus
  safe event metadata. Request bodies, headers, cookies, Authorization tokens, passwords,
  emails and query strings are never logged by the middleware; `AccessLogRedactionFilter`
  redacts sensitive query parameters in **all** string elements of tuple/mapping log args and
  in every rendered/preformatted message (no early-return paths), clears args safely except
  for uvicorn's redacted 5-tuple `AccessFormatter` shape, and HTTP-client INFO loggers are
  quieted because their URLs can contain tokens. Unhandled exceptions use #28's safe
  `api_error request_id=... status=500 code=internal_error path=... method=... exception=<Class> stack=...`
  logging (no exception message/body/query/headers) and pass only metadata/class + the same
  request ID to the optional error-tracking hook.
- **Health/readiness:** `/health` keeps its existing liveness semantics (200/503, pings the
  configured shared rate-limit store, `status`/`app`/`environment`); `/ready` runs DB
  `SELECT 1` and the shared-store ping **concurrently** under one overall
  `WT_READINESS_TIMEOUT_SECONDS` deadline (0.1–10) and returns structured `checks` using only
  `ok`/`unavailable` and `ready`/`not_ready`. A configured-store outage fails both probes
  503; a DB outage fails only `/ready` when the store is healthy. `/ready/` redirects 307
  and is also `no-store`. Both probe endpoints are unauthenticated by design (standard probe
  practice), return no credentials/connection strings/exception text, are forced
  `Cache-Control: no-store` with the usual security headers, and follow production HTTPS
  redirect/CSP/HSTS guardrails. **Plain-HTTP production healthchecks:** the Compose and
  Dockerfile healthchecks call loopback `http://127.0.0.1:8000/ready` with
  `X-Forwarded-Proto: https`; uvicorn honors forwarded proto headers only from
  `FORWARDED_ALLOW_IPS` (loopback/Docker bridge, never `*`), so untrusted/direct plain HTTP
  still receives 307 and public HTTPS enforcement is not weakened. Healthcheck timeouts are
  15s with a readiness+2s urllib margin (max 12s for the 10s allowed readiness max). Because
  `/ready` is unauthenticated and runs `SELECT 1` per call with no app cache/rate limit
  (to keep probe semantics accurate), restrict/rate-limit it at the reverse proxy/network if
  publicly reachable and monitor DB load. Cancelled `/ready` requests cancel and await both
  inner probe tasks (no orphaned background tasks).
- **Error tracking hook:** opt-in via `WT_ERROR_TRACKING_DSN` (Sentry-compatible) and/or
  `WT_ERROR_TRACKING_WEBHOOK_URL`; URLs are `SecretStr`/masked in settings, validated at
  startup and never logged. Plain `http://` is allowed only for explicit loopback
  development targets; HTTPS is required otherwise. Validation rejects link-local
  (`169.254.0.0/16`, `fe80::/10`), cloud-metadata/known metadata hostnames and IPs
  (`169.254.169.254`, `fd00:ec2::254`, `100.100.100.200`), **all IPv4-mapped IPv6 forms**
  (including mapped metadata/link-local/loopback), unspecified, multicast,
  reserved/site-local IP literals, legacy/obfuscated numeric IPv4 hostnames (hex
  `0xa9fea9fe`/`0x7f000001`, leading-zero octal `0177.0.0.1`, single integer `2130706433`,
  shortened `127.1`, mixed numeric labels), malformed/trailing-dot hosts, empty hosts,
  webhook userinfo/whitespace/control chars and DSN query/fragment; `@` in path/query
  (e.g. `/hooks/@team`) is allowed, userinfo is not. HTTPS private LAN targets remain
  allowed for self-hosted receivers (operator-owned egress). Events
  contain only app/environment/timestamp/request_id/method/path (query stripped)/status and
  the exception class name — never request bodies, headers, cookies, query strings,
  exception messages or tracebacks. Both configured targets share **one overall
  `WT_ERROR_TRACKING_TIMEOUT_SECONDS` deadline** (0.1–10, default 2); the hook is awaited on
  the 500 path (not background-queued) so the response can be delayed by at most that
  deadline. Failures are swallowed/logged as class only; the request still returns the
  generic 500 with security headers. Sentry endpoint construction brackets IPv6 literals
  correctly. Operators choose the destination, so treat it as trusted outbound egress and
  prefer HTTPS; a compromised config can direct safe error metadata to an attacker-chosen
  endpoint (but not bodies/secrets).
- **Operational alerts:** `WT_ALERT_WEBHOOK_URL` (masked) is opt-in with the same
  HTTPS-except-loopback/special-target validation and receives only
  `event/source/alert/summary/timestamp/app/environment` plus allowlisted `job`/`error_type`
  details (no exception text, filenames, credentials or free-form request data). Scheduler
  wrappers catch failures, never raise even if alert delivery fails, and are bounded by the
  app timeout (0.1–10). `scripts/backup.sh` and `scripts/restore.sh` source
  `scripts/alert.sh`: URL/timeout come from process env then `.env` (simple parser: optional
  `export`, quotes, unquoted inline ` # comment`, CRLF; no expansion/multiline), timeout must
  be numeric `>0` and `<=30` (invalid values warn and fall back to 5, never
  `--max-time 0`), the URL is never printed and is passed to curl via a private mode-600
  `--config` file (not process arguments), JSON fields are escaped, and missing `.env`,
  early/operational failures and HUP/INT/TERM signal paths alert best-effort while
  preserving the original exit status/cleanup (usage errors/interactive restore abort do not
  alert). Script URL validation uses strict anchored parsing (never prefix matching): exact
  loopback `localhost`/`127.0.0.1`/`[::1]` with optional port/path, `@` allowed only in
  path/query, userinfo/empty-host/malformed-port/trailing-colon-empty-port rejected,
  IPv4-mapped/metadata/link-local and legacy numeric/hex/octal/short IPv4 forms rejected;
  it prefers Python `ipaddress` (full IPv4/IPv6 literal validation) and has a strict shell
  fallback when Python is absent. Fallback parity: IPv4/hostnames, exact loopback
  (`localhost`/`127.0.0.1`/`[::1]`), userinfo/port/empty-port rules and 2048-char URL /
  253-char host / 63-char label limits match the Python branch; fallback rejects IPv6
  literals other than `[::1]` (use Python or a hostname for private/public IPv6 receivers).
  Treat the webhook URL (and `.env`) as secrets and use HTTPS.
- **Tests:** `tests/unit/test_observability.py` covers request-id validation/generation/
  context, the request-state non-dict/None middleware seam, contextvar/log filters,
  formatters, comprehensive tuple/mapping/preformatted/JSON-pipeline redaction, idempotent
  logging configuration, safe error reports (generic webhook + Sentry DSN endpoints incl.
  IPv6 bracket construction, shared overall deadline across two slow targets),
  unconfigured no-HTTP behavior, secret masking/validation and alert payload/delivery
  failures; `tests/integration/test_observability_ops.py` covers concurrent `/ready` checks
  under one deadline, DB/Redis/timeout failures, `/ready/` no-store redirect, production
  HTTPS guardrails, the exact Compose/Dockerfile healthcheck commands with
  `X-Forwarded-Proto: https` against a real production-settings uvicorn server (and plain
  HTTP 307 still enforced), real-app request-id echo + structured access log + query-secret
  absence, unhandled-error hook safety/failure tolerance and scheduler job alerts/
  never-raise; `tests/integration/test_observability_scripts.py` covers backup/restore
  alerts (pure alert library timer/JSON/URL validation including `@` path/query allowance,
  exact-loopback/no-prefix and numeric/mapped bypass rejection with Python and shell
  fallback, `.env` parsing, process-env precedence, no URL in args, missing `.env`,
  signals), smoke script external validation/readiness-field checks/URL redaction, local
  partial-`up` cleanup/KEEP/down-failure-retention and mocked local happy path asserting
  copied `alert.sh`/`backup.sh`/`restore.sh` and backup/restore commands, plus CI workflow
  pinning; `tests/unit/test_config.py` covers observability config defaults/validation/
  masking including HTTPS-except-loopback, legacy numeric/hex/octal/short IPv4 and
  IPv4-mapped/link-local/metadata/unspecified rejection and `@` path/query allowance;
  `tests/integration/test_request_id_correlation.py` asserts REST
  `error.request_id == X-Request-ID == access-log request_id` for valid/generated/invalid/
  duplicate incoming IDs across REST/OAuth/MCP/health and CSRF/rate-limit/body-limit/500 paths
  with log redaction/escaping checks. All tests use mocked transports/fake commands; no live
  Sentry/webhook/network calls are made.

### Other
- Tenant isolation: every REST query scopes by the authenticated user's `household_id` (except
  explicitly shared/metal-rate data); cross-household IDs return 404. View/asset/loan/insurance
  IDs are checked against the household.
- SQL uses SQLAlchemy parameter binding; no raw string SQL with user input (data-migration
  SQL is static).
- SPA static serving checks resolved paths stay under the built dist directory; the SPA
  fallback never shadows `/api` or `/mcp` and static manifest/SW/icon/offline files are served
  directly instead of falling back to `index.html`. Explicit admin/health/OAuth metadata routes
  are registered before the fallback and keep their `no-store` headers; sensitive SPA routes
  stay `no-store`.
- `ErrorBoundary` renders a fallback instead of blank page; backend REST errors return the
  structured envelope (with legacy `detail` for compatibility) and protocol surfaces keep
  their documented shapes, never stack traces or secrets.
- Change-password UI in Settings calls `POST /auth/password` (current password required,
  policy enforced, other sessions revoked).

### Dependency and supply-chain scanning
- **Dependabot** (`.github/dependabot.yml`) checks weekly for updates to Python
  dependencies (`uv.lock` at `/`), npm packages (`/apps/web`), Docker base images (`/`) and
  GitHub Actions (`/`), using `chore(deps)` commit prefixes. Minor/patch Python, npm and
  Actions updates are grouped; major updates and Docker base-image updates open separately.
  Actions stay pinned to release tags in the CI/publish workflows, while the security
  workflow pins them to verified commit SHAs with version comments so Dependabot can update
  them. The config is committed, but Dependabot alerts and security updates still need to be
  enabled in the repository's GitHub settings.
- **Security workflow** (`.github/workflows/security.yml`) runs on every pull request, on
  pushes to `main`, and weekly on a schedule (plus manual dispatch). It grants
  `contents: read` everywhere; the container job adds `actions: read` and
  `security-events: write` for optional SARIF upload (private repositories need
  `actions: read` so `github/codeql-action/upload-sarif` can read workflow-run metadata).
  Code Scanning ingestion is opt-in via repository variable
  `ENABLE_CODE_SCANNING == 'true'` and is currently disabled because this private
  repository does not have Code Scanning/GitHub Advanced Security enabled. The workflow
  uses no repository secrets, never pushes an image, and disables persisted checkout
  credentials (`persist-credentials: false`). Only pull-request runs cancel in-progress
  runs; weekly and `main` runs are not cancelled by pushes. Audits time out after 10
  minutes and the container scan after 30.
  - **Python:** exports locked runtime + dev dependencies from `uv.lock` with
    `uv export --frozen --all-extras --no-emit-project --no-hashes` (the local project
    package is excluded cleanly) and runs `pip-audit==2.10.1` with
    `--no-deps --disable-pip --strict`. Platform-marker dependencies are included in the
    export; `pip-audit` evaluates markers for the CI OS. Known vulnerabilities in the locked
    dependencies fail the job. The lockfile audit was clean when the workflow was added.
  - **npm:** installs from `apps/web/package-lock.json` (`npm ci`) and runs
    `npm audit --audit-level=high`. High/critical advisories fail the job; low/moderate
    findings are reported without blocking. The audit was clean when the workflow was added.
  - **Container:** builds the Docker image locally without pushing and generates an SPDX
    JSON SBOM with Syft (`anchore/sbom-action`), uploaded as the `sbom-spdx` artifact when
    generated (an SBOM generation failure fails the job). Trivy scans runtime OS packages and
    libraries (`vuln-type: os,library`) at `HIGH,CRITICAL` severity with
    `ignore-unfixed: true` and `limit-severities-for-sarif: true`; fixable
    high/critical findings fail the job. `limit-severities-for-sarif: true` is required
    because `trivy-action` otherwise unsets the severity filter for SARIF output, allowing
    lower-severity findings to affect `exit-code`; with the input enabled, both the SARIF
    report and the exit code are limited to the gated HIGH/CRITICAL range (lower-severity
    findings are not represented in SARIF). In the initial CI run on PR #4, Trivy scanned
    successfully and reported only MEDIUM/LOW findings (`pip 25.0.1` and `rsa 0.9.10` in the
    bundled `uv` binary), with no HIGH/CRITICAL findings — this is not a clean
    full-severity report. When Trivy produces SARIF (including when it exits non-zero on
    findings), it is always stored as the `trivy-sarif` workflow artifact; if Trivy fails
    before producing SARIF, no SARIF artifact is uploaded. GitHub Code Scanning ingestion is
    opt-in: the upload step runs only when repository variable
    `ENABLE_CODE_SCANNING == 'true'`. To enable it, first enable Code Scanning/GitHub
    Advanced Security (Code Security) for the repository, then create a repository variable
    at **Settings → Secrets and variables → Actions → Variables → New repository variable**
    named `ENABLE_CODE_SCANNING` with value `true`. It is currently unset/disabled, so no
    Code Scanning alerts are uploaded yet; when enabled, upload failures are tolerated only
    on fork pull requests (read-only token), while failures on `main`, scheduled runs or
    same-repository PRs surface. GitHub Actions runs on `main` at `fe9cc1c` completed
    successfully: [Security run 51946338459](https://github.com/aravindmyd/networth-tracker/actions/runs/51946338459),
    [CI run 51946338422](https://github.com/aravindmyd/networth-tracker/actions/runs/51946338422)
    and [Publish Docker image run 51946338370](https://github.com/aravindmyd/networth-tracker/actions/runs/51946338370).
    The Security run's gated Trivy step passed with zero HIGH/CRITICAL findings at the gated
    severity; the lower-severity MEDIUM/LOW findings above still exist and remain as
    documented below the gate. Code Scanning uploads remain opt-in/disabled while
    `ENABLE_CODE_SCANNING` is unset.
- **Container publishing** (`.github/workflows/publish.yml`): runs only on pushes to `main`
  and `v*` tags (no pull-request or untrusted inputs), defaults to `contents: read`, and
  grants `packages: write` only to the GHCR job using `GITHUB_TOKEN`. Runs are serialized
  per ref without cancelling in-progress publishes (`cancel-in-progress: false`) and each
  job times out after 30 minutes. The independent Docker Hub job uses repository
  credentials (`DOCKERHUB_USERNAME` as a secret or variable, plus the secret-only
  `DOCKERHUB_TOKEN`) only via step-level env on its gate, login and metadata-sync steps
  (never job-level env, literals or `if:` expressions); the gate writes `enabled=true|false`
  to `$GITHUB_OUTPUT` and a skip notice/summary when either credential is missing, and all
  later steps are guarded by `steps.gate.outputs.enabled == 'true'`. Metadata sync uses
  Python stdlib against Docker Hub's API with token validation and never logs credentials.
  Checkouts disable persisted credentials. Both metadata steps set `flavor: latest=false` with
  explicit stable-tag rules so `v*` prerelease tags cannot retag `latest` or `X.Y`. Live
  Docker Hub publishing and repository secrets are not verified in this sandbox; see
  [`DEVELOPMENT.md`](DEVELOPMENT.md#container-publishing-ghcr--docker-hub).
- **Limits:** `pip-audit` checks locked versions against public advisory data and
  `npm audit` uses the npm registry; neither proves a package is vulnerability-free. Trivy
  covers runtime image OS/library CVEs, not the Node build stage. `ignore-unfixed: true`
  suppresses unfixed findings, and only fixable HIGH/CRITICAL findings fail the job; lower
  severities are not gated. A fixable high/critical CVE will fail CI until the base image or
  dependency is updated. The initial CI run found only MEDIUM/LOW findings in the bundled
  `uv` binary (`pip 25.0.1`, `rsa 0.9.10`); the Dockerfile/base image was not changed for
  those non-gating findings. Docker/Trivy cannot be run in sandboxes without Docker, so CI
  is the source of truth for the container scan.

## 3. Configuration reference (security)

| Variable | Default | Notes |
|---|---|---|
| `WT_ENVIRONMENT` | development | `production` enables HTTPS redirect, HSTS, CSP, secure cookies and startup checks |
| `WT_FORCE_HTTPS` | unset | blank → true in production / false otherwise; explicit true/false overrides |
| `WT_SECRET_KEY` | change-me | production requires ≥32 random chars |
| `WT_SESSION_COOKIE_SECURE` | false | forced true in production |
| `WT_SESSION_COOKIE_SAMESITE` | lax | `lax`/`strict`/`none` for both auth cookies |
| `WT_SESSION_TTL_DAYS` | 14 | session lifetime |
| `WT_ALLOWED_ORIGINS` | empty | extra comma-separated origins for unsafe requests |
| `WT_AUTH_MAX_LOGIN_ATTEMPTS` | 5 | failed attempts per IP+email per window (1–10,000) |
| `WT_AUTH_LOGIN_WINDOW_SECONDS` | 300 | throttling window seconds (1–86,400) |
| `WT_PASSWORD_RESET_TTL_MIN` | 30 | reset token lifetime in minutes (1–1440) |
| `WT_PASSWORD_RESET_REQUEST_MAX_REQUESTS` | 5 | reset requests per IP+email per reset window |
| `WT_PASSWORD_RESET_CONFIRM_MAX_ATTEMPTS` | 10 | reset confirm attempts per IP per reset window |
| `WT_PASSWORD_RESET_RATE_LIMIT_WINDOW_SECONDS` | 900 | reset throttling window (seconds) |
| `WT_RATE_LIMIT_REDIS_URL` | empty | optional Redis/Redis-compatible shared rate-limit store URL (`redis://`/`rediss://`, optional DB path 0–65535, no query/fragment; credentials SecretStr/masked); blank = in-process single-worker fallback; pinged at startup and by `/health` + `/ready` |
| `WT_RATE_LIMIT_REDIS_PREFIX` | `wealthtracker:ratelimit` | key namespace prefix (`[A-Za-z0-9._:-]{1,100}`) |
| `WT_RATE_LIMIT_REDIS_TIMEOUT_SECONDS` | 2 | Redis connect/read/script/ping timeout seconds (0.1–30) |
| `WT_API_RATE_LIMIT_MAX_REQUESTS` | 600 | general `/api/v1` + `/mcp/` requests per window per pre-auth IP and per verified credential (`0` disables, max 10,000) |
| `WT_API_RATE_LIMIT_WINDOW_SECONDS` | 60 | general API/agent limiter window seconds (1–3600) |
| `WT_MCP_ENABLED` | true | false disables `/mcp` |
| `WT_MCP_AUTH_TOKEN` | empty | optional shared Bearer fallback; if set in production (MCP enabled) must be ≥32 chars; empty allows OAuth-only |
| `WT_PUBLIC_BASE_URL` | empty | required in production: explicit canonical https origin for OAuth issuer/resource metadata, token audience and password-reset email links |
| `WT_ACCESS_TOKEN_TTL_MIN` | 30 | OAuth access token lifetime in minutes (1–1440) |
| `WT_REFRESH_TOKEN_TTL_DAYS` | 30 | OAuth refresh token lifetime in days (1–3650) |
| `WT_OAUTH_MAX_BODY_BYTES` | 65536 | OAuth/consent POST body cap (413 above limit) |
| `WT_OAUTH_RATE_LIMIT_WINDOW_SECONDS` | 60 | Per-IP OAuth rate-limit window (shared store when configured) |
| `WT_OAUTH_REGISTER_MAX_REQUESTS` | 60 | Registration requests per IP/window |
| `WT_OAUTH_TOKEN_MAX_REQUESTS` | 300 | Token/revocation requests per IP/window |
| `WT_OAUTH_CONSENT_MAX_REQUESTS` | 60 | Consent decisions per IP/window |
| `WT_UPLOADS_DIR` | data/uploads (`/data/uploads` in Compose) | image and document storage directory (images at root, documents under `documents/`; not web-served; back up separately) |
| `WT_UPLOAD_MAX_IMAGES_PER_ASSET` | 5 | max images per asset (1–50) |
| `WT_UPLOAD_MAX_IMAGE_BYTES` | 5242880 | max bytes per uploaded image (JPEG/PNG/WebP only) |
| `WT_UPLOAD_MAX_DOCUMENTS_PER_ENTITY` | 10 | max documents per asset/loan/insurance policy (1–100) |
| `WT_UPLOAD_MAX_DOCUMENT_BYTES` | 10485760 | max bytes per document (1 KiB–100 MiB; PDF/JPEG/PNG/WebP/UTF-8 text only) |
| `WT_UPLOAD_MAX_DOCUMENT_BATCH_BYTES` | 104857600 | max aggregate document batch bytes (1 KiB–256 MiB; effective body cap adds 1 MiB) |
| `WT_FULL_BACKUP_MAX_BYTES` | 536870912 | max portable full household backup ZIP bytes for download/upload (1 KiB–4 GiB; restore body cap adds 1 MiB multipart overhead) |
| `WT_FULL_BACKUP_MAX_UNCOMPRESSED_BYTES` | 1073741824 | max total uncompressed bytes in a full backup ZIP (1 KiB–8 GiB) |
| `WT_FULL_BACKUP_MAX_FILES` | 10000 | max ZIP entries in a full backup (2–100000) |
| `WT_FULL_BACKUP_MAX_COMPRESSION_RATIO` | 100 | max per-entry/archive uncompressed:compressed ratio (1–1000; zip-bomb guard); server-created archives use `ZIP_STORED` (ratio 1) so low ratios still round-trip |
| `WT_IMPORT_MAX_BYTES` | 10485760 | also caps full-backup `backup.json` metadata before in-memory parsing (413 over limit); manifest capped by `min(64 KiB + 1 KiB × WT_FULL_BACKUP_MAX_FILES, archive/uncompressed limits)` |
| `WT_AUTO_CREATE_TABLES` | true | production must be false |

### Full household backup/restore security

Portable full backups (`GET /api/v1/backup/full`, `GET /api/v1/backup/full/config`,
`GET /api/v1/backup/full/status`, `POST /api/v1/restore/full`) are a sensitive,
**per-household** owner operation:

- **Auth:** cookie session + CSRF/Origin only; any `Authorization` header is rejected (401
  `"Session authentication required"`), so scoped REST agent tokens and Bearer tokens cannot
  download/restore. Download, config, status and restore require `user.role == "owner"` (403
  otherwise). The existing JSON export/import endpoints stay cookie-only and unchanged.
- **Same-origin framing only on the download path:** `/api/v1/backup/full` sends
  `X-Frame-Options: SAMEORIGIN` and production CSP `frame-ancestors 'self'` on every response
  (success or error, any method) so the UI hidden same-origin iframe can display/read error
  bodies; sibling `/config` and `/status`, `/restore/full`, and all other routes keep
  `DENY`/`frame-ancestors 'none'`.
- **Pre-body auth/owner/rate-limit gate:** `POST /restore/full` declares no FastAPI `File`/
  `Form` parameters, so Starlette does not parse/spool multipart before auth. Auth, owner and
  the restore limiter run before any body read; rate-limit attempts are consumed pre-parse so
  password guessing is blocked without reading bodies. Only then is
  `request.form(max_files=1, max_fields=3)` called manually; uploads are closed in `finally`,
  non-multipart content types are rejected without reading the body, parser-level multipart
  failures (malformed body/more than one file/more than three fields) return sanitized 400,
  and semantic field validation errors (duplicate/unknown/missing/wrong-type/overlong fields)
  return sanitized 422 without echoing passwords. The body-limit middleware still caps
  declared/streamed sizes (declared over-limit returns 413 without reading). The route
  documents its required multipart fields (`file` binary, `confirmation`, `password`) and
  400/401/403/413/415/422/429 responses via `openapi_extra` without reintroducing FastAPI
  pre-parsed body parameters. Anonymous, non-owner and rate-limited requests are verified by
  ASGI receive-call tests never to consume the body.
- **Destructive restore confirmation and re-auth:** replace-only; requires typed `REPLACE`
  exactly and the current account password verified with Argon2id (`verify_password`). Failed
  attempts are throttled by the shared/in-memory limiter keyed by normalized client IP +
  account email using `WT_AUTH_MAX_LOGIN_ATTEMPTS` / `WT_AUTH_LOGIN_WINDOW_SECONDS` (429 +
  `Retry-After`), with successful restore resetting the key best-effort. Validation errors are
  sanitized and never echo password/form values; failure audits use a fresh session with a
  generic summary.
- **Data minimization/isolation:** archive contains `manifest.json`, `backup.json` (existing
  export payload; attachment metadata only inside JSON) and only the authenticated
  household's referenced image/document binaries. Credentials, password hashes, sessions,
  agent/OAuth tokens, other households' ledgers/files and global metal rates are never
  included or modified. Audit events `household.full_backup_downloaded`,
  `household.full_restore_completed` and best-effort `household.full_restore_failed` (fresh
  session after rollback) contain no raw bytes, tokens, passwords or exception payloads.
  Orphan live upload files are reported only as a global count (config/status/manifest
  warning/header), never by path or content, and are omitted from archives; the uploads base
  is resolved like upload services so a symlinked `WT_UPLOADS_DIR` still scans correctly
  without exposing resolved paths.
- **Streaming/limits/zip safety:** archive creation streams to a private temporary ZIP with
  bounded chunks and cleans it up after download; restore upload is copied in chunks to a
  private temp file and capped by middleware + exact archive byte check. Before any live DB or
  uploads mutation the entire archive is validated/staged: **EOCD/Zip64 metadata and the
  central-directory bytes (`cd_offset..cd_offset+cd_size`) are stream-scanned before
  `ZipFile`/`infolist()`** so oversized/lying declared counts and central directories are
  rejected without materializing millions of `ZipInfo` objects. The scan validates each
  central-directory header signature/lengths/bounds, counts actual records, rejects actual
  records exceeding the EOCD-declared count or configured `WT_FULL_BACKUP_MAX_FILES`, and
  rejects malformed/truncated/trailing bytes; central directory size is capped at
  `64 KiB + 2048 bytes × entries`; literal EOCD `0xFFFF` = 65,535 entries without a Zip64
  locator is accepted and checked against configured limits (valid Zip64 archives are also
  scanned/accepted). Corrupt/encrypted/unsupported compression rejected; zip-slip traversal,
  absolute/drive/backslash/control/dot/reserved paths, duplicate entries, directory/symlink/
  device entries rejected (offending paths named in errors); entry count, total uncompressed
  bytes (declared + actual), archive bytes and per-entry/archive compression ratio enforced
  (zip-bomb guard) with 413;
  manifest bytes capped by the derived file-count limit and `backup.json` metadata capped by
  `WT_IMPORT_MAX_BYTES` before in-memory parsing; iterative JSON nesting pre-scan (max 64)
  plus `RecursionError` handling prevents deep-JSON 500/stack crashes, and the **same max-64
  nesting rule is enforced on stored ledger JSON at build/preflight** (clear failure before
  archive creation) so server-generated archives always restore; manifest/format/version,
  entry set, sizes and SHA-256 checksums verified; missing/extra/duplicate media mappings
  rejected; media content and sizes validated with the existing image/document validators
  (magic bytes, MIME match, allowlists, size caps, safe plain text) on both build and restore
  before writes.
- **Atomic restore/rollback and conservative commit ambiguity:** validated files are installed
  under new random UUID filenames with `O_EXCL`/`0600` before the DB transaction starts (so
  copies do not hold a transaction), while DB rows/flushes/commit run in one transaction.
  Pre-commit validation/file-install failures roll back the DB, remove only newly installed
  files, and leave existing household rows/old files and other households' files intact; old
  files are removed only after a confirmed commit. **Any `commit()` exception** — including
  real DBAPI commit failures that may occur after the server processed COMMIT (where
  SQLAlchemy may still report an active transaction), lost acknowledgements, connection
  errors, rollback failures, and probe errors — is treated as ambiguous; session transaction
  state is never used as proof of rollback. A fresh DB session is probed up to 4 times with
  a short bounded wait: a positive committed observation keeps new files and treats the
  restore as successful; if the probe never positively confirms committed (including no-row
  probe results), newly installed files are **preserved for reconciliation**, the request
  returns a clear 400, and the failed audit summary says the outcome is unconfirmed/manual
  verification is needed (not "no changes were saved"), so committed rows never point to
  deleted files. Normal non-full JSON imports whose commit raises return a generic 400
  `Import completion could not be confirmed; verify data before retrying` without
  full-backup/file/reconciliation wording. Cancellation/`BaseException` during spooling/
  install/commit cleans temporary/staging and uncommitted files, preserving an already-
  committed result; temp upload/staging files/directories are cleaned in all paths.
- **No open DB transaction during offload / worker threads/concurrency:** auth and metadata
  read transactions are ended (rollback after capturing user id/household/actor/email/password
  hash primitives; no post-rollback ORM lazy loads) before body spooling or offloaded ZIP/
  validation/staging/media-install work; fresh DB transactions start only for the later
  restore/audit work after staging/installed files, and media files are never installed inside
  a transaction. ZIP pre-scan/extraction, media validation/content checks, hashing/ZIP
  writing, orphan directory scanning and media installation/cleanup run via
  `anyio.to_thread.run_sync`; those worker functions never receive or touch the async DB
  session. Async DB work remains on the event loop. Concurrent operations contend for the
  bounded worker thread pool and disk/CPU, and SQLite/Postgres write serialization still
  applies; large archives are CPU/IO intensive but do not block the event loop or hold DB
  transactions during copies.
- **Scope distinction:** `scripts/backup.sh` / `restore.sh` remain host-level admin backups
  (whole DB + uploads volume, all households, credentials, global settings). The UI full
  backup is per-household and excludes those global/secret scopes.

## 4. Production checklist

The fastest secure path is the bundled Compose stack (`./install.sh`, or
`./scripts/bootstrap.sh` then `docker compose -f docker-compose.yml -f docker-compose.build.yml up -d --build`; details in [`DEPLOYMENT.md`](DEPLOYMENT.md)):

1. Put the app behind HTTPS: Caddy is included in `docker-compose.yml` (automatic Let's Encrypt for
   a public `WT_DOMAIN`, internal CA for `localhost`/IPs or LAN hostnames with `WT_TLS_INTERNAL=1`), or use your
   own TLS reverse proxy with `X-Forwarded-Proto`, trusted proxy headers and loopback-only app
   port.
2. Use production mode with a random 32+ character `WT_SECRET_KEY`, `WT_AUTO_CREATE_TABLES=false`,
   `WT_FORCE_HTTPS=true` (default in prod), and a real `WT_DATABASE_URL`. `install.sh`,
   `scripts/bootstrap.sh` and `docker-compose.yml` do this for you. Verify `.env` permissions (`600`) and never commit it.
   For multi-worker deployments configure `WT_RATE_LIMIT_REDIS_URL` (Compose does this with its
   private Redis service); a configured-but-unavailable store fails closed with HTTP 503.
3. Choose MCP: OAuth 2.1 with PKCE, scopes and consent is built for per-user agents; keep the
   generated random `WT_MCP_AUTH_TOKEN` (≥32 chars) for legacy trusted clients, or set
   `WT_MCP_ENABLED=false` to disable MCP entirely. Set `WT_PUBLIC_BASE_URL` if the public
   origin differs from the request Host. Review dynamic client registration exposure before
   opening `/mcp/` to untrusted networks.
4. Run migrations automatically via the container entrypoint (`WT_RUN_MIGRATIONS=true` in
   Compose) or `wealth-tracker migrate` / `just migrate`; schedule `scripts/backup.sh`
   (gzipped `pg_dump` **plus the `/data/uploads` uploads archive (images + documents)** with retention) and copy both
   backup sets off-host.
5. Set email provider keys (`WT_EMAIL_API_KEY`) if reminder digests or self-service password
   reset emails are needed (blank key skips email while in-app notifications and password-reset
   requests still work without sending); keep `WT_EMAIL_API_KEY` out of logs/repos. Do not
   deploy local `.env.example` defaults.
6. Use strong unique household passwords (12+ chars); change any existing short password via
   Settings → Change password.
7. Keep host OS/Docker/Postgres updated, rebuild after upgrades, and review the deployment
   security checklist in [`DEPLOYMENT.md`](DEPLOYMENT.md#security-checklist-for-self-hosting).

## 5. Tests

`tests/unit/test_rate_limit.py` and `tests/integration/test_rate_limit_shared.py` cover the
shared rate-limit store and limiters with `fakeredis[lua]` and a faked Redis server clock
(no live Redis): sliding-window limits/remaining/reset/retry-after, Redis `TIME` ignoring
skewed worker clocks, TTL, hashed key/namespace isolation, multi-instance concurrent
atomicity (exactly the allowed count across 40 parallel hits on two Redis clients),
in-memory per-key/global timestamp and LRU bounds, auth/password-reset/OAuth
register/token/consent/revoke/general-API/MCP limits shared across worker store instances,
successful login/reset-confirm key resets across workers, arbitrary Authorization headers
unable to bypass the pre-auth IP bucket or create keys, verified-only per-token buckets,
IPv4/IPv6 normalization/isolation, `max=0` disabling, dedicated-path pre-auth coverage,
best-effort post-success reset failure, startup/store initialization, health 503 on shared
store loss, config URL/prefix/bounds validation and SecretStr masking, and fail-closed 503
responses without credential/email leakage in bodies or logs.
`tests/integration/test_full_backup_api.py` (35 tests) covers full ZIP download/restore
round trips (images/documents recreated with metadata including `uploaded_by`/`created_at`/
size/order, old household files removed, other households/files untouched, global metal
rates/auth/agent tokens unchanged, secrets/other households/global rates absent from
archives, download not mutating ledger/uploads, owner role + cookie-only/Bearer rejection +
CSRF + missing sanitized 422, exact `REPLACE` confirmation, current-password verification and
failed-attempt rate limiting with safe failure audits, ASGI receive-counter proof that
anonymous/member/rate-limited/non-multipart bodies are never read, corrupt/unsafe ZIP entries
with offending extra paths, EOCD/Zip64 entry-count and central-directory pre-scan tricks,
central-directory stream scan rejecting actual records beyond declared count (including with
a high configured max) and malformed/truncated/trailing CD bytes before any `ZipFile`
construction, valid Zip64 acceptance, literal 65,535-entry legacy EOCD acceptance without
Zip64 and configured file-count rejection, `WT_IMPORT_MAX_BYTES` metadata cap on
build/restore, manifest cap/schema 422/deeply nested JSON recursion guards, deep stored-ledger
build/preflight max-depth rejection plus normal round trip, configured archive/uncompressed/
file-count/compression-ratio limits and middleware 413, low compression ratio `1` round trip
with stored entries, missing/unreadable/same-size invalid-content stored media build failures
with clear status/errors, orphan upload counts/warnings without path/content leaks including
symlinked uploads base, real-app same-origin frame headers on success/401/413/500 with DENY on
other routes, delayed commit-probe visibility success, DBAPI `do_commit` post-commit failure
with false probes preserving files for committed rows and "outcome unconfirmed; manual
verification" failed audit summary, false-negative probe after a persisted commit preserving
files, commit-failure and rollback-failure preserve-for-reconciliation semantics, unverifiable
commit preservation, cancellation during spool/install/commit temp/staging/file cleanup,
worker-thread offload and no-open-request-transaction assertions during build/validation/
preflight/install, OpenAPI multipart schema/error responses, pre-commit file-install failure
cleanup, and config bounds).
`tests/integration/test_error_envelope.py` covers the structured REST error envelope for
400 domain vs bad_request, 401, 403 CSRF/Origin/agent scope, 404, 409, 413 body-limit and
upload/FullBackupError, 415, 422 validation details/sanitization (no secret echo), 429
`Retry-After`, 405 `Allow` preservation, 502 `bad_gateway`, 503 fail-closed rate-limit
outage, `/health` 503 health shape, 500/502/503 HTTPException and DomainError generic
no-secret responses + secret-free server-side logging, request-ID generation/propagation/
sanitization/duplicates, path-aware protocol shapes and no-leak checks for OAuth 404/405/500,
MCP pre-auth 429/503, `/api/v1/oauth/consent` pre-auth 401/403/CSRF/429/503 vs validation/
route-limiter/body-cap/404/500 shapes, path-injection-safe logging for exception, CSRF,
rate-limit and body-limit logs, legacy `detail` compatibility, and OpenAPI REST operations
referencing typed `ErrorEnvelopeOut`/`ErrorInfoOut`/`ValidationIssueOut` schemas (24 tests).
`tests/integration/test_security.py` covers: password policy validation, SecretStr masking,
register/login/change-password policy and compatibility for existing short passwords, cookie
flags (`HttpOnly`, `SameSite=Lax`, Secure option, non-HttpOnly CSRF), login rate limiting (429 +
Retry-After, clear on success), CSRF token + Origin rejection (evil origin, same-origin, dev Vite
origin, cross-site login), security headers/no-store/HSTS/CSP, HTTPS redirect in middleware,
production configuration guardrails (OAuth-only and explicit https public base), production
`/api/v1/backup/full` framing/CSP exception (`SAMEORIGIN` + `frame-ancestors 'self'` on
success/400/413/custom-CSP/500 responses while every other path stays `DENY` +
`frame-ancestors 'none'`), MCP bearer-token gate (401 challenges, non-ASCII header handling,
production OAuth-only 401, actual `/mcp/` endpoint and `/mcp` redirect), and password change
policy.
`tests/integration/test_oauth_mcp.py` covers OAuth metadata, dynamic client registration and
redirect validation, authorization login/consent/deny, logged-out authorize -> login -> consent
flow, duplicate parameter rejection, validated consent field submission, PKCE
valid/invalid/expired/reused codes (replay revokes family), token hashing and TTLs, refresh
rotation/reuse/scope narrowing/expiry and previous-access revocation, access expiry,
revocation and token management (including RFC 7009 client_id nuance), OAuth rate limits and
body caps, opportunistic expired code/token cleanup, `WWW-Authenticate` challenges,
scope-filtered `tools/list` and per-call 403 denials, unknown-tool fail-closed scope,
fail-closed default auth context, OAuth household binding and cross-household
asset/loan/resource denial, resource scope checks for read/write/other-household tokens,
static-token fallback with non-ASCII header handling, agent audit actor/source, and
`WT_MCP_ENABLED=false`. `tests/integration/test_oauth_migration.py` verifies fresh upgrade,
downgrade/re-upgrade, upgrading existing data, FK/nullability/unique-index metadata and model
DDL compilation for SQLite and PostgreSQL (live PostgreSQL execution remains pending).
`tests/integration/test_password_reset.py` covers reset request enumeration safety
(known/unknown/inactive identical generic response), hashed-only token storage (no plaintext
token/email in audit/logs; audit actor is empty), pending audit committed before background
delivery and status updated after mocked sent/failed/raised delivery, no token creation plus
honest skipped audits for unconfigured email and `no_public_base_url`, loopback dev fallback,
configured `WT_PUBLIC_BASE_URL` reset-link construction ignoring a spoofed Host, stale-token
cleanup, 422 responses never echoing passwords/tokens, `/reset-password` no-referrer header,
token expiry/invalid/reuse rejection, password policy/strength and schema limits, single-use
confirmation revoking all sessions, other reset tokens, OAuth/MCP access+refresh tokens and
pending authorization codes (refresh endpoint rejects; access validation returns None),
change-password OAuth revocation, legacy short-password login until reset, request/confirm
rate limits (429 + `Retry-After`), and CSRF-exempt/Origin-checked reset endpoints.
`tests/unit/test_password_reset_service.py` covers reset URL validation (including
loopback-only/malformed-host rejection), email content, mocked Resend payload/headers/log
hygiene, unconfigured skip and `SecretStr` masking;
`tests/integration/test_password_reset_migration.py` verifies migration `9f4c2a7b1e5d` fresh
upgrade/downgrade/re-upgrade, existing-data preservation, unique hash index/foreign keys and
PostgreSQL/SQLite model DDL compilation (live PostgreSQL execution remains pending).
`apps/web/tests/navigation.test.mjs` tests `next` open-redirect hardening (including reset
routes), reset-token query stripping and backend-path detection; packaging/CLI tests cover the
example env file and migration CLI.

`tests/integration/test_agent_tokens.py` covers REST agent-token create/list/revoke, one-time
plaintext response and SHA-256-only storage (plaintext absent from DB/list/audit), scope
trimming/dedupe/validation and least-privilege default, 403 CSRF protection for cookie
management, bearer authentication with read/write scope enforcement, CSRF-exempt bearer calls
(including with a session cookie present), 401 invalid/revoked/fallback rejection, malformed
(missing/duplicate/wrong-scheme/whitespace) and non-ASCII/oversized/wrong-prefix Authorization
handling, `last_used_at` unchanged on 401/403 and updated on successful read/write, household
isolation/cross-household 404, bearer rejection across cookie-only endpoint families (auth,
sessions, OAuth consent/token management, agent-token management, import/export), and
`source=agent` audit attribution. `test_oauth_mcp.py` covers OAuth listing fields including
seeded revoked/expired flags, revoke-all-for-client with pending authorization-code
invalidation and cross-user/household isolation. `apps/web/tests/navigation.test.mjs` tests `next` open-redirect hardening
and backend-path detection; packaging/CLI tests cover the example env file and migration CLI.

## 6. Still pending (security-focused auth milestones)

- The static `WT_MCP_AUTH_TOKEN` fallback remains a shared compatibility token across legacy
  callers; prefer per-user OAuth 2.1 grants (Settings → Agent access shows/revokes them) or
  household-bound REST agent tokens for `/api/v1`.
- Multi-user household invites and owner/member role enforcement are built (see “Household
  invites, roles and member administration” above); TOTP 2FA remains pending.
- Forced rotation for legacy weak passwords (users are guided to change them; self-service
  password reset is built and uses the configured email provider).
- TOTP 2FA and recovery codes.
- Session-management UI in Settings is built alongside Agent access (keep both covered by
  smoke checks when changing auth UI).
- Per-account lockout notification (the shared rate-limit store and configurable general
  API/agent limits are built; per-account notification remains a follow-up).
- Monitoring/error tracking hooks (structured request-id logs, `/ready` DB/store probe,
  opt-in error tracking + alert webhook, `scripts/smoke_compose.sh`/CI Compose smoke) are
  built and documented in [`OPERATIONS.md`](OPERATIONS.md); an operator-owned receiver,
  external monitoring, off-host backup copy/rotation/verification and any staging/public
  deployment target remain operational responsibilities. Automated browser E2E in CI is
  built (Playwright suite in `.github/workflows/ci.yml` `e2e` job; temporary SQLite, no live
  network/email) — keep it passing when changing auth UI/CSRF/cookie behavior.
- Enable Dependabot alerts/security updates and optional Code Scanning/GitHub Advanced
  Security in repository settings (config/workflow are committed; Code Scanning ingestion
  remains disabled until enabled and `ENABLE_CODE_SCANNING=true` is set).
- Password hashes remain the only credential store; there is no MFA yet. Database backups
  (`scripts/backup.sh`) exist but are manual/scheduled by the operator and contain sensitive
  financial data — store them encrypted and off-host, and protect `.env` secrets separately.
