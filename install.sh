#!/usr/bin/env bash
set -eu

# ─────────────────────────────────────────────
#  Wealth Tracker Installer
#  https://github.com/aravindmyd/networth-tracker
# ─────────────────────────────────────────────

REPO="aravindmyd/networth-tracker"
BRANCH="main"
ARCHIVE_URL="https://github.com/${REPO}/archive/refs/heads/${BRANCH}.tar.gz"
DEFAULT_INSTALL_DIR="/opt/wealth-tracker"
DEFAULT_DOMAIN="localhost"
DEFAULT_HTTPS_PORT="8443"
DEFAULT_APP_PORT="8000"
DEFAULT_IMAGE="aravindmdy/wealth-tracker"
GHCR_IMAGE="ghcr.io/aravindmyd/networth-tracker"

# Interactive prompts read from /dev/tty (see ask/confirm), so the script
# works even when piped via 'curl ... | bash'. Require a usable terminal.
if [ ! -r /dev/tty ]; then
    printf "This installer is interactive and needs a terminal (/dev/tty).\n" >&2
    exit 1
fi

# Surface unexpected failures instead of a bare non-zero exit
trap 'code=$?; if [ $code -ne 0 ]; then printf "\n  \033[0;31m✗ Installer failed (exit %s). See the message above.\033[0m\n\n" "$code" >&2; fi' EXIT

# ── Colors ────────────────────────────────────
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
BOLD='\033[1m'
DIM='\033[2m'
NC='\033[0m'

# ── Helpers ───────────────────────────────────
info()    { printf "  ${BLUE}→${NC} %s\n" "$1"; }
success() { printf "  ${GREEN}✓${NC} %s\n" "$1"; }
warn()    { printf "  ${YELLOW}!${NC} %s\n" "$1"; }
error()   { printf "  ${RED}✗${NC} %s\n" "$1"; }
header()  { printf "\n${BOLD}%s${NC}\n" "$1"; }
divider() { printf "${DIM}────────────────────────────────────────${NC}\n"; }

ask() {
    # ask <var_name> <prompt> <default>
    local var="$1" prompt="$2" default="$3" input=""
    case "$var" in
        [a-zA-Z_]*) ;;
        *) error "Invalid variable name: ${var}"; exit 1 ;;
    esac
    printf "  ${BOLD}%s${NC} ${DIM}[%s]${NC}: " "$prompt" "$default"
    read -r input < /dev/tty || true
    printf -v "$var" '%s' "${input:-$default}"
}

confirm() {
    # confirm <prompt> <default y|n> → returns 0=yes 1=no
    local prompt="$1" default="${2:-y}"
    local hint
    [ "$default" = "y" ] && hint="Y/n" || hint="y/N"
    printf "  ${BOLD}%s${NC} ${DIM}[%s]${NC}: " "$prompt" "$hint"
    read -r answer < /dev/tty
    answer="${answer:-$default}"
    case "$answer" in
        [Yy]*) return 0 ;;
        *) return 1 ;;
    esac
}

gen_hex() {
    # gen_hex <bytes> → lowercase hex string of 2×bytes characters
    local bytes="$1"
    if command -v od >/dev/null 2>&1; then
        od -An -tx1 -N "$bytes" /dev/urandom | tr -d ' \n'
    elif command -v openssl >/dev/null 2>&1; then
        openssl rand -hex "$bytes"
    else
        error "Need 'od' or 'openssl' to generate random secrets."
        exit 1
    fi
}

detect_timezone() {
    local tz=""
    if [ -f /etc/timezone ]; then
        tz=$(cat /etc/timezone)
    elif [ -L /etc/localtime ]; then
        tz=$(readlink /etc/localtime | sed 's|.*/zoneinfo/||')
    elif command -v timedatectl >/dev/null 2>&1; then
        tz=$(timedatectl show --property=Timezone --value 2>/dev/null || true)
    fi
    echo "${tz:-Asia/Kolkata}"
}

is_private_hostname() {
    local host="$1"
    case "$host" in
        ""|localhost) return 1 ;;
        *[!0-9.]*) return 0 ;;
        *) return 1 ;;
    esac
}

