# Security

This document records the security model, the hardening implemented so far, how to deploy
securely, and what is still pending (OAuth 2.1 for MCP, invites, password reset, 2FA).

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
- `WT_MCP_AUTH_TOKEN` is at least 32 characters if MCP is enabled, or `WT_MCP_ENABLED=false`.
Secure cookies are forced on in production regardless of `WT_SESSION_COOKIE_SECURE`.

### MCP endpoint (interim gate)
OAuth 2.1 is still pending. Until then:
- The endpoint is mounted at `/mcp/`; a request to `/mcp` is redirected (307) to `/mcp/` so
  clients that omit the trailing slash work.
- If `WT_MCP_AUTH_TOKEN` is set, every `/mcp/...` request must send
  `Authorization: Bearer <token>` (constant-time compare). Missing/wrong token → 401 with
  `WWW-Authenticate: Bearer`.
- If empty: development allows local unauthenticated MCP use; production fails closed (startup
  error; requests return 503 if reached).
- `WT_MCP_ENABLED=false` disables the endpoint (404).
- `install.sh` and `scripts/bootstrap.sh` generate a random 64-hex-character token for Docker Compose; store
  it only in `.env` and trusted client configuration.
- MCP tools currently take `household_id` arguments and assume a single-household deployment;
  OAuth tokens and tenant binding are part of the pending OAuth milestone. Do not expose MCP
  to untrusted networks until OAuth 2.1 is implemented.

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
| `WT_MCP_AUTH_TOKEN` | empty | interim Bearer token; required ≥32 chars in production if MCP enabled |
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
3. Choose MCP: keep the generated random `WT_MCP_AUTH_TOKEN` (≥32 chars) for trusted agents
   only, or set `WT_MCP_ENABLED=false` until OAuth 2.1 is ready. Do not expose `/mcp/` to the
   internet.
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
production configuration guardrails, MCP bearer-token gate (401/404/503/200 wrapper + actual
`/mcp/` endpoint and `/mcp` redirect), and password change policy. Packaging/CLI tests in
`tests/integration/test_packaging.py` cover the example env file and migration CLI; CI also
builds the wheel and Docker image.

## 6. Still pending (security-focused auth milestones)

- OAuth 2.1 resource server for MCP (metadata, PKCE authorization-code flow, scopes
  `wealth:read`/`wealth:write`, agent-access UI, token revocation, per-token household binding).
  The static `WT_MCP_AUTH_TOKEN` gate is only an interim measure and is shared across all MCP
  callers.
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
