set shell := ["sh", "-uc"]

default:
	@just --list

# --- Setup ---------------------------------------------------------------------------------

# Create .env from .env.example if missing (local development).
setup:
	@test -f .env || cp .env.example .env

# Resolve Python packages (including dev/test tools).
install:
	uv sync --extra dev

# Create .env with fresh secrets for Docker Compose / home-lab deployment.
bootstrap:
	./scripts/bootstrap.sh

# --- Local development ---------------------------------------------------------------------

# Start Postgres for local development (docker-compose.development.yml).
infra:
	docker compose -f docker-compose.development.yml up -d --wait

infra-down:
	docker compose -f docker-compose.development.yml down

# Apply database migrations.
migrate:
	uv run alembic upgrade head

# Generate a new migration (autogenerate).
revision msg:
	uv run alembic revision --autogenerate -m "{{msg}}"

# Frontend (React + Vite) tasks.
ui-install:
	cd apps/web && npm ci

ui-build: ui-install
	cd apps/web && npm run build

ui-test:
	cd apps/web && npm run test:navigation && npm run test:sw && npm run test:chart && npm run test:donut && npm run test:realestate && npm run test:classes && npm run test:ledger && npm run test:units && npm run test:summary && npm run test:deposits && npm run test:api && npm run test:invite && npm run test:fullbackup && npm run test:settings && npm run test:details && npm run test:editforms && npm run test:pwamobile

# Verify generated API types match the committed OpenAPI snapshot (Node-only; backend deps not needed).
ui-check-api:
	cd apps/web && npm run check:api:types

# Regenerate apps/web/openapi.json and apps/web/src/generated/api.ts from the FastAPI app.
ui-generate-api:
	cd apps/web && npm run generate:api

# Browser E2E against the built single-port SPA (temp SQLite, no live network/email/jobs).
# In a sandbox without Playwright browsers, set PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH=/usr/bin/chromium.
e2e:
	cd apps/web && npm run test:e2e

ui-dev:
	cd apps/web && npm run dev -- --host 0.0.0.0 --port 5173

# env + packages + Postgres + migrations + UI deps, then API (:8000) and UI (:5173) together.
dev: setup install infra migrate ui-install
	@api_pid=""; ui_pid=""; cleanup() { [ -n "$api_pid" ] && kill "$api_pid" 2>/dev/null || true; [ -n "$ui_pid" ] && kill "$ui_pid" 2>/dev/null || true; }; trap cleanup EXIT INT TERM; uv run uvicorn wealthtracker.main:app --reload --host 0.0.0.0 --port 8000 & api_pid=$!; (cd apps/web && npm run dev -- --host 0.0.0.0 --port 5173) & ui_pid=$!; wait

# Backend + built SPA on one port (:8000).
serve: ui-build
	uv run uvicorn wealthtracker.main:app --host 0.0.0.0 --port 8000

# --- Checks --------------------------------------------------------------------------------

test:
	uv run pytest -q

test-cov:
	uv run pytest --cov=wealthtracker --cov-report=term-missing

lint:
	uv run ruff check .

format:
	uv run ruff format .

typecheck:
	uv run mypy src

# Run the full local check suite used by CI.
check: lint typecheck test ui-check-api ui-test ui-build

# --- Packaging -----------------------------------------------------------------------------

# Build Python wheel + sdist (the build hook builds the SPA and bundles migrations).
package:
	uv build

# Build the Docker image.
docker-build:
	docker build -t wealth-tracker:latest .

# Try the image with a throwaway SQLite database (no Postgres needed).
docker-run: docker-build
	docker run --rm -p 8000:8000 -e WT_ENVIRONMENT=development -e WT_DATABASE_URL=sqlite+aiosqlite:////tmp/wealthtracker.db -e WT_AUTO_CREATE_TABLES=true wealth-tracker:latest

# --- Home lab (Docker Compose) -------------------------------------------------------------

# Build from source and start the home-lab stack (app + Postgres + Caddy HTTPS).
up: bootstrap
	docker compose -f docker-compose.yml -f docker-compose.build.yml up -d --build

# Pull the published Docker Hub image (override WT_IMAGE for GHCR) and start the stack.
up-image:
	docker compose up -d

down:
	docker compose -f docker-compose.yml -f docker-compose.build.yml down

logs:
	docker compose -f docker-compose.yml -f docker-compose.build.yml logs -f app caddy

ps:
	docker compose -f docker-compose.yml -f docker-compose.build.yml ps

# Back up the Postgres database to backups/ (retention: WT_BACKUP_KEEP_DAYS=30).
backup:
	./scripts/backup.sh

# Restore a backup: just restore backups/wealthtracker-YYYYmmdd-HHMMSS.sql.gz
restore file:
	./scripts/restore.sh {{file}}

# Compose smoke test + backup/restore validation (requires Docker daemon; see docs/OPERATIONS.md).
smoke-compose:
	./scripts/smoke_compose.sh

# Probe an existing staging/public deployment (set WT_SMOKE_BASE_URL, optional credentials).
smoke-staging:
	@test -n "$$WT_SMOKE_BASE_URL" || (echo "Set WT_SMOKE_BASE_URL=https://your-host first" >&2; exit 2)
	./scripts/smoke_compose.sh