validate_port() {
    local value="$1"
    case "$value" in
        ""|*[!0-9]*) return 1 ;;
    esac
    [ "$value" -ge 1 ] && [ "$value" -le 65535 ]
}

env_value() {
    # env_value <file> <key> → unquoted value from a KEY=VALUE file (empty if missing)
    local file="$1" key="$2"
    [ -f "$file" ] || return 0
    sed -n "s/^${key}=//p" "$file" | tail -n 1 | sed -e 's/^"//' -e 's/"$//'
}

set_env_value() {
    # set_env_value <file> <key> <value> — update or append KEY=VALUE, keeping mode 600
    local file="$1" key="$2" value="$3" tmp
    tmp="${file}.tmp.$$"
    (
        umask 077
        awk -v key="$key" -v value="$value" '
            BEGIN { done = 0 }
            index($0, key "=") == 1 { print key "=" value; done = 1; next }
            { print }
            END { if (!done) print key "=" value }
        ' "$file" > "$tmp"
    )
    chmod 600 "$tmp"
    mv "$tmp" "$file"
}

# ── Checks ────────────────────────────────────
check_root() {
    if [ "$(id -u)" -ne 0 ]; then
        error "This script must be run as root (or with sudo)."
        printf "\n  Try: ${BOLD}sudo bash install.sh${NC}\n\n"
        exit 1
    fi
}

check_dependencies() {
    header "Checking requirements"
    divider

    if ! command -v curl >/dev/null 2>&1; then
        error "curl is not installed."
        printf "\n  Install curl and try again.\n\n"
        exit 1
    fi
    success "curl available"

    if ! command -v docker >/dev/null 2>&1; then
        error "Docker is not installed."
        printf "\n  Docker is required to run Wealth Tracker.\n"
        printf "  Install it from: ${BOLD}https://docs.docker.com/engine/install/${NC}\n\n"
        printf "  Quick install (Linux):\n"
        printf "    ${DIM}curl -fsSL https://get.docker.com | bash${NC}\n\n"
        exit 1
    fi
    success "Docker $(docker --version | awk '{print $3}' | tr -d ',')"

    if ! docker compose version >/dev/null 2>&1; then
        error "Docker Compose plugin is not installed."
        printf "\n  Install it from: ${BOLD}https://docs.docker.com/compose/install/${NC}\n\n"
        exit 1
    fi
    success "Docker Compose $(docker compose version --short 2>/dev/null || echo '')"

    if ! docker info >/dev/null 2>&1; then
        error "Docker daemon is not running."
        printf "\n  Start it with: ${BOLD}sudo systemctl start docker${NC}\n\n"
        exit 1
    fi
    success "Docker daemon running"
}

# ── Configuration ─────────────────────────────
collect_config() {
    header "Installation mode"
    divider

    if confirm "Use default settings?" "y"; then
        INSTALL_DIR="$DEFAULT_INSTALL_DIR"
        WT_DOMAIN="$DEFAULT_DOMAIN"
        WT_HTTPS_PORT="$DEFAULT_HTTPS_PORT"
        WT_APP_PORT="$DEFAULT_APP_PORT"
        TZ=$(detect_timezone)
        WT_TLS_INTERNAL=""
        WT_MCP_ENABLED="true"
        USE_DEFAULTS=true
        printf "\n"
        info "Install dir : ${INSTALL_DIR}"
        info "App URL     : https://localhost:${WT_HTTPS_PORT} (accept the local certificate once)"
        info "Timezone    : ${TZ}"
        info "MCP server  : enabled (OAuth 2.1 + static fallback token generated)"
    else
        USE_DEFAULTS=false
        printf "\n"
        header "Custom configuration"
        divider

        ask INSTALL_DIR "Install directory" "$DEFAULT_INSTALL_DIR"

        local detected_tz
        detected_tz=$(detect_timezone)
        ask TZ "Timezone" "$detected_tz"

        ask WT_DOMAIN "Domain or hostname (localhost for this machine)" "$DEFAULT_DOMAIN"
        WT_DOMAIN="${WT_DOMAIN#http://}"
        WT_DOMAIN="${WT_DOMAIN#https://}"
        WT_DOMAIN="${WT_DOMAIN%%/*}"

        WT_TLS_INTERNAL=""
        if is_private_hostname "$WT_DOMAIN"; then
            if confirm "Use an internal self-signed certificate for ${WT_DOMAIN}? (choose No for a public domain with Let's Encrypt)" "y"; then
                WT_TLS_INTERNAL="1"
            fi
        fi

        ask WT_HTTPS_PORT "HTTPS port" "$DEFAULT_HTTPS_PORT"
        if ! validate_port "$WT_HTTPS_PORT"; then
            error "Invalid HTTPS port: ${WT_HTTPS_PORT}"
            exit 1
        fi
        ask WT_APP_PORT "Local app port (loopback only)" "$DEFAULT_APP_PORT"
        if ! validate_port "$WT_APP_PORT"; then
            error "Invalid app port: ${WT_APP_PORT}"
            exit 1
        fi

        if confirm "Enable MCP server for AI assistants?" "y"; then
            WT_MCP_ENABLED="true"
        else
            WT_MCP_ENABLED="false"
        fi
    fi
}

