# Operations, observability & recovery

This guide covers running Wealth Tracker with confidence: structured logs and request ids,
liveness/readiness probes, optional error tracking and alert webhooks, the repeatable Compose
smoke/restore validation, staging/public hosting checks, and the PostgreSQL major-upgrade path.
For installation, TLS, day-to-day backups and the security checklist see
[`DEPLOYMENT.md`](DEPLOYMENT.md); for every setting see [`CONFIGURATION.md`](CONFIGURATION.md).

## Structured logging and request ids

The app configures logging from two validated settings (both optional, with safe defaults):

| Setting | Default | Values |
|---|---|---|
| `WT_LOG_FORMAT` | `text` | `text` (structured key=value lines) or `json` (one JSON object per line) |
| `WT_LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL` (case-insensitive) |

`WT_LOG_FORMAT=json` is convenient for container log shippers; `text` keeps the same fields
in a compact key=value line. Every log record includes a `request_id` (or `-` outside an HTTP
request); access logs come from `RequestObservabilityMiddleware` as one line per request:

```text
ts=2026-12-27T05:41:57.422519Z level=INFO logger=wealthtracker.access request_id=req_b0819d01ecfd4d348ca9ff69e28106b7 msg="HTTP request completed" event=http_request method=GET path=/health status=200 duration_ms=142.78
```

```json
{"timestamp": "2026-12-27T05:41:57.422519Z", "level": "INFO", "logger": "wealthtracker.access", "message": "HTTP request completed", "request_id": "req_b0819d01ecfd4d348ca9ff69e28106b7", "event": "http_request", "method": "GET", "path": "/health", "status": 200, "duration_ms": 142.78}
```

### Request id contract

- Header: `X-Request-ID`. An incoming value is accepted only when it is a single safe value
  of 1–128 characters from `[A-Za-z0-9._:-]` (surrounding whitespace is trimmed). Missing,
  duplicate or malformed headers are replaced with a generated `req_<32 hex>` id.
- `request_context.py` is the single owner of request-ID generation/validation, the one
  `ContextVar`/`request.state.request_id`, and the single `X-Request-ID` response-header
  injector (`RequestContextMiddleware`). `errors.py` uses the same resolver/context for REST
  error envelopes (`error.request_id`), and #47's `RequestObservabilityMiddleware` is a thin
  subclass that only emits the access-log line (no second ContextVar or header injection).
- Every HTTP response — including redirects, 401/403/404/413/422/429 and handled 500s —
  echoes the resolved id in `X-Request-ID` (exactly one header).
- The id is available as a context variable (`wealthtracker.request_context.get_request_id()`,
  re-exported by `observability`) and as `request.state.request_id`
  (`scope["state"]["request_id"]`), so route handlers, #28 error logs/envelopes, #47 access
  logs and optional error tracking correlate on the same value. The context resets at the end
  of each request; non-dict ASGI state is left untouched safely.
- The access line logs method, path only (never query strings), status and duration. Request
  headers, cookies, Authorization tokens, request bodies, query strings and passwords are
  never logged by the access middleware. Sensitive query parameters (`token`, `reset_token`,
  `code`, `code_verifier`, `access_token`, `refresh_token`, `id_token`, `client_secret`,
  `password`, `secret`, `api_key`, `state`) remain redacted by the existing
  `AccessLogRedactionFilter` wherever log messages/args contain a query string, including
  the preserved `uvicorn.access` integration for direct-uvicorn setups. HTTP-client INFO logs
  (`httpx`/`httpcore`) are quieted because they can include full URLs.
- `configure_logging(settings)` configures root/app/uvicorn loggers and is idempotent. The
  app disables uvicorn's duplicate `uvicorn.access` line because the middleware emits the
  single structured access line; keep `--no-access-log` when embedding the app in a custom
  uvicorn logger setup. For direct `uvicorn wealthtracker.main:app` runs the app's import-time
  configuration still applies.

