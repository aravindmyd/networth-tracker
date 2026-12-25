## Summary

<!-- What does this PR change and why? Link related issues with "Closes #123". -->

## Type of change

- [ ] Bug fix
- [ ] New feature
- [ ] Documentation / packaging / tooling
- [ ] Security hardening
- [ ] Refactor (no functional change)

## Verification

<!-- Commands run and manual checks performed. -->

- [ ] `just check` passes (ruff, mypy, pytest, SPA build/typecheck)
- [ ] Added/updated tests for behavior changes
- [ ] Tested affected UI at desktop and mobile widths (if UI changed)
- [ ] Tested packaging/Docker/Compose changes where applicable (`just package`, `just docker-build`)

## Migrations / configuration / docs

- [ ] No schema migration needed (or Alembic revision added and tested on PostgreSQL + SQLite)
- [ ] New/changed env vars documented in `.env.example` and `docs/CONFIGURATION.md`
- [ ] Updated relevant docs (`docs/`, `README.md`, `CHANGELOG.md`)
- [ ] No secrets, personal financial data, generated builds, databases or certificates committed
- [ ] Security impact considered (auth, CSRF, tenant isolation, money math, production guardrails)

## Notes for reviewers

<!-- Screenshots, trade-offs, follow-ups, anything reviewers should know. -->
