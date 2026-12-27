#!/bin/sh
# Repeatable smoke test for the Wealth Tracker Compose stack and backup/restore path.
#
# Local mode (default): builds a throwaway image (unless WT_SMOKE_SKIP_BUILD=1), starts the
# app+db+redis+caddy Compose stack in a temp directory with fresh secrets, waits for /ready
# over HTTPS, registers/logs in, creates an asset + document upload, runs scripts/backup.sh,
# mutates data, runs scripts/restore.sh, and verifies the pre-backup data/uploads and normal
# login still work after restore. Checks X-Request-ID propagation and structured JSON logs.
# Requires Docker Engine + Compose v2 (daemon must be running). Copies backup.sh/restore.sh
# and alert.sh into the temp project scripts dir. Cleans up (tears down the temp
# stack/volumes and removes the temp directory) unless WT_SMOKE_KEEP=1 (which retains BOTH
# the running stack and the temp directory for debugging; teardown command is printed). If
# teardown itself fails, the temp directory is retained and its path printed for manual cleanup.
#
# External/staging mode: set WT_SMOKE_BASE_URL=https://staging.example.com to probe an existing
# deployment without Docker (checks /health, /ready status + checks.database/rate_limit_store,
# SPA shell, 401 API + security headers, X-Request-ID echo, /ready/ no-store, and optional
# login with WT_SMOKE_EMAIL/WT_SMOKE_PASSWORD). Optional WT_SMOKE_HTTP_URL (http:// URL
# without credentials/query/fragment) asserts an HTTP -> HTTPS redirect. URLs must be HTTPS
# except loopback (WT_SMOKE_ALLOW_HTTP=1 permits http:// loopback targets); use
# WT_SMOKE_INSECURE=1 for a self-signed staging certificate. URLs are not printed in logs.
#
# Environment tunables:
#   WT_SMOKE_IMAGE (wealth-tracker:smoke), WT_SMOKE_SKIP_BUILD=1, WT_SMOKE_KEEP=1 (retain
#   running stack + temp dir), WT_SMOKE_HTTPS_PORT / WT_SMOKE_APP_PORT (default random free
#   ports), WT_SMOKE_TIMEOUT (seconds to wait for /ready, default 180),
#   WT_SMOKE_BASE_URL, WT_SMOKE_HTTP_URL, WT_SMOKE_INSECURE, WT_SMOKE_ALLOW_HTTP,
#   WT_SMOKE_EMAIL, WT_SMOKE_PASSWORD.
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
MODE="local"
TEMP_DIR=""
COMPOSE_CREATED=0
WT_SMOKE_PROJECT=""
WT_SMOKE_KEEP=${WT_SMOKE_KEEP:-0}
WT_SMOKE_TIMEOUT=${WT_SMOKE_TIMEOUT:-180}
CURL_TLS_FLAGS=""
BASE_URL=""

log() {
    printf '[smoke] %s\n' "$1"
}

fail() {
    printf '[smoke] FAIL: %s\n' "$1" >&2
    exit 1
}

cleanup() {
    status=$?
    if [ -n "$TEMP_DIR" ] && [ -d "$TEMP_DIR" ]; then
        if [ "$MODE" = "local" ] && [ "$COMPOSE_CREATED" = "1" ] && [ -n "$WT_SMOKE_PROJECT" ]; then
            if [ "$status" -ne 0 ]; then
                printf '%s\n' "--- compose logs (tail) ---" >&2
                (cd "$TEMP_DIR" && docker compose -p "$WT_SMOKE_PROJECT" logs --no-color --tail=120 app db 2>&1) >&2 || true
            fi
            if [ "$WT_SMOKE_KEEP" = "1" ]; then
                printf '[smoke] keeping running stack + temp dir %s (WT_SMOKE_KEEP=1)\n' "$TEMP_DIR" >&2
                printf '[smoke] teardown: cd %s && docker compose -p %s down -v --remove-orphans\n' "$TEMP_DIR" "$WT_SMOKE_PROJECT" >&2
                return "$status"
            fi
            if ! (cd "$TEMP_DIR" && docker compose -p "$WT_SMOKE_PROJECT" down -v --remove-orphans >/dev/null 2>&1); then
                printf '[smoke] warning: compose down failed for %s; retaining temp directory %s (inspect/cleanup manually)\n' "$WT_SMOKE_PROJECT" "$TEMP_DIR" >&2
                return "$status"
            fi
        fi
        if [ "$WT_SMOKE_KEEP" = "1" ] && [ "$MODE" = "local" ] && [ "$COMPOSE_CREATED" = "1" ]; then
            return "$status"
        fi
        rm -rf "$TEMP_DIR"
    fi
    return "$status"
}

