# Security

This document records the security model, the hardening implemented so far, how to deploy
securely, and what is still pending (invites, password reset, 2FA, agent-access management UI).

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
- **Request models mask secrets.** `RegisterRequest`, `LoginRequest` and `PasswordChange` use
  Pydantic `SecretStr`, so `repr`/`model_dump` never print the password; no code logs request
  bodies (uvicorn access logs contain method/path/status only). Passwords are never written to
  the audit/activity log or responses.
- **Limits:** password fields cap at 128 characters to avoid hashing-cost abuse; email caps at
  254; names at 120.
- Local `just dev` is HTTP on localhost; do not expose it on an untrusted network without TLS.

## 2. Implemented controls

### Password storage and policy
- Argon2id via `argon2-cffi`, explicit parameters: time_cost=3, memory_cost=65536 (64 MiB),
  parallelism=4, hash_len=32, salt_len=16 (`auth/passwords.py`).
- New registrations and password changes require: 12–128 characters, no leading/trailing
  whitespace, at least 5 distinct characters, not in a small common-password list, and not
  containing the user's name or email local part (4+ chars). Pydantic enforces length limits
  (422); policy failures return 400 with a user-facing message.
- **Existing accounts with older shorter passwords can still sign in** (login has only a
  1–128 length check); new policy applies to new registrations and password changes.
- Hashes are transparently re-hashed with current parameters on successful login when
  `needs_rehash` is true.
- Unknown-user login verifies against a dummy Argon2id hash so failed-login timing does not
  reveal whether an email exists; wrong password/inactive/unknown all return the same generic
  401 `"Invalid email or password"`.

### Login throttling
- Sliding-window limiter (`auth/rate_limit.py`, in-process, thread-safe) keyed by client IP +
  lowercased email: after `WT_AUTH_MAX_LOGIN_ATTEMPTS` (default 5) failed logins within
  `WT_AUTH_LOGIN_WINDOW_SECONDS` (default 300), further attempts get HTTP 429 with
  `Retry-After` — even with the correct password until the window clears. Successful login
  clears the key. Bound to 10k keys to limit memory abuse.
- Single-process only; use a shared store (Redis/DB) if running multiple workers.
- Unknown-user attempts consume the same limit (no enumeration advantage).

### Sessions and cookies
- Opaque 256-bit random session token (`secrets.token_urlsafe(32)`), only SHA-256 hash stored
  in `user_sessions`; CSRF token 256-bit random stored with the session.
- `wt_session` cookie: `HttpOnly`, `SameSite=Lax`, `Path=/`, `Secure` in production (forced by
  `cookies_secure` when `WT_ENVIRONMENT=production` or `WT_SESSION_COOKIE_SECURE=true`), TTL
  `WT_SESSION_TTL_DAYS` (14). `wt_csrf` is readable by JS for the double-submit header.
- Logout revokes the server-side session and clears both cookies with matching attributes.
- Changing password revokes all other active sessions and keeps the current device signed in.
- Sessions expire server-side; revoked/expired sessions → 401. `/auth/me` returns CSRF token;
  `/auth/sessions` lists and revokes sessions; `DELETE /auth/sessions/{id}` is ownership-checked.
- First-run registration closes after the first user (409 thereafter).

### CSRF and cross-origin protection
- Unsafe `/api/v1/*` requests with a session cookie require `X-CSRF-Token` to equal the
  `wt_csrf` cookie using `hmac.compare_digest` (login/register are token-exempt but still
  Origin-checked).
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
- All responses: `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`,
  `Referrer-Policy: strict-origin-when-cross-origin`, `Permissions-Policy` (camera/mic/geo/payment
  disabled), `Cross-Origin-Opener-Policy: same-origin`, `X-Robots-Tag: noindex, nofollow`.
- In production, a strict `Content-Security-Policy` is sent: `default-src 'self'; script-src
  'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src 'self'
  https://fonts.gstatic.com; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none';
  base-uri 'self'; form-action 'self'; object-src 'none'`. (In development the CSP is omitted
  so Vite HMR works.)
- `/api/*`, `/mcp*` and HTML responses get `Cache-Control: no-store` so authenticated data and
  the app shell are not cached by browsers/proxies.

### Production configuration guardrails
At startup, `WT_ENVIRONMENT=production` fails closed unless:
- `WT_SECRET_KEY` is set to a non-default value of at least 32 characters;
- `WT_AUTO_CREATE_TABLES=false` (apply migrations with `just migrate`; the Compose entrypoint
  runs `wealth-tracker migrate` on startup);
- `WT_PUBLIC_BASE_URL` is set to the canonical public https origin (required so OAuth
  metadata and token audience cannot be Host-header poisoned);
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
  rate limited per client IP (`WT_OAUTH_*_MAX_REQUESTS` / window, 429 + `Retry-After`,
  in-process single-worker limiter) and capped by `WT_OAUTH_MAX_BODY_BYTES` (413).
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
  `DELETE /api/v1/oauth/tokens/{id}` revokes a family (ownership checked, CSRF protected).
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
  rate limit/WAF if publicly exposed. The in-process OAuth limiter assumes a single worker.

### Other
- Tenant isolation: every REST query scopes by the authenticated user's `household_id` (except
  explicitly shared/metal-rate data); cross-household IDs return 404. View/asset/loan/insurance
  IDs are checked against the household.
- SQL uses SQLAlchemy parameter binding; no raw string SQL with user input (data-migration
  SQL is static).
- SPA static serving checks resolved paths stay under the built dist directory.
- `ErrorBoundary` renders a fallback instead of blank page; backend errors return `detail`
  without stack traces.
- Change-password UI in Settings calls `POST /auth/password` (current password required,
  policy enforced, other sessions revoked).