**Shared ownership with issue #28:** `src/wealthtracker/request_context.py` and `errors.py`
own request-ID validation/generation, the single ContextVar/log record filter,
`X-Request-ID` header injection and the structured REST error envelope. `observability.py`
re-exports/delegates the request-ID helpers for compatibility (no duplicate ContextVar or
header injection), and `RequestObservabilityMiddleware` subclasses `RequestContextMiddleware`
to add the single structured access log line while the same request ID is active. `main.py`
registers only that one outermost middleware; `security.py` catches unhandled errors through
`errors.internal_error_response` (path-aware envelope + safe error log) and calls the optional
#47 error-tracking hook with the same request ID. `tests/integration/test_request_id_correlation.py`
asserts `error.request_id == X-Request-ID response header == access-log request_id` for valid,
generated, invalid and duplicate incoming IDs across REST/OAuth/MCP/health paths and
CSRF/rate-limit/body-limit/unhandled-500 errors (with query/path redaction/escaping and no
secrets). `RequestIdLogFilter` remains a compatibility alias for #28's
`RequestContextLogFilter`; `configure_logging` installs the shared record factory/filter,
structured formatters and redaction filters.

## Health & readiness probes

| Endpoint | Purpose | Checks | Responses |
|---|---|---|---|
| `GET /health` | Liveness (existing semantics) | App process + configured shared rate-limit store ping | `200 {"status":"ok","app":...,"environment":...}` or `503 {"status":"unavailable",...}` with `Retry-After: 1` |
| `GET /ready` | Readiness | DB `SELECT 1` + configured shared rate-limit store ping run **concurrently** under one overall `WT_READINESS_TIMEOUT_SECONDS` deadline (default `3`, allowed 0.1–10) | `200 {"status":"ready","app":...,"environment":...,"checks":{"database":"ok","rate_limit_store":"ok"}}` or `503 {"status":"not_ready",...,"checks":{...}}` with `Retry-After: 1` |

`GET /ready/` redirects (307) to `/ready` and also carries `Cache-Control: no-store`. Both
probe endpoints are unauthenticated by design (standard probe practice), return no
credentials/connection strings/exception text, are forced `no-store` with the usual security
headers, and follow production HTTPS redirect/HSTS/CSP guardrails (`WT_FORCE_HTTPS`/Caddy).

- **`/health` vs `/ready` behavior:** the in-memory rate-limit fallback always pings
  successfully. When `WT_RATE_LIMIT_REDIS_URL` is configured, a Redis outage makes **both**
  `/health` and `/ready` report `503` (fail-closed; `/health` is not a pure process-only
  liveness check in that configuration). A DB outage makes `/ready` report `503` with
  `database: unavailable` while `/health` stays `200` if Redis is healthy, so orchestrators
  can distinguish a DB problem from total unavailability.
- **Production plain-HTTP healthchecks:** in production `WT_FORCE_HTTPS` redirects plain
  HTTP requests (307) to HTTPS. Both the Compose `app` healthcheck and the image-level
  Dockerfile `HEALTHCHECK` therefore call `GET http://127.0.0.1:8000/ready` with
  `X-Forwarded-Proto: https` from loopback. Uvicorn trusts forwarded proto headers only from
  `FORWARDED_ALLOW_IPS` (default loopback + Docker bridge range in Compose; never `*`), so
  this works without weakening the public redirect: direct/untrusted plain HTTP still gets
  307. Both healthchecks use a 15s Docker timeout and a Python `urlopen` timeout of
  `WT_READINESS_TIMEOUT_SECONDS + 2s` (max 12s for the allowed 10s readiness max), giving
  margin for a slow-but-healthy probe. The installer waits for `https://.../ready` via Caddy.
- **Kubernetes/other orchestrators:** use `GET /health` for liveness and `GET /ready` for
  readiness, with a probe timeout at least `WT_READINESS_TIMEOUT_SECONDS` + margin. If you
  healthcheck the app directly over loopback HTTP in production, send
  `X-Forwarded-Proto: https` from a trusted loopback/proxy address (or use HTTPS).
- **Manual check (direct loopback in production):**
  `curl -fsS -H 'X-Forwarded-Proto: https' http://127.0.0.1:8000/ready` or
  `docker compose exec app python -c "import urllib.request; req=urllib.request.Request('http://127.0.0.1:8000/ready', headers={'X-Forwarded-Proto':'https'}); print(urllib.request.urlopen(req, timeout=5).read().decode())"`.
  Through Caddy/HTTPS use `curl -fsS https://localhost:8443/ready`.
- **Unauthenticated DB pressure (honest limitation):** `/ready` is intentionally
  unauthenticated and each call runs `SELECT 1` on a fresh DB connection plus the shared
  store ping. The app does not cache results or rate-limit `/ready` (doing so would make
  probes stale or make readiness depend on the rate-limit store); the overall timeout bounds
  latency, not request rate. Restrict `/ready`/`/health` to trusted probe networks at your
  reverse proxy or put an edge rate limit/allowlist in front of them if exposed publicly,
  and monitor DB connection/query load. `SELECT 1` is cheap, but an attacker can still
  generate connection churn.
