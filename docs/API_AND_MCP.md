# API & MCP guide

Wealth Tracker exposes a JSON REST API under `/api/v1` and an MCP server at `/mcp/`.
Interactive OpenAPI documentation is generated at `/docs` (ReDoc at `/redoc`). The full
endpoint and MCP tool catalogue lives in [`LLD.md`](LLD.md#7-rest-api-apiv1).

## REST API basics

- **Base URL:** `https://<your-host>/api/v1` (dev: `http://localhost:8000/api/v1`).
- **Content type:** JSON for normal endpoints; CSV import endpoints take raw CSV with
  `Content-Type: text/csv; charset=utf-8`. Money is integer **paise**; dates are ISO
  `YYYY-MM-DD`; months are `YYYY-MM`.
- **Auth:** browser session cookie `wt_session` (`HttpOnly`) set by register/login. Every
  unsafe request (`POST`, `PUT`, `PATCH`, `DELETE`) from a cookie-authenticated client must
  also send `X-CSRF-Token` equal to the readable `wt_csrf` cookie. Login and register do not
  require a CSRF token (but still reject cross-site `Origin` headers).
- **Errors:** non-2xx responses have `{"detail": "..."}` (or a Pydantic validation list in
  `detail` for 422). Common codes: 400 domain rule, 401 not signed in, 403 CSRF/Origin, 404
  not found or other household, 409 conflict (e.g. registration closed), 422 validation,
  429 too many login attempts.
- **Tenant isolation:** the household is derived from the signed-in user; IDs from another
  household return 404.
- **REST API tokens / agent tokens** are not implemented yet (planned with OAuth 2.1). The
  bearer token currently protects MCP only.

### First-run registration

Registration is open only while no user exists; afterwards it returns 409. Passwords must be
12–128 characters, have at least 5 distinct characters, not be common, and not contain your
name or email local part.

```sh
BASE=http://localhost:8000          # use https://your-host in production
curl -sS -c /tmp/wt.cookies -X POST "$BASE/api/v1/auth/register" \
  -H 'Content-Type: application/json' \
  -d '{
    "household_name": "Our household",
    "name": "Aravindh",
    "email": "you@example.com",
    "password": "WealthLedger#2026"
  }'
```

The response sets two cookies:

- `wt_session` — `HttpOnly`, `Secure` in production, `SameSite=Lax`;
- `wt_csrf` — readable by JavaScript, used for the double-submit header.

### Sign in, read state and make a write

```sh
# Sign in (also accepts an Origin header from the same site; cross-site origins are rejected)
curl -sS -c /tmp/wt.cookies -X POST "$BASE/api/v1/auth/login" \
  -H 'Content-Type: application/json' \
  -d '{"email": "you@example.com", "password": "WealthLedger#2026"}'

# Read the CSRF token from the cookie jar (or from GET /api/v1/auth/me -> "csrf_token")
CSRF=$(awk '$6 == "wt_csrf" { print $7 }' /tmp/wt.cookies)

# Who am I?
curl -sS -b /tmp/wt.cookies "$BASE/api/v1/auth/me"

# Create an asset (net worth is derived from assets, loans, valuations and ledgers)
curl -sS -b /tmp/wt.cookies -X POST "$BASE/api/v1/assets" \
  -H 'Content-Type: application/json' -H "X-CSRF-Token: $CSRF" \
  -d '{
    "category": "real_estate",
    "name": "Family flat",
    "invested_paise": 500000000,
    "current_value_paise": 650000000,
    "acquired_on": "2020-04-01",
    "owner_allocations": {"Aravindh": 100}
  }'

# Net worth summary
curl -sS -b /tmp/wt.cookies "$BASE/api/v1/networth"
```

More examples (business/investment ledgers, loans, insurance, income, metal rates) are in
[`VALIDATION.md`](VALIDATION.md#manual-api-smoke-test). Note that the example password there
is `WealthLedger#2026`; the old short demo password is no longer accepted for new accounts.

### Sessions and password change

```sh
# List sessions for the current device/user
curl -sS -b /tmp/wt.cookies "$BASE/api/v1/auth/sessions"

# Revoke one session by id
curl -sS -b /tmp/wt.cookies -X DELETE "$BASE/api/v1/auth/sessions/123" \
  -H "X-CSRF-Token: $CSRF"

# Change password (revokes other sessions; keeps this device signed in)
curl -sS -b /tmp/wt.cookies -X POST "$BASE/api/v1/auth/password" \
  -H 'Content-Type: application/json' -H "X-CSRF-Token: $CSRF" \
  -d '{"current_password": "WealthLedger#2026", "new_password": "NewWealthLedger#2026"}'
```

The Settings page also has a Change password form. Both require the current password.

### Loan payment correction

If you accidentally record an EMI or payment, remove the most recent payment from an
active loan (CSRF header required, like all unsafe requests):

```sh
curl -sS -b /tmp/wt.cookies -X DELETE \
  -H "X-CSRF-Token: $CSRF" \
  "$BASE/api/v1/loans/12/payments/34"
```

Only the latest payment recorded on that loan can be removed, and the loan must be
active. Regular-loan prepayments cannot be removed because they recast the schedule;
gold-loan payments are replayed safely. The response is the updated `LoanOut` with
recalculated `outstanding_principal_paise` and `remaining_total_paise`; schedule rows
are preserved, and an `activity_events` entry with action `loan.payment_removed` is
recorded. Removing all payments (possible only if no prepayment remains) makes loan terms editable again. In the UI, open the
loan detail → **Payments** → **Remove** on the latest eligible row and confirm.

### CSV templates and import

Download a quoted, headers-only template for `assets`, `valuations`, `loans`, `loan_payments`,
`insurance`, `premiums`, `income` or `owners`, then preview (`dry_run=true`, the default) and
commit (`dry_run=false`):

```sh
# Template download
curl -sS -b /tmp/wt.cookies \
  "$BASE/api/v1/import/assets/template.csv" -o assets-template.csv

# Preview: validates rows and reports counts/errors without writing anything
curl -sS -b /tmp/wt.cookies -X POST \
  "$BASE/api/v1/import/assets.csv?dry_run=true" \
  -H 'Content-Type: text/csv; charset=utf-8' -H "X-CSRF-Token: $CSRF" \
  --data-binary @assets.csv

# Commit atomically (all rows or none)
curl -sS -b /tmp/wt.cookies -X POST \
  "$BASE/api/v1/import/assets.csv?dry_run=false" \
  -H 'Content-Type: text/csv; charset=utf-8' -H "X-CSRF-Token: $CSRF" \
  --data-binary @assets.csv
```

Unknown modules return `404`, wrong content types return `415`, malformed headers/CSV return
`400`, and oversized bodies return `413` (`WT_IMPORT_MAX_BYTES`). Preview returns `200` with
`valid`, `counts`, `warnings` and per-row `errors` (`row`, `column`, `message`); commit writes
rows plus one `import.completed` audit event. History modules (`valuations`, `loan_payments`,
`premiums`) reference an existing parent by unique household name in `asset_name`, `loan_name`
or `policy_name`; parents must be active, and unknown, cross-household, inactive or ambiguous
duplicate names return row/column errors. Payment/prepayment/premium dates cannot be in the
future, and rows for the same parent within the CSV file must be non-decreasing. Full column tables, formats,
limits and examples are in [`IMPORT_EXPORT.md`](IMPORT_EXPORT.md#csv-import).

### CORS, Origin and CSRF rules

The SPA is served same-origin by FastAPI; there is no CORS middleware. Browser requests that
send an `Origin` header must match the Host or be explicitly allowed via
`WT_ALLOWED_ORIGINS` (development already allows `http://localhost:5173`,
`http://127.0.0.1:5173`, and the Vite preview ports 4173). Non-browser clients (curl, scripts)
normally omit `Origin`, so they are governed by the session cookie + CSRF token. MCP clients
use the bearer token described below.

### Login throttling

After 5 failed sign-in attempts for the same client IP + email within 5 minutes (configurable
via `WT_AUTH_MAX_LOGIN_ATTEMPTS` / `WT_AUTH_LOGIN_WINDOW_SECONDS`), further attempts receive
HTTP **429** with a `Retry-After` header until the window passes. Successful login clears the
counter. The limiter is in-process (single worker).

### Upcoming obligations

```sh
# Upcoming EMIs, insurance premiums and loan/gold-loan maturities (default 60 days)
curl -sS -b /tmp/wt.cookies "$BASE/api/v1/upcoming"

# Wider window (days must be an integer from 1 to 365; invalid values return 422)
curl -sS -b /tmp/wt.cookies "$BASE/api/v1/upcoming?days=90"
```

`GET /api/v1/upcoming` is authenticated and scoped to the signed-in household. It is
read-only and returns a JSON array sorted by `(due_date, kind, source_id)` with items shaped
like:

```json
{
  "kind": "emi",
  "title": "Car loan — EMI #4",
  "due_date": "2026-01-25",
  "days_until": 10,
  "overdue": false,
  "amount_paise": 200000,
  "source_type": "loan",
  "source_id": 12,
  "loan_id": 12,
  "policy_id": null
}
```

- `kind` is one of `emi`, `insurance_premium`, `loan_maturity`, `gold_loan_maturity`.
- `days_until` is relative to today's date in the household's timezone (default
  `Asia/Kolkata`); negative values mean overdue (`overdue: true`). Overdue unpaid items are
  included regardless of the future window.
- Active loan EMIs come from remaining unpaid schedule items (recorded EMI payments and
  prepayment recasts are respected; closed loans are excluded). Regular loan maturity is
  derived from the last pending instalment unless `maturity_on` is set; gold-loan maturity
  uses `maturity_on` (legacy/imported gold loans with a NULL `maturity_on` fall back to
  `start_on` + 11 months, and are skipped if both are NULL) and its amount includes accrued
  unpaid interest through today in the household timezone, matching loan detail.
- Active insurance premiums use `next_due_on` (advanced by the policy frequency when a
  premium is recorded); policies without a next due date or with non-active status are
  excluded.
- `amount_paise` is integer paise (nullable). The Dashboard "Coming up" section consumes
  this endpoint; the planned `get_upcoming_obligations` MCP tool is not implemented yet.
- Scheduled reminders (daily 08:00 IST `send_reminders` job) run alongside this live view:
  EMIs start 3 days before and catch up on days 0–2 or once when overdue (stable 3-day
  dedupe key), insurance premiums and loan/gold-loan maturities at exact 30/7/1 days before,
  and monthly valuation/stale-valuation checks. They are deduplicated per entity/period in
  `activity_events` and surfaced in-app regardless of email configuration.

### In-app notifications (reminder alerts)

```sh
# Reminder notifications recorded by the daily 08:00 IST job (default limit 50)
curl -sS -b /tmp/wt.cookies "$BASE/api/v1/notifications"

# Optional limit (1–200; invalid values return 422)
curl -sS -b /tmp/wt.cookies "$BASE/api/v1/notifications?limit=20"
```

`GET /api/v1/notifications` is authenticated and scoped to the signed-in household. It
returns persisted **unresolved** reminder events newest-first (not the live `/upcoming` list),
reconciled against current entity state, shaped like:

```json
{
  "id": 123,
  "occurred_at": "2026-01-15T02:30:00Z",
  "kind": "emi",
  "title": "Car loan — EMI #4",
  "summary": "Car loan — EMI #4 due in 3 days (18/01/2026) — ₹2,000",
  "due_date": "2026-01-18",
  "days_until": 3,
  "overdue": false,
  "amount_paise": 200000,
  "source_type": "loan",
  "source_id": 12,
  "loan_id": 12,
  "policy_id": null,
  "asset_id": null,
  "period": "2026-01-18"
}
```

- `kind` is one of `emi`, `insurance_premium`, `loan_maturity`, `gold_loan_maturity`,
  `valuation`, `stale_valuation`.
- `days_until`/`overdue` are recomputed relative to the household-timezone today when read;
  monthly valuation/stale reminders have `due_date: null` and `period: "YYYY-MM"`. Reminders
  whose obligation is resolved are filtered out: paid EMIs, advanced premiums, closed
  loans/policies, revalued assets and cleared stale warnings no longer appear.
- Notifications are persisted without a schema migration as `activity_events` with action
  `reminder.<kind>`, source `system`, structured metadata/dedupe marker and delivery metadata
  (`email_status`, `email_attempts`, safe `email_error`) in `after_json`. Re-running the job
  for the same entity and period is a no-op; a later reminder window (for example 30 → 7 → 1
  days) or a new month creates a new notification.
- Email delivery is optional: with `WT_EMAIL_API_KEY` blank the job skips email (and
  logs/audits `reminders.run` with `email_status: "skipped"`); with a key configured it POSTs
  one plain-text digest per household to active household users via the Resend-compatible API.
  Provider/network failures are recorded as `failed`, never roll back in-app notifications,
  never include keys or message bodies in logs, and are retried on later runs without creating
  duplicate in-app notifications (resolved reminders are not retried). The `WT_EMAIL_API_KEY`
  setting is a `SecretStr` masked in repr/dumps. No email is claimed to be delivered when
  unconfigured.
- System reminder rows (`reminder.*` and `reminders.run`) are excluded from `GET /api/v1/activity`
  so the normal activity feed / Dashboard recent activity only shows user actions; they remain
  available in the database for notifications/audit.
- Reminder jobs serialize per household with a `SELECT ... FOR UPDATE` row lock on PostgreSQL
  through detection/write/email/commit; SQLite ignores `FOR UPDATE` (use one process). Email is
  at-least-once in the rare crash-after-provider-accept-before-commit window; see `docs/LLD.md`
  §11 for exact guarantees/limits.

## MCP server

- **Endpoint:** `https://<your-host>/mcp/` (Streamable HTTP transport; the app redirects
  `/mcp` → `/mcp/` with 307 so clients that omit the trailing slash still work). Dev:
  `http://localhost:8000/mcp/`.
- **SDK:** official `mcp` Python SDK v2 (`MCPServer`), stateless HTTP session manager.
- **Auth:** interim static bearer token. When `WT_MCP_AUTH_TOKEN` is set, every request must
  include `Authorization: Bearer <token>` (constant-time compare). Missing/wrong → 401 with
  `WWW-Authenticate: Bearer`. In development an empty token allows unauthenticated local use;
  production requires a ≥32-char token or `WT_MCP_ENABLED=false` (startup fails otherwise).
  If disabled, `/mcp/` returns 404.
- **Tools and resources:** see [`LLD.md` §8](LLD.md#8-mcp-server-mcp). Read tools:
  `get_net_worth`, `list_assets`, `get_asset`, `list_loans`, `get_loan`,
  `list_transactions`. Write tools: `create_asset`, `record_valuation`, `dispose_asset`,
  `create_loan`, `record_loan_payment`, `record_prepayment`, `close_loan`. Resource:
  `wealth://household/summary`; templates `wealth://assets/{asset_id}` and
  `wealth://loans/{loan_id}`.
- **Current limitations:** tools accept explicit `household_id` defaults and assume a
  single-household deployment; there are no OAuth scopes yet, and newer features (investment
  and business ledgers, insurance, income, views) are not all exposed through MCP. Keep MCP
  private (WireGuard/Tailscale/LAN) or disabled until OAuth 2.1 arrives. Do not expose it to
  the public internet.

### MCP client configuration

Use the URL with the trailing slash and send the bearer token as an `Authorization` header.
Client configuration format varies; the shape for clients that support remote Streamable
HTTP servers is:

```json
{
  "mcpServers": {
    "wealth-tracker": {
      "type": "http",
      "url": "https://wealth.example.com/mcp/",
      "headers": {
        "Authorization": "Bearer REPLACE_WITH_WT_MCP_AUTH_TOKEN"
      }
    }
  }
}
```

For the default Compose deployment the token is generated into `.env` by
`install.sh` or `scripts/bootstrap.sh` (`grep WT_MCP_AUTH_TOKEN .env`). If a client only supports stdio
servers, use your client's HTTP-to-stdio bridge and forward the same header; see the client's
documentation for the exact syntax.

### MCP smoke test with curl

```sh
curl -sS -X POST "https://localhost:8443/mcp/" \
  -H "Authorization: Bearer $WT_MCP_AUTH_TOKEN" \
  -H 'Content-Type: application/json' \
  -H 'Accept: application/json, text/event-stream' \
  -d '{
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
      "protocolVersion": "2025-06-18",
      "capabilities": {},
      "clientInfo": {"name": "curl-smoke", "version": "0.1"}
    }
  }'
```

The Streamable HTTP transport replies with an `Mcp-Session-Id` header (and an SSE/JSON
body). Subsequent JSON-RPC calls (`tools/list`, `tools/call`, `resources/read`, …) must send
that session id header. A normal MCP client handles this handshake for you.

Without a token in development, omit the `Authorization` header. In production
`WT_MCP_AUTH_TOKEN` must be at least 32 characters unless MCP is disabled; OAuth 2.1 with
per-token scopes and household binding is on the roadmap ([`LLD.md`](LLD.md#9-auth--security-built-baseline-oauth-21--invites--2fa-planned)).
