# syntax=docker/dockerfile:1.7

# --- Stage 1: build the React SPA ---------------------------------------------------------
FROM --platform=$BUILDPLATFORM node:26-alpine AS web
WORKDIR /web
COPY apps/web/package.json apps/web/package-lock.json ./
RUN npm ci
COPY apps/web/ ./
RUN npm run build

# --- Stage 2: runtime ---------------------------------------------------------------------
FROM python:3.15-slim AS runtime

# uv is pinned for reproducible installs.
COPY --from=ghcr.io/astral-sh/uv:0.14.0 /uv /uvx /bin/

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PATH="/app/.venv/bin:$PATH"

WORKDIR /app

RUN groupadd --system --gid 10001 wealthtracker \
    && useradd --system --uid 10001 --gid wealthtracker --create-home --home-dir /home/wealthtracker wealthtracker

# Install Python dependencies and the project (editable in the image so /app/src is used).
# The build hook builds the SPA normally; here the web stage already produced apps/web/dist.
COPY pyproject.toml uv.lock README.md LICENSE hatch_build.py ./
COPY src ./src
COPY alembic.ini ./
COPY migrations ./migrations
COPY --from=web /web/dist ./apps/web/dist
COPY scripts/docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh

RUN chmod +x /usr/local/bin/docker-entrypoint.sh \
    && WT_SKIP_WEB_BUILD=1 uv sync --frozen --no-dev \
    && mkdir -p /data/uploads \
    && chown -R wealthtracker:wealthtracker /app /data/uploads

USER wealthtracker

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=15s --start-period=30s --retries=5 \
    CMD ["python", "-c", "import os, sys, urllib.request; t = float(os.environ.get('WT_READINESS_TIMEOUT_SECONDS', '3')) + 2.0; req = urllib.request.Request('http://127.0.0.1:8000/ready', headers={'X-Forwarded-Proto': 'https'}); sys.exit(0 if urllib.request.urlopen(req, timeout=t).status == 200 else 1)"]

ENTRYPOINT ["docker-entrypoint.sh"]
CMD ["wealth-tracker", "serve", "--host", "0.0.0.0", "--port", "8000"]
