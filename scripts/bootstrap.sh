#!/bin/sh
# Create .env with freshly generated secrets for Docker Compose / home-lab deployment.
# Existing .env files are never overwritten.
set -eu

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

tmp_file="${ENV_FILE}.tmp.$$"
trap 'rm -f "$tmp_file"' EXIT HUP INT TERM

awk \
    -v secret_key="$secret_key" \
    -v postgres_password="$postgres_password" \
    -v mcp_token="$mcp_token" '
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
  docker compose up -d --build
  Open https://localhost (accept the local Caddy certificate) or your configured WT_DOMAIN.

Docker Compose enables MCP by default. The bearer token is WT_MCP_AUTH_TOKEN in $ENV_FILE;
set WT_MCP_ENABLED=false there if you do not need MCP.
EOF
