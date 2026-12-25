set shell := ["sh", "-uc"]

default:
	@just --list

# Bootstrap: create .env from the example if missing.
setup:
	@test -f .env || cp .env.example .env

# Resolve Python packages.
install:
	uv sync --extra dev

# Resolve infrastructure (Postgres via docker compose).
infra:
	docker compose up -d --wait

infra-down:
	docker compose down

# Apply DB migrations.
migrate:
	uv run alembic upgrade head

# Generate a new migration (autogenerate).
revision msg:
	uv run alembic revision --autogenerate -m "{{msg}}"

# Frontend (React + Vite) tasks.
ui-install:
	cd apps/web && npm install

ui-build: ui-install
	cd apps/web && npm run build

ui-dev:
	cd apps/web && npm run dev -- --host 0.0.0.0 --port 5173

# Everything: env + packages + infra + migrations + UI deps, then API (:8000) and UI (:5173) together.
dev: setup install infra migrate ui-install
	@api_pid=""; ui_pid=""; cleanup() { [ -n "$api_pid" ] && kill "$api_pid" 2>/dev/null || true; [ -n "$ui_pid" ] && kill "$ui_pid" 2>/dev/null || true; }; trap cleanup EXIT INT TERM; uv run uvicorn wealthtracker.main:app --reload --host 0.0.0.0 --port 8000 & api_pid=$!; (cd apps/web && npm run dev -- --host 0.0.0.0 --port 5173) & ui_pid=$!; wait

# Backend + built SPA on one port (:8000).
serve: ui-build
	uv run uvicorn wealthtracker.main:app --host 0.0.0.0 --port 8000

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

docker-build:
	docker build -t wealth-tracker:latest .

docker-run:
	docker run --rm -p 8000:8000 --env-file .env wealth-tracker:latest
