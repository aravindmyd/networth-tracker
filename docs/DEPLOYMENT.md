# Deployment & home-lab guide

This guide is for self-hosting Wealth Tracker with Docker Compose on a home server, NAS,
Raspberry Pi (64-bit, 2 GB+ RAM recommended) or a small VPS. Published container images are
`linux/amd64,linux/arm64` only; arm64 hosts (including a 64-bit Raspberry Pi) must build from source with
`docker-compose.build.yml` (the installer falls back to a source build). For local development
see [`DEVELOPMENT.md`](DEVELOPMENT.md); for every setting see [`CONFIGURATION.md`](CONFIGURATION.md).

## What you get

`docker-compose.yml` runs four services on a private Docker network:

| Service | Image | Role |
|---|---|---|
| `app` | `aravindmdy/wealth-tracker:latest` | FastAPI REST API + MCP server + built React SPA on port 8000 (published Docker Hub image; `latest` tracks the latest stable release, or override `WT_IMAGE=ghcr.io/aravindmyd/networth-tracker` for the GHCR mirror or build from source) |
| `db` | `postgres:16-alpine` | PostgreSQL database (persistent volume) |
| `redis` | `redis:7-alpine` | Ephemeral shared rate-limit store (no volume or published port; 64 MiB maxmemory + allkeys-lru eviction; not required for backups) |
| `caddy` | `caddy:2-alpine` | HTTPS reverse proxy with automatic certificates |

```text
browser / MCP client
        │ HTTPS (host port 8443 by default)
        ▼
     caddy ──HTTP──► app:8000 ──► db:5432
     [certs volume]     │        [Postgres volume]
                        └───────► redis:6379 (ephemeral rate-limit counters)
```

The app container runs as a non-root user and applies Alembic migrations on startup before
serving. The raw app port is published only on host loopback (`127.0.0.1:8000`) for an
external reverse proxy or debugging; **browsers should use the HTTPS URL**.

> **Why HTTPS even at home?** Production mode sets `Secure` cookies and forces HTTPS, so
> logging in over plain `http://<lan-ip>` will not work by design. Caddy provides HTTPS
> automatically, using its internal CA for `localhost`/IPs and Let's Encrypt for public
> domains.

## Prerequisites

- Docker Engine 24+ with Compose v2 (`docker compose version`)
- `curl` (for the installer or manual download)
- Optional: `git` if you prefer cloning the repository instead of downloading the source archive
- A free host port for HTTPS (default **8443**; use **443** for a public domain with Let's
  Encrypt)
- Outbound internet access for pulling images and (optionally) daily metal-rate refresh.
  Running fully offline works too: set `WT_METAL_SCHEDULER_ENABLED=false` (pauses all
  APScheduler jobs: metal refresh, snapshots, reminders and monthly investments).

## Quick start

> **Platforms:** Published Docker Hub/GHCR images are `linux/amd64,linux/arm64` only. On arm64 hosts
> (including a 64-bit Raspberry Pi), use the local source-build overlay
> (`docker-compose.build.yml`); the installer falls back to a source build if no image can be
> pulled. Multi-arch/QEMU publishing is not enabled yet.
>
> **Docker Hub availability:** `docker-compose.yml` defaults to the public Docker Hub
> image (`aravindmdy/wealth-tracker:latest`, the latest stable release; until the first
> stable `vX.Y.Z` release tag is pushed, existing `latest` remains the last default-branch
> image). If Docker Hub is unavailable or the image cannot be pulled, use
> `WT_IMAGE=ghcr.io/aravindmyd/networth-tracker` for the GHCR mirror or the source-build
> overlay; the installer falls back automatically. To follow unreleased development commits
> instead of stable releases, set `WT_VERSION=main` (see README maintainer setup/release tags).

### Option 1: Automated installer (recommended)

```bash
curl -fsSL https://raw.githubusercontent.com/aravindmyd/networth-tracker/main/install.sh | sudo bash
```

The interactive installer:

- checks that Docker, Docker Compose and the Docker daemon are available;
- asks whether to use default settings (`/opt/wealth-tracker`, `localhost:8443`, detected
  timezone, MCP enabled) or custom settings (install directory, domain/hostname, ports,
  timezone, MCP on/off);
- generates fresh `WT_SECRET_KEY`, `POSTGRES_PASSWORD` and `WT_MCP_AUTH_TOKEN` secrets and
  writes `.env` with mode `600` (an existing `.env` is preserved on re-runs, except `WT_IMAGE`
  is updated to the GHCR mirror if the Docker Hub pull fails and the GHCR fallback succeeds;
  the installer logs this and how to switch back with `WT_IMAGE=aravindmdy/wealth-tracker`);
- downloads `docker-compose.yml` and the application source, pulls the Docker Hub image
  (`aravindmdy/wealth-tracker`) when available, falls back to the GHCR mirror
  (`ghcr.io/aravindmyd/networth-tracker`) and then to building locally if no image can be pulled;
- starts the stack, waits for `/ready`, and prints the URL, MCP token and management commands.