- **Cancellation:** if a `/ready` request is cancelled while probes are running, the finally
  path cancels and awaits both inner DB/store tasks so no orphaned probes keep running.
- **Startup:** the app applies migrations and pings the configured shared store before
  serving; `/ready` returning `200` confirms DB + store + app are usable.

## Error tracking hook (optional)

Enable unhandled-error tracking by setting either or both:

- `WT_ERROR_TRACKING_DSN`: Sentry-compatible DSN
  `https://PUBLIC_KEY[:SECRET]@host[:port]/PROJECT_ID` (IPv6 hosts are bracketed correctly in
  the derived `/api/PROJECT_ID/store/` endpoint). The app sends a minimal Sentry event with
  `X-Sentry-Auth`.
- `WT_ERROR_TRACKING_WEBHOOK_URL`: generic JSON webhook receiving a report.

URL/destination policy (startup-validated; repackaged in `secret`/masked fields that are
never logged):

- HTTPS is required. Plain `http://` is allowed only for explicit loopback development
  targets (`localhost`, `127.0.0.0/8`, `::1`).
- Rejects IP literals that are link-local (`169.254.0.0/16`, `fe80::/10`), cloud metadata
  endpoints (`169.254.169.254`, `fd00:ec2::254`, `100.100.100.200`, known metadata hostnames),
  **all IPv4-mapped IPv6 forms** (including `[::ffff:169.254.169.254]`,
  `[::ffff:100.100.100.200]`, `[::ffff:a9fe:a9fe]`, mapped loopback), unspecified
  (`0.0.0.0`, `::`), multicast, reserved/site-local, plus legacy numeric IPv4 hostnames
  (hex `0xa9fea9fe`/`0x7f000001`, leading-zero octal `0177.0.0.1`, single integer
  `2130706433`, shortened `127.1`, mixed numeric labels), malformed/trailing-dot hostnames
  and empty hosts (e.g. `https://`). Private/LAN HTTPS targets (for example
  `https://192.168.1.20/hook`) remain allowed for self-hosted receivers; validate/trust your
  own network egress.
- Webhook URLs reject credentials/userinfo, whitespace and control characters, but `@` in
  the path/query is allowed (for example `/hooks/@team` or `?email=team@example.test`). DSNs
  must include a public key and numeric project path with no query/fragment; backslashes are
  rejected.

`WT_ERROR_TRACKING_TIMEOUT_SECONDS` (default `2`, 0.1–10) is **one overall deadline shared
by both targets**, not a per-target timeout: if the DSN request consumes the deadline the
webhook is not started, and total delivery time never exceeds the deadline. The hook is
awaited on the unhandled-exception path (not background-queued), so a 500 response can be
delayed by at most this deadline while tracking is attempted. Delivery is fail-safe: network
errors/timeouts/non-2xx responses are logged only as an exception class/HTTP status and never
propagate into the request. If both are configured both are attempted in sequence within the
one deadline.

Unhandled request exceptions are caught by the outermost security middleware using #28's
`internal_error_response` (path-aware error envelope + safe structured `api_error` log line
with `request_id`/`status`/`code`/safe path/method/exception class/stack locations), and
reported to the optional tracking hook with the same `request_id` and only:

- `event: "unhandled_error"`, `timestamp`, `app`, `environment`
- `request_id`, `method`, `path` (query/fragment stripped), `status: 500`
- `error_type` (class name only — never the exception message, traceback, request body,
  headers, cookies or query string)

REST `/api/v1` responses remain the #28 structured envelope
`{"error":{"code":"internal_error","message":"Internal server error","details":null,"request_id":"..."},"detail":"Internal server error"}`
with security headers and `X-Request-ID`; OAuth/MCP/legacy paths keep their documented
protocol shapes but the same request-ID header. Error tracking events do not include the
request body or secrets and carry the same request ID as the response envelope/header and
access/error logs.

## Operational alert webhook (optional)

Set `WT_ALERT_WEBHOOK_URL` to a generic HTTPS (or loopback HTTP for local dev) JSON webhook to receive failure alerts:

