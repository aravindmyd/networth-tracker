# Security policy

Wealth Tracker handles personal financial data and is intended to be self-hosted privately.
We take security reports seriously and appreciate responsible disclosure.

## Reporting a vulnerability

**Please do not open a public issue, discussion or pull request for a security problem.**

Use GitHub's private vulnerability reporting for this repository:

1. On the repository page, open **Security → Advisories → Report a vulnerability**
   (GitHub may also show a "Report a vulnerability" button under the Security tab).
2. Include:
   - a description of the issue and its impact;
   - steps to reproduce or a proof of concept (redact personal data/secrets);
   - affected version/commit and deployment mode (Docker Compose, local dev, reverse proxy);
   - any suggested fix or mitigation.

If GitHub private advisories are unavailable, contact the maintainer privately via their
GitHub profile (`@aravindmyd`) rather than posting details publicly.

Please give us a reasonable opportunity to investigate and release a fix before public
disclosure. This is a volunteer-maintained project; we will acknowledge reports as soon as
practical and keep you updated through the advisory. We do not currently offer a bug bounty.

## Supported versions

The `main` branch and the latest release receive security fixes. Older releases, forks and
unpatched deployments are not supported. If you self-host, track releases/commits and rebuild
your image after security updates.

## Security model and documentation

The full security model — password transport (HTTPS + server-side Argon2id), password policy,
session cookies, CSRF/Origin checks, login throttling, security headers/CSP, production
guardrails, MCP OAuth 2.1/static-fallback authentication, and the list of still-pending controls — is documented in
**[`docs/SECURITY.md`](docs/SECURITY.md)**.

Deployment hardening checklist (TLS, secrets, MCP exposure, backups) is in
**[`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md#security-checklist-for-self-hosting)**.

### Important current limitations (0.1.x)

- **MCP authentication supports OAuth 2.1** (PKCE, scoped `wealth:read`/`wealth:write`,
  consent screen, hashed/rotating/revocable tokens, household binding) plus an optional
  shared static bearer token (`WT_MCP_AUTH_TOKEN`) for compatibility. Production requires an
  explicit https `WT_PUBLIC_BASE_URL`; dynamic registration is unauthenticated by design but
  rate limited/body capped. **Settings → Agent access** reviews/revokes OAuth grants and
  manages hashed, scoped, household-bound REST agent tokens (`Authorization: Bearer` on
  domain `/api/v1` endpoints). Keep MCP behind TLS/network controls until reviewed, or set
  `WT_MCP_ENABLED=false`.
- **Single owner login per household.** User invites, separate family member logins,
  password reset and TOTP 2FA are not implemented yet.
- **Run behind HTTPS.** Production mode forces `Secure` cookies and HTTPS redirect; do not
  expose plain HTTP or the raw app port to untrusted networks.
- **Login throttling is in-process** and assumes a single app worker. Multiple workers need a
  shared limiter (planned).
- **No application-level backup/export yet**; use `scripts/backup.sh` for PostgreSQL backups
  and store them securely (they contain all financial data).
- **Default Compose setup uses Caddy** with either `localhost` (internal CA) or a configured
  domain. Verify the certificate and hostname before entering real data.

## Safe harbor

We support good-faith security research that avoids privacy violations, data destruction,
service disruption and social engineering, and that only tests against deployments you own or
have explicit permission to test. Report findings privately as above; we will not pursue legal
action for accidental, good-faith issues reported promptly and responsibly.

## Dependency and supply-chain notes

- Python dependencies are locked in `uv.lock`; Node dependencies in `apps/web/package-lock.json`.
- The Docker image installs from the lockfile with `uv sync --frozen --no-dev`, runs as a
  non-root user (UID 10001), and ships no development dependencies.
- Do not commit `.env`, backups, certificates, database files or build artifacts; they are
  listed in `.gitignore` and `.dockerignore`.
- Dependabot checks weekly for dependency updates, and the CI security workflow runs
  `pip-audit`, `npm audit`, Trivy container scanning and SBOM generation. Trivy SARIF is
  uploaded as a workflow artifact; GitHub Code Scanning ingestion is opt-in via repository
  variable `ENABLE_CODE_SCANNING=true` and currently disabled. See
  [`docs/SECURITY.md`](docs/SECURITY.md#dependency-and-supply-chain-scanning).
