# Wealth Tracker

**Wealth Tracker** is a free, open-source, self-hosted household net-worth ledger for Indian families. Track assets, loans, insurance, gold & silver, business capital and investments in one private place you control — with a REST API and an MCP server for AI assistants.

[![CI](https://github.com/aravindmyd/networth-tracker/actions/workflows/ci.yml/badge.svg)](https://github.com/aravindmyd/networth-tracker/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB.svg?logo=python&logoColor=white)](https://www.python.org/)
[![React 19 + Vite](https://img.shields.io/badge/UI-React%2019%20%2B%20Vite-61DAFB.svg?logo=react&logoColor=white)](apps/web/package.json)
[![Docker Compose](https://img.shields.io/badge/Docker-Compose-2496ED.svg?logo=docker&logoColor=white)](docker-compose.yml)

---

## Screenshots

> All screenshots use fictional demo data (`Demo Household`, `Demo User`, generic asset and member names).

### Desktop

<a href="docs/images/screenshots/desktop-dashboard.png">
    <img alt="Wealth Tracker desktop dashboard" src="docs/images/screenshots/desktop-dashboard.png" style="width: 49%; float: left;" />
</a>
<a href="docs/images/screenshots/desktop-assets.png">
    <img alt="Wealth Tracker desktop assets" src="docs/images/screenshots/desktop-assets.png" style="width: 49%; float: right;" />
</a>
<div style="clear: both;"></div>
<p><small><strong>Dashboard & assets:</strong> month-over-month comparisons, portfolio XIRR, asset classes, gain/loss in rupees and XIRR per asset.</small></p>

<a href="docs/images/screenshots/desktop-loans.png">
    <img alt="Wealth Tracker desktop loans" src="docs/images/screenshots/desktop-loans.png" style="width: 49%; float: left;" />
</a>
<a href="docs/images/screenshots/desktop-business.png">
    <img alt="Wealth Tracker desktop business capital accounts" src="docs/images/screenshots/desktop-business.png" style="width: 49%; float: right;" />
</a>
<div style="clear: both;"></div>
<p><small><strong>Loans & businesses:</strong> Record Payment menu (mark paid, partial, dated payments, history), last payment/closed dates, and business capital-account tabs.</small></p>

### Mobile

<a href="docs/images/screenshots/mobile-dashboard.png">
    <img alt="Wealth Tracker mobile dashboard" src="docs/images/screenshots/mobile-dashboard.png" style="width: 24%; float: left; margin-right: 1%;" />
</a>
<a href="docs/images/screenshots/mobile-assets.png">
    <img alt="Wealth Tracker mobile assets" src="docs/images/screenshots/mobile-assets.png" style="width: 24%; float: left; margin-right: 1%;" />
</a>
<a href="docs/images/screenshots/mobile-loans.png">
    <img alt="Wealth Tracker mobile loans" src="docs/images/screenshots/mobile-loans.png" style="width: 24%; float: left; margin-right: 1%;" />
</a>
<a href="docs/images/screenshots/mobile-business.png">
    <img alt="Wealth Tracker mobile business" src="docs/images/screenshots/mobile-business.png" style="width: 24%; float: left;" />
</a>
<div style="clear: both;"></div>
<p><small><strong>Mobile experience:</strong> bottom navigation, compact cards, bottom-sheet dialogs and floating add buttons on smaller screens.</small></p>

---

## Features

- 🏠 **Household net worth** — assets, liabilities, invested capital, monthly EMI ratio, income and high-level asset-class allocation (Business, Equity, Real Estate, Debt, Gold & Silver, Cash, Other)
- 📊 **Dashboard comparisons & portfolio XIRR** — net worth, assets, liabilities and invested capital compared with last month-end; money-weighted portfolio XIRR from combined dated cash flows; automatic month-end snapshots at 23:55 IST
- 💼 **Assets** — real estate, stocks, mutual funds, NPS, EPF, FD, RD, gold, silver, bank, cash and more; gain/loss in rupees, XIRR, valuations, sale recording, archive/restore, owner shares and chart-class overrides
- 🏦 **Loans** — EMI schedules, payments, prepayments (reduce tenure/EMI), closing, progress, last payment/closed dates, owner/type filters. Gold loans accrue simple interest (actual days ÷ 365); payments clear interest first and then reduce principal
- 🪙 **Gold & silver purchase lots** — record monthly buys, coins or jewellery with date, grams and amount paid; total grams, invested cost, current value from daily Indian retail rates and XIRR update automatically
- 🏢 **Business capital accounts** — investment/profit/withdrawal ledger, per-member capital accounts, XIRR, simple returns, statements and monthly profit history
- 📈 **Investment accounts** — NPS, EPF, stocks and mutual funds with contribution, redemption and value-update ledgers, cost basis, XIRR and an optional monthly investment plan
- 🛡️ **Insurance & income** — policies by owner with premiums, renewal reminders and next-due countdowns; monthly take-home income per family member
- 👥 **Family members & custom views** — split assets/loans/policies between family members, filter every screen by member, or save combined views such as "Me + Spouse"
- 🤖 **AI assistant integration** — built-in [MCP server](docs/MCP_SERVER.md) for Claude, Cursor and other MCP clients
- 📱 **Responsive design** — works on desktop, tablet and mobile with a dedicated mobile layout
- 🔐 **Security-focused** — Argon2id passwords, `HttpOnly`/`SameSite` sessions, CSRF and Origin checks, login throttling, strict security headers/CSP, production guardrails and HTTPS-first deployment

---

## Quick Start

### Option 1 — Automated installer (recommended)

Requires Docker. Installs and starts Wealth Tracker interactively:

```bash
curl -fsSL https://raw.githubusercontent.com/aravindmyd/networth-tracker/main/install.sh | sudo bash
```

The installer will:

- Verify Docker, Docker Compose and the Docker daemon are available
- Ask whether to use default or custom settings (domain, ports, timezone, MCP)
- Generate a secure `WT_SECRET_KEY`, database password and MCP bearer token
- Download the compose file and application source, then pull the published image (or build locally if the image is unavailable)
- Start the application and print the URL, MCP token and management commands

---

### Option 2 — Docker Compose (manual)

**1. Create a directory and download the compose file:**

```bash
mkdir -p /opt/wealth-tracker && cd /opt/wealth-tracker
curl -fsSL https://raw.githubusercontent.com/aravindmyd/networth-tracker/main/docker-compose.yml -o docker-compose.yml
```

**2. Create a `.env` file:**

```bash
cat > .env <<EOF
WT_DOMAIN=localhost
WT_HTTPS_PORT=8443
WT_APP_PORT=8000
WT_SECRET_KEY=$(openssl rand -hex 32)
POSTGRES_PASSWORD=$(openssl rand -hex 18)
WT_MCP_AUTH_TOKEN=$(openssl rand -hex 32)
EOF
chmod 600 .env
```

**3. Start:**

```bash
docker compose up -d
```

App is available at **https://localhost:8443** (accept the local Caddy certificate once), then create your first household and owner account.

**Useful commands:**

```bash
docker compose logs -f                        # view logs
docker compose pull && docker compose up -d   # update to latest image
docker compose down                           # stop (data volumes are kept)
```

> **Building from source:** clone the repository and run
> `./scripts/bootstrap.sh && docker compose -f docker-compose.yml -f docker-compose.build.yml up -d --build`.
> See [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) for all options.

---

### Option 3 — Existing reverse proxy / custom domain

- **Public domain:** set `WT_DOMAIN=wealth.example.com`, forward port `443` to the host (and `WT_HTTPS_PORT=443`) — Caddy obtains a Let's Encrypt certificate automatically.
- **Private/LAN hostname:** set `WT_DOMAIN=wealth.home.arpa` and `WT_TLS_INTERNAL=1` to use Caddy's internal CA.
- **Your own reverse proxy (Nginx, Traefik, Nginx Proxy Manager, Tailscale, …):** run only `app` and `db`:

  ```bash
  docker compose up -d app db
  ```

  Proxy HTTPS to `http://127.0.0.1:8000`, preserve the `Host` header and send `X-Forwarded-Proto: https`.

Step-by-step domain, TLS, backup and troubleshooting instructions are in [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md).

---

## Mobile

Wealth Tracker has a mobile-first responsive layout — bottom navigation, stacked cards, bottom-sheet dialogs and floating add buttons — so the full ledger works on phones and tablets without a separate app. See the mobile screenshots above.

---

## What you can track

### Net worth & portfolio XIRR

Net worth combines all active assets minus loan liabilities (remaining principal + interest). Each asset can carry an ownership share, a high-level asset class and dated cash-flow history:

- **Simple assets** (real estate, gold & silver lots, FD/RD, other) use their purchase/opening date as the cash outflow and current value as the terminal inflow.
- **Investment accounts** (stocks, mutual funds, NPS, EPF) use their dated contribution, redemption and value-update ledger.
- **Businesses** use their member capital-account ledger.

**Portfolio XIRR** at the top of the Dashboard and Assets is money-weighted: it combines all dated cash flows into one stream, so larger and longer-held investments carry more weight than a simple average of individual XIRRs. Assets without dates or at least 30 days of history are excluded and shown in the coverage count.

### Loans & gold-loan interest

Track EMI, shop, personal and gold loans with schedules, payments, prepayments and closure. The **Record Payment** action offers Mark as Paid, Record Partial Payment, Add Payment with Date and View Payment History. For gold loans, simple interest accrues on the outstanding principal for the days since the last payment (actual days ÷ 365); payments clear interest first and only the remainder reduces principal.

### Gold & silver purchase lots

Record every monthly purchase, coin or jewellery item with its date, grams and amount paid. Wealth Tracker values the total grams at the latest Indian retail rate for the selected purity (GoodReturns Chennai by default, with manual override), tracks total invested cost and calculates XIRR from each purchase date.

### Businesses & investments

Businesses have a shared capital-account ledger with per-member investments, profit reinvested/taken out, capital withdrawals, XIRR and monthly profit history. NPS, EPF, stocks and mutual funds support dated ledgers, cost basis, redemptions, value updates and an optional monthly investment plan.

---

## AI Assistants (MCP)

Wealth Tracker exposes a built-in [MCP (Model Context Protocol)](https://modelcontextprotocol.io/) server at `/mcp/`, so AI assistants like Claude, Cursor or pi can read your ledger and record entries programmatically with the same permissions as the web app.

Point your MCP client at `https://your-wealth-tracker-host/mcp/` with the Bearer token from `.env` (`WT_MCP_AUTH_TOKEN`), and ask things like *"what is my net worth?"*, *"list my active loans"* or *"record a ₹5,000 valuation update for my gold"*. MCP is protected by a static bearer token for now; OAuth 2.1 is planned. Keep the endpoint private (LAN, VPN or trusted proxy) or disable it with `WT_MCP_ENABLED=false`.

See [`docs/MCP_SERVER.md`](docs/MCP_SERVER.md) for setup, client configuration, available tools and proxy notes.

---

## Backups & upgrades

```bash
./scripts/backup.sh                              # gzip a PostgreSQL dump into backups/
./scripts/restore.sh backups/wealthtracker-*.sql.gz
docker compose pull && docker compose up -d      # upgrade to the latest image
```

Database migrations run automatically on app startup. Data lives in Docker volumes (`wealthtracker_pgdata`, `caddy_data`), so `docker compose down` keeps everything; `docker compose down -v` deletes it. Full backup, restore and upgrade notes: [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md#data-volumes-and-backups).

---

## Documentation

| Document | What it covers |
|---|---|
| [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) | Home-lab installer, Docker Compose, HTTPS/domains, reverse proxy, backups, upgrades, troubleshooting |
| [`docs/CONFIGURATION.md`](docs/CONFIGURATION.md) | Every `WT_*` and Docker Compose variable |
| [`docs/MCP_SERVER.md`](docs/MCP_SERVER.md) | MCP server setup, authentication, client config and tools |
| [`docs/API_AND_MCP.md`](docs/API_AND_MCP.md) | REST API authentication examples, CSRF rules and MCP details |
| [`docs/DEVELOPMENT.md`](docs/DEVELOPMENT.md) | Local setup, tests, migrations, frontend workflow, packaging and CI |
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | Architecture, request flow, data model and repository map |
| [`docs/SECURITY.md`](docs/SECURITY.md) | Security model, production guardrails and remaining security work |
| [`docs/LLD.md`](docs/LLD.md) | Detailed low-level design, data model, endpoint and tool catalogues |
| [`docs/README.md`](docs/README.md) | Full documentation index incl. feature deep-dives |

Also see [`CONTRIBUTING.md`](CONTRIBUTING.md), [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md), [`SECURITY.md`](SECURITY.md), [`CHANGELOG.md`](CHANGELOG.md) and [`docs/DESIGN_GUIDE.md`](docs/DESIGN_GUIDE.md).

---

## Community & Discussions

Have a question, idea, or want to share how you use Wealth Tracker?

👉 **[Join the discussion on GitHub](https://github.com/aravindmyd/networth-tracker/discussions)**

- 💡 **Ideas & feature requests** — suggest what you'd like to see
- ❓ **Q&A** — ask questions and get help from the community
- 🗣️ **Show & tell** — share your setup or how you use Wealth Tracker

---

## Support

### 💬 Bug reports & questions

Found a bug or need help?

- [Open an issue](https://github.com/aravindmyd/networth-tracker/issues) for bug reports
- [Start a discussion](https://github.com/aravindmyd/networth-tracker/discussions) for questions and ideas
- Report security vulnerabilities privately — see [`SECURITY.md`](SECURITY.md)

### ❤️ Contributing

Contributions are welcome — bugs, docs, tests, UI polish and features. Read [`CONTRIBUTING.md`](CONTRIBUTING.md) and [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md), and start with issues labeled `good first issue`.

> **Project status:** early (0.1.x) but actively used. Multi-user invites, OAuth 2.1 for MCP, password reset, 2FA and import/export are on the roadmap — see [`docs/LLD.md` §15](docs/LLD.md#15-build-status--roadmap).

---

## License

Wealth Tracker is open-source software licensed under the [MIT License](LICENSE).
