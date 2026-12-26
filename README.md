# Wealth Tracker

[![CI](https://github.com/aravindmyd/networth-tracker/actions/workflows/ci.yml/badge.svg)](https://github.com/aravindmyd/networth-tracker/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-3776AB.svg)](https://www.python.org/)
[![React 19 + Vite](https://img.shields.io/badge/UI-React%2019%20%2B%20Vite-61DAFB.svg)](apps/web/package.json)

A self-hosted, mobile-first household net-worth ledger built for Indian families, with a
REST API and an [MCP](https://modelcontextprotocol.io) server for AI assistants. Track
assets, loans, insurance, income, gold/silver, business capital and investment accounts in
one private place you control.

> **Project status:** early (0.1.x) but actively used. The web session baseline, REST API,
> MCP tools and self-hosting stack are working. Multi-user invites, OAuth 2.1 for MCP,
> password reset, 2FA and import/export are on the roadmap — see
> [`docs/LLD.md` §15](docs/LLD.md#15-build-status--roadmap).

## Features

- **Household net worth** — assets, liabilities, invested capital, monthly EMI ratio, income
  and high-level asset-class allocation (Business, Equity, Real Estate, Debt, Gold & Silver,
  Cash, Other); month-end snapshots (auto-saved at 23:55 IST on the last day), previous-month
  comparisons, portfolio XIRR and activity history.
- **Owners and custom views** — split assets/loans/policies between family members, filter
  every screen by member, or save combined views such as "Me + Spouse".
- **Assets** — real estate, stocks, mutual funds, NPS, EPF, FD, RD, gold, silver, bank, cash
  and more; valuations, XIRR, rupee gain/loss, sale recording, archive/restore, owner shares,
  per-owner filtering and a per-asset chart class override.
- **Loans** — EMI schedule generation, payments, prepayments (reduce tenure/EMI), closing,
  one-click "Mark EMI paid", progress and loan-type/owner filters. Gold loans accrue simple
  interest on outstanding principal (actual days / 365); payments clear interest first and
  then reduce principal.
- **Business capital accounts** — investment/profit/withdrawal ledger, per-member capital
  accounts, XIRR, simple returns, statements and monthly profit history.
- **Investment accounts** — NPS, EPF, stocks and mutual funds with contribution,
  redemption, value-update ledgers, cost basis, XIRR and an optional monthly investment plan.
- **Insurance and income** — policies by owner with premium payments; monthly take-home
  income per family member.
- **Gold and silver** — purchase lots (date, grams, amount paid), weight + purity valuation
  using daily Indian retail rates from GoodReturns (Chennai by default), XIRR from purchase
  dates, manual override and an optional spot provider.
- **MCP server** — Streamable HTTP endpoint exposing read/write tools and resources for
  trusted AI assistants (interim bearer-token gate; OAuth 2.1 planned).
- **Security-focused** — Argon2id passwords, `HttpOnly`/`SameSite` sessions, CSRF and Origin
  checks, login throttling, strict security headers/CSP, production config guardrails and
  HTTPS-first deployment. See [`docs/SECURITY.md`](docs/SECURITY.md).

The UI uses a clean, compact design system (Inter, white canvas, `#387ED1` primary blue,
minimal bordered cards and responsive mobile cards); see
[`docs/DESIGN_GUIDE.md`](docs/DESIGN_GUIDE.md).

## Quick start (home lab)

Everything needed for a small home server is in the repository: Docker Compose runs the app,
PostgreSQL and Caddy for HTTPS.

**Prerequisites:** Docker Engine 24+ with Compose v2 and `git`. Ports 80 and 443 should be
free (or set `WT_HTTP_PORT` / `WT_HTTPS_PORT` in `.env`).

```sh
git clone https://github.com/aravindmyd/networth-tracker.git
cd networth-tracker
./scripts/bootstrap.sh          # creates .env with random secrets (never overwrites)
docker compose up -d --build    # app + Postgres + Caddy HTTPS
```

Open **<https://localhost>** (accept Caddy's local certificate once) and create the first
household and owner account. Passwords must be at least 12 characters.

- `docker compose logs -f app caddy` — follow logs (or `just logs`)
- `docker compose down` — stop; data stays in named volumes
- `just up` — bootstrap (if needed) + build + start
- `./scripts/backup.sh` — gzip a PostgreSQL dump into `backups/`
- `.env` settings: see [`docs/CONFIGURATION.md`](docs/CONFIGURATION.md)

**Custom domain / LAN hostname / existing reverse proxy?** The default Caddyfile serves
`localhost` with its internal CA. For a public domain set `WT_DOMAIN` and forward ports
80/443; for a private LAN hostname use `deploy/caddy/Caddyfile.internal`; or skip Caddy and
put your own TLS proxy in front of the loopback app port. Step-by-step instructions, backup
and upgrade notes, and troubleshooting are in **[`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md)**.

> **Why HTTPS even at home?** Production mode sets `Secure` cookies and forces HTTPS, so
> logging in over plain `http://<lan-ip>` will not work by design. Caddy provides HTTPS
> automatically.

## Local development

**Prerequisites:** Python 3.12+, [`uv`](https://docs.astral.sh/uv/), Node 20.19+ (22 LTS
recommended), Docker (for the dev PostgreSQL) and optionally
[`just`](https://github.com/casey/just).

```sh
just dev        # .env + uv sync + Postgres (compose.dev.yaml) + migrations + npm ci,
                # then FastAPI on :8000 and Vite on :5173
```

| Surface | Dev (`just dev`) | Single-port (`just serve`) |
|---|---|---|
| UI | <http://localhost:5173> (proxies `/api` and `/mcp`) | <http://localhost:8000> |
| REST API | <http://localhost:8000/api/v1> | same |
| OpenAPI | <http://localhost:8000/docs> | same |
| MCP | <http://localhost:8000/mcp/> | same |
| Health | <http://localhost:8000/health> | same |

Without Docker, try it on SQLite. With Node installed, this builds the UI and serves everything
on one port (API/MCP-only alternative below):

```sh
uv sync --extra dev
WT_DATABASE_URL=sqlite+aiosqlite:///./wealthtracker.db \
WT_AUTO_CREATE_TABLES=true \
just serve
```

To run only the API/MCP server without Node: build/install the SPA separately or run
`uv run uvicorn wealthtracker.main:app --host 127.0.0.1 --port 8000` with the same two
variables (the API is at `/api/v1`, OpenAPI at `/docs`, MCP at `/mcp/`).

Build the SPA and serve UI + API + MCP from one process with `just serve`. Run checks with
`just check` (ruff, pytest, TypeScript build). Detailed contributor instructions, manual
commands, migrations, project layout and packaging are in
**[`docs/DEVELOPMENT.md`](docs/DEVELOPMENT.md)**.

### Install as a Python package

`uv build` (or `just package`) builds a wheel that bundles the built SPA and Alembic
migrations:

```sh
uv build
pip install dist/wealth_tracker-0.1.0-py3-none-any.whl
wealth-tracker migrate
wealth-tracker serve --host 0.0.0.0 --port 8000
```

See [`docs/DEVELOPMENT.md`](docs/DEVELOPMENT.md#packaging-and-release) for details.

## Configuration

Settings are read from environment variables (or `.env`) prefixed with `WT_`. Common
production values are set automatically by `compose.yaml`; local defaults live in
[`.env.example`](.env.example).

| Variable | Purpose |
|---|---|
| `WT_DATABASE_URL` | SQLAlchemy async URL, e.g. `postgresql+asyncpg://user:pass@host:5432/db` |
| `WT_SECRET_KEY` | Required in production, ≥32 random characters |
| `WT_ENVIRONMENT` | `development` or `production` (enables guardrails, HTTPS redirect, CSP) |
| `WT_AUTO_CREATE_TABLES` | `false` in production (Alembic owns schema) |
| `WT_MCP_ENABLED` / `WT_MCP_AUTH_TOKEN` | Enable/disable MCP and its Bearer token (≥32 chars in production) |
| `WT_METAL_PROVIDER` | `goodreturns` (default) or `spot` |
| `WT_DOMAIN` | Compose-only: Caddy site address (default `localhost`) |

The complete reference (every variable, defaults, security notes and Compose-only options)
is in **[`docs/CONFIGURATION.md`](docs/CONFIGURATION.md)**.

## Using the API and MCP

The REST API uses an `HttpOnly` session cookie plus an `X-CSRF-Token` header on unsafe
methods; interactive docs are served at `/docs`. The MCP server is Streamable HTTP at
`/mcp/` and accepts `Authorization: Bearer <WT_MCP_AUTH_TOKEN>` (development allows an
empty token; production requires a token or `WT_MCP_ENABLED=false`).

Examples for registration, CSRF-protected writes, net worth and MCP client configuration
are in **[`docs/API_AND_MCP.md`](docs/API_AND_MCP.md)**. The full endpoint and tool
catalogue is in [`docs/LLD.md`](docs/LLD.md#7-rest-api-apiv1).

## Documentation

Start at **[`docs/README.md`](docs/README.md)** for the full index. Highlights:

| Document | What it covers |
|---|---|
| [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) | Home-lab Docker Compose, HTTPS/Caddy, reverse proxies, backups, upgrades, troubleshooting |
| [`docs/CONFIGURATION.md`](docs/CONFIGURATION.md) | Every `WT_*` and Compose variable |
| [`docs/DEVELOPMENT.md`](docs/DEVELOPMENT.md) | Local setup, tests, migrations, frontend workflow, packaging, CI |
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | High-level architecture, request flow and repository map |
| [`docs/API_AND_MCP.md`](docs/API_AND_MCP.md) | API authentication examples, MCP setup and client config |
| [`docs/SECURITY.md`](docs/SECURITY.md) | Security model, implemented controls, production checklist, remaining gaps |
| [`docs/LLD.md`](docs/LLD.md) | Detailed backend low-level design, data model, endpoint/tool catalogue, roadmap |
| [`docs/TODO.md`](docs/TODO.md) | Prioritised backlog/handoff: planned-but-unimplemented features, MCP tools, endpoints, jobs, constraints and gotchas |
| [`docs/VALIDATION.md`](docs/VALIDATION.md) | Verification checklist, test map and UI smoke history |
| [`docs/DESIGN_GUIDE.md`](docs/DESIGN_GUIDE.md) | Visual design system |
| [`docs/TECH_STACK.md`](docs/TECH_STACK.md) | Chosen stack and layout |

Feature deep-dives: [`OWNER_FILTER.md`](docs/OWNER_FILTER.md),
[`CUSTOM_VIEWS.md`](docs/CUSTOM_VIEWS.md), [`BUSINESS_LEDGER.md`](docs/BUSINESS_LEDGER.md),
[`INVESTMENT_LEDGER.md`](docs/INVESTMENT_LEDGER.md), [`METAL_RATES.md`](docs/METAL_RATES.md).

## Project layout

```text
src/wealthtracker/     FastAPI app: domain, services, REST routes, MCP server, auth, jobs, CLI
apps/web/              React 19 + TypeScript + Vite SPA
migrations/            Alembic migrations (bundled into the wheel)
tests/                 Domain unit tests + API/service/MCP integration tests
scripts/               bootstrap.sh, backup.sh, restore.sh, docker-entrypoint.sh
deploy/caddy/          Caddyfiles for automatic HTTPS and internal LAN CA
docs/                  Architecture, deployment, configuration, security and feature docs
compose.yaml           Home-lab stack: app + PostgreSQL + Caddy
compose.dev.yaml       Local development PostgreSQL only
Dockerfile             Multi-stage image (non-root runtime, healthcheck)
```

## Security

- Report vulnerabilities privately — see [`SECURITY.md`](SECURITY.md). Please do not open
  a public issue for security problems.
- Passwords are sent over HTTPS and hashed server-side with Argon2id; client-side password
  hashing is deliberately not used. See [`docs/SECURITY.md`](docs/SECURITY.md#1-passwords-in-sign-in--sign-up-requests).
- Production startup fails closed on a weak `WT_SECRET_KEY`, `WT_AUTO_CREATE_TABLES=true`,
  or an MCP token shorter than 32 characters.
- MCP OAuth 2.1, user invites, password reset and 2FA are not implemented yet; keep MCP
  private or disabled until OAuth lands.

## Contributing

Contributions are welcome — bug reports, docs, tests, UI polish and features. Read
[`CONTRIBUTING.md`](CONTRIBUTING.md) and [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md), and
start with issues labeled `good first issue`. For larger changes, open an issue to discuss
the approach first.

## License

[MIT](LICENSE) © Wealth Tracker contributors.
