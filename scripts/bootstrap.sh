#!/bin/sh
# Create .env with freshly generated secrets for Docker Compose / home-lab deployment.
# Existing .env files are never overwritten. For an interactive install that also starts
# the stack, use ./install.sh.
set -eu
umask 077

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
ENV_FILE=${ENV_FILE:-"$ROOT/.env"}

if [ -e "$ENV_FILE" ]; then
    echo "Using existing $ENV_FILE (not modified)."
    echo "Delete it and re-run this script if you want freshly generated secrets."
    exit 0
fi

random_hex() {
    if command -v od >/dev/null 2>&1; then
        od -An -tx1 -N "$1" /dev/urandom | tr -d ' \n'
    elif command -v openssl >/dev/null 2>&1; then
        openssl rand -hex "$1"
    else
        echo "Error: need 'od' or 'openssl' to generate random secrets." >&2
        exit 1
    fi
}

secret_key=$(random_hex 32)
postgres_password=$(random_hex 18)
mcp_token=$(random_hex 32)
wt_domain=${WT_DOMAIN:-localhost}
wt_https_port=${WT_HTTPS_PORT:-8443}
if [ "$wt_https_port" = "443" ]; then
    public_base_url="https://${wt_domain}"
else
    public_base_url="https://${wt_domain}:${wt_https_port}"
fi

tmp_file="${ENV_FILE}.tmp.$$"
trap 'rm -f "$tmp_file"' EXIT HUP INT TERM

awk \
    -v secret_key="$secret_key" \
    -v postgres_password="$postgres_password" \
    -v mcp_token="$mcp_token" \
    -v public_base_url="$public_base_url" '
    /^WT_SECRET_KEY=/ {
        print "WT_SECRET_KEY=" secret_key
        next
    }
    /^POSTGRES_PASSWORD=/ {
        print "POSTGRES_PASSWORD=" postgres_password
        next
    }
    /^WT_MCP_AUTH_TOKEN=/ {
        print "WT_MCP_AUTH_TOKEN=" mcp_token
        next
    }
    /^WT_PUBLIC_BASE_URL=/ {
        print "WT_PUBLIC_BASE_URL=" public_base_url
        next
    }
    /^WT_DATABASE_URL=/ {
        line = $0
        sub(/:\/\/[^:@\/]+:[^@\/]+@/, "://wealth:" postgres_password "@", line)
        print line
        next
    }
    { print }
' "$ROOT/.env.example" > "$tmp_file"

mv "$tmp_file" "$ENV_FILE"
chmod 600 "$ENV_FILE"

cat <<EOF
Created $ENV_FILE with fresh secrets (mode 600).

Next steps:
  # Pull the Docker Hub image (available after maintainer setup and first publish):
  docker compose up -d
  # Or pull the GHCR mirror until Docker Hub is published:
  WT_IMAGE=ghcr.io/aravindmyd/networth-tracker docker compose up -d
  # Or build the image locally from source:
  docker compose -f docker-compose.yml -f docker-compose.build.yml up -d --build
  Open https://localhost:8443 (accept the local Caddy certificate) or your configured
  WT_DOMAIN / WT_HTTPS_PORT.

Until the Docker Hub repository is set up and .github/workflows/publish.yml succeeds,
set WT_IMAGE=ghcr.io/aravindmyd/networth-tracker in .env or use the source build above.
For the interactive home-lab installer (pulls an available image, falls back to GHCR or a
source build, writes .env and starts the stack), use ./install.sh instead.

Docker Compose enables MCP by default. The bearer token is WT_MCP_AUTH_TOKEN in $ENV_FILE;
set WT_MCP_ENABLED=false there if you do not need MCP.
EOF