# ── Install ───────────────────────────────────
do_install() {
    header "Installing Wealth Tracker"
    divider

    info "Creating directory: ${INSTALL_DIR}"
    if ! mkdir -p "$INSTALL_DIR"; then
        error "Could not create ${INSTALL_DIR}. Try running with sudo."
        exit 1
    fi
    if ! cd "$INSTALL_DIR"; then
        error "Could not enter ${INSTALL_DIR}."
        exit 1
    fi

    # Download the compose file and source (used for the image build fallback).
    info "Downloading docker-compose.yml"
    local compose_tmp
    compose_tmp=$(mktemp "${INSTALL_DIR}/docker-compose.yml.tmp.XXXXXX")
    if ! curl --proto '=https' --tlsv1.2 -fsSL \
        "https://raw.githubusercontent.com/${REPO}/${BRANCH}/docker-compose.yml" \
        -o "$compose_tmp" || [ ! -s "$compose_tmp" ]; then
        rm -f "$compose_tmp"
        error "Failed to download docker-compose.yml"
        exit 1
    fi
    chmod 644 "$compose_tmp"
    mv "$compose_tmp" docker-compose.yml
    success "docker-compose.yml downloaded"

    info "Downloading application source (for local build fallback)"
    local tmp_extract tmp_archive
    tmp_extract=$(mktemp -d)
    tmp_archive="${tmp_extract}/source.tar.gz"
    if curl --proto '=https' --tlsv1.2 -fsSL "$ARCHIVE_URL" -o "$tmp_archive" \
        && [ -s "$tmp_archive" ] \
        && tar -xzf "$tmp_archive" -C "$tmp_extract"; then
        rm -f "$tmp_archive"
        local extracted
        extracted=$(find "$tmp_extract" -mindepth 1 -maxdepth 1 -type d | head -n 1)
        if [ -n "$extracted" ] && [ -f "$extracted/docker-compose.build.yml" ]; then
            cp -R "$extracted/." "$INSTALL_DIR/"
            success "Application source downloaded"
        else
            warn "Downloaded archive was incomplete; continuing with the prebuilt image only"
        fi
    else
        warn "Could not download source; continuing with the prebuilt image only"
    fi
    rm -rf "$tmp_extract"

    if [ -f .env ]; then
        info "Keeping existing .env (existing settings preserved)"
        WT_DOMAIN=$(env_value .env WT_DOMAIN)
        WT_DOMAIN="${WT_DOMAIN:-$DEFAULT_DOMAIN}"
        WT_HTTPS_PORT=$(env_value .env WT_HTTPS_PORT)
        WT_HTTPS_PORT="${WT_HTTPS_PORT:-$DEFAULT_HTTPS_PORT}"
        WT_APP_PORT=$(env_value .env WT_APP_PORT)
        WT_APP_PORT="${WT_APP_PORT:-$DEFAULT_APP_PORT}"
        TZ=$(env_value .env TZ)
        TZ="${TZ:-Asia/Kolkata}"
        WT_TLS_INTERNAL=$(env_value .env WT_TLS_INTERNAL)
        WT_MCP_ENABLED=$(env_value .env WT_MCP_ENABLED)
        WT_MCP_ENABLED="${WT_MCP_ENABLED:-true}"
    else
        local secret_key postgres_password mcp_token public_base_url port_suffix
        secret_key=$(gen_hex 32)
        postgres_password=$(gen_hex 18)
        mcp_token=$(gen_hex 32)
        port_suffix=":${WT_HTTPS_PORT}"
        [ "$WT_HTTPS_PORT" = "443" ] && port_suffix=""
        if [ "$WT_DOMAIN" = "localhost" ]; then
            public_base_url="https://localhost${port_suffix}"
        else
            public_base_url="https://${WT_DOMAIN}${port_suffix}"
        fi

        info "Writing .env"
        umask 077
        cat > .env <<EOF
# Wealth Tracker configuration
# Generated by install.sh on $(date -u +"%Y-%m-%dT%H:%M:%SZ")

TZ=${TZ}
WT_DOMAIN=${WT_DOMAIN}
WT_HTTPS_PORT=${WT_HTTPS_PORT}
WT_APP_PORT=${WT_APP_PORT}
WT_TLS_INTERNAL=${WT_TLS_INTERNAL}
WT_SECRET_KEY=${secret_key}
POSTGRES_USER=wealth
POSTGRES_PASSWORD=${postgres_password}
POSTGRES_DB=wealthtracker
WT_MCP_ENABLED=${WT_MCP_ENABLED}
WT_MCP_AUTH_TOKEN=${mcp_token}
WT_PUBLIC_BASE_URL=${public_base_url}
WT_ACCESS_TOKEN_TTL_MIN=30
WT_REFRESH_TOKEN_TTL_DAYS=30
WT_IMAGE=${WT_IMAGE:-$DEFAULT_IMAGE}
WT_VERSION=${WT_VERSION:-latest}
EOF
        chmod 600 .env
        umask 022
        success ".env written with fresh secrets (mode 600)"
        MCP_TOKEN="$mcp_token"
    fi

    # Prefer the published Docker Hub image; fall back to the GHCR mirror, then to building
    # from source if neither registry image is available.
    INSTALL_MODE="image"
    info "Pulling Docker images (this may take a few minutes)..."
    if docker compose pull >/dev/null 2>&1; then
        success "Images pulled"
        info "Starting services..."
        docker compose up -d
    else
        local configured_image
        configured_image="${WT_IMAGE:-$(env_value .env WT_IMAGE)}"
        configured_image="${configured_image:-$DEFAULT_IMAGE}"
        if [ "$configured_image" = "$DEFAULT_IMAGE" ] \
            && WT_IMAGE="$GHCR_IMAGE" docker compose pull >/dev/null 2>&1; then
            warn "Docker Hub image unavailable; using the GHCR mirror ${GHCR_IMAGE}"
            set_env_value .env WT_IMAGE "$GHCR_IMAGE"
            info "Updated .env: WT_IMAGE=${GHCR_IMAGE} (set WT_IMAGE=${DEFAULT_IMAGE} to switch back to Docker Hub)"
            success "Images pulled"
            info "Starting services..."
            WT_IMAGE="$GHCR_IMAGE" docker compose up -d
        elif [ -f docker-compose.build.yml ] && [ -f Dockerfile ]; then
            warn "Prebuilt image not available; building locally from source"
            INSTALL_MODE="build"
            info "Building and starting services..."
            docker compose -f docker-compose.yml -f docker-compose.build.yml up -d --build
        else
            error "Could not pull images and no source is available to build locally."
            printf "\n  Check your network/registry access, then run: ${BOLD}docker compose pull${NC}\n\n"
            exit 1
        fi
    fi
    success "Services started"

    info "Waiting for application to be ready..."
    local attempts=0
    local health_url="https://localhost:${WT_HTTPS_PORT}/health"
    until curl -ksf --max-time 3 "$health_url" >/dev/null 2>&1 || [ "$attempts" -ge 45 ]; do
        sleep 2
        attempts=$((attempts + 1))
        printf "."
    done
    printf "\n"
    if [ "$attempts" -lt 45 ]; then
        success "Application is ready"
    else
        warn "The application is still starting. Check logs with: docker compose logs -f app caddy"
    fi
}

