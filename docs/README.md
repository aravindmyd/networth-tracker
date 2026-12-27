# Wealth Tracker documentation

Start with the [project README](../README.md) for screenshots, features and the quick-start
installer. This page indexes the detailed docs.

## Getting started & operating

| Document | Audience | Contents |
|---|---|---|
| [README.md](../README.md) | everyone | Screenshots, features, quick start (installer, Docker Compose, custom domain), MCP and docs index |
| [DEPLOYMENT.md](DEPLOYMENT.md) | self-hosters / home lab | Installer, Docker Compose, HTTPS with Caddy (localhost, public domain, LAN, external proxy), configuration, volumes, backup/restore, upgrades, operations, troubleshooting, security checklist |
| [CONFIGURATION.md](CONFIGURATION.md) | operators / developers | Complete reference for every `WT_*`, Compose, container, script and build variable |
| [MCP_SERVER.md](MCP_SERVER.md) | AI-agent users | MCP endpoint, OAuth 2.1/static-fallback auth, client configuration, tools/resources and reverse-proxy notes |
| [IMPORT_EXPORT.md](IMPORT_EXPORT.md) | users / operators | Portable full household backup/restore ZIP (ledger + images/documents, checksums, limits, rollback, owner password confirmation), JSON backup/restore (merge vs replace), CSV exports, CSV templates/preview/atomic import for eight modules, validation rules and Settings UI |
| [API_AND_MCP.md](API_AND_MCP.md) | integrators / AI-agent users | REST authentication with curl, CSRF/Origin/rate-limit rules, password reset/agent tokens, OpenAPI snapshot/generated TypeScript sync, OAuth 2.1/MCP details and smoke test |
| [SECURITY.md](SECURITY.md) | operators / reviewers | Password transport explanation, implemented controls, production guardrails, remaining security work |
| [SECURITY.md (policy)](../SECURITY.md) | reporters | How to report a vulnerability privately |

## Contributing & internals

| Document | Contents |
|---|---|
| [CONTRIBUTING.md](../CONTRIBUTING.md) | Development workflow, coding standards, PR process, docs, release steps |
| [CODE_OF_CONDUCT.md](../CODE_OF_CONDUCT.md) | Community expectations |
| [DEVELOPMENT.md](DEVELOPMENT.md) | Local setup, manual commands, repository layout, backend/frontend workflow, migrations, tests, packaging, CI, troubleshooting |
| [ARCHITECTURE.md](ARCHITECTURE.md) | High-level architecture, request lifecycle, data model map, frontend, deployment topology |
| [TECH_STACK.md](TECH_STACK.md) | Chosen technologies, current implementation notes and layout |
| [LLD.md](LLD.md) | Detailed low-level design: domain rules, data model, endpoint and MCP catalogues, jobs, error handling, roadmap |
| [VALIDATION.md](VALIDATION.md) | Automated checks, manual API smoke script, frontend/UI verification history and test map |
| [TODO.md](TODO.md) | Prioritised backlog/handoff: planned-but-unimplemented features, MCP tools/resources/prompts, endpoints, jobs, constraints and gotchas |
| [DESIGN_GUIDE.md](DESIGN_GUIDE.md) | Clean blue Inter design system (type, colour, spacing, components) |
| [CHANGELOG.md](../CHANGELOG.md) | Release history |

## Feature deep-dives

| Document | Contents |
|---|---|
| [OWNER_FILTER.md](OWNER_FILTER.md) | Global household/member filter and per-owner values |
| [CUSTOM_VIEWS.md](CUSTOM_VIEWS.md) | Saved groups of family members and combined calculations |
| [BUSINESS_LEDGER.md](BUSINESS_LEDGER.md) | Business capital-account ledger, profit splits, withdrawals, XIRR, statements |
| [INVESTMENT_LEDGER.md](INVESTMENT_LEDGER.md) | NPS/EPF/stocks/mutual-fund contribution, redemption, value updates, monthly plan and derived per-member sub-ledgers |
| [METAL_RATES.md](METAL_RATES.md) | Gold/silver valuation, GoodReturns city retail rates (Chennai default, configurable), spot fallback, overrides, scheduler |
| [apps/web/README.md](../apps/web/README.md) | Frontend-specific quick reference |

## Screenshots

Curated UI screenshots live in [`images/screenshots/`](images/screenshots/): desktop
dashboard, assets, loans, business and insurance; mobile dashboard, assets, loans and business.
They are the images shown in the [project README](../README.md#screenshots).
