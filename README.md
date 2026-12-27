# Wealth Tracker

**Wealth Tracker** is a free, open-source, self-hosted household net-worth ledger for Indian families. Track assets, loans, insurance, gold & silver, business capital and investments in one private place you control — with a REST API and an MCP server for AI assistants.

[![CI](https://github.com/aravindmyd/networth-tracker/actions/workflows/ci.yml/badge.svg)](https://github.com/aravindmyd/networth-tracker/actions/workflows/ci.yml)
[![Docker Pulls](https://img.shields.io/docker/pulls/aravindmdy/wealth-tracker?logo=docker&logoColor=white)](https://hub.docker.com/r/aravindmdy/wealth-tracker)
[![Docker Image Version](https://img.shields.io/docker/v/aravindmdy/wealth-tracker?sort=semver&logo=docker&logoColor=white)](https://hub.docker.com/r/aravindmdy/wealth-tracker/tags)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB.svg?logo=python&logoColor=white)](https://www.python.org/)
[![React 19 + Vite](https://img.shields.io/badge/UI-React%2019%20%2B%20Vite-61DAFB.svg?logo=react&logoColor=white)](apps/web/package.json)
[![Docker Compose](https://img.shields.io/badge/Docker-Compose-2496ED.svg?logo=docker&logoColor=white)](docker-compose.yml)

## Screenshots

### Desktop

[![Dashboard](docs/images/screenshots/desktop-dashboard.png)](docs/images/screenshots/desktop-dashboard.png)

[![Assets](docs/images/screenshots/desktop-assets.png)](docs/images/screenshots/desktop-assets.png)

[![Loans](docs/images/screenshots/desktop-loans.png)](docs/images/screenshots/desktop-loans.png)

[![Business](docs/images/screenshots/desktop-business.png)](docs/images/screenshots/desktop-business.png)

### Mobile

| Dashboard | Assets |
| :---: | :---: |
| [![Mobile dashboard](docs/images/screenshots/mobile-dashboard.png)](docs/images/screenshots/mobile-dashboard.png) | [![Mobile assets](docs/images/screenshots/mobile-assets.png)](docs/images/screenshots/mobile-assets.png) |

| Loans | Business |
| :---: | :---: |
| [![Mobile loans](docs/images/screenshots/mobile-loans.png)](docs/images/screenshots/mobile-loans.png) | [![Mobile business](docs/images/screenshots/mobile-business.png)](docs/images/screenshots/mobile-business.png) |

## Features

- 🏠 **Household net worth** — assets, liabilities, invested capital, monthly EMI ratio, income and high-level asset-class allocation (Business, Equity, Real Estate, Debt, Silver / Gold Coins, Jewellery, Cash, Other)
- 📊 **Dashboard comparisons & portfolio XIRR** — net worth, assets, liabilities and invested capital compared with last month-end; money-weighted portfolio XIRR from combined dated cash flows; automatic month-end snapshots at 23:55 IST
- 💼 **Assets** — real estate, stocks, mutual funds, NPS, EPF, FD and RD (deposit terms with maturity and accrued-value calculations, plus legacy manual mode), gold, silver, jewellery, bank, cash and more; gain/loss in rupees, filtered group/search XIRR with a signed Total gain / loss summary card, valuations, sale recording, archive/restore, owner shares and chart-class overrides
- 💍 **Jewellery inventory** — metal type (gold/silver/platinum), quality-dependent purity, net weight, optional buy price/purchase date and notes; live value from daily metal rates (server-computed), gain/loss vs buy price, explicit unavailable state when a rate is missing, and up to 5 photos per item stored privately with the uploads volume backed up alongside Postgres
- 📎 **Document attachments** — private PDF, JPEG, PNG, WebP and plain-text records on assets, loans and insurance policies, with per-entity/size limits, safe attachment downloads and delete confirmation; stored in the uploads volume with backup/restore and orphan cleanup
- 🏦 **Loans** — EMI schedules, payments, prepayments (reduce tenure/EMI), closing, progress, last payment/closed dates and owner/type filters. Gold loans accrue simple interest (actual days ÷ 365); payments clear interest first, then reduce principal
- 🪙 **Gold & silver purchase lots** — record monthly buys, coins or jewellery with date, grams and amount paid; total grams, invested cost, current value from daily Indian retail rates and XIRR update automatically
- 🏢 **Business capital accounts** — investment/profit/withdrawal ledger, per-member capital accounts, XIRR, simple returns, statements and monthly profit history
- 📈 **Investment accounts** — NPS, EPF, stocks and mutual funds with contribution, redemption and value-update ledgers, cost basis, XIRR, an optional monthly investment plan and daily scheduled recurring monthly contributions, plus derived per-member sub-ledgers (share %, member value/cost/gain/simple return/XIRR and statements from the current ownership split)
- 🛡️ **Insurance & income** — policies by owner with premiums, renewal reminders and next-due countdowns; monthly take-home income per family member
- 🔔 **Reminders & notifications** — daily in-app reminders for EMIs, premiums, maturities, monthly valuations and stale valuations, Dashboard "Coming up" obligations, header bell + `/notifications` page, and an optional Resend-compatible email digest
- 🔑 **Password reset & Agent access** — self-service email password reset, session review/revocation in Settings → Sessions, and OAuth grant review/revocation plus scoped REST agent tokens in Settings → Agent access
- 👪 **Multiple family logins & invites** — household owners invite members by email (single-use expiring link shown once + optional email), each person gets their own login/session and role (owner/member) sharing the same ledger; Settings → Members & access manages invites, roles, deactivation/reactivation and session revocation, while members see a read-only view and keep day-to-day financial tools
- 📦 **Import & export** — portable per-household **full backup ZIP** with the ledger JSON plus every uploaded image and document (owner-only preflight/direct streamed iframe download with in-page error reporting, password-confirmed replace-only restore with exact `REPLACE`, SHA-256 checksums, metadata/manifest/archive/zip-bomb hard limits, zip-slip/Zip64 pre-scan safety, staged atomic DB+file rollback, orphan-upload reporting and worker-thread offload), separate versioned JSON backup/restore (safe merge or confirmed replace; metadata only for media), per-module CSV exports, and template-based CSV import for assets, valuations, loans, loan payments, insurance, premiums, income and family members from Settings or the REST API
- 👥 **Family members & custom views** — split assets/loans/policies between family members, edit multi-owner asset percentages later with validation, filter every screen by member, or save combined views such as "Me + Spouse"
- 🤖 **AI assistant integration** — built-in [MCP server](docs/MCP_SERVER.md) for Claude, Cursor and other MCP clients with OAuth 2.1 (PKCE consent, scoped household-bound tokens) or an optional legacy static token
- 📱 **Responsive design** — desktop sidebar, tablet/mobile bottom navigation, compact cards and bottom-sheet dialogs; no separate app required
- 📲 **Installable PWA shell** — web app manifest, icons and a production-only, build-stamped service worker cache only the app shell, manifest/icons/offline page and hashed static assets for offline launch; API/MCP/auth/health and arbitrary responses are never cached, shell updates replace the cache network-first, and changes still need a network connection
- 🧪 **Browser E2E in CI** — Playwright + headless Chromium smoke suite (desktop 1440px + 390px mobile) runs against the built single-port app with temporary SQLite: register/login/change password, owner invite/member accept/member read-only access/deactivation, assets, loans, insurance, income, business/investment ledgers, custom views, REST agent tokens + MCP Streamable HTTP, keyboard basics and failure trace/screenshot uploads
- 📐 **Synced API types** — committed FastAPI OpenAPI snapshot + generated TypeScript contracts (`swagger-typescript-api`) for the SPA, with deterministic regenerate/check commands and CI checks that fail on backend schema drift or stale generated types
- 🔐 **Security-focused** — Argon2id passwords, `HttpOnly`/`SameSite` sessions, CSRF and Origin checks, login throttling, strict security headers/CSP, production guardrails and HTTPS-first deployment

## Quick Start

### Pull from Docker Hub

Pull the public image:

```bash
docker pull aravindmdy/wealth-tracker:latest
```

> **Release tags:** `latest` is updated by stable release tags. Until the first stable `vX.Y.Z` tag is pushed, the existing `latest` image is the last default-branch build; pushes to `main` after that publish `main` + `sha-*` only.

The image is published at [hub.docker.com/r/aravindmdy/wealth-tracker](https://hub.docker.com/r/aravindmdy/wealth-tracker) and mirrored to GHCR at `ghcr.io/aravindmyd/networth-tracker`. Tags follow release-oriented best practice:

| Tag | Meaning |
|---|---|
| `latest` | **Latest stable release** — updated by stable, non-prerelease `vX.Y.Z` git tags (re-running an older release workflow can move it back; avoid rerunning old tags) |
| `X.Y.Z` | Exact release version (e.g. `0.1.0`, no leading `v`) |
| `X.Y` | Latest stable patch in that minor line (e.g. `0.1`) |
| `main` | Latest development build from the `main` branch (`main` tracks the default branch; may be unstable) |
| `sha-<short>` | Commit-pinned image for rollback/reproducibility |

Prerelease tags such as `vX.Y.Z-rc1` publish their exact semver version plus `sha-*` and never move `latest` or `X.Y`. The Docker Compose stack defaults to Docker Hub (`aravindmdy/wealth-tracker:latest`). To follow unreleased commits set `WT_VERSION=main`; if the registry is unavailable set `WT_IMAGE=ghcr.io/aravindmyd/networth-tracker` in `.env`, use `docker-compose.build.yml`, or use the installer (which falls back to GHCR and then a local source build). The pull-count and version badges above are live dynamic shields.io metrics; no pull or popularity numbers are claimed here.

### Option 1 — Automated installer (recommended)

Requires Docker. Installs and starts Wealth Tracker interactively:

```bash
curl -fsSL https://raw.githubusercontent.com/aravindmyd/networth-tracker/main/install.sh | sudo bash
```

The installer verifies Docker and Compose, asks for default or custom settings (install dir, domain, ports, timezone, MCP), generates secure secrets into a `.env` (mode 600), downloads the compose file and source, pulls the Docker Hub image if available (falling back to the GHCR mirror, then to building locally if no image is available), starts the stack and prints the URL, MCP token and management commands. Existing `.env` files are preserved; if the GHCR fallback is used the installer updates `WT_IMAGE` in `.env` to the GHCR mirror and logs how to switch back.

### Option 2 — Docker Compose (manual)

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

Open **https://localhost:8443** (accept the local Caddy certificate once) and create your first household and owner account.

`docker compose up -d` pulls `aravindmdy/wealth-tracker:latest` from Docker Hub by default once that image has been published (see the maintainer setup below). If it is not available yet, add `WT_IMAGE=ghcr.io/aravindmyd/networth-tracker` to `.env` to pull the GHCR mirror, or use the source build below. Set `WT_VERSION` to pin an image tag such as `0.1.0` (no leading `v`; a git tag `v0.1.0` publishes image tag `0.1.0`).

```bash
docker compose logs -f                        # follow logs
docker compose pull && docker compose up -d   # update to the latest image
docker compose down                           # stop (data volumes are kept)
```

> **Building from source:** clone the repository and run
> `./scripts/bootstrap.sh && docker compose -f docker-compose.yml -f docker-compose.build.yml up -d --build`.
> The build override uses `wealth-tracker:local` and ignores the registry image settings.

### Option 3 — Existing reverse proxy / custom domain

- **Public domain:** set `WT_DOMAIN=wealth.example.com` and `WT_HTTPS_PORT=443`, forward port `443` — Caddy obtains a Let's Encrypt certificate automatically.
- **Private/LAN hostname:** set `WT_DOMAIN=wealth.home.arpa` and `WT_TLS_INTERNAL=1` to use Caddy's internal CA.
- **Your own reverse proxy (Nginx, Traefik, Tailscale, …):** run `docker compose up -d app db` and proxy HTTPS to `http://127.0.0.1:8000`, preserving `Host` and sending `X-Forwarded-Proto: https`.

See [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) for domain, TLS, backup and troubleshooting details.

## Portfolio XIRR

Wealth Tracker shows XIRR per asset and a money-weighted **Portfolio XIRR** on the Dashboard and Assets summary. It combines dated cash flows across simple assets (purchase date/value), investment ledgers and businesses, so larger and longer-held investments carry more weight than a simple average of individual returns. Assets without dates or at least 30 days of history show `—` and are excluded from the portfolio return; the coverage count is shown alongside.

On the Assets page the XIRR card (fourth summary card) follows the selected asset group pill, search query, status and owner/custom view. All groups with no search shows **Portfolio XIRR**; group filters show labels such as **Real Estate XIRR**, **Silver / Gold Coins XIRR** or **Jewellery XIRR**, calculated with the same combined cash-flow method for the filtered assets. XIRR is shown for active assets only: Sold, Archived and All statuses show `—` with an explicit hint instead of a household number. The third summary card is a signed **Total gain / loss** (`current value − invested` across matching assets with a current value): unavailable jewellery and available jewellery without a buy price are excluded from gain/loss (matching the table/detail `—`; the no-buy-price item still counts in Total assets and 0 in Total invested, while other zero-cost categories follow their row display), with hints such as `Excludes 1 unavailable asset · 1 without a buy price` and `—` when no gain-eligible assets remain. Positive values show `+₹…` green, negative `−₹…` red, and neutral zero `₹0`; non-active statuses show `—` rather than a misleading sold/archived gain. Asset counts remain in the page subtitle and filter pills.

## AI Assistants (MCP)

Wealth Tracker exposes a built-in [MCP (Model Context Protocol)](https://modelcontextprotocol.io/) server at `/mcp/`, so AI assistants like Claude, Cursor or pi can read your ledger and record entries programmatically. Point your MCP client at `https://your-host:8443/mcp/` and connect with OAuth 2.1 (Protected Resource Metadata, PKCE authorization-code flow, browser consent, scoped `wealth:read`/`wealth:write`, revocable household-bound tokens), or keep the optional static bearer token in `.env` (`WT_MCP_AUTH_TOKEN`) as a legacy fallback. Production requires an explicit https `WT_PUBLIC_BASE_URL` (set by installer/bootstrap and Compose); leave `WT_MCP_AUTH_TOKEN` empty for OAuth-only MCP or set `WT_MCP_ENABLED=false` to disable MCP entirely. **Settings → Agent access** lists and revokes OAuth grants (individually or all tokens for a client) and creates scoped, hashed REST agent tokens (`Authorization: Bearer ...` on domain `/api/v1` endpoints) that cannot manage tokens or access another household.

See [`docs/MCP_SERVER.md`](docs/MCP_SERVER.md) for client configuration, tools and proxy notes.

## Backups & upgrades

```bash
./scripts/backup.sh                              # gzip a PostgreSQL dump into backups/
./scripts/restore.sh backups/wealthtracker-*.sql.gz
docker compose pull && docker compose up -d      # upgrade to the latest image
```

Database migrations run automatically on app startup. Data lives in Docker volumes (`wealthtracker_pgdata`, `caddy_data`): `docker compose down` keeps everything, while `docker compose down -v` deletes it. The host scripts (`scripts/backup.sh` / `restore.sh`) remain the whole-instance backup for PostgreSQL, uploads and global settings. In the browser, **Settings → Import & export** offers a portable **Full backup (with images & documents)** ZIP per household (ledger JSON + images/documents, owner-only, password-confirmed restore with atomic rollback) alongside JSON-only backup/import (metadata-only media), CSV exports and CSV import (eight modules) — see [`docs/IMPORT_EXPORT.md`](docs/IMPORT_EXPORT.md); the original Excel workbook importer remains planned.

## Container image publishing (maintainers)

`.github/workflows/publish.yml` publishes `ghcr.io/aravindmyd/networth-tracker` to GHCR and mirrors the same tags to Docker Hub as `aravindmdy/wealth-tracker`. Pushes to `main` publish `main` + `sha-*` only; stable `vX.Y.Z` tags publish `X.Y.Z`, `X.Y`, `sha-*` and move `latest`; prerelease `vX.Y.Z-*` tags publish their exact semver version plus `sha-*` and never move `latest`/`X.Y`. Tag generation is per-workflow, so avoid re-running an older release workflow (it would republish that version's `latest`/`X.Y` aliases). Both metadata steps set `flavor: latest=false` so metadata-action never auto-adds `latest`, and `latest` comes only from an explicit stable-tag rule. Images are built for `linux/amd64` only; arm64 hosts (for example a 64-bit Raspberry Pi) must use the local source build (`docker-compose.build.yml`) until multi-arch publishing is tested. The GHCR job only uses the built-in `GITHUB_TOKEN` and stays independent. The Docker Hub job checks credentials in a gate step and is skipped (with a summary notice) when credentials are missing; when enabled it also syncs the Docker Hub short/full description from `docs/DOCKERHUB_SHORT_DESCRIPTION.txt` and `docs/DOCKERHUB.md` after pushing the image.

Docker Hub setup and release flow (maintainer):

1. Create or confirm the **public** Docker Hub repository `aravindmdy/wealth-tracker` (the first successful push can auto-create it; verify visibility is public).
2. Create a Docker Hub personal access token with **Read & Write** access to that repository; no account/admin scope is required.
3. Add `DOCKERHUB_USERNAME` (`aravindmdy`) under GitHub **Settings → Secrets and variables → Actions** as a repository secret or variable, and add `DOCKERHUB_TOKEN` (the token) as a repository **secret**. Never commit tokens or echo them in workflow logs.
4. Push/merge to `main`, then cut releases with annotated git tags (`git tag -a v0.1.0 -m "v0.1.0" && git push origin v0.1.0`, plus a GitHub Release). Verify both image jobs, the Docker Hub tags (`latest`, `X.Y.Z`, `X.Y`, `main`, `sha-*`) and the synced repository description; pull-count/version badges populate from live shield metrics.

See [`docs/DEVELOPMENT.md`](docs/DEVELOPMENT.md#container-publishing-ghcr--docker-hub) for workflow details and [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) for registry/image overrides.

## Documentation

| Document | What it covers |
|---|---|
| [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) | Home-lab installer, Docker Compose, HTTPS/domains, reverse proxy, backups, upgrades, troubleshooting |
| [`docs/CONFIGURATION.md`](docs/CONFIGURATION.md) | Every `WT_*` and Docker Compose variable |
| [`docs/IMPORT_EXPORT.md`](docs/IMPORT_EXPORT.md) | JSON backup/restore (merge vs replace), CSV exports, CSV import templates/validation rules and Settings UI |
| [`docs/MCP_SERVER.md`](docs/MCP_SERVER.md) | MCP setup, authentication, client config and tools |
| [`docs/DEVELOPMENT.md`](docs/DEVELOPMENT.md) | Local setup, tests, migrations, frontend workflow, packaging and CI |
| [`docs/README.md`](docs/README.md) | Full documentation index incl. architecture, API, security and feature deep-dives |

Also see [`CONTRIBUTING.md`](CONTRIBUTING.md), [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md), [`SECURITY.md`](SECURITY.md), [`CHANGELOG.md`](CHANGELOG.md) and [`docs/DESIGN_GUIDE.md`](docs/DESIGN_GUIDE.md).

## Community & support

- 💡 **Ideas & feature requests** — open an [issue](https://github.com/aravindmyd/networth-tracker/issues) or start a [discussion](https://github.com/aravindmyd/networth-tracker/discussions)
- 🐞 **Bug reports** — open an [issue](https://github.com/aravindmyd/networth-tracker/issues) with steps to reproduce
- 🔐 **Security vulnerabilities** — report privately, see [`SECURITY.md`](SECURITY.md)
- 🤝 **Contributing** — read [`CONTRIBUTING.md`](CONTRIBUTING.md) and [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md); good first issues are labeled

> **Project status:** early (0.1.x) but actively used. Built features include OAuth 2.1 MCP + Settings Agent access/REST agent tokens, self-service password reset, Settings sessions/UX, portable full household backup/restore ZIP with images & documents in Settings (issue #76), JSON backup/restore + CSV exports/import for eight modules, reminders/in-app notifications, stale valuations, recurring monthly investments and an installable PWA/offline shell (app shell/static assets only; authenticated data is never cached and writes require network). Jewellery inventory with live metal valuation, multi-image asset uploads and platinum rates (issue #64), private document attachments on assets/loans/insurance (issue #38), shared rate limiting for multi-worker deployments (issue #31), household invites with separate logins and owner/member roles (issue #30), automated browser E2E in CI (Playwright + headless Chromium, desktop + 390px mobile, issue #46), and generated OpenAPI TypeScript contract sync (committed FastAPI snapshot + CI drift checks, issue #44) are also built. Remaining roadmap items include TOTP 2FA, the original Excel workbook importer, and CSV import for remaining ledger/history modules — see [`docs/LLD.md` §15](docs/LLD.md#15-build-status--roadmap).

## License

Wealth Tracker is open-source software licensed under the [MIT License](LICENSE).