# ── Summary ───────────────────────────────────
print_summary() {
    local ip
    ip=$(hostname -I 2>/dev/null | awk '{print $1}' || echo "localhost")

    local port_suffix=":${WT_HTTPS_PORT}"
    [ "$WT_HTTPS_PORT" = "443" ] && port_suffix=""
    local url="https://${WT_DOMAIN}${port_suffix}"
    if [ "$WT_DOMAIN" = "localhost" ]; then
        url="https://localhost${port_suffix}"
    fi

    printf "\n"
    divider
    printf "${GREEN}${BOLD}  Wealth Tracker installed successfully!${NC}\n"
    divider
    printf "\n"
    printf "  ${BOLD}App URL:${NC}       %s\n" "$url"
    if [ "$WT_DOMAIN" = "localhost" ] && [ -n "$ip" ] && [ "$ip" != "localhost" ]; then
        printf "  ${BOLD}LAN address:${NC}   https://%s%s  ${DIM}(needs a trusted certificate or browser warning accepted)${NC}\n" "$ip" "$port_suffix"
    fi
    printf "  ${BOLD}Install dir:${NC}   %s\n" "$INSTALL_DIR"
    printf "\n"
    printf "  Open the App URL in your browser (accept the local certificate warning once)\n"
    printf "  and create your household and owner account. Passwords need 12+ characters.\n"
    printf "\n"

    if [ "$WT_MCP_ENABLED" = "true" ]; then
        local token token_source
        token_source="${MCP_TOKEN:-$(env_value "${INSTALL_DIR}/.env" WT_MCP_AUTH_TOKEN)}"
        token="${token_source}"
        if [ -n "$token" ]; then
            printf "  ${BOLD}MCP endpoint:${NC}  %s/mcp/\n" "$url"
            printf "  ${BOLD}MCP token:${NC}     ${YELLOW}%s${NC}\n" "$token"
            printf "  ${DIM}Stored as WT_MCP_AUTH_TOKEN in %s/.env${NC}\n" "$INSTALL_DIR"
            printf "\n"
        fi
    fi

    printf "  ${BOLD}Manage:${NC}\n"
    if [ "${INSTALL_MODE:-image}" = "build" ]; then
        printf "    Logs:    ${DIM}cd %s && docker compose logs -f${NC}\n" "$INSTALL_DIR"
        printf "    Stop:    ${DIM}cd %s && docker compose -f docker-compose.yml -f docker-compose.build.yml down${NC}\n" "$INSTALL_DIR"
        printf "    Update:  ${DIM}re-run this installer${NC}\n"
    else
        printf "    Logs:    ${DIM}cd %s && docker compose logs -f${NC}\n" "$INSTALL_DIR"
        printf "    Stop:    ${DIM}cd %s && docker compose down${NC}\n" "$INSTALL_DIR"
        printf "    Update:  ${DIM}cd %s && docker compose pull && docker compose up -d${NC}\n" "$INSTALL_DIR"
    fi
    printf "    Backups: ${DIM}cd %s && ./scripts/backup.sh${NC}\n" "$INSTALL_DIR"
    printf "\n"
    printf "  ${BOLD}Docs:${NC}          https://github.com/${REPO}/tree/${BRANCH}/docs\n"
    printf "\n"
    divider
    printf "\n"
}

# ── Main ──────────────────────────────────────
main() {
    clear 2>/dev/null || true
    printf "\n"
    printf "${BOLD}  ╔═══════════════════════════════════════╗${NC}\n"
    printf "${BOLD}  ║      Wealth Tracker Installer         ║${NC}\n"
    printf "${BOLD}  ║   Self-hosted household net worth     ║${NC}\n"
    printf "${BOLD}  ╚═══════════════════════════════════════╝${NC}\n"
    printf "\n"

    check_root
    check_dependencies
    MCP_TOKEN=""
    collect_config
    do_install
    print_summary
}

main "$@"
