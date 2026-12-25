# syntax=docker/dockerfile:1
FROM node:24-alpine AS web
WORKDIR /web
COPY apps/web/package*.json ./
RUN npm ci
COPY apps/web ./
RUN npm run build

FROM python:3.12-slim AS base
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app

# Install uv (pinned, static binary)
COPY --from=ghcr.io/astral-sh/uv:0.14.0 /uv /uvx /bin/

# Install Python dependencies first for better layer caching.
COPY pyproject.toml uv.lock ./
COPY src ./src
RUN uv sync --frozen --no-dev

# Copy the rest of the application, then the built SPA.
COPY . .
COPY --from=web /web/dist ./apps/web/dist

EXPOSE 8000
CMD ["uv", "run", "uvicorn", "wealthtracker.main:app", "--host", "0.0.0.0", "--port", "8000"]