```json
{"event":"wealthtracker.alert","source":"scheduler","alert":"job_failed","summary":"Scheduled job send_reminders failed","timestamp":"2026-12-27T05:41:57Z","app":"Wealth Tracker","environment":"production","details":{"job":"send_reminders","error_type":"RuntimeError"}}
```

- **Scheduler jobs:** each APScheduler wrapper (`daily_metal_rate_refresh`,
  `month_end_snapshot`, `send_reminders`, `monthly_investments`) catches exceptions, logs a
  safe error class, and calls `send_alert` with `source=scheduler`, `event=job_failed` and
  `details.job`/`error_type`. Delivery failures are swallowed/logged and never break the
  scheduler; jobs remain non-raising.
- **Host backup/restore scripts (`scripts/alert.sh`):** `scripts/backup.sh` and
  `scripts/restore.sh` source `scripts/alert.sh`, which reads `WT_ALERT_WEBHOOK_URL` and
  `WT_ALERT_WEBHOOK_TIMEOUT_SECONDS` from the process environment first, then the last
  matching assignment in `.env`. The simple `.env` parser supports optional leading
  `export `, single/double quotes, unquoted inline ` # comment`, and CRLF; it does **not**
  perform variable expansion, escape processing or multi-line values (document limits).
  Script URL validation uses strict anchored host parsing (never prefix matching): HTTPS or
  exact loopback HTTP (`localhost`, `127.0.0.1`, `[::1]` with optional port/path), no
  userinfo, `@` allowed in path/query, rejects empty host/malformed ports/trailing-colon
  empty ports (`https://host:/hook`, `http://localhost:/hook`, `https://[::1]:/hook`),
  IPv4-mapped metadata/link-local forms, legacy numeric/hex/octal/short IPv4 forms,
  metadata/link-local IPs/hostnames and malformed URLs. It prefers Python `ipaddress` (URL
  passed via stdin, not args; validates full IPv4/IPv6 literal policy) with a strict
  POSIX-shell fallback when Python is absent. Fallback parity: IPv4/hostnames, exact
  loopback (`localhost`/`127.0.0.1`/`[::1]`), userinfo/port/empty-port rules and
  2048-char URL / 253-char host / 63-char label limits match the Python branch; the one
  documented difference is that the no-Python fallback supports only bracket `[::1]` IPv6
  and rejects other IPv6 literals (private/public) — use Python or a hostname for IPv6
  literal receivers. The URL is never printed
  and is passed to `curl` via a private mode-600 `--config` file (not process arguments);
  JSON payload fields are properly escaped (quotes, backslashes, control newlines). Host timeout must be
  numeric `> 0` and `<= 30` (process env or `.env`; default 5s); `0`, negative, non-numeric or
  out-of-range values are rejected with a warning and fall back to 5s/never `--max-time 0`.
  Missing `.env`, missing backup files, restore validation/decompression/DB/uploads/restart
  failures, unexpected script errors and HUP/INT/TERM signals send best-effort alerts; a
  restore usage error or interactive user abort does not alert. Alerts never mask the
  original exit status or restart/cleanup behavior.
- The app uses `WT_ALERT_WEBHOOK_TIMEOUT_SECONDS` (default `2`, 0.1–10) for scheduler
  alerts and reads the same `WT_ALERT_WEBHOOK_URL` with the same HTTPS-except-loopback and
  special-target rejection rules; Compose passes both variables to the app container. Use
  HTTPS for public webhooks, treat the webhook URL as a secret, and keep the receiver
  tolerant of retries/duplicates. The payload deliberately contains no free-form exception
  text, filenames, database credentials or tokens.

Example smoke receiver for testing (never log request URLs with tokens):

```sh
python3 -m http.server 9999  # point WT_ALERT_WEBHOOK_URL at http://127.0.0.1:9999/alert only for local tests
```

## Compose smoke test and restore validation

`scripts/smoke_compose.sh` is a repeatable local/CI check (also `just smoke-compose`). It
requires Docker Engine + Compose v2 with a running daemon. It works in a throwaway temp
directory with fresh secrets and a unique Compose project name, so it does not touch your
`.env`, `.local` or real volumes:

1. Builds `wealth-tracker:smoke` (override with `WT_SMOKE_IMAGE`; skip with
   `WT_SMOKE_SKIP_BUILD=1` if the image already exists).