trap cleanup EXIT
trap 'exit 1' HUP INT TERM

require_curl() {
    command -v curl >/dev/null 2>&1 || fail "curl is required"
}

random_hex() {
    bytes=$1
    if command -v openssl >/dev/null 2>&1; then
        openssl rand -hex "$bytes"
    else
        od -An -tx1 -N "$bytes" /dev/urandom | tr -d ' \n'
    fi
}

pick_port() {
    if command -v python3 >/dev/null 2>&1; then
        python3 - <<'PY'
import socket
with socket.socket() as s:
    s.bind(("127.0.0.1", 0))
    print(s.getsockname()[1])
PY
    else
        printf '0\n'
    fi
}

http_status() {
    url=$1
    shift
    if [ -n "$CURL_TLS_FLAGS" ]; then
        curl -sS $CURL_TLS_FLAGS --max-time 10 -o /dev/null -w '%{http_code}' "$@" "$url" || true
    else
        curl -sS --max-time 10 -o /dev/null -w '%{http_code}' "$@" "$url" || true
    fi
}

wait_for_ready() {
    label=$1
    waited=0
    while [ "$waited" -lt "$WT_SMOKE_TIMEOUT" ]; do
        code=$(http_status "$BASE_URL/ready")
        if [ "$code" = "200" ]; then
            log "$label ready after ${waited}s"
            return 0
        fi
        sleep 2
        waited=$((waited + 2))
    done
    fail "$label did not become ready within ${WT_SMOKE_TIMEOUT}s (last HTTP $code)"
}

validate_external_base_url() {
    url=$1
    if printf '%s' "$url" | grep -q '[[:space:]@?#]'; then
        fail "WT_SMOKE_BASE_URL must be an http(s) origin URL without credentials, whitespace, query or fragment"
    fi
    case "$url" in
        https://*) ;;
        http://127.0.0.1|http://127.0.0.1:*|http://127.0.0.1/*|http://127.0.0.1:*/*|http://localhost|http://localhost:*|http://localhost/*|http://localhost:*/*|http://\[::1\]|http://\[::1\]:*|http://\[::1\]/*|http://\[::1\]:*/*)
            [ "${WT_SMOKE_ALLOW_HTTP:-0}" = "1" ] || fail "WT_SMOKE_BASE_URL must use https:// (set WT_SMOKE_ALLOW_HTTP=1 only for loopback HTTP targets)"
            ;;
        http://*) fail "WT_SMOKE_BASE_URL must use https:// except for loopback targets" ;;
        *) fail "WT_SMOKE_BASE_URL must be an http(s) URL" ;;
    esac
}

validate_external_http_url() {
    url=$1
    if printf '%s' "$url" | grep -q '[[:space:]@?#]'; then
        fail "WT_SMOKE_HTTP_URL must be an http(s) URL without credentials, whitespace, query or fragment"
    fi
    case "$url" in
        http://*) ;;
        https://*) fail "WT_SMOKE_HTTP_URL must be an http:// URL to assert redirect-to-HTTPS" ;;
        *) fail "WT_SMOKE_HTTP_URL must be an http:// URL" ;;
    esac
}

