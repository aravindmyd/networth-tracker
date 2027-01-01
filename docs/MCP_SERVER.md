# MCP server

Wealth Tracker exposes an [MCP (Model Context Protocol)](https://modelcontextprotocol.io/) server so AI
agents and MCP-capable clients (Claude, Cursor, pi, etc.) can read your ledger and record entries
programmatically.

- Endpoint: `POST /mcp/` (Streamable HTTP transport; `/mcp` redirects with 307 to `/mcp/`)
- Server name: `wealth-tracker`
- Implementation: `src/wealthtracker/mcp/server.py` (official `mcp` Python SDK v2)
- OpenAPI / REST reference: `/docs` · full tool catalogue: [`LLD.md` §8](LLD.md#8-mcp-server-mcp)

## Authentication

MCP supports OAuth 2.1 (recommended) with a static bearer fallback.

### OAuth 2.1 (recommended)

- Discovery: `GET /.well-known/oauth-protected-resource` (and
  `/.well-known/oauth-protected-resource/mcp`) advertises the canonical `<base>/mcp/`
  resource, authorization server, scopes `wealth:read`/`wealth:write` and documentation;
  `GET /.well-known/oauth-authorization-server` advertises the authorization, token,
  dynamic registration and revocation endpoints (`S256` PKCE, public clients).
- Register a public client with `POST /oauth/register` (validated HTTPS or loopback HTTP
  redirect URIs; no client secret; omitting `scope` allows requesting any supported scope,
  subject to explicit user approval on the consent screen). Authorize in a browser via
  `GET /oauth/authorize` with `code_challenge_method=S256`; sign in and approve on the
  consent screen at `/oauth/consent`. Exchange the single-use code at `POST /oauth/token`
  with the PKCE verifier; refresh tokens rotate on use and reuse revokes the token family.
- Access tokens are opaque, stored only as SHA-256 hashes, expire after
  `WT_ACCESS_TOKEN_TTL_MIN` (default 30 min), refresh after `WT_REFRESH_TOKEN_TTL_DAYS`
  (default 30 days), and are bound to the canonical `/mcp/` audience, scopes, user and
  household. `POST /oauth/revoke`, `GET /api/v1/oauth/tokens`,
  `DELETE /api/v1/oauth/tokens/{id}` and `DELETE /api/v1/oauth/clients/{client_id}/tokens`
  list/revoke grants (including all of a client's grants for the signed-in user; no token
  hashes exposed). Settings → Agent access provides the same management UI. REST agent
  tokens created in Settings are scoped hashed bearer tokens for domain `/api/v1` endpoints
  only and are **not** accepted by `/mcp/`.
- Scopes: read tools/resources require `wealth:read`; write tools require `wealth:write`.
  `tools/list` hides tools outside the token scopes and calling them returns HTTP 403
  `insufficient_scope`. Unknown tools require write scope and missing request auth context
  fails closed. OAuth tool calls are bound to the token household: a supplied mismatched
  `household_id` is rejected and cross-household assets/loans/resources are not found.
- Authorization-code replay revokes the token family from the first exchange; refresh
  rotation revokes the previous access token and refresh reuse revokes the family. Repeated
  query/form/JSON parameters are rejected; expired codes/tokens are purged opportunistically.
  Register/token/consent/revoke endpoints are per-IP rate limited (`WT_OAUTH_*`) and body
  capped (`WT_OAUTH_MAX_BODY_BYTES`), using the shared Redis store (server `TIME`) when
  configured or the bounded in-process single-worker fallback. `/mcp/` requests also use the
  general limiter: always pre-auth per client IP, plus a per-token bucket only after
  verified OAuth/static credential authentication (disabled together when
  `WT_API_RATE_LIMIT_MAX_REQUESTS=0`; rejected requests do not stamp OAuth `last_used_at`).
- Set `WT_PUBLIC_BASE_URL` to the canonical public https origin in production (required; in
  development blank derives from the request Host) and review network exposure for the public
  `/oauth/register` endpoint. Full details and examples: [`API_AND_MCP.md`](API_AND_MCP.md).

### Static fallback (legacy)

When `WT_MCP_AUTH_TOKEN` is set, every `/mcp/` request may instead send
`Authorization: Bearer <WT_MCP_AUTH_TOKEN>` (constant-time compare). This shared token has
full legacy scopes and keeps explicit `household_id` arguments for compatibility. Missing or
wrong tokens return `401` with a `WWW-Authenticate` header that includes the Protected
Resource Metadata URL and supported scopes.

- Production allows OAuth-only MCP with `WT_MCP_AUTH_TOKEN` empty; when set while MCP is
  enabled, the static token must be at least 32 characters. Production startup also requires
  explicit https `WT_PUBLIC_BASE_URL`.
- `install.sh` and `scripts/bootstrap.sh` write `WT_PUBLIC_BASE_URL` and generate a random
  64-character fallback token into `.env` (remove or blank it for OAuth-only).
- Development with an empty static token allows unauthenticated local MCP use.
- Set `WT_MCP_ENABLED=false` to disable all MCP access (including OAuth); `/mcp/` returns 404.

Read the static token from `.env`:

```bash
grep WT_MCP_AUTH_TOKEN .env
```

The installer prints the token once at the end of installation.

## Client configuration

Use the URL with the trailing slash and send the bearer token as an `Authorization` header.
Client configuration format varies; the shape for clients that support remote Streamable HTTP
servers is:

```json
{
  "mcpServers": {
    "wealth-tracker": {
      "type": "http",
      "url": "https://localhost:8443/mcp/",
      "headers": {
        "Authorization": "Bearer REPLACE_WITH_WT_MCP_AUTH_TOKEN"
      }
    }
  }
}
```

Once connected you can ask things like:

- *"What is my net worth?"*
- *"List my active loans and their next payments."*
- *"Create a loan for ₹1,00,000 at 10% for 12 months."*
- *"Record an EMI payment on my shop loan."*
- *"Update the value of my gold to ₹9,00,000."*

## Available tools & resources

The MCP server exposes **88 tools** (**34 read**, **54 write**), plus static resources and templates.

### Read tools (`wealth:read`, 34)

| Area | Tool | Purpose |
|---|---|---|
| Net worth & activity | `get_net_worth` | Net worth summary, asset lines, liabilities |
| Net worth & activity | `get_net_worth_history` | Historical monthly net-worth snapshots |
| Net worth & activity | `get_upcoming_obligations` | Upcoming loan EMIs and insurance premiums |
| Net worth & activity | `list_transactions` | Recent household activity |
| Assets | `list_assets` / `get_asset` / `list_asset_valuations` | List or fetch assets (includes FD/RD effective values, units/NAV) and valuation history |
| Loans | `list_loans` / `get_loan` / `get_loan_schedule` / `list_loan_payments` | List or fetch loans, balances, `next_due_on`, amortization schedules, and payments |
| Insurance | `list_insurance_policies` / `get_insurance_policy` | List or fetch insurance policies and due dates |
| Cash ledger | `list_cash_transactions` | List cash ledger entries and reconciled balance for bank/cash assets |
| Business ledger | `list_business_transactions` | List business asset summary and transactions |
| Investment ledger | `list_investment_transactions` | List investment asset summary and transactions |
| Metal rates | `get_latest_metal_rates` | Latest recorded gold/silver/platinum rates per gram (INR) |
| Expenses | `list_expenses` / `get_expense` | List or fetch household expenses |
| Expenses | `get_expense_summary` | Monthly expense summary by category and member |
| Expenses | `list_expense_categories` | List expense categories and budgets |
| Recurring bills | `list_recurring_expenses` | List recurring expense/bill definitions |
| Income | `list_income` / `get_latest_income` | Monthly take-home income records per member |
| Income | `list_income_entries` | List itemized income entries (filter by `month`, `owner`) |
| Credit cards | `list_credit_cards` | List cards (`has_statement_password` bool only, never passwords) |
| Credit cards | `list_credit_card_bills` | List monthly credit card bills and splits |
| Goals | `list_goals` / `get_goals_summary` / `get_goal` | List goals, summary progress, or single goal detail |
| Notifications | `list_notifications` | List unresolved persisted reminder notifications |
| Household & owners | `get_household` / `list_owners` | Read household settings and family member owners |
| Custom views | `list_custom_views` | List saved custom views (groups of family members) |

### Write tools (`wealth:write`, 54)

| Area | Tool | Purpose |
|---|---|---|
| Assets | `create_asset` / `update_asset` | Add or update an asset (stocks/MF accept optional `units` + `nav_paise`) |
| Assets | `record_valuation` | Record an asset valuation |
| Assets | `record_units_nav` | Record a stocks/MF valuation snapshot from `units` x `nav_paise` |
| Assets | `dispose_asset` | Record an asset sale |
| Loans | `create_loan` / `update_loan` | Add or update a loan |
| Loans | `record_loan_payment` | Record a loan payment |
| Loans | `record_prepayment` | Record a prepayment |
| Loans | `close_loan` | Close a loan |
| Insurance | `create_insurance_policy` / `update_insurance_policy` / `delete_insurance_policy` | Add, update, or delete an insurance policy |
| Insurance | `record_premium_payment` | Record a policy premium payment |
| Cash ledger | `create_cash_transaction` / `delete_cash_transaction` | Add or delete a bank/cash ledger entry (syncs balance) |
| Business ledger | `create_business_transaction` / `delete_business_transaction` | Add or delete a business asset transaction |
| Investment ledger | `create_investment_transaction` / `delete_investment_transaction` | Add or delete an investment asset transaction |
| Metal rates | `record_metal_rates` | Record manual metal-rate overrides (INR/gram) and revalue metal assets |
| Income | `update_monthly_income` | Upsert a member's monthly take-home total |
| Income | `create_income_entry` / `update_income_entry` / `delete_income_entry` | Manage itemized income entries (auto-seeds legacy `Base income` and syncs totals) |
| Expenses | `create_expense` / `update_expense` / `delete_expense` | Add (`source="agent"`), edit, or delete an expense |
| Expenses | `create_expense_category` / `update_expense_category` / `delete_expense_category` | Manage expense categories and monthly budgets |
| Recurring bills | `create_recurring_expense` / `update_recurring_expense` / `delete_recurring_expense` | Manage recurring expense definitions |
| Recurring bills | `log_recurring_expense` | Log a recurring bill as an expense and advance next due date |
| Credit cards | `create_credit_card` / `update_credit_card` / `delete_credit_card` | Manage credit cards (omits statement password input) |
| Credit cards | `upsert_credit_card_bill` / `delete_credit_card_bill` | Create/update or delete a monthly credit card bill |
| Credit cards | `mark_credit_card_bill_paid` | Mark a card bill paid (optionally withdrawing from a bank asset) |
| Credit cards | `toggle_credit_card_bill_split` | Toggle reimbursed status on a card bill split |
| Goals | `create_goal` / `update_goal` / `delete_goal` | Create, update (including asset/category links), or delete a goal |
| Notifications | `dismiss_notification` / `dismiss_all_notifications` / `restore_notification` | Dismiss or restore reminder notifications (requires user-bound OAuth token) |
| Household & owners | `create_owner` / `update_owner` | Add or update family member owners |
| Custom views | `create_custom_view` / `update_custom_view` / `delete_custom_view` | Manage saved custom views |
| Snapshots | `create_net_worth_snapshot` | Generate or refresh a manual monthly net-worth snapshot |

### Resources & templates

| Kind | Name | Purpose |
|---|---|---|
| Resource | `wealth://household/summary` | Household net-worth snapshot JSON |
| Resource | `wealth://networth/history` | Household net-worth history JSON |
| Resource | `wealth://activity/recent` | Recent household activity JSON |
| Resource template | `wealth://assets/{asset_id}` | Asset details |
| Resource template | `wealth://loans/{loan_id}` | Loan details |
| Resource template | `wealth://insurance/{policy_id}` | Insurance policy details |

Security note: `GET /api/v1/credit-cards/{card_id}/statement-password` is deliberately **not**
exposed via MCP (interactive browser session-only). Asset images, entity documents, import/export,
settings updates, and user/token management remain REST-only. Notification dismissal/restore tools
require a user-bound OAuth token. OAuth calls are bound to the token
household (explicit matching `household_id` is optional); static fallback keeps legacy
`household_id` defaults.

## Running behind a reverse proxy (Docker)

The bundled Compose stack runs the app behind Caddy and trusts `X-Forwarded-*` headers only from
loopback and Docker's default bridge range (`FORWARDED_ALLOW_IPS`, defaulting to
`127.0.0.1,172.16.0.0/12`). When using your own reverse proxy:

- Proxy to `http://127.0.0.1:8000` (or your `WT_APP_PORT`).
- Preserve the original `Host` header and forward `X-Forwarded-Proto: https`.
- Pass the `Authorization` header through untouched, and keep the `/mcp/` path with its trailing
  slash.
- Do not expose port `8000` directly to untrusted networks.

Example Caddy snippet:

```caddyfile
wealth.example.com {
    reverse_proxy 127.0.0.1:8000 {
        header_up X-Forwarded-Proto https
    }
}
```

The MCP endpoint is stateless and needs no sticky sessions.

### Troubleshooting

- **OAuth sign-in links point to `localhost` or the wrong host:** `WT_PUBLIC_BASE_URL` in
  `.env` must match the exact origin clients connect to (for example your LAN IP or domain,
  not `https://localhost:8443`). When `WT_PUBLIC_BASE_URL` is blank in development, the
  server derives the origin from validated `X-Forwarded-Proto` / `X-Forwarded-Host` headers
  and then the request `Host`. Settings → Agent access also warns when the advertised OAuth
  issuer does not match the browser origin.
- **401 when sending a `wt_agent_*` token to `/mcp/`:** REST agent tokens created in
  Settings are for `/api/v1/*` only and are not accepted by `/mcp/`. Use OAuth 2.1 (recommended)
  or the static `WT_MCP_AUTH_TOKEN` from `.env`.

## Security notes

- Treat `WT_MCP_AUTH_TOKEN` like a password; rotate it by updating `.env` and running
  `docker compose up -d app`.
- Prefer OAuth 2.1 with least-privilege scopes; keep MCP behind TLS/network controls and
  review dynamic client registration exposure before opening `/mcp/` publicly.
- Review Settings → Agent access periodically and revoke OAuth grants or REST agent tokens
  you no longer use (revoking one OAuth token revokes its access + refresh family; revoking
  a client revokes all of its grants for your user).
- Every MCP write records an `activity_events` row with `source=agent`; OAuth calls show the
  OAuth client name as the actor marker in the activity feed (static fallback shows a generic
  Agent marker).