### Dependency and supply-chain scanning
- **Dependabot** (`.github/dependabot.yml`) checks weekly for updates to Python
  dependencies (`uv.lock` at `/`), npm packages (`/apps/web`), Docker base images (`/`) and
  GitHub Actions (`/`), using `chore(deps)` commit prefixes. Minor/patch Python, npm and
  Actions updates are grouped; major updates and Docker base-image updates open separately.
  Actions stay pinned to release tags in the CI/publish workflows, while the security
  workflow pins them to verified commit SHAs with version comments so Dependabot can update
  them.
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
    same-repository PRs surface. In the second CI run (run 51913216974) the gated Trivy step
    passed with zero HIGH/CRITICAL findings and produced an empty 552-byte SARIF; the
    lower-severity MEDIUM/LOW findings above still exist and are not included in that gated
    SARIF. The first fully green security workflow run is pending this opt-in gate change.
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
| `WT_AUTH_MAX_LOGIN_ATTEMPTS` | 5 | failed attempts per IP+email per window |
| `WT_AUTH_LOGIN_WINDOW_SECONDS` | 300 | throttling window |
| `WT_MCP_ENABLED` | true | false disables `/mcp` |
| `WT_MCP_AUTH_TOKEN` | empty | optional shared Bearer fallback; if set in production (MCP enabled) must be ≥32 chars; empty allows OAuth-only |
| `WT_PUBLIC_BASE_URL` | empty | required in production: explicit canonical https origin for OAuth issuer/resource metadata and token audience |
| `WT_ACCESS_TOKEN_TTL_MIN` | 30 | OAuth access token lifetime in minutes (1–1440) |
| `WT_REFRESH_TOKEN_TTL_DAYS` | 30 | OAuth refresh token lifetime in days (1–3650) |
| `WT_OAUTH_MAX_BODY_BYTES` | 65536 | OAuth/consent POST body cap (413 above limit) |
| `WT_OAUTH_RATE_LIMIT_WINDOW_SECONDS` | 60 | Per-IP OAuth rate-limit window (in-process) |
| `WT_OAUTH_REGISTER_MAX_REQUESTS` | 60 | Registration requests per IP/window |
| `WT_OAUTH_TOKEN_MAX_REQUESTS` | 300 | Token/revocation requests per IP/window |
| `WT_OAUTH_CONSENT_MAX_REQUESTS` | 60 | Consent decisions per IP/window |
| `WT_AUTO_CREATE_TABLES` | true | production must be false |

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
3. Choose MCP: OAuth 2.1 with PKCE, scopes and consent is built for per-user agents; keep the
   generated random `WT_MCP_AUTH_TOKEN` (≥32 chars) for legacy trusted clients, or set
   `WT_MCP_ENABLED=false` to disable MCP entirely. Set `WT_PUBLIC_BASE_URL` if the public
   origin differs from the request Host. Review dynamic client registration exposure before
   opening `/mcp/` to untrusted networks.
4. Run migrations automatically via the container entrypoint (`WT_RUN_MIGRATIONS=true` in
   Compose) or `wealth-tracker migrate` / `just migrate`; schedule `scripts/backup.sh`
   (gzipped `pg_dump` with retention) and copy backups off-host.
5. Set email provider keys if reminders are enabled (blank key skips email while in-app
   notifications still work); keep `WT_EMAIL_API_KEY` out of logs/repos; password reset remains
   planned. Do not deploy
   local `.env.example` defaults.
6. Use strong unique household passwords (12+ chars); change any existing short password via
   Settings → Change password.
7. Keep host OS/Docker/Postgres updated, rebuild after upgrades, and review the deployment
   security checklist in [`DEPLOYMENT.md`](DEPLOYMENT.md#security-checklist-for-self-hosting).

## 5. Tests

`tests/integration/test_security.py` covers: password policy validation, SecretStr masking,
register/login/change-password policy and compatibility for existing short passwords, cookie
flags (`HttpOnly`, `SameSite=Lax`, Secure option, non-HttpOnly CSRF), login rate limiting (429 +
Retry-After, clear on success), CSRF token + Origin rejection (evil origin, same-origin, dev Vite
origin, cross-site login), security headers/no-store/HSTS/CSP, HTTPS redirect in middleware,
production configuration guardrails (OAuth-only and explicit https public base), MCP
bearer-token gate (401 challenges, non-ASCII header handling, production OAuth-only 401,
actual `/mcp/` endpoint and `/mcp` redirect), and password change policy.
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
`apps/web/tests/navigation.test.mjs` tests `next` open-redirect hardening and backend-path
detection; packaging/CLI tests cover the example env file and migration CLI.

## 6. Still pending (security-focused auth milestones)

- Agent-access management UI (Batch 2; OAuth 2.1 flow, consent UI, token list/revoke API and
  MCP household-bound scopes are built) and optional REST PAT (`agent_tokens`) issuance.
  The static `WT_MCP_AUTH_TOKEN` fallback remains shared across legacy callers.
- User invites / separate logins for family members; role enforcement beyond `owner`.
- Password reset / forgot-password flow (requires email) and forced rotation for legacy weak
  passwords.
- TOTP 2FA and recovery codes.
- Session-management UI in Settings (API already lists/revokes sessions; UI still pending).
- Shared rate-limit store for multi-worker deployments; per-account lockout/notification.
- Automated browser E2E in CI, monitoring/error tracking (including production monitoring
  notes), and automated off-host backup rotation/verification.
- Password hashes remain the only credential store; there is no MFA yet. Database backups
  (`scripts/backup.sh`) exist but are manual/scheduled by the operator and contain sensitive
  financial data — store them encrypted and off-host, and protect `.env` secrets separately.