smoke_external() {
    MODE="external"
    BASE_URL=${WT_SMOKE_BASE_URL%/}
    validate_external_base_url "$BASE_URL"
    if [ -n "${WT_SMOKE_HTTP_URL:-}" ]; then
        validate_external_http_url "${WT_SMOKE_HTTP_URL%/}"
    fi
    require_curl
    if [ "${WT_SMOKE_INSECURE:-0}" = "1" ]; then
        CURL_TLS_FLAGS="-k"
    fi
    TEMP_DIR=$(mktemp -d "${TMPDIR:-/tmp}/wealthtracker-smoke-ext.XXXXXX")
    headers="$TEMP_DIR/headers.txt"
    body="$TEMP_DIR/body.txt"

    log "external target probe starting (URL redacted from logs)"
    code=$(curl -sS $CURL_TLS_FLAGS --max-time 10 -D "$headers" -o "$body" -w '%{http_code}' \
        -H "X-Request-ID: smoke-ext-ready-1" "$BASE_URL/ready")
    [ "$code" = "200" ] || fail "GET /ready returned HTTP $code"
    grep -Eq '"status"[[:space:]]*:[[:space:]]*"ready"' "$body" || fail "/ready response missing ready status"
    grep -Eq '"database"[[:space:]]*:[[:space:]]*"ok"' "$body" || fail "/ready response database check not ok"
    grep -Eq '"rate_limit_store"[[:space:]]*:[[:space:]]*"ok"' "$body" || fail "/ready response rate-limit store check not ok"
    grep -Eiq '^x-request-id:[[:space:]]*smoke-ext-ready-1' "$headers" || fail "/ready did not echo X-Request-ID"
    grep -Eiq '^cache-control:[[:space:]]*no-store' "$headers" || fail "/ready missing Cache-Control: no-store"
    grep -Eiq '^x-content-type-options:[[:space:]]*nosniff' "$headers" || fail "/ready missing nosniff"

    headers="$TEMP_DIR/ready-slash-headers.txt"
    code=$(curl -sS $CURL_TLS_FLAGS --max-time 10 -D "$headers" -o /dev/null -w '%{http_code}' "$BASE_URL/ready/")
    case "$code" in
        200|301|302|307|308) ;;
        *) fail "GET /ready/ returned unexpected HTTP $code" ;;
    esac
    grep -Eiq '^cache-control:[[:space:]]*no-store' "$headers" || fail "/ready/ missing Cache-Control: no-store"

    code=$(curl -sS $CURL_TLS_FLAGS --max-time 10 -o "$body" -w '%{http_code}' "$BASE_URL/health")
    [ "$code" = "200" ] || fail "GET /health returned HTTP $code"
    grep -Eq '"status"[[:space:]]*:[[:space:]]*"ok"' "$body" || fail "/health response missing ok status"

    code=$(curl -sS $CURL_TLS_FLAGS --max-time 10 -o "$body" -w '%{http_code}' "$BASE_URL/")
    [ "$code" = "200" ] || fail "GET / returned HTTP $code"
    grep -q 'id="root"' "$body" || fail "/ did not serve the SPA shell"
    grep -q '/assets/' "$body" || fail "SPA shell missing built asset reference"

    headers="$TEMP_DIR/api-headers.txt"
    code=$(curl -sS $CURL_TLS_FLAGS --max-time 10 -D "$headers" -o /dev/null -w '%{http_code}' \
        "$BASE_URL/api/v1/auth/me")
    [ "$code" = "401" ] || fail "unauthenticated GET /api/v1/auth/me returned HTTP $code (expected 401)"
    grep -Eiq '^cache-control:[[:space:]]*no-store' "$headers" || fail "API response missing Cache-Control: no-store"
    grep -Eiq '^x-content-type-options:[[:space:]]*nosniff' "$headers" || fail "API response missing nosniff"
    grep -Eiq '^x-frame-options:[[:space:]]*deny' "$headers" || fail "API response missing X-Frame-Options: DENY"

    if [ -n "${WT_SMOKE_HTTP_URL:-}" ]; then
        http_base=${WT_SMOKE_HTTP_URL%/}
        headers="$TEMP_DIR/http-headers.txt"
        code=$(curl -sS --max-time 10 -D "$headers" -o /dev/null -w '%{http_code}' "$http_base/ready" || true)
        case "$code" in
            301|302|307|308) ;;
            *) fail "HTTP URL did not redirect to HTTPS (got HTTP ${code:-000})" ;;
        esac
        grep -Eiq '^location:[[:space:]]*https://' "$headers" || fail "HTTP redirect Location is not https"
    fi

    if [ -n "${WT_SMOKE_EMAIL:-}" ] || [ -n "${WT_SMOKE_PASSWORD:-}" ]; then
        [ -n "${WT_SMOKE_EMAIL:-}" ] && [ -n "${WT_SMOKE_PASSWORD:-}" ] || fail "set both WT_SMOKE_EMAIL and WT_SMOKE_PASSWORD for authenticated staging checks"
        command -v python3 >/dev/null 2>&1 || fail "python3 is required for the optional staging login check"
        payload="$TEMP_DIR/login.json"
        WT_SMOKE_EMAIL="$WT_SMOKE_EMAIL" WT_SMOKE_PASSWORD="$WT_SMOKE_PASSWORD" python3 - "$payload" <<'PY'
import json, os, sys
with open(sys.argv[1], "w", encoding="utf-8") as handle:
    json.dump({"email": os.environ["WT_SMOKE_EMAIL"], "password": os.environ["WT_SMOKE_PASSWORD"]}, handle)
