# Wealth Tracker

Wealth Tracker is a free, open-source, self-hosted household finance ledger for Indian families. Track your family's net worth, assets, loans, insurance, investments, income, gold/silver/jewellery, documents and more in one private place you control, with a REST API, an OAuth 2.1 MCP server for AI assistants, and an installable mobile-friendly web app.

**Source, full documentation and issues:** <https://github.com/aravindmyd/networth-tracker>

## Highlights

- **Household net worth dashboard:** assets, liabilities, invested capital, monthly EMI ratio, income, month-end comparisons and portfolio XIRR.
- **Assets:** real estate, stocks, mutual funds, NPS, EPF, fixed/recurring deposits, gold, silver, jewellery, bank, cash and more; valuations, owner shares, gain/loss, archive/restore and XIRR.
- **Loans:** EMI schedules, payments, prepayments, reduce-tenure/reduce-EMI recasts, gold-loan simple interest and closing.
- **Insurance & income:** policies by owner, premiums, renewal reminders and monthly take-home income per family member.
- **Business & investments:** capital-account ledgers, per-member sub-ledgers, XIRR and recurring monthly investment plans.
- **Private uploads:** images on assets and PDF/JPEG/PNG/WebP/plain-text documents on assets, loans and insurance policies, stored on a separate uploads volume.
- **Family views:** ownership splits, combined custom views and per-owner filters.
- **Import & export:** versioned JSON backup/restore, CSV exports and template-based CSV import; host backup/restore scripts for PostgreSQL and uploads.
- **Automation & AI:** reminders and notifications, optional email digests, installable PWA shell, scoped REST agent tokens and an OAuth 2.1 MCP server.
- **Security-focused:** Argon2id passwords, HttpOnly/SameSite cookies, CSRF/Origin checks, rate limiting, strict security headers and HTTPS via Caddy.

## Quick start

Run the full stack (app + PostgreSQL + Redis + Caddy HTTPS) with Docker Compose. The interactive installer is the recommended path:

```bash
curl -fsSL https://raw.githubusercontent.com/aravindmyd/networth-tracker/main/install.sh | sudo bash
```

Or download `docker-compose.yml` and follow the [deployment guide](https://github.com/aravindmyd/networth-tracker/blob/main/docs/DEPLOYMENT.md). Open `https://localhost:8443` and create the first household account.

The default Compose configuration pulls `aravindmdy/wealth-tracker:latest`.

## Image tags

| Tag | Tracks |
|---|---|
| `latest` | Latest stable release (`vX.Y.Z` tag without a prerelease suffix) |
| `X.Y.Z` | Release version, e.g. `0.1.0` |
| `X.Y` | Latest stable patch release in that minor line, e.g. `0.1` |
| `main` | Latest development build from the `main` branch |
| `sha-<short>` | Commit-pinned build for rollback and reproducibility |

Pin a release tag in production (`WT_VERSION=0.1.0` in `.env`). Use `main` only if you want the newest unreleased changes. Prerelease tags publish their exact semver version plus `sha-*` and never move `latest` or `X.Y`. Re-running an older stable release workflow can move `latest`/`X.Y` backwards; avoid re-running old release tags (prefer pinning exact `X.Y.Z` tags).

## Platforms

Published images are `linux/amd64,linux/arm64` only. On arm64 hosts (including a 64-bit Raspberry Pi), build from source using `docker-compose.build.yml`; see the deployment guide.

## Configuration, backups & documentation

- Configuration reference: <https://github.com/aravindmyd/networth-tracker/blob/main/docs/CONFIGURATION.md>
- Deployment, HTTPS and backup guide: <https://github.com/aravindmyd/networth-tracker/blob/main/docs/DEPLOYMENT.md>
- Import, export and host backups: <https://github.com/aravindmyd/networth-tracker/blob/main/docs/IMPORT_EXPORT.md>
- MCP server setup: <https://github.com/aravindmyd/networth-tracker/blob/main/docs/MCP_SERVER.md>
- Security policy: <https://github.com/aravindmyd/networth-tracker/blob/main/SECURITY.md>

Images contain the application only. Household data lives in PostgreSQL and the `wealthtracker_uploads` volume. Back up both (or use `scripts/backup.sh` / `scripts/restore.sh`) before upgrades.

## License

MIT; see <https://github.com/aravindmyd/networth-tracker/blob/main/LICENSE>.
