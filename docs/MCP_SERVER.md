# MCP server

Wealth Tracker exposes an [MCP (Model Context Protocol)](https://modelcontextprotocol.io/) server so AI
agents and MCP-capable clients (Claude, Cursor, pi, etc.) can read your ledger and record entries
programmatically.

- Endpoint: `POST /mcp/` (Streamable HTTP transport; `/mcp` redirects with 307 to `/mcp/`)
- Server name: `wealth-tracker`
- Implementation: `src/wealthtracker/mcp/server.py` (official `mcp` Python SDK v2)
- OpenAPI / REST reference: `/docs` · full tool catalogue: [`LLD.md` §8](LLD.md#8-mcp-server-mcp)

## Authentication

MCP uses an interim static Bearer token (`WT_MCP_AUTH_TOKEN`). When the token is set, every
request must send `Authorization: Bearer <WT_MCP_AUTH_TOKEN>`. Missing or wrong tokens return
`401` with `WWW-Authenticate: Bearer`.

- In production (including Docker Compose), the token must be at least 32 characters when MCP is
  enabled; startup fails closed otherwise.
- `install.sh` and `scripts/bootstrap.sh` generate a random 64-character token into `.env`.
- Development with an empty token allows unauthenticated local MCP use.
- Set `WT_MCP_ENABLED=false` to disable the endpoint entirely (`/mcp/` returns 404).

Read the token from `.env`:

```bash
grep WT_MCP_AUTH_TOKEN .env
```

The installer prints the token once at the end of installation. OAuth 2.1 discovery and dynamic
client registration are planned for a follow-up phase.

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

| Kind | Name | Purpose |
|---|---|---|
| Tool (read) | `get_net_worth` | Net worth summary, asset lines, liabilities |
| Tool (read) | `list_assets` / `get_asset` | List or fetch assets |
| Tool (read) | `list_loans` / `get_loan` | List or fetch loans and balances |
| Tool (read) | `list_transactions` | Recent household activity |
| Tool (write) | `create_asset` | Add an asset |
| Tool (write) | `record_valuation` | Record an asset valuation |
| Tool (write) | `dispose_asset` | Record an asset sale |
| Tool (write) | `create_loan` | Add a loan |
| Tool (write) | `record_loan_payment` | Record a loan payment |
| Tool (write) | `record_prepayment` | Record a prepayment |
| Tool (write) | `close_loan` | Close a loan |
| Resource | `wealth://household/summary` | Household net-worth snapshot JSON |
| Resource template | `wealth://assets/{asset_id}` | Asset details |
| Resource template | `wealth://loans/{loan_id}` | Loan details |

Newer features (business and investment ledgers, insurance, income, custom views) are not all
exposed through MCP yet; use the REST API for those. Tools currently assume a single-household
deployment and accept explicit `household_id` defaults.

## Running behind a reverse proxy (Docker)

The bundled Compose stack runs the app behind Caddy and trusts `X-Forwarded-*` headers from the
Docker network (`FORWARDED_ALLOW_IPS=*`). When using your own reverse proxy:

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

## Security notes

- Treat `WT_MCP_AUTH_TOKEN` like a password; rotate it by updating `.env` and running
  `docker compose up -d app`.
- Keep MCP private (LAN, WireGuard/Tailscale or behind an authenticated proxy) until OAuth 2.1
  scopes land.
- Every write records an `activity_events` row; agent-sourced entries show an agent marker in the
  activity feed once agent tokens are implemented.