PY
        cookies="$TEMP_DIR/cookies.txt"
        code=$(curl -sS $CURL_TLS_FLAGS --max-time 10 -c "$cookies" -H 'Content-Type: application/json' \
            --data-binary "@$payload" -o "$TEMP_DIR/login-response.json" -w '%{http_code}' \
            "$BASE_URL/api/v1/auth/login")
        rm -f "$payload"
        [ "$code" = "200" ] || fail "login returned HTTP $code"
        code=$(curl -sS $CURL_TLS_FLAGS --max-time 10 -b "$cookies" -o /dev/null -w '%{http_code}' \
            "$BASE_URL/api/v1/networth")
        rm -f "$cookies"
        [ "$code" = "200" ] || fail "authenticated GET /api/v1/networth returned HTTP $code"
        log "staging login + authenticated API check passed"
    fi
    log "external smoke checks passed"
}

smoke_local() {
    MODE="local"
    require_curl
    command -v docker >/dev/null 2>&1 || fail "docker CLI is required"
    docker info >/dev/null 2>&1 || fail "Docker daemon is not available; use WT_SMOKE_BASE_URL for staging checks instead"
    docker compose version >/dev/null 2>&1 || fail "Docker Compose v2 is required"

    image=${WT_SMOKE_IMAGE:-wealth-tracker:smoke}
    if [ "${WT_SMOKE_SKIP_BUILD:-0}" != "1" ]; then
        log "building smoke image $image"
        docker build -t "$image" "$ROOT" >/dev/null
    else
        docker image inspect "$image" >/dev/null 2>&1 || fail "image $image is not present and WT_SMOKE_SKIP_BUILD=1"
    fi
    case "$image" in
        *:*) image_repo=${image%:*}; image_tag=${image##*:} ;;
        *) image_repo=$image; image_tag=latest ;;
    esac

    https_port=${WT_SMOKE_HTTPS_PORT:-}
    app_port=${WT_SMOKE_APP_PORT:-}
    if [ -z "$https_port" ]; then
        https_port=$(pick_port)
        [ "$https_port" != "0" ] || https_port=18443
    fi
    if [ -z "$app_port" ]; then
        app_port=$(pick_port)
        [ "$app_port" != "0" ] || app_port=18000
    fi
    [ "$https_port" != "$app_port" ] || fail "WT_SMOKE_HTTPS_PORT and WT_SMOKE_APP_PORT must differ"

    TEMP_DIR=$(mktemp -d "${TMPDIR:-/tmp}/wealthtracker-smoke.XXXXXX")
    WT_SMOKE_PROJECT="wealth-tracker-smoke-$$"
    COMPOSE_CREATED=1
    mkdir -p "$TEMP_DIR/scripts"
    cp "$ROOT/docker-compose.yml" "$TEMP_DIR/docker-compose.yml"
    cp "$ROOT/scripts/backup.sh" "$ROOT/scripts/restore.sh" "$ROOT/scripts/alert.sh" "$TEMP_DIR/scripts/"
    chmod +x "$TEMP_DIR/scripts/backup.sh" "$TEMP_DIR/scripts/restore.sh" "$TEMP_DIR/scripts/alert.sh"
    secret_key=$(random_hex 32)
    db_password=$(random_hex 18)
    mcp_token=""
    if command -v openssl >/dev/null 2>&1 || [ -r /dev/urandom ]; then
        mcp_token=$(random_hex 32)
    fi
    cat > "$TEMP_DIR/.env" <<EOF