2. Starts the full stack (app + PostgreSQL 16 + Redis 7 + Caddy HTTPS) with a random free
   loopback HTTPS/app port (override with `WT_SMOKE_HTTPS_PORT`/`WT_SMOKE_APP_PORT`) and
   `WT_LOG_FORMAT=json`, waits for `/ready` over HTTPS (self-signed internal CA; timeout
   `WT_SMOKE_TIMEOUT`, default 180s).
3. Checks `/ready` (DB + rate-limit store ok), `/health`, `X-Request-ID` echo,
   registration, asset creation, a document upload (real `/data/uploads` volume write),
   structured JSON access logs contain the request id, and logs do not contain the
   registration or database passwords.
4. Runs `scripts/backup.sh` (stops/restarts app, writes SQL dump + uploads archive), verifies
   both files exist and gzip integrity, then mutates the database by creating a post-backup
   asset.
5. Runs `scripts/restore.sh` with `WT_RESTORE_YES=1`, waits for `/ready`, logs in again,
   verifies the post-backup asset is gone, the pre-backup asset and uploaded document
   metadata survive, and the restored document content matches.
6. Always attempts teardown (`docker compose -p <project> down -v --remove-orphans`, with
   the explicit `-p` project on every Compose call) before removing the temp directory — even
   when `docker compose up` fails partway; prints recent app/db logs on failure. Only after
   that attempt does it delete the temp directory. If the `down` attempt itself fails, cleanup
   retains the temp directory and prints the project + path for manual cleanup instead of
   deleting it. `WT_SMOKE_KEEP=1` (local mode) retains **both the running stack/volumes and
   the temp directory** and prints the exact project teardown command; it does not tear the
   stack down for you. Local mode copies `backup.sh`, `restore.sh` and `alert.sh` into the
   temp scripts directory (mocked happy-path test asserts the copied executable set and
   reaches the backup/restore commands).

Run it directly or in CI (`.github/workflows/ci.yml` has a `compose-smoke` job):

```sh
./scripts/smoke_compose.sh
# or: just smoke-compose
```

If Docker is unavailable (for example in a restricted sandbox), only the script syntax,
mocked local-mode partial-`up` cleanup/KEEP behavior, external mode with a mocked curl, and
backup/restore alert hooks can be validated locally; run the script on a Docker host or let
CI execute the Compose job (`.github/workflows/ci.yml` `compose-smoke` pins checkout to the
same commit SHA as the other hardened jobs, disables persisted credentials, and uploads the
smoke log artifact on failure). Local pytest tests cover the backup/restore alert library
(timeout validation, `.env` parsing, JSON escaping, no URL in curl process args, missing
`.env`/signal alerts) and smoke external/cleanup behavior without live network/Docker.

## Staging/public hosting smoke checklist

No staging or public target is committed in this repository. Once a target exists, run the
external mode (no Docker required) from your workstation/CI:

```sh
WT_SMOKE_BASE_URL=https://staging.example.com \
WT_SMOKE_HTTP_URL=http://staging.example.com \
./scripts/smoke_compose.sh
```

Optional authenticated check (credentials are read from env, never printed; use a dedicated
test account, not a personal one):

```sh
WT_SMOKE_BASE_URL=https://staging.example.com \
WT_SMOKE_EMAIL=smoke@example.com WT_SMOKE_PASSWORD='…' \
./scripts/smoke_compose.sh
```

External mode validates `WT_SMOKE_BASE_URL` as an HTTPS origin (plain `http://` only for
loopback with `WT_SMOKE_ALLOW_HTTP=1`; no credentials/whitespace/query/fragment) and
`WT_SMOKE_HTTP_URL` as an `http://` URL without credentials/query/fragment; URLs are redacted
from script logs. It verifies `/ready` with `status: ready` **and**
`checks.database: ok`/`checks.rate_limit_store: ok`, `/ready/` returns `no-store` (redirect
or allowed response), `/health`, the SPA shell at `/`, unauthenticated `/api/v1/auth/me` →
`401`, `no-store`/`nosniff`/`DENY` headers, `X-Request-ID` echo, optional HTTP→HTTPS redirect
(`WT_SMOKE_HTTP_URL` Location must be `https://`), and optional login + `GET
/api/v1/networth`. Flags: `WT_SMOKE_INSECURE=1` only for a staging self-signed cert.

Also confirm manually before exposing a deployment:

- [ ] DNS/TLS certificate valid for the public hostname; HTTP redirects to HTTPS; HSTS present
      on HTTPS responses; Caddy (or the external proxy) is the only route to app port 8000.