Open the printed URL (default **<https://localhost:8443>**), accept the local certificate
warning once, and create the first household and owner account (password: 8–20 characters;
see the password policy in [`SECURITY.md`](SECURITY.md)). Registration closes after the first
user.

### Option 2: Docker Compose (manual)

```bash
mkdir -p /opt/wealth-tracker && cd /opt/wealth-tracker
curl -fsSL https://raw.githubusercontent.com/aravindmyd/networth-tracker/main/docker-compose.yml -o docker-compose.yml

cat > .env <<EOF
WT_DOMAIN=localhost
WT_HTTPS_PORT=8443
WT_APP_PORT=8000
WT_SECRET_KEY=$(openssl rand -hex 32)
POSTGRES_PASSWORD=$(openssl rand -hex 18)
WT_MCP_AUTH_TOKEN=$(openssl rand -hex 32)
EOF
chmod 600 .env

docker compose up -d
docker compose logs -f app caddy
```

Open **<https://localhost:8443>** and accept Caddy's local certificate warning once.

`docker compose up -d` pulls `aravindmdy/wealth-tracker:latest` (the latest stable release;
until the first stable `vX.Y.Z` tag is pushed, this remains the last default-branch image)
from Docker Hub by default. Pin an exact release with `WT_VERSION=0.1.0` (no leading `v`; a
`v0.1.0` git tag publishes `0.1.0`, `0.1`, `sha-*` and moves `latest`), follow unreleased
development with `WT_VERSION=main`, or use `WT_IMAGE=ghcr.io/aravindmyd/networth-tracker` for
the GHCR mirror/source build if Docker Hub is unavailable. Pre-pull with
`docker pull aravindmdy/wealth-tracker:latest`.

**Useful commands:**

```bash
docker compose logs -f                        # follow logs
docker compose pull && docker compose up -d   # update to the latest image
docker compose down                           # stop; data volumes are kept
docker compose ps                             # service status
```

### Option 3: Build from source

Clone the repository and build the image locally (no registry access needed):

```bash
git clone https://github.com/aravindmyd/networth-tracker.git
cd networth-tracker
./scripts/bootstrap.sh       # creates .env (mode 600) with fresh random secrets, never overwrites
docker compose -f docker-compose.yml -f docker-compose.build.yml up -d --build
```

Or use `just up` (runs bootstrap if needed, then builds and starts). The `app` image is built
from `Dockerfile` using the multi-stage Node + Python build; the build override sets
`wealth-tracker:local` and ignores the Docker Hub/GHCR image reference (the Node/Python/uv
base images are still pulled over the network). Use this path on arm64 hosts since published
images are `linux/amd64,linux/arm64` only. The same compose flags are used for `down`, `logs` and `ps`
(`just down`, `just logs`, `just ps`).

### What `scripts/bootstrap.sh` does

- Copies `.env.example` to `.env` (never overwrites an existing `.env`).
- Generates random `WT_SECRET_KEY` (64 hex chars), `POSTGRES_PASSWORD` (36 hex chars) and
  `WT_MCP_AUTH_TOKEN` (64 hex chars).
- Updates the local-dev `WT_DATABASE_URL` password to match `POSTGRES_PASSWORD` and sets
  file mode `600`.
- Prints the next steps; read the MCP token with `grep WT_MCP_AUTH_TOKEN .env`.

## HTTPS and domain options

### 1. Default: `https://localhost:8443`

With `WT_DOMAIN=localhost` Caddy issues a local certificate from its internal CA. Browsers
show a warning until you accept or trust it. To trust it system-wide:

```bash
docker compose cp caddy:/data/caddy/pki/authorities/local/root.crt ./caddy-root.crt
# Then import caddy-root.crt into your OS/browser trust store.
```

`caddy-root.crt` is gitignored. This mode is convenient for a laptop or a single machine on
localhost, not for other devices on the LAN (the certificate is valid only for localhost).

### 2. Public domain (automatic Let's Encrypt)

1. Point an A/AAAA record (e.g. `wealth.example.com`) at the server's public IP.
2. Set **443** as the host HTTPS port (`WT_HTTPS_PORT=443`) so Let's Encrypt can validate the
   domain, and forward TCP 443 (and TCP 80 if you also want HTTP→HTTPS redirects) to the host.
3. Set `WT_DOMAIN=wealth.example.com` in `.env`.
4. Run `docker compose up -d` (or `docker compose up -d caddy`).

Caddy obtains and renews the certificate automatically. Certificates persist in the
`caddy_data` volume.

### 3. Private/LAN hostname or IP (internal CA)

For a hostname like `wealth.home.arpa` or `192.168.1.20` where public ACME cannot issue a
certificate:

1. Point local DNS at the host (or use the IP).
2. In `.env`, set:
   ```dotenv
   WT_DOMAIN=wealth.home.arpa
   WT_TLS_INTERNAL=1
   ```
3. `docker compose up -d caddy`
4. Trust Caddy's internal root CA on client devices (copy/import `caddy-root.crt` as above)
   or click through the warning once per device.

IP addresses and `localhost` use Caddy's internal CA automatically; `WT_TLS_INTERNAL=1`
forces it for private hostnames too.

### 4. Existing reverse proxy (Nginx, Traefik, Nginx Proxy Manager, Tailscale, …)

Skip the bundled Caddy and point your own TLS-terminating proxy at the app's loopback port:

```bash
docker compose up -d app db     # starts app + db only; Caddy and the HTTPS port untouched
```

- Proxy to `http://127.0.0.1:8000` (change `WT_APP_PORT` in `.env` if needed).
- Preserve the original `Host` header and send `X-Forwarded-Proto: https`.
- Uvicorn in the container trusts forwarded headers only from loopback and Docker's default
  bridge range (`FORWARDED_ALLOW_IPS`, defaulting to `127.0.0.1,172.16.0.0/12` in Compose;
  never `*`), so HTTPS redirects, HSTS and secure cookies work behind Caddy or a host proxy
  without trusting spoofed leftmost `X-Forwarded-For` entries. Override `FORWARDED_ALLOW_IPS`
  in `.env` if your proxy uses a different address/subnet or to pin a single proxy IP. Do not
  expose port 8000 to untrusted networks.

Nginx example:

```nginx
server {
    listen 443 ssl http2;
    server_name wealth.example.com;

    # ssl_certificate / ssl_certificate_key ...

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
    }
}
```

Caddy example:

```caddyfile
wealth.example.com {
    reverse_proxy 127.0.0.1:8000
}
```

> **MCP through a proxy:** use the `/mcp/` path with the trailing slash (the app redirects
> `/mcp` → `/mcp/`). Preserve the `Authorization` header. See
> [`MCP_SERVER.md`](MCP_SERVER.md).

## Configuration

Edit `.env` and apply changes with `docker compose up -d` (Compose recreates changed
services). Never commit `.env`. Key options for the home-lab stack:

| Variable | Default | Notes |
|---|---|---|
| `TZ` | `Asia/Kolkata` | Container timezone for logs/shells (business logic uses IST) |
| `WT_DOMAIN` | `localhost` | Caddy site address (hostname; no scheme) |
| `WT_HTTPS_PORT` | `8443` | Host port mapped to Caddy HTTPS (`443` for public ACME domains) |
| `WT_APP_PORT` | `8000` | Loopback-only raw app port (`127.0.0.1:8000`) |
| `WT_TLS_INTERNAL` | empty | Set `1` to force Caddy's internal CA for private/LAN hostnames |
| `WT_IMAGE` | `aravindmdy/wealth-tracker` | Container image repository (no tag) pulled by `docker-compose.yml`; defaults to the public Docker Hub repository. Set `ghcr.io/aravindmyd/networth-tracker` to use the GHCR mirror or another registry/mirror. `docker-compose.build.yml` overrides it for local source builds. |
| `WT_VERSION` | `latest` | Image tag appended to `WT_IMAGE`. `latest` is the latest stable release (updated by stable `vX.Y.Z` tags; until the first release tag it remains the last default-branch image); `main` tracks the default branch (development, may be unstable); stable release tags publish `X.Y.Z`, `X.Y`, `sha-*` and `latest`, while prerelease `vX.Y.Z-*` tags publish their exact semver version plus `sha-*` and never move `latest`/`X.Y`. Re-running an older release workflow can move `latest`/`X.Y` back, so pin exact versions or avoid rerunning old tags. Pin `WT_VERSION=0.1.0` (no leading `v`; default `latest`). Existing `.env` files without `WT_IMAGE` pull from Docker Hub on the next update; add `WT_IMAGE=ghcr.io/aravindmyd/networth-tracker` to stay on GHCR. |
| `WT_SECRET_KEY` | generated | ≥32 random chars (required in production) |
| `POSTGRES_USER` / `POSTGRES_DB` | `wealth` / `wealthtracker` | Database role/name |
| `POSTGRES_PASSWORD` | generated | Database password (keep in sync; bootstrap/installer handles it) |
| `WT_MCP_ENABLED` | `true` | Set `false` to disable `/mcp/` and all OAuth/static access |
| `WT_PUBLIC_BASE_URL` | generated by installer | Canonical public https origin (required in production; edits needed if `WT_DOMAIN`/`WT_HTTPS_PORT` change) |
| `WT_MCP_AUTH_TOKEN` | generated | Optional legacy static Bearer fallback for MCP (≥32 chars if set; remove/blank for OAuth-only) |
| `WT_RATE_LIMIT_REDIS_URL` | `redis://redis:6379/0` (Compose unless overridden) | Shared rate-limit store used by login/reset/OAuth and general API/MCP limits across workers; uses Redis server `TIME`. Compose defaults it to the bundled private `redis` service but honors an explicit blank `.env` value to select the single-worker in-memory fallback; override to point at external Redis (`redis://`/`rediss://`, optional numeric DB path, no query/fragment; credentials masked). Startup pings the store; unreachable/invalid configuration fails startup, later outages fail closed with HTTP 503 and `/health` + `/ready` return 503. |
| `WT_RATE_LIMIT_REDIS_PREFIX` / `WT_RATE_LIMIT_REDIS_TIMEOUT_SECONDS` | `wealthtracker:ratelimit` / `2` | Redis key namespace and connect/read/script/ping timeout. Compose Redis caps memory at 64 MiB with `allkeys-lru`; the single-key Lua operation is Cluster-safe (namespace `clear()` is admin/test-only and not Cluster-safe). |
| `WT_API_RATE_LIMIT_MAX_REQUESTS` / `WT_API_RATE_LIMIT_WINDOW_SECONDS` | `600` / `60` | General `/api/v1` + `/mcp/` limit always enforced pre-auth per normalized client IP (including dedicated/trailing-slash paths) plus per verified bearer credential after auth (`0` disables both buckets and skips general limiter store calls; max 10,000). |
| `WT_METAL_SCHEDULER_ENABLED` | `true` | Master switch for all APScheduler jobs: daily metal-rate refresh at `WT_METAL_RATES_REFRESH_TIME_IST` (legacy `WT_METAL_RATE_REFRESH_HOUR`), month-end snapshots at 23:55 IST, daily reminders at 08:00 IST and recurring monthly investments at 09:00 IST |
| `WT_METAL_RATES_AUTO_REFRESH_ENABLED` | `true` | Enables or disables only the daily metal-rate refresh job (leaving month-end snapshots, reminders and monthly investments running when `WT_METAL_SCHEDULER_ENABLED=true`) |
| `WT_METAL_RATES_REFRESH_TIME_IST` | `10:00` | Daily metal-rate refresh time in `Asia/Kolkata` (`HH:MM`, `00:00` to `23:59`). Overrides legacy `WT_METAL_RATE_REFRESH_HOUR` when set explicitly |
| `WT_UPLOADS_DIR` | `/data/uploads` in Compose (`data/uploads` locally) | Image and document storage directory mounted from the `wealthtracker_uploads` named volume (images at root, documents under `documents/`); must be included in backups (see below). Limits: `WT_UPLOAD_MAX_IMAGES_PER_ASSET` (default 5), `WT_UPLOAD_MAX_IMAGE_BYTES` (default 5 MiB), `WT_UPLOAD_MAX_DOCUMENTS_PER_ENTITY` (default 10), `WT_UPLOAD_MAX_DOCUMENT_BYTES` (default 10 MiB) and `WT_UPLOAD_MAX_DOCUMENT_BATCH_BYTES` (default 100 MiB, max 256 MiB). |
| `WT_FULL_BACKUP_MAX_BYTES` / `WT_FULL_BACKUP_MAX_UNCOMPRESSED_BYTES` / `WT_FULL_BACKUP_MAX_FILES` / `WT_FULL_BACKUP_MAX_COMPRESSION_RATIO` | `536870912` / `1073741824` / `10000` / `100` | Portable per-household full backup ZIP limits (Settings → Import & export): archive bytes 1 KiB–4 GiB, total uncompressed bytes 1 KiB–8 GiB, file/entry count 2–100000, compression ratio 1–1000 (server archives are stored uncompressed so ratio 1 round-trips); restore body cap adds 1 MiB multipart overhead. `backup.json` is additionally capped by `WT_IMPORT_MAX_BYTES` (default 10 MiB), manifest bytes by `min(archive/uncompressed caps, 64 KiB + 1 KiB × max files)`, central-directory metadata/records stream-scanned before ZipFile by `64 KiB + 2048 bytes × entries` (headers/bounds/count validated against declared count and max files; literal legacy EOCD 65,535 entries without Zip64 accepted then checked against max files), and JSON nesting depth max 64 on build/preflight/restore. |
| `WT_APP_NAME` | `Wealth Tracker` | Shown in API metadata/health |
| `WT_LOG_FORMAT` / `WT_LOG_LEVEL` | `text` / `INFO` | Structured `key=value` (`text`) or one-JSON-object-per-line (`json`) application/access logs, with request ids and no headers/bodies/query tokens. See [`OPERATIONS.md`](OPERATIONS.md#structured-logging-and-request-ids). |
| `WT_READINESS_TIMEOUT_SECONDS` | `3` | Overall deadline (0.1–10) for concurrent `/ready` DB `SELECT 1` + shared-store probes; Compose/Dockerfile healthchecks add a 2s margin within a 15s health timeout. |
| `WT_ERROR_TRACKING_DSN` / `WT_ERROR_TRACKING_WEBHOOK_URL` / `WT_ERROR_TRACKING_TIMEOUT_SECONDS` | empty / empty / `2` | Optional fail-safe unhandled-error tracking (Sentry-compatible DSN and/or generic JSON webhook; masked secrets; safe payloads only). URLs require HTTPS except exact loopback HTTP, reject IPv4-mapped IPv6, link-local/metadata/unspecified/multicast/reserved targets, legacy numeric IPv4 (hex/octal/short/integer) and malformed/empty hosts; `@` allowed in path/query but not userinfo; one shared overall timeout deadline (0.1–10) across both targets. |
| `WT_ALERT_WEBHOOK_URL` / `WT_ALERT_WEBHOOK_TIMEOUT_SECONDS` | empty / `2` | Optional generic JSON webhook for failed scheduled jobs and failed `scripts/backup.sh`/`restore.sh` runs (same HTTPS-except-loopback/special-target URL policy; masked secret; best-effort). App timeout default 2s (0.1–10); host scripts use strict anchored URL parsing (exact loopback hosts only, no userinfo, `@` allowed in path/query, numeric/mapped/metadata rejected), read URL/timeout from process env then `.env` (simple quoted/inline-comment parser, no expansion/multiline; positive numeric timeout <=30 default 5s), never print the URL and pass it via a private curl config file. |
| `WT_BACKUP_S3_ENABLED` | `false` | Enables daily scheduled remote backups to Backblaze B2 or any S3-compatible bucket |
| `WT_BACKUP_S3_ENDPOINT_URL` | empty | Path-style S3 endpoint URL (e.g. `https://s3.us-west-004.backblazeb2.com` for Backblaze B2) |
| `WT_BACKUP_S3_REGION` | `us-east-1` | S3 signing region (e.g. `us-west-004` for Backblaze B2) |
| `WT_BACKUP_S3_BUCKET` | empty | Target bucket name |
| `WT_BACKUP_S3_PREFIX` | `wealth-tracker/backups` | Object key prefix inside the bucket |
| `WT_BACKUP_S3_ACCESS_KEY_ID` / `WT_BACKUP_S3_SECRET_ACCESS_KEY` | empty | Credentials (Backblaze B2 `keyID` and `applicationKey`); masked secrets, never logged or returned by API |
| `WT_BACKUP_S3_SCHEDULE_TIME_IST` | `02:00` | Daily backup time in `Asia/Kolkata` (`HH:MM`, 24-hour) |
| `WT_BACKUP_S3_RETENTION_COUNT` | `14` | Number of newest backup objects retained per household prefix |
| `WT_BACKUP_S3_INCLUDE_MEDIA` | `true` | `true` uploads full ZIP backup with media; `false` uploads ledger JSON |
| `WT_IMAP_ENABLED` | `false` | Enables background read-only IMAP polling for Indian bank/UPI alert emails |
| `WT_IMAP_HOST` / `WT_IMAP_PORT` | empty / `993` | IMAP-over-SSL host and port (for example `imap.gmail.com` or `imap.fastmail.com`) |
| `WT_IMAP_USERNAME` / `WT_IMAP_PASSWORD` | empty | IMAP login and App Password (never logged or returned by the API) |
| `WT_IMAP_FOLDER` | `INBOX` | Mailbox folder opened in read-only mode (`readonly=True`, `BODY.PEEK[]`) |
| `WT_IMAP_POLL_INTERVAL_MINUTES` | `15` | Poll frequency in minutes (5 to 1440) |
| `WT_IMAP_LOOKBACK_DAYS` | `7` | Number of recent days scanned per poll (1 to 30) |
| `WT_IMAP_SENDER_ALLOWLIST` | empty | Optional comma-separated sender addresses or domains to accept |

`docker-compose.yml` always runs the app with `WT_ENVIRONMENT=production`,
`WT_AUTO_CREATE_TABLES=false`, `WT_FORCE_HTTPS=true`, `WT_SESSION_COOKIE_SECURE=true` and
`WT_RUN_MIGRATIONS=true`. All application settings are documented in
[`CONFIGURATION.md`](CONFIGURATION.md). If you change `WT_SECRET_KEY` in production, existing
sessions remain valid until expiry (session tokens are stored hashed, not signed with this
key), but rotate it if exposed.

## Data, volumes and backups

### Scheduled cloud backups (Backblaze B2 / S3-compatible)

To enable automated off-site household backups using Backblaze B2 (S3-compatible API), add:

```env
WT_BACKUP_S3_ENABLED=true
WT_BACKUP_S3_ENDPOINT_URL=https://s3.us-west-004.backblazeb2.com
WT_BACKUP_S3_REGION=us-west-004
WT_BACKUP_S3_BUCKET=my-wealth-tracker-backups
WT_BACKUP_S3_PREFIX=wealth-tracker/backups
WT_BACKUP_S3_ACCESS_KEY_ID=your-b2-key-id
WT_BACKUP_S3_SECRET_ACCESS_KEY=your-b2-application-key
WT_BACKUP_S3_SCHEDULE_TIME_IST=02:00
WT_BACKUP_S3_RETENTION_COUNT=14
WT_BACKUP_S3_INCLUDE_MEDIA=true
```

Backups use pure AWS SigV4 signing over HTTPS with path-style URLs, so Cloudflare R2, MinIO,
Wasabi, and AWS S3 work with the same variables. Check backup health or trigger an immediate
upload under Settings -> Import & export -> Scheduled cloud backup.

### Read-only IMAP email ingest and SMS webhook

Wealth Tracker can poll an email mailbox in strict read-only mode (`readonly=True` and
`BODY.PEEK[]`) so bank and UPI alerts are never marked read, altered, or deleted. OTP, PIN,
CVV, password reset, and login-alert messages are dropped in memory before any logging or
database write. Parsed transactions appear in **Expenses -> Inbox** for manual Confirm or
Ignore, and the scrubbed snippet is cleared on resolve.

Create an App Password (do not use your main account password) for Gmail, Fastmail, or
Outlook, and optionally filter alerts into a dedicated folder such as `BankAlerts`:

```env
WT_IMAP_ENABLED=true
WT_IMAP_HOST=imap.gmail.com
WT_IMAP_PORT=993
WT_IMAP_USERNAME=you@gmail.com
WT_IMAP_PASSWORD=your-16-char-app-password
WT_IMAP_FOLDER=BankAlerts
WT_IMAP_POLL_INTERVAL_MINUTES=15
WT_IMAP_LOOKBACK_DAYS=7
WT_IMAP_SENDER_ALLOWLIST=hdfcbank.net,icicibank.com,sbi.co.in,axisbank.com,kotak.com
```

Check sync health or trigger an immediate poll under Settings -> Import & export -> Email
ingest.

You can also forward SMS alerts from Android (Tasker or MacroDroid) or iOS (Shortcuts) using
an authenticated session to `POST /api/v1/ingest/message` (16 KB max body):

```bash
curl -X POST https://wealth.example.com/api/v1/ingest/message \
  -H "Content-Type: application/json" \
  -H "Cookie: wt_session=YOUR_SESSION; wt_csrf=YOUR_CSRF" \
  -H "X-CSRF-Token: YOUR_CSRF" \
  -d '{"source":"sms","sender":"HDFCBK","body":"Rs. 1,250.00 debited from A/c XX1234 at Swiggy on 02-01-2027"}'
```

#### Optional local SLM fallback (Ollama)

By default, bank and UPI alerts are parsed with fast, zero-dependency deterministic regexes
and `docker compose up -d` does not start any model container. If you want an opt-in local
SLM fallback for unusual bank email or SMS formats, start the `slm` Compose profile and pull
a small model:

```bash
docker compose --profile slm up -d
docker compose exec ollama ollama pull qwen2.5:1.5b
```

The `ollama` service runs on the internal Docker network only with no host port exposed.
Enable it under **Settings -> Import & export -> Email ingest -> Optional local SLM parser**
(using `http://ollama:11434/v1` and model `qwen2.5:1.5b`), or set `WT_SLM_ENABLED=true` and
`WT_SLM_BASE_URL=http://ollama:11434/v1` in `.env`. OTP, PIN, CVV, password, and login
alerts are always dropped in memory and are never sent to the model.

Named Docker volumes (prefixed with the Compose project name, `wealth-tracker_`):

| Volume | Contents |
|---|---|
| `wealthtracker_pgdata` | PostgreSQL data (ledger, snapshots, metal rates, image and document metadata) |
| `wealthtracker_uploads` | Uploaded asset/jewellery images and entity documents (`/data/uploads`, controlled by `WT_UPLOADS_DIR`; documents in `documents/`) |
| `caddy_data` | TLS certificates and ACME account keys |
| `caddy_config` | Caddy runtime config |

The app container is otherwise stateless. Redis holds only ephemeral rate-limit counters (no
volume; capped at 64 MiB with `allkeys-lru`; restarting it resets windows), so it is not
included in backups. The bundled `redis` service always starts and must be healthy in
Compose even when `WT_RATE_LIMIT_REDIS_URL` is explicitly blanked (in-memory fallback) or
points at an external Redis; in those cases the bundled container is simply unused. Remove
it and the app `redis` dependency if you manage Redis yourself. Back up **both** PostgreSQL and `wealthtracker_uploads`
(JSON exports contain image and document metadata only, not the files). `docker compose down` stops services
and keeps volumes; `docker compose down -v` **deletes the database, uploaded images/documents and
certificates** (destructive).

> **Two complementary backup scopes:** `scripts/backup.sh` / `scripts/restore.sh` remain the
> host-level whole-instance backup (all households, users/sessions/agent/OAuth tokens, global
> metal rates, PostgreSQL and the entire uploads volume). **Settings → Import & export → Full
> backup (with images & documents)** is a portable **per-household** ZIP (`GET
> /api/v1/backup/full` / `POST /api/v1/restore/full`) containing that household's ledger JSON
> plus only its referenced images/documents, restorable in the browser without shell/Docker
> access. It deliberately excludes credentials, sessions/tokens, other households and global
> metal rates, so it does not replace the host backup for disaster recovery or migration of
> the whole instance; see [`IMPORT_EXPORT.md`](IMPORT_EXPORT.md#full-backup-ledger--images--documents).

### Back up

```bash
./scripts/backup.sh            # or: just backup
```

The script briefly stops the `app` container if it is running (for a consistent database +
uploads snapshot), runs `pg_dump --clean --if-exists` inside the `db` container into
`backups/wealthtracker-YYYYmmdd-HHMMSS.sql.gz` (UTC timestamp), archives `/data/uploads`
through a one-off `app` container into
`backups/wealthtracker-uploads-YYYYmmdd-HHMMSS.tar.gz` with the same timestamp, then restarts
the app automatically (even if the backup fails). If the app was already stopped it stays
stopped. Backups older than `WT_BACKUP_KEEP_DAYS` (default 30; `0` disables pruning) are
removed from both sets. `backups/` is gitignored. Run it before every upgrade and schedule it,
for example with cron:

```cron
15 2 * * * cd /opt/wealth-tracker && WT_BACKUP_KEEP_DAYS=30 ./scripts/backup.sh >> backups/backup.log 2>&1
```

Copy backups off the machine (e.g. to another NAS/cloud). A backup on the same disk is not
a real backup. Back up `.env` and `caddy-root.crt` separately in a password manager or
secret store; they are not part of the database dump. The Caddy certificate volume can be
recreated automatically, though backing it up avoids re-issuing certificates.

### Restore

```bash
./scripts/restore.sh backups/wealthtracker-20261225-020015.sql.gz
# uploads archive is auto-detected as backups/wealthtracker-uploads-20261225-020015.tar.gz;
# or pass it explicitly: ./scripts/restore.sh <sql.gz> <uploads.tar.gz>
# or: just restore backups/wealthtracker-20261225-020015.sql.gz
```

The script asks you to type `restore`. Before touching Postgres or uploads it validates the
uploads archive with `wealth-tracker uploads-restore --verify-only -` (tar-slip/absolute/
symlink/device entries and corrupt archives abort with the current database and uploads
untouched). It then stops the `app` container, restores the dump with `psql -v ON_ERROR_STOP=1`,
restores the matching uploads archive through a one-off `app` container using
`wealth-tracker uploads-restore --uploads-dir /data/uploads -` (validate, extract to a staging
directory, then swap with rollback so a failed extraction keeps the previous uploads), and
starts the app again (which re-runs migrations if needed). Set `WT_RESTORE_YES=1` to skip the
interactive prompt. If the database restore fails the app stays stopped and uploads are
unchanged; if the uploads restore fails the previous uploads are preserved but the app stays
stopped so you can fix the archive and retry, then start the app. Restoring replaces the
current database (and uploads when an archive is restored). Take a fresh backup first.
Without an uploads archive the database is restored and the existing uploads volume is left
unchanged (image/document metadata may refer to missing files if it came from a different backup).
Administrators can also run `wealth-tracker uploads-restore <archive>` manually and
`wealth-tracker cleanup-uploads` to delete UUID-named image files and `documents/` files not referenced by the database (unrelated files are untouched).

## Upgrades

**Image-based install (installer / manual compose):**

```bash
./scripts/backup.sh
docker compose pull && docker compose up -d
docker compose logs -f app
```

The default image-based upgrade pulls the latest stable `aravindmdy/wealth-tracker`
release from Docker Hub; set `WT_IMAGE` in `.env` to use GHCR (or another mirror) and
`WT_VERSION` to pin an image release such as `0.1.0` (no leading `v`) or track development
with `WT_VERSION=main`.

Server image updates always run on the host: the browser cannot pull or update its own
container. After the new image is healthy, open **Settings → App → App updates** and use
**Check for updates**, then **Update now** or **Reload** to load the updated web app (and
activate a waiting service worker if present). See [CLIENT_UPDATES.md](CLIENT_UPDATES.md).

**Source build (`docker-compose.build.yml` / `just up`):**

```bash
./scripts/backup.sh
git pull
docker compose -f docker-compose.yml -f docker-compose.build.yml up -d --build
docker compose logs -f app
```

- Migrations run automatically on `app` startup (`WT_RUN_MIGRATIONS=true` in
  `docker-compose.yml`). To run them manually without starting the server:
  ```bash
  docker compose run --rm -e WT_RUN_MIGRATIONS=false app wealth-tracker migrate
  ```
- The installer downloads a fresh source archive and reuses the existing `.env`, so re-running
  `install.sh` is also a supported upgrade path.
- Wait for `docker compose ps` to show `app` healthy and verify `/ready` (DB + shared
  store) and `/health` through HTTPS.
- PostgreSQL is pinned to major version 16. Upgrading to a new Postgres major requires
  dumping/restoring (or `pg_upgrade`); do not just change the image tag against an existing
  volume. See below.

## PostgreSQL major-version upgrades

`docker-compose.yml` pins `postgres:16-alpine` and stores data in the named volume
`wealthtracker_pgdata` (actual Docker name is prefixed by the Compose project, default
`wealth-tracker_wealthtracker_pgdata`; verify with `docker volume ls`). PostgreSQL cannot
open a data directory created by a different major version, and major downgrades are not
supported in place. Never just edit the image tag and start against the existing volume.

### Recommended: logical backup + restore (dump/restore)

Works for any major upgrade and reuses the tested host backup/restore path. For a typical
home-lab database this is the simplest and safest route; allow a maintenance window and
enough disk for the SQL + uploads backups and the new volume.

1. Choose a target major supported by your Docker host (for example
   `postgres:17-alpine`; use `postgres:16-alpine` -> future major as appropriate) and read
   its release notes. Take the stack out of use for writes during the cutover.
2. With the **old** stack running, take a fresh verified backup and copy it off-host:
   ```bash
   ./scripts/backup.sh
   gzip -t backups/wealthtracker-*.sql.gz
   ls -lh backups/wealthtracker-*.sql.gz backups/wealthtracker-uploads-*.tar.gz
   # Copy BOTH backup sets plus .env (separately/encrypted) off the machine.
   ```
   Note the timestamp and current app/PostgreSQL image tags.
3. Rehearse first (strongly recommended): restore those files into a throwaway Compose
   project/copy of the stack running the target major on different host ports; verify
   `/ready`, login, assets/documents and a fresh backup there.
4. Stop the stack (`docker compose down`; this keeps volumes). Find the exact PostgreSQL
   volume and keep a rollback snapshot before touching it:
   ```bash
   docker volume ls | grep wealthtracker_pgdata
   # Example default project name; adjust if COMPOSE_PROJECT_NAME / compose name differs:
   docker volume create wealthtracker_pgdata_pre_upgrade
   docker run --rm \
     -v wealth-tracker_wealthtracker_pgdata:/from:ro \
     -v wealthtracker_pgdata_pre_upgrade:/to \
     alpine sh -c 'cd /from && tar cf - . | (cd /to && tar xf -)'
   ```
   The `wealthtracker_uploads` and Caddy volumes can stay (the restore script replaces
   uploads from the archive; deleting the uploads volume is optional only if you will
   restore it).
5. Change the `db` image in `docker-compose.yml` (or a local Compose override) to the target
   major, e.g. `postgres:17-alpine`. Then remove only the active PostgreSQL volume so the
   new major initializes a **fresh empty cluster** (never point the new major at the old data
   directory):
   ```bash
   docker compose down
   docker volume rm wealth-tracker_wealthtracker_pgdata
   ```
   Verify the exact volume name from step 4 before running `docker volume rm`; this is
   destructive to the active volume, so confirm the off-host backup and rollback snapshot
   first.
6. Start the new stack (`docker compose up -d`). Wait for `db` to be healthy; the app
   entrypoint runs Alembic migrations against the fresh DB and starts serving.
7. Restore the full-instance backup (database **and** uploads) using the existing script:
   ```bash
   WT_RESTORE_YES=1 ./scripts/restore.sh backups/wealthtracker-YYYYmmdd-HHMMSS.sql.gz
   ```
   The dump was created with `--clean --if-exists`, so it replaces the fresh schema/data in
   the new cluster; the matching `wealthtracker-uploads-<stamp>.tar.gz` is auto-detected and
   restored through the validated staging/swap path. The script stops/starts the app and
   sends an optional alert on failure (`WT_ALERT_WEBHOOK_URL`).
8. Validate before removing anything:
   ```bash
   curl -fsS https://localhost:8443/ready   # or your domain/port: DB + rate-limit store ok
   curl -fsS https://localhost:8443/health
   # Sign in through the UI/API, inspect sample assets/loans/documents/uploads,
   # then take and verify a fresh backup:
   ./scripts/backup.sh
   gzip -t backups/wealthtracker-*.sql.gz
   ```
   Check `docker compose logs db app` for errors and confirm row counts / sample data.
   Optionally run `./scripts/smoke_compose.sh` against the build/image separately.
9. Only after validation, remove the rollback snapshot/old volume when no longer needed
   (`docker volume rm wealthtracker_pgdata_pre_upgrade`), and record the new PostgreSQL major
   and image tag in your runbook/release notes.

Rollback before validation: stop the new stack, restore the old PostgreSQL image tag, and
mount the pre-upgrade snapshot (or re-create the active volume from it) with the old stack's
uploads/`.env`; verify `/ready` and login. Do not point the old major at a data directory
already converted by `pg_upgrade`.

### Alternative: `pg_upgrade` (advanced, large databases)

`pg_upgrade` needs binaries for **both** old and new major versions in the same environment
(the official `postgres:17-alpine` image does not include PostgreSQL 16 binaries), requires
a clean shutdown and a maintenance window, and still needs the same verified backup first.
Outline:

1. Take `./scripts/backup.sh` and copy the SQL + uploads archives off-host (non-negotiable);
   snapshot the old volume as above.
2. Stop the app and old database cleanly (`docker compose stop app`, `docker compose stop db`)
   so the old data directory has a clean shutdown; copy it or use `--link` only on the same
   filesystem with a rollback snapshot.
3. On a host or custom container with matching old and new binaries (for example Debian
   `postgresql-16` + `postgresql-17` packages), run
   `pg_upgrade --old-bindir … --new-bindir … --old-datadir … --new-datadir … --check` and
   resolve every reported incompatibility (locale/encoding, extensions/contrib, reserved
   objects, tablespaces) before the real run. Initialize the new cluster with matching
   `initdb` locale/encoding.
4. Run `pg_upgrade` (copy mode by default; `--link` is faster but leaves old files unusable,
   so only with the snapshot/backup), start the new major on a **new volume**, update
   `docker-compose.yml` to the new major, start the app (migrations run), and validate as in
   step 8 above (readiness, login, sample data, fresh backup). Run `ANALYZE`/vacuum as
   recommended by `pg_upgrade`.
5. Rollback is restoring the snapshot/backup + old image; there is no in-place downgrade.

For most self-hosted households the dump/restore procedure is shorter, portable across
filesystems/architectures and reuses `restore.sh`'s uploads validation; prefer it unless
database size makes the dump/restore window impractical. Point-in-time recovery/WAL
archiving is not built into the Compose stack (managed PostgreSQL PITR remains a manual
operator choice).

## Operations

- **Logs:** `docker compose logs -f app caddy db` (`just logs` follows app + caddy).
  App logs are structured `key=value` by default (`WT_LOG_FORMAT=text`) or JSON
  (`WT_LOG_FORMAT=json`), carry an `X-Request-ID`-correlated `request_id`, and never log
  request bodies, headers, cookies, passwords or query tokens. Send a client id with
  `curl -H 'X-Request-ID: my-trace-123'`; responses echo it. See
  [`OPERATIONS.md`](OPERATIONS.md#structured-logging-and-request-ids).
- **Restart:** `docker compose restart app`; recreate after `.env` changes:
  `docker compose up -d app`.
- **Health/readiness:** `curl -fsS https://<domain>:<port>/ready` is the readiness probe
  (concurrent DB `SELECT 1` + configured shared rate-limit store ping under one overall
  `WT_READINESS_TIMEOUT_SECONDS` deadline, 0.1–10; 200/503 structured checks; `/ready/`
  redirects no-store). `https://<domain>:<port>/health` remains liveness with existing
  semantics (pings the configured shared store and returns status/app/environment or 503; a
  configured Redis outage makes both `/health` and `/ready` return 503, while a DB outage
  only fails `/ready` if Redis is healthy). Both are unauthenticated, `no-store`, and follow
  production HTTPS redirects/CSP; restrict/rate-limit them at your proxy if exposed
  publicly (each `/ready` call runs `SELECT 1`; see
  [`OPERATIONS.md`](OPERATIONS.md#health--readiness-probes)). Both the Compose app healthcheck
  and the image-level Dockerfile `HEALTHCHECK` call `/ready` over loopback HTTP with trusted
  `X-Forwarded-Proto: https` (uvicorn trusts forwarded headers only from
  `FORWARDED_ALLOW_IPS`/loopback/Docker bridge, never `*`, so direct plain HTTP still gets
  307) and use a 15s timeout with a readiness+2s urllib margin. `docker inspect --format
  '{{.State.Health.Status}}' $(docker compose ps -q app)` reports Compose health. Manual
  direct-loopback check in production: `curl -fsS -H 'X-Forwarded-Proto: https'
  http://127.0.0.1:8000/ready`.
- **Error tracking & alerts:** optionally set `WT_ERROR_TRACKING_DSN` (Sentry-compatible)
  and/or `WT_ERROR_TRACKING_WEBHOOK_URL` for unhandled error reports, and
  `WT_ALERT_WEBHOOK_URL` for failed scheduler jobs and `backup.sh`/`restore.sh` failures.
  URLs require HTTPS except loopback development HTTP; link-local/cloud-metadata/
  unspecified/multicast/reserved targets and malformed hostnames are rejected. Secrets are
  masked; payloads contain only safe metadata/error classes/alert summaries and never
  request bodies or credentials. Error tracking uses one overall timeout deadline across
  both targets and blocks the 500 only up to that deadline; alerts are bounded and
  fail-safe, and host scripts send JSON via a private curl config (URL not in process args).
  See [`OPERATIONS.md`](OPERATIONS.md#error-tracking-hook-optional) and
  [`OPERATIONS.md`](OPERATIONS.md#operational-alert-webhook-optional).
- **Smoke/restore validation:** `./scripts/smoke_compose.sh` (or `just smoke-compose`)
  builds/starts a throwaway Compose stack (app+db+redis+Caddy), runs registration/upload,
  `scripts/backup.sh`, a mutation, `scripts/restore.sh`, and verifies restored data/uploads,
  login and logs. Set `WT_SMOKE_BASE_URL` to probe an existing staging/public HTTPS target
  (see [`OPERATIONS.md`](OPERATIONS.md#stagingpublic-hosting-smoke-checklist)).
- **Scheduler:** `WT_METAL_SCHEDULER_ENABLED=true` (default) runs all in-process
  APScheduler jobs: daily metal-rate refresh at 10:00 IST (`WT_METAL_RATES_REFRESH_TIME_IST`,
  or legacy `WT_METAL_RATE_REFRESH_HOUR`, requires outbound HTTPS; toggle this job alone with
  `WT_METAL_RATES_AUTO_REFRESH_ENABLED`), month-end snapshots at 23:55 IST on the last day of each month,
  daily reminders/in-app notifications at 08:00 IST, and recurring monthly investments at
  09:00 IST. Setting `WT_METAL_SCHEDULER_ENABLED=false` pauses all four jobs; manual
  **Refresh live rates now** / `POST /api/v1/metal-rates/refresh`, manual overrides, manual
  snapshots/investment entries and in-app upcoming views still work. See
  [`METAL_RATES.md`](METAL_RATES.md).
- **MCP token rotation:** revoke OAuth grants via `POST /oauth/revoke` or
  `DELETE /api/v1/oauth/tokens/{id}` (or let short access TTLs/refresh rotation run); for
  the static fallback generate a new token (e.g. `openssl rand -hex 32`), update
  `WT_MCP_AUTH_TOKEN` in `.env`, run `docker compose up -d app`, update trusted clients.
- **Disable MCP:** set `WT_MCP_ENABLED=false` in `.env` and run `docker compose up -d app`.
- **Password/account:** after registering, change the password in Settings if needed.
  Additional users are not supported yet (one owner login per household).

## Security checklist for self-hosting

- [ ] `.env` exists with generated secrets, mode `600`, and is not committed or shared.
- [ ] The site is served over HTTPS with a trusted certificate; plain HTTP redirects.
- [ ] Port 8000 is bound to loopback only (default) and not forwarded from the internet.
- [ ] MCP is disabled, protected by OAuth 2.1 (with canonical https `WT_PUBLIC_BASE_URL`,
      per-IP OAuth rate/body limits and dynamic registration exposure reviewed), or protected
      with a long random static token fallback. Existing installs upgrading to this version
      must add `WT_PUBLIC_BASE_URL=https://<domain>[:port]` to `.env`.
- [ ] Backups run on a schedule and are copied off-host; restore has been tested once
      (for example with `./scripts/smoke_compose.sh` or a disposable stack).
- [ ] Logs are structured/captured with `request_id` and no secrets; `/ready` is monitored;
      optional error tracking and alert webhooks are configured and tested if desired.
- [ ] Host OS, Docker and images receive security updates; rebuild/pull after updates.
- [ ] For multi-worker deployments, `WT_RATE_LIMIT_REDIS_URL` points to a reachable shared
      Redis/Redis-compatible store (Compose does this by default); verify `/health` and login
      while Redis is running (shared-store outages fail closed for rate-limited endpoints).
- [ ] Household password is 8–20 characters and not reused elsewhere.
- [ ] If using an external reverse proxy, `X-Forwarded-Proto` is set and the proxy is the
      only route to the app.

See [`SECURITY.md`](SECURITY.md) for the full security model and production checklist.

## Troubleshooting

| Symptom | Likely cause / fix |
|---|---|
| `app` exits immediately with `WT_SECRET_KEY must be set...` | Missing or short `WT_SECRET_KEY`; run `install.sh` / `scripts/bootstrap.sh` or set a 32+ char random value in `.env`. |
| `app` exits with `WT_PUBLIC_BASE_URL ...` | Production requires explicit canonical https `WT_PUBLIC_BASE_URL` (installer/bootstrap write it); add `WT_PUBLIC_BASE_URL=https://<your-domain>[:port]` to `.env` and restart. |
| `app` exits with `WT_MCP_AUTH_TOKEN ...` | A static fallback token is set but shorter than 32 characters; generate a longer token, blank `WT_MCP_AUTH_TOKEN` for OAuth-only, or set `WT_MCP_ENABLED=false`. |
| `app` exits with `WT_AUTO_CREATE_TABLES=false` | Only in production if variables were overridden; keep it false and run migrations. |
| Browser warns certificate is invalid | Expected on `localhost`/internal CA until you accept or trust `caddy-root.crt` (see above). |
| Login appears to succeed but returns to sign-in over `http://` | Secure cookies require HTTPS; use the Caddy HTTPS URL or a TLS reverse proxy. |
| `docker compose up` fails: port already allocated | Another service owns the port; change `WT_HTTPS_PORT` in `.env` (e.g. `9443`) or `WT_APP_PORT`, or use an external reverse proxy and start only `app db`. |
| `docker compose pull` fails for the app image | The Docker Hub repo/image may not exist yet, Docker Hub may be unavailable/rate-limited, or network access failed; the installer falls back to the GHCR mirror (`ghcr.io/aravindmyd/networth-tracker`, updated in `.env` with a log line) and then to a local source build. Manually set `WT_IMAGE=ghcr.io/aravindmyd/networth-tracker` in `.env`, switch back with `WT_IMAGE=aravindmdy/wealth-tracker`, or use `docker-compose.build.yml` (required on arm64 hosts). |
| Caddy keeps retrying ACME / no certificate for a domain | DNS not pointing at the host, port 443 not reachable from the internet, `WT_HTTPS_PORT` not `443`, or `WT_DOMAIN` typo. For private/LAN hostnames set `WT_TLS_INTERNAL=1`. |
| `app` unhealthy / DB connection errors | Check `docker compose ps` and `docker compose logs db`; `/ready` returns `503` with `checks.database: unavailable` while `/health` may stay `200` when the DB is down (unless the shared rate-limit store is also down). Verify `.env` `POSTGRES_PASSWORD` still matches `WT_DATABASE_URL` if you changed it manually. Healthchecks use loopback `/ready` with `X-Forwarded-Proto: https`; direct plain HTTP is still redirected (307). |
| App fails startup or `/health`/`/ready` returns `503` after the rate-limit store was up | The configured shared rate-limit store (`WT_RATE_LIMIT_REDIS_URL`, Compose `redis` service) is unreachable/timing out. Startup eagerly pings it and `/health`/`/ready` fail closed (`503`); runtime rate-limited endpoints also return `503` with the fixed generic `"Internal server error"` message (OAuth shape where applicable) and `Retry-After`. Check `docker compose ps`/`logs redis app` and `.env` URL (no query/fragment, numeric DB path). Fix/restore Redis, or set `WT_RATE_LIMIT_REDIS_URL=` explicitly blank only for a single-worker deployment. |
| No alerts on failed backup/job | Set `WT_ALERT_WEBHOOK_URL` in `.env`/environment, ensure the host has `curl` and outbound access; delivery is best-effort with a timeout and never changes the script/job result. Error tracking uses `WT_ERROR_TRACKING_DSN`/`WT_ERROR_TRACKING_WEBHOOK_URL`. See [`OPERATIONS.md`](OPERATIONS.md). |
| App logs are not JSON / no request id | Set `WT_LOG_FORMAT=json` (or `text` key=value) and `WT_LOG_LEVEL`; app-generated access lines include `request_id` and echo/accept `X-Request-ID`. Use `WT_LOG_FORMAT` in `.env` and recreate the app container. |
| `502`/`503` from Caddy | App still starting or unhealthy; check `docker compose logs app` and health status. |
| MCP returns `401` | Missing/expired/revoked OAuth access token or wrong static token; check `WWW-Authenticate` (`resource_metadata`, `scope`), refresh via `/oauth/token` or verify `WT_MCP_AUTH_TOKEN` in `.env`. |
| MCP returns `403` | OAuth token lacks the required scope (`wealth:read`/`wealth:write`); check `WWW-Authenticate` and request least-privilege scopes at consent. |
| MCP returns `404` | `WT_MCP_ENABLED=false`, or request path lacks trailing slash through a strict proxy (`/mcp/`). |
| MCP returns `307` | Request used `/mcp`; follow redirect or use `/mcp/`. |
| Metal rates not updating | Outbound network blocked, GoodReturns page structure changed, or provider error. The last good rate is retained; use the UI manual override. Check `docker compose logs app`. |
| Forgot admin password | Use **Forgot password?** on the sign-in page (`/forgot-password`) once `WT_EMAIL_API_KEY` and `WT_PUBLIC_BASE_URL` are configured and mail delivery works; the reset link expires after `WT_PASSWORD_RESET_TTL_MIN` (default 30 min) and signs out all sessions. If email delivery is not configured/working, restore a backup or recreate the database (`docker compose down -v`, which deletes data). Keep backups and a safe password! |
| Need to start fresh | Back up anything you need, then `docker compose down -v` (deletes DB + cert volumes) and `docker compose up -d`. |

## Running without Docker

The Python wheel is self-contained. On any host with Python 3.12+ and a PostgreSQL database:

```bash
pip install dist/wealth_tracker-0.1.0-py3-none-any.whl
export WT_ENVIRONMENT=production WT_SECRET_KEY=... WT_DATABASE_URL=postgresql+asyncpg://...
export WT_AUTO_CREATE_TABLES=false WT_MCP_ENABLED=false
wealth-tracker migrate
wealth-tracker serve --host 127.0.0.1 --port 8000
```

Put a TLS reverse proxy in front, keep production guardrails enabled, and manage backups with
`pg_dump` yourself. See [`DEVELOPMENT.md`](DEVELOPMENT.md#packaging-and-release) for building
the wheel.