WT_DOMAIN=localhost
WT_HTTPS_PORT=$https_port
WT_APP_PORT=$app_port
WT_SECRET_KEY=$secret_key
POSTGRES_USER=wealth
POSTGRES_DB=wealthtracker
POSTGRES_PASSWORD=$db_password
WT_PUBLIC_BASE_URL=https://localhost:$https_port
WT_MCP_AUTH_TOKEN=$mcp_token
WT_IMAGE=$image_repo
WT_VERSION=$image_tag
WT_LOG_FORMAT=json
WT_LOG_LEVEL=INFO
WT_ALERT_WEBHOOK_URL=
WT_ERROR_TRACKING_DSN=
WT_ERROR_TRACKING_WEBHOOK_URL=
EOF
    chmod 600 "$TEMP_DIR/.env"
    COMPOSE_PROJECT_NAME=$WT_SMOKE_PROJECT
    export COMPOSE_PROJECT_NAME
    CURL_TLS_FLAGS="-k"
    BASE_URL="https://localhost:$https_port"
    # Must not contain the email local part ("smoke") or the account name.
    password="LedgerVault#2026"
    email="smoke@example.test"

    log "starting Compose stack ($WT_SMOKE_PROJECT)"
    (cd "$TEMP_DIR" && docker compose -p "$WT_SMOKE_PROJECT" up -d) >/dev/null
    wait_for_ready "compose stack"

    responses="$TEMP_DIR/responses"
    mkdir -p "$responses"
    headers="$responses/headers.txt"
    code=$(curl -sS $CURL_TLS_FLAGS --max-time 10 -D "$headers" -o "$responses/ready.json" -w '%{http_code}' \
        -H "X-Request-ID: smoke-ready-1" "$BASE_URL/ready")
    [ "$code" = "200" ] || fail "GET /ready returned HTTP $code"
    grep -Eq '"status"[[:space:]]*:[[:space:]]*"ready"' "$responses/ready.json" || fail "/ready missing ready status"
    grep -Eq '"database"[[:space:]]*:[[:space:]]*"ok"' "$responses/ready.json" || fail "/ready database check not ok"
    grep -Eq '"rate_limit_store"[[:space:]]*:[[:space:]]*"ok"' "$responses/ready.json" || fail "/ready rate-limit store check not ok"
    grep -Eiq '^x-request-id:[[:space:]]*smoke-ready-1' "$headers" || fail "/ready did not echo X-Request-ID"
    code=$(curl -sS $CURL_TLS_FLAGS --max-time 10 -o "$responses/health.json" -w '%{http_code}' "$BASE_URL/health")
    [ "$code" = "200" ] || fail "GET /health returned HTTP $code"

    cookies="$TEMP_DIR/cookies.txt"
    cat > "$responses/register.json" <<EOF
{"household_name":"Smoke Household","name":"Smoke Owner","email":"$email","password":"$password"}
EOF
    code=$(curl -sS $CURL_TLS_FLAGS --max-time 10 -c "$cookies" -H 'Content-Type: application/json' \
        --data-binary "@$responses/register.json" -o "$responses/register-out.json" -w '%{http_code}' \
        "$BASE_URL/api/v1/auth/register")
    [ "$code" = "200" ] || fail "register returned HTTP $code"
    csrf=$(sed -n 's/.*"csrf_token":"\([^"]*\)".*/\1/p' "$responses/register-out.json")
    [ -n "$csrf" ] || fail "register response did not include csrf_token"

    cat > "$responses/asset.json" <<EOF
{"category":"cash","name":"Smoke cash","invested_paise":12345,"current_value_paise":12345}
EOF
    code=$(curl -sS $CURL_TLS_FLAGS --max-time 10 -b "$cookies" -H 'Content-Type: application/json' \
        -H "X-CSRF-Token: $csrf" --data-binary "@$responses/asset.json" \
        -o "$responses/asset-out.json" -w '%{http_code}' "$BASE_URL/api/v1/assets")
    [ "$code" = "200" ] || fail "create asset returned HTTP $code"
    asset_id=$(sed -n 's/.*"id":\([0-9][0-9]*\).*/\1/p' "$responses/asset-out.json")
    [ -n "$asset_id" ] || fail "create asset response did not include id"

    printf 'smoke upload marker\n' > "$responses/smoke-doc.txt"
    code=$(curl -sS $CURL_TLS_FLAGS --max-time 20 -b "$cookies" -H "X-CSRF-Token: $csrf" \
        -F "files=@$responses/smoke-doc.txt;type=text/plain" \
        -o "$responses/doc-out.json" -w '%{http_code}' \
        "$BASE_URL/api/v1/assets/$asset_id/documents")
    [ "$code" = "200" ] || fail "upload document returned HTTP $code"
    grep -q 'smoke-doc.txt' "$responses/doc-out.json" || fail "uploaded document missing from response"

    app_logs=$(cd "$TEMP_DIR" && docker compose -p "$WT_SMOKE_PROJECT" logs --no-color app 2>/dev/null || true)
    printf '%s\n' "$app_logs" | grep -q '"event": "http_request"' || fail "structured JSON access log not found in app logs"
    printf '%s\n' "$app_logs" | grep -q 'smoke-ready-1' || fail "request id missing from structured app logs"
    if printf '%s\n' "$app_logs" | grep -Fq "$password"; then
        fail "registration password leaked into app logs"
    fi
    if printf '%s\n' "$app_logs" | grep -Fq "$db_password"; then
        fail "database password leaked into app logs"
    fi

    log "running backup.sh"
    (cd "$TEMP_DIR" && WT_BACKUP_KEEP_DAYS=30 ./scripts/backup.sh) >/dev/null
    sql_backup=$(ls "$TEMP_DIR"/backups/wealthtracker-*.sql.gz 2>/dev/null | head -n 1 || true)
    uploads_backup=$(ls "$TEMP_DIR"/backups/wealthtracker-uploads-*.tar.gz 2>/dev/null | head -n 1 || true)
    [ -n "$sql_backup" ] && [ -s "$sql_backup" ] || fail "backup.sh did not produce a non-empty SQL backup"
    [ -n "$uploads_backup" ] && [ -s "$uploads_backup" ] || fail "backup.sh did not produce a non-empty uploads archive"
    gzip -t "$sql_backup" || fail "SQL backup gzip integrity check failed"
    wait_for_ready "stack after backup"

    cat > "$responses/post-backup-asset.json" <<EOF
{"category":"cash","name":"Post-backup asset","invested_paise":999,"current_value_paise":999}
EOF
    code=$(curl -sS $CURL_TLS_FLAGS --max-time 10 -b "$cookies" -H 'Content-Type: application/json' \
        -H "X-CSRF-Token: $csrf" --data-binary "@$responses/post-backup-asset.json" \
        -o "$responses/post-backup-asset-out.json" -w '%{http_code}' "$BASE_URL/api/v1/assets")
    [ "$code" = "200" ] || fail "post-backup mutation returned HTTP $code"

    log "running restore.sh from $(basename "$sql_backup")"
    (cd "$TEMP_DIR" && WT_RESTORE_YES=1 ./scripts/restore.sh "$sql_backup") >/dev/null
    wait_for_ready "stack after restore"

    cookies2="$TEMP_DIR/cookies2.txt"
    code=$(curl -sS $CURL_TLS_FLAGS --max-time 10 -c "$cookies2" -H 'Content-Type: application/json' \
        --data-binary "@$responses/register.json" -o "$responses/login-out.json" -w '%{http_code}' \
        "$BASE_URL/api/v1/auth/login")
    [ "$code" = "200" ] || fail "login after restore returned HTTP $code"
    csrf2=$(sed -n 's/.*"csrf_token":"\([^"]*\)".*/\1/p' "$responses/login-out.json")
    [ -n "$csrf2" ] || fail "login after restore did not return csrf_token"

    headers="$responses/post-restore-headers.txt"
    code=$(curl -sS $CURL_TLS_FLAGS --max-time 10 -b "$cookies2" -D "$headers" \
        -H "X-Request-ID: smoke-post-restore-1" -o "$responses/assets.json" -w '%{http_code}' \
        "$BASE_URL/api/v1/assets?status=active")
    [ "$code" = "200" ] || fail "list assets after restore returned HTTP $code"
    grep -Eiq '^x-request-id:[[:space:]]*smoke-post-restore-1' "$headers" || fail "X-Request-ID missing after restore"
    grep -q 'Smoke cash' "$responses/assets.json" || fail "pre-backup asset missing after restore"
    if grep -q 'Post-backup asset' "$responses/assets.json"; then
        fail "post-backup asset survived restore (restore did not replace database)"
    fi
    code=$(curl -sS $CURL_TLS_FLAGS --max-time 10 -b "$cookies2" \
        -o "$responses/docs.json" -w '%{http_code}' "$BASE_URL/api/v1/assets/$asset_id/documents")
    [ "$code" = "200" ] || fail "list documents after restore returned HTTP $code"
    grep -q 'smoke-doc.txt' "$responses/docs.json" || fail "pre-backup document metadata missing after restore"
    doc_id=$(sed -n 's/.*"id":\([0-9][0-9]*\).*/\1/p' "$responses/docs.json")
    [ -n "$doc_id" ] || fail "document list response missing id"
    code=$(curl -sS $CURL_TLS_FLAGS --max-time 10 -b "$cookies2" \
        -o "$responses/doc-content.txt" -w '%{http_code}' \
        "$BASE_URL/api/v1/assets/$asset_id/documents/$doc_id/content")
    [ "$code" = "200" ] || fail "download restored document returned HTTP $code"
    grep -q 'smoke upload marker' "$responses/doc-content.txt" || fail "restored upload content mismatch"

    log "compose smoke + backup/restore validation passed"
}

if [ -n "${WT_SMOKE_BASE_URL:-}" ]; then
    smoke_external
else
    smoke_local
fi