- [ ] `.env` has fresh random secrets (`WT_SECRET_KEY`, `POSTGRES_PASSWORD`,
      `WT_MCP_AUTH_TOKEN` if used), mode `600`, not committed; `WT_PUBLIC_BASE_URL` matches the
      canonical public HTTPS origin.
- [ ] `/ready` and `/health` return `200`; `/ready` reports `database` and `rate_limit_store`
      `ok`; shared Redis is healthy (or in-memory fallback is intentional single-worker).
- [ ] First household/owner exists and public registration is closed (`409` on a second
      register attempt); sign-in/sign-out works over HTTPS with Secure cookies; password is
      strong and unique.
- [ ] MCP is disabled, OAuth-only, or protected with a long random static token as intended;
      `/mcp/` is behind TLS/network controls; OAuth state/consent UI reviewed.
- [ ] `WT_LOG_FORMAT=json` (or agreed structured format) is shipped/captured; logs contain
      `request_id` and no passwords/tokens/emails/query tokens; retention is set.
- [ ] Error tracking (`WT_ERROR_TRACKING_DSN` or `WT_ERROR_TRACKING_WEBHOOK_URL`) and alert
      webhook (`WT_ALERT_WEBHOOK_URL`) are configured and delivered to an owned receiver;
      test an alert (e.g. failed backup on a throwaway copy) and confirm no secrets appear.
- [ ] Scheduled `scripts/backup.sh` runs off-host copies of both SQL and uploads archives;
      a restore has been rehearsed on a disposable stack and `/ready` + login + sample data
      verified afterwards; recovery time/retention/encryption agreed.
- [ ] Staging API smoke includes `WT_SMOKE_BASE_URL` checks above and (optionally) the full
      local Compose smoke with the same image tag being promoted.
- [ ] Monitor `/ready` externally and alert on failures; check disk/PG/Redis capacity and
      image updates.

## PostgreSQL major-version upgrades

The Compose stack pins `postgres:16-alpine` and stores data in the
`wealthtracker_pgdata` volume. Never change the image major tag against an existing data
directory: PostgreSQL refuses to start or requires a major upgrade, and downgrades are not
supported. Full step-by-step dump/restore procedures (recommended, portable) and the
`pg_upgrade` alternative, rollback/validation notes, and volume handling are in
[`DEPLOYMENT.md`](DEPLOYMENT.md#postgresql-major-version-upgrades). In short: take a
verified `scripts/backup.sh` backup (SQL **and** uploads) and copy it off-host, keep the old
volume/snapshot, start the new major on a fresh volume, restore both DB and uploads with
`scripts/restore.sh`, then validate `/ready`, login, sample data and a fresh backup before
removing the old volume.

## Troubleshooting quick reference

| Symptom | Check / fix |
|---|---|
| `/ready` 503 with `database: unavailable` | Check `docker compose ps db`, `docker compose logs db`, `WT_DATABASE_URL`/`POSTGRES_PASSWORD`, migrations; `/health` may still be `200` (liveness). |
| `/ready` 503 with `rate_limit_store: unavailable` | Shared `WT_RATE_LIMIT_REDIS_URL` unreachable/timeout; check Redis service/URL/credentials (never printed in logs), or blank the URL only for intentional single-worker mode. `WT_READINESS_TIMEOUT_SECONDS` bounds probes. |
| No `request_id` in logs | Ensure the app (not only a proxy) receives/propagates `X-Request-ID`; app generates one otherwise. Set `WT_LOG_FORMAT=json` for machine parsing; check `configure_logging` not overridden by custom logging config. |
| Error tracking not arriving | Verify `WT_ERROR_TRACKING_DSN`/`WT_ERROR_TRACKING_WEBHOOK_URL` syntax at startup, outbound network/firewall, and timeout; failures are intentionally swallowed with only an exception-class warning. No request bodies are sent. |
| No alert on backup failure | Set `WT_ALERT_WEBHOOK_URL` in `.env` or the script environment (process env wins; HTTPS or loopback HTTP; metadata/link-local rejected); host scripts need `curl`; check timeout validation/fallback warning, receiver and outbound network. Alerts are best-effort; original failure/exit status is preserved. |
| Compose smoke cannot connect | Confirm Docker daemon (`docker info`) and Compose v2 (`docker compose version`); check temp port conflicts with `WT_SMOKE_HTTPS_PORT`/`WT_SMOKE_APP_PORT`; on failure logs are printed automatically. |
