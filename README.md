# Wealth Tracker

**Wealth Tracker** is a free, open-source, self-hosted household net-worth ledger for Indian families. Track assets, loans, insurance, gold & silver, business capital and investments in one private place you control, with a REST API and an MCP server for AI assistants.

[![CI](https://github.com/aravindmyd/networth-tracker/actions/workflows/ci.yml/badge.svg)](https://github.com/aravindmyd/networth-tracker/actions/workflows/ci.yml)
[![Docker Pulls](https://img.shields.io/docker/pulls/aravindmdy/wealth-tracker?logo=docker&logoColor=white)](https://hub.docker.com/r/aravindmdy/wealth-tracker)
[![Docker Image Version](https://img.shields.io/docker/v/aravindmdy/wealth-tracker?sort=semver&logo=docker&logoColor=white)](https://hub.docker.com/r/aravindmdy/wealth-tracker/tags)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB.svg?logo=python&logoColor=white)](https://www.python.org/)
[![React 19 + Vite](https://img.shields.io/badge/UI-React%2019%20%2B%20Vite-61DAFB.svg?logo=react&logoColor=white)](apps/web/package.json)
[![Docker Compose](https://img.shields.io/badge/Docker-Compose-2496ED.svg?logo=docker&logoColor=white)](docker-compose.yml)

## Features

- **Household net worth & XIRR:** track assets, liabilities, invested capital, monthly EMI ratio, income, allocation and money-weighted portfolio XIRR with automatic month-end snapshots.
- **Interactive `/analytics` hub:** configurable Cashflow & Savings Rate basis (toggle outflows like loan EMIs, insurance and investments with interactive chips), Emergency fund runway and a dual-line Loan prepayment simulator.
- **Assets, jewellery & deposits:** real estate, stocks, mutual funds, NPS, EPF, FD/RD (with accrual & maturity calculations), gold, silver, cash and jewellery valued from daily IST Indian metal-rate auto-refresh, with photos, valuations and optional **units + NAV per unit** tracking.
- **Loans, due dates & multi-year insurance:** EMI schedules, prepayments/recasts, gold-loan simple interest, due date urgency indicators, sortable data tables across the app, and insurance policies supporting annual, **2-year (biennial)** and **3-year (triennial)** renewals.
- **Itemized monthly income & spending:** itemized take-home income per member with category split charts, expenses, spending calendar, budgets, recurring entries, credit cards (with fee-waiver tracking) and linked financial goals.
- **Business & investment ledgers:** capital-account profit/withdrawal ledgers, per-member sub-ledgers, XIRR, statements and optional recurring monthly investment plans.
- **Family logins & custom views:** invite family members with separate logins and roles (owner/member), split ownership percentages, and save combined views like "Me + Spouse".
- **Scheduled backups & portability:** scheduled S3-compatible / Backblaze B2 backups with a health badge, private document attachments (PDF/images/text), per-household full backup ZIP (ledger + media), JSON backup/restore, CSV exports and template-based CSV imports.
- **AI assistants & reminders:** built-in [MCP server](docs/MCP_SERVER.md) with **88 MCP tools** (`34` read, `54` write) and OAuth 2.1 (plus optional static token), scoped REST agent tokens, and daily in-app reminders with optional email digests.
- **Global Quick-Add, theme & PWA:** fast Global Quick-Add from any screen, **Dark/Light mode**, installable responsive web app, Argon2id passwords, `HttpOnly`/`SameSite` sessions, CSRF/Origin checks, rate limiting, strict CSP and HTTPS via Caddy.
- **Operations & observability:** structured key=value/JSON logs with shared `X-Request-ID` correlation, `/health` liveness + `/ready` DB/rate-limit readiness probes, optional Sentry-compatible/generic-webhook error tracking, alert webhooks for failed jobs/backups/restores, repeatable Compose smoke + backup/restore validation, and PostgreSQL major-upgrade docs.

## Screenshots

### Desktop (Dark & Light)

| Dashboard (Dark) | Dashboard (Light) |
| :---: | :---: |
| [![Dashboard dark mode](docs/screenshots/dashboard-dark.png)](docs/screenshots/dashboard-dark.png) | [![Dashboard light mode](docs/screenshots/dashboard-light.png)](docs/screenshots/dashboard-light.png) |

| Analytics Cashflow & Savings Rate | Loan Prepayment Simulator |
| :---: | :---: |
| [![Analytics cashflow dark mode](docs/screenshots/analytics-cashflow-dark.png)](docs/screenshots/analytics-cashflow-dark.png) | [![Loan prepayment simulator dark mode](docs/screenshots/loans-prepayment-dark.png)](docs/screenshots/loans-prepayment-dark.png) |

### Expenses Reports & Mobile

| Expenses Reports (Light) | Mobile Dashboard (Dark) |
| :---: | :---: |
| [![Expenses reports light mode](docs/screenshots/expenses-reports-light.png)](docs/screenshots/expenses-reports-light.png) | <img src="docs/screenshots/mobile-dashboard-dark.png" alt="Mobile dashboard dark mode" width="260" /> |

## Quick Start

### Automated installer (recommended)

Requires Docker. Prompts for settings, writes `.env` (mode `600`), pulls the image (falling back to GHCR or a local source build if unavailable; if GHCR is used it updates `WT_IMAGE` in `.env`), and starts the stack:

```bash
curl -fsSL https://raw.githubusercontent.com/aravindmyd/networth-tracker/main/install.sh | sudo bash
```

### Docker Compose (manual)

```bash
mkdir -p /opt/wealth-tracker && cd /opt/wealth-tracker
curl -fsSL https://raw.githubusercontent.com/aravindmyd/networth-tracker/main/docker-compose.yml -o docker-compose.yml

cat > .env <<EOF
WT_DOMAIN=localhost
WT_HTTPS_PORT=8443
WT_APP_PORT=8000
WT_SECRET_KEY=$(openssl rand -hex 32)
POSTGRES_PASSWORD=$(openssl rand -hex 18)
WT_PUBLIC_BASE_URL=https://localhost:8443
WT_MCP_AUTH_TOKEN=$(openssl rand -hex 32)
EOF
chmod 600 .env

docker compose up -d
```

Open **https://localhost:8443** (accept the local Caddy certificate once) and create your first household owner account.

```bash
docker compose logs -f                        # follow logs
docker compose pull && docker compose up -d   # update to the latest image
docker compose down                           # stop (data volumes are kept)
```

> **Building from source:** clone the repo and run
> `./scripts/bootstrap.sh && docker compose -f docker-compose.yml -f docker-compose.build.yml up -d --build`.

### Container image & tags

```bash
docker pull aravindmdy/wealth-tracker:latest
```

Images are published on [Docker Hub](https://hub.docker.com/r/aravindmdy/wealth-tracker) (default) and mirrored to GHCR (`ghcr.io/aravindmyd/networth-tracker`):

| Tag | Tracks |
|---|---|
| `latest` | Latest stable release (`vX.Y.Z` without a prerelease suffix) |
| `X.Y.Z` | Exact release version (e.g. `0.1.0`, no leading `v`) |
| `X.Y` | Latest stable patch in that minor line (e.g. `0.1`) |
| `main` | Development build (`main` tracks the default branch; may be unstable) |
| `sha-<short>` | Commit-pinned image for rollback/reproducibility |

Prerelease tags such as `vX.Y.Z-rc1` publish their exact semver version plus `sha-*` and never move `latest` or `X.Y`. To use the GHCR mirror instead, set `WT_IMAGE=ghcr.io/aravindmyd/networth-tracker` in `.env`. Published images are `linux/amd64,linux/arm64` only; on `arm64` hosts (e.g. 64-bit Raspberry Pi), build locally with `docker-compose.build.yml`.

## Configuration, Backups & MCP

- **Configuration:** copy `.env.example` or edit `.env` to set `WT_DOMAIN`, `WT_HTTPS_PORT`, `WT_VERSION`, email/SMTP, metal-rate city and more. See [`docs/CONFIGURATION.md`](docs/CONFIGURATION.md) and [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) for custom domains, LAN TLS and external reverse proxies.
- **Email Expense Inbox (default: no SLM required):** connect Gmail or any IMAP mailbox with an app password under **Settings → Import & export → Email ingest**. Polling is strictly read-only (`readonly=True`, `BODY.PEEK[]`), uses incremental `UID` sync, drops OTP/PIN/CVV alerts in memory, skips credits and credit card bill payments, and flags possible duplicates (exact or rounded up to the nearest ₹10) in **Expenses → Inbox**.
- **Optional Local SLM Fallback (Ollama):** the default Docker image and `docker compose up -d` run without any model sidecar. To enable local fallback parsing and category suggestions for unusual bank email formats, start the opt-in Ollama profile and pull a small CPU-friendly model:
  ```bash
  docker compose --profile slm up -d
  docker compose exec ollama ollama pull qwen2.5:1.5b
  ```
  Then enable **Local SLM parser** under **Settings → Import & export**, pick the **Ollama (sidecar)** preset, click **Test model**, and save. See [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) for full details.
- **Backups:** use `./scripts/backup.sh` and `./scripts/restore.sh` for whole-instance PostgreSQL + uploads backups, or **Settings → Import & export** to configure scheduled S3/Backblaze B2/R2 cloud backups, portable per-household ZIP backups, JSON backups and CSV imports/exports. See [`docs/IMPORT_EXPORT.md`](docs/IMPORT_EXPORT.md).
- **Operations:** logs/request IDs, `/health` vs `/ready`, error tracking/alerts, Compose smoke/restore validation and PostgreSQL major upgrades are documented in [`docs/OPERATIONS.md`](docs/OPERATIONS.md) and [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md).
- **MCP (AI assistants):** connect Claude, Cursor or other MCP clients to `https://your-host:8443/mcp/` via OAuth 2.1 (or the optional `WT_MCP_AUTH_TOKEN` fallback). Manage OAuth grants and scoped REST agent tokens in **Settings → Agent access**. See [`docs/MCP_SERVER.md`](docs/MCP_SERVER.md).

## Documentation

| Document | Covers |
|---|---|
| [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) | Installer, Docker Compose, HTTPS/domains, reverse proxy, backups, upgrades, troubleshooting |
| [`docs/OPERATIONS.md`](docs/OPERATIONS.md) | Structured logs + request IDs, `/health` vs `/ready` probes, error tracking/alerts, Compose smoke/restore validation, staging checklist and troubleshooting |
| [`docs/CONFIGURATION.md`](docs/CONFIGURATION.md) | Every `WT_*` and Compose environment variable |
| [`docs/IMPORT_EXPORT.md`](docs/IMPORT_EXPORT.md) | Full backup ZIP, JSON backup/restore, CSV exports and template-based imports |
| [`docs/MCP_SERVER.md`](docs/MCP_SERVER.md) | MCP endpoint, OAuth 2.1 auth, client setup and tools |
| [`docs/API_AND_MCP.md`](docs/API_AND_MCP.md) | REST API authentication, contracts, agent tokens and smoke tests |
| [`docs/DEVELOPMENT.md`](docs/DEVELOPMENT.md) | Local dev setup, tests, migrations, browser E2E, packaging and CI |
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | High-level system architecture and request lifecycle |
| [`docs/SECURITY.md`](docs/SECURITY.md) | Security architecture, implemented controls and production guardrails |
| [`docs/README.md`](docs/README.md) | Full index including feature deep-dives and design docs |

<details>
<summary>Maintainer notes: container image publishing</summary>

`.github/workflows/publish.yml` builds `linux/amd64,linux/arm64` images for GHCR and mirrors them to the **public** Docker Hub repository `aravindmdy/wealth-tracker` when `DOCKERHUB_USERNAME` (secret or variable) and `DOCKERHUB_TOKEN` (secret) are configured. Both metadata steps set `flavor: latest=false` so only explicit stable non-prerelease `vX.Y.Z` tags move `latest`. When enabled, the workflow also syncs repository metadata from [`docs/DOCKERHUB.md`](docs/DOCKERHUB.md) and [`docs/DOCKERHUB_SHORT_DESCRIPTION.txt`](docs/DOCKERHUB_SHORT_DESCRIPTION.txt). See [`docs/DEVELOPMENT.md`](docs/DEVELOPMENT.md#container-publishing-ghcr--docker-hub) for full setup and release steps.

</details>

## Contributing & Community

- **Contributing:** read [`CONTRIBUTING.md`](CONTRIBUTING.md) and [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md).
- **Bugs & ideas:** open an [issue](https://github.com/aravindmyd/networth-tracker/issues) or [discussion](https://github.com/aravindmyd/networth-tracker/discussions).
- **Security:** report vulnerabilities privately; see [`SECURITY.md`](SECURITY.md).
- **Changelog:** see [`CHANGELOG.md`](CHANGELOG.md).

## License

Wealth Tracker is open-source software licensed under the [MIT License](LICENSE).
