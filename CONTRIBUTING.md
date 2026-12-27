# Contributing to Wealth Tracker

Thanks for considering a contribution! Bug reports, documentation fixes, UI polish, tests and
new features are all welcome. This project is a private household finance tool, so changes
that affect money math, data safety, auth or privacy get extra review.

By participating you agree to follow our [Code of Conduct](CODE_OF_CONDUCT.md). Contributions
are licensed under the project's [MIT License](LICENSE).

## Ways to help

- **Report a bug:** use the bug report issue template. Include your deployment method
  (Docker Compose or local dev), browser/OS, steps to reproduce, expected vs actual result,
  and relevant log lines (never paste secrets or `.env` contents).
- **Request a feature:** open an issue describing the problem first, then the proposed
  solution. Check [`docs/LLD.md`](docs/LLD.md) to see if it is already on the roadmap.
- **Improve docs:** fixes to `README.md` or `docs/` are valuable; keep instructions tested.
- **Submit code:** pick an issue (or open one for larger changes), fork the repository, work
  on a branch, and open a pull request.
- **Report a security issue:** do **not** open a public issue; follow [`SECURITY.md`](SECURITY.md).

## Development setup

The full contributor guide is [`docs/DEVELOPMENT.md`](docs/DEVELOPMENT.md). The short version:

```sh
git clone <your-fork>
cd wealth-tracker
just dev        # .env + uv sync + Postgres + migrations + npm ci + API + Vite
```

Prerequisites: Python 3.12+, `uv`, Node 20.19+ (22 LTS), Docker (for dev Postgres), `just`.
You can also run the backend with SQLite without Docker (see the development guide).

Run the same checks CI runs before opening a PR:

```sh
just check      # ruff + mypy + pytest + UI build/typecheck
```

## Making changes

### Keep changes focused

- One logical change per pull request; avoid unrelated formatting churn.
- Match the existing code style and patterns (async SQLAlchemy services, Pydantic schemas,
  domain helpers, React function components, CSS classes in `styles.css`).
- Add or update tests for behavior changes. Bug fixes should include a regression test where
  practical.
- Update documentation when you change configuration, setup, APIs, deployment or user-facing
  behavior (`docs/`, `README.md`, `.env.example`, `CHANGELOG.md`).

### Backend (Python)

- Python 3.12, type hints, 120-char lines, `ruff` rules in `pyproject.toml`.
- Keep business rules in `src/wealthtracker/domain/` (pure, no I/O; mypy strict) and
  transactions/audit in `src/wealthtracker/services/`.
- Money is integer paise; use `domain/money.py` helpers (`paise`, `round_paise`) and
  `Decimal` for rates — never floats for money.
- Every household query must scope by the authenticated user's `household_id`.
- Financial mutations append an `activity_events` row (`services/audit.py`).
- Never log or return secrets/passwords; auth request fields use `SecretStr`.
- Schema changes require an Alembic migration in `migrations/versions/` (do not edit
  revisions already applied to shared databases). Test PostgreSQL compatibility and SQLite
  for tests; see [`docs/DEVELOPMENT.md`](docs/DEVELOPMENT.md#database-migrations).
- REST route changes should update the endpoint catalogue in `docs/LLD.md` and add
  integration tests (including cross-household isolation where relevant).

### Frontend (TypeScript / React)

- React 19 + TypeScript strict + Vite; no UI framework. Follow
  [`docs/DESIGN_GUIDE.md`](docs/DESIGN_GUIDE.md): clean white canvas, `#387ED1` primary,
  Inter typography, minimal bordered cards, defined colour tokens, mobile-first (breakpoints
  at 768px and 1024px; tokens in `apps/web/src/theme.css`).
- All API calls go through `apps/web/src/api.ts` so cookies/CSRF/401 handling stay consistent.
- API types are generated from the committed `apps/web/openapi.json` snapshot into
  `apps/web/src/generated/api.ts` (`npm run generate:api` in `apps/web`, or
  `npm --prefix apps/web run generate:api` at the root). Never hand-edit generated files;
  update backend schemas, regenerate, and run `npm run check:api`.
- Keep components typed, small and accessible (labels, keyboard focus, aria labels for
  meters/charts). Check desktop (1280px) and mobile (390px) layouts.
- `npm run build` runs `tsc --noEmit`; make sure it passes with no warnings.

### Documentation

- Markdown, wrap prose roughly at 80–100 columns for readability; use tables for references.
- Prefer relative links between repository files so docs work on any fork.
- Update `docs/CONFIGURATION.md` and `.env.example` together when adding a setting.
- Keep commands copy-pasteable; test them locally if you can.
- Do not commit generated screenshots, databases, `.env`, certificates or build output.

### Security-sensitive changes

Auth, session cookies, CSRF/Origin checks, rate limiting, MCP authentication, production
guardrails and dependency additions receive a security review. Mention threat-model impact
in the PR and update [`docs/SECURITY.md`](docs/SECURITY.md) when controls change. Avoid
weakening secure defaults; any opt-out must be explicit and documented.

## Commit and pull request process

1. Branch from `main` (e.g. `feat/month-end-reminders`, `fix/loan-csv-rounding`, `docs/home-lab`).
2. Write clear commit messages. Conventional prefixes (`feat:`, `fix:`, `docs:`, `test:`,
   `chore:`) are appreciated, not required. Explain *why* in the body when non-obvious.
3. Rebase or merge `main` if needed; resolve conflicts locally.
4. Open a PR using the template. Describe the change, link the issue (`Closes #123`), list
   verification steps (commands + manual checks), and call out migrations/config/security
   changes.
5. Ensure CI is green. A maintainer will review; keep discussions constructive and focused on
   the code. Squash-merge is used to keep `main` history readable.

Please avoid force-pushing during an active review unless asked; add commits to address
feedback.

## Releases (maintainers)

1. Ensure `main` is green and CHANGELOG has an entry for the release.
2. Bump the version in `pyproject.toml`, `apps/web/package.json`, and the FastAPI `version`
   in `src/wealthtracker/main.py` (and `cli._package_version` fallback if needed).
3. Tag `vX.Y.Z`; build artifacts: `just package` (wheel + sdist), `just docker-build`.
   Pushing `main` or a `v*` tag also triggers `.github/workflows/publish.yml` to publish the
   Docker image to GHCR and (when secrets are configured) Docker Hub; one-time Docker Hub
   repository/secrets setup is documented in [`docs/DEVELOPMENT.md`](docs/DEVELOPMENT.md#container-publishing-ghcr--docker-hub).
4. Update the GitHub release notes from [`CHANGELOG.md`](CHANGELOG.md) and attach the wheel
   if distributing Python packages.

## Getting help

Use GitHub Discussions or an issue for usage questions. For anything security-related, use the
private advisory process in [`SECURITY.md`](SECURITY.md). There is no guaranteed response time
(the project is maintained by volunteers), but we aim to acknowledge new issues and PRs within
a few days.

Thank you for helping make household finance a little more legible!
