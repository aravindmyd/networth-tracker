# Wealth Tracker documentation

Start with the [project README](../README.md) for screenshots, features and quick start.
This page indexes the detailed documentation.

## Getting started & operating

| Document | Audience | Contents |
|---|---|---|
| [README.md](../README.md) | everyone | Screenshots, features, quick start (installer, Docker Compose), MCP and docs index |
| [DEPLOYMENT.md](DEPLOYMENT.md) | self-hosters / home lab | Installer, Docker Compose, HTTPS with Caddy (localhost, public domain, LAN, external proxy), volumes, backup/restore, upgrades (incl. PostgreSQL major versions), troubleshooting, security checklist |
| [OPERATIONS.md](OPERATIONS.md) | operators / on-call | Structured logs + request IDs, `/health` vs `/ready` probes, optional error tracking and alert webhooks, Compose smoke + restore validation, staging/public smoke checklist, troubleshooting |
| [CONFIGURATION.md](CONFIGURATION.md) | operators / developers | Complete reference for every `WT_*`, Compose, container, script and build variable |
| [MCP_SERVER.md](MCP_SERVER.md) | AI-agent users | MCP endpoint, OAuth 2.1/static-fallback auth, client configuration, tools/resources and reverse-proxy notes |
| [IMPORT_EXPORT.md](IMPORT_EXPORT.md) | users / operators | Portable full household backup/restore ZIP (ledger + images/documents), JSON backup/restore (merge vs replace), CSV exports, CSV templates/preview/import and Settings UI |
| [API_AND_MCP.md](API_AND_MCP.md) | integrators / AI-agent users | REST authentication, CSRF/Origin/rate-limit rules, password reset/agent tokens, OpenAPI snapshot/generated TypeScript sync and OAuth 2.1/MCP details |
| [SECURITY.md](SECURITY.md) | operators / reviewers | Security architecture, implemented controls, production guardrails and supply-chain scanning |
| [SECURITY.md (policy)](../SECURITY.md) | reporters | How to report a vulnerability privately |

## Contributing & internals

| Document | Contents |
|---|---|
| [CONTRIBUTING.md](../CONTRIBUTING.md) | Development workflow, coding standards, PR process, docs and release steps |
| [CODE_OF_CONDUCT.md](../CODE_OF_CONDUCT.md) | Community expectations |
| [DEVELOPMENT.md](DEVELOPMENT.md) | Local setup, repository layout, backend/frontend workflow, migrations, tests, browser E2E, packaging and CI |
| [ARCHITECTURE.md](ARCHITECTURE.md) | High-level architecture, request lifecycle, data model map, frontend and deployment topology |
| [TECH_STACK.md](TECH_STACK.md) | Chosen technologies, implementation notes and repository layout |
| [LLD.md](LLD.md) | Detailed low-level design: domain rules, data model, endpoint and MCP catalogues, jobs, error handling and roadmap |
| [GLOSSARY.md](GLOSSARY.md) | Terminology glossary: Household, Family member, Custom view, Login account and Access roles |
| [DESIGN_GUIDE.md](DESIGN_GUIDE.md) | Clean blue Inter design system (type, colour, spacing, components) |
| [CHANGELOG.md](../CHANGELOG.md) | Release history |

## Feature deep-dives

| Document | Contents |
|---|---|
| [OWNER_FILTER.md](OWNER_FILTER.md) | Global household/member filter and per-owner values |
| [CLIENT_UPDATES.md](CLIENT_UPDATES.md) | Server image updates on the host, the in-app version check and service-worker reload flow |
| [CUSTOM_VIEWS.md](CUSTOM_VIEWS.md) | Saved groups of family members and combined calculations |
| [BUSINESS_LEDGER.md](BUSINESS_LEDGER.md) | Business capital-account ledger, profit splits, withdrawals, XIRR and statements |
| [INVESTMENT_LEDGER.md](INVESTMENT_LEDGER.md) | NPS/EPF/stocks/mutual-fund contribution, redemption, value updates, monthly plan and derived per-member sub-ledgers |
| [METAL_RATES.md](METAL_RATES.md) | Gold/silver/platinum valuation, GoodReturns city retail rates (Chennai default, configurable), spot fallback, overrides and scheduler |
| [apps/web/README.md](../apps/web/README.md) | Frontend-specific quick reference |

## Container metadata

| Document | Contents |
|---|---|
| [DOCKERHUB.md](DOCKERHUB.md) | Full Docker Hub repository description synced by `publish.yml` |
| [DOCKERHUB_SHORT_DESCRIPTION.txt](DOCKERHUB_SHORT_DESCRIPTION.txt) | Short single-line Docker Hub description synced by `publish.yml` |

## Screenshots

Curated UI screenshots live in [`images/screenshots/`](images/screenshots/): desktop
dashboard, assets, loans, business and insurance; mobile dashboard, assets, loans and business.
They are shown in the [project README](../README.md#screenshots).
