# Deployment & home-lab guide

This guide is for self-hosting Wealth Tracker with Docker Compose on a home server, NAS,
Raspberry Pi (64-bit, 2 GB+ RAM recommended) or a small VPS. For local development see
[`DEVELOPMENT.md`](DEVELOPMENT.md); for every setting see [`CONFIGURATION.md`](CONFIGURATION.md).

## What you get

`compose.yaml` runs three services on a private Docker network:

| Service | Image | Role |
|---|---|---|
| `app` | built from `Dockerfile` | FastAPI REST API + MCP server + built React SPA on port 8000 |
| `db` | `postgres:16-alpine` | PostgreSQL database (persistent volume) |
| `caddy` | `caddy:2-alpine` | HTTPS reverse proxy with automatic certificates |

```text
browser / MCP client
        │ HTTPS (80/443)
        ▼
     caddy ──HTTP──► app:8000 ──► db:5432
     [certs volume]              [Postgres volume]
```

The app container runs as a non-root user and applies Alembic migrations on startup before
serving. The raw app port is published only on host loopback (`127.0.0.1:8000`) for an
external reverse proxy or debugging; **browsers should use the HTTPS URL**.

## Prerequisites

- Docker Engine 24+ with Compose v2 (`docker compose version`)
- `git`
- Ports **80** and **443** available on the host (or custom `WT_HTTP_PORT` / `WT_HTTPS_PORT`
  in `.env`, e.g. `8080`/`8443` if another proxy owns 80/443)
- Outbound internet access for pulling images and (optionally) daily metal-rate refresh.
  Running fully offline works too: set `WT_METAL_SCHEDULER_ENABLED=false`.

## Quick start

```sh
git clone https://github.com/aravindmyd/networth-tracker.git
cd networth-tracker
./scripts/bootstrap.sh          # creates .env (mode 600) with random secrets
docker compose up -d --build
```

Or use `just up` (runs bootstrap if needed, then builds and starts).

Check status and logs:

```sh
docker compose ps               # all services should become healthy
docker compose logs -f app caddy
```

Open **<https://localhost>** and accept Caddy's local certificate warning once. Register the
first household and owner account (password: 12–128 characters; see the password policy in
[`SECURITY.md`](SECURITY.md)). Registration closes after the first user.

> **HTTPS is required for sign-in.** Production mode forces `Secure` cookies and redirects
> plain HTTP, so `http://<lan-ip>:8000` will not hold a session. Use the HTTPS endpoint.

### What `bootstrap.sh` does

- Copies `.env.example` to `.env` (never overwrites an existing `.env`).
- Generates random `WT_SECRET_KEY` (64 hex chars), `POSTGRES_PASSWORD` (36 hex chars) and
  `WT_MCP_AUTH_TOKEN` (64 hex chars).
- Updates the local-dev `WT_DATABASE_URL` password to match `POSTGRES_PASSWORD` and sets
  file mode `600`.
- Prints the next steps. The generated MCP token is stored in `.env`; read it with
  `grep WT_MCP_AUTH_TOKEN .env` when configuring a trusted client.

`compose.yaml` always runs the app with `WT_ENVIRONMENT=production`,
`WT_AUTO_CREATE_TABLES=false`, `WT_FORCE_HTTPS=true`, `WT_SESSION_COOKIE_SECURE=true` and
`WT_DATABASE_URL` pointing at the `db` service. Variables in `.env` are used by Compose for
interpolation; the local-development defaults (`WT_ENVIRONMENT=development`, localhost DB URL)
do not leak into the container.

## HTTPS and domain options

### 1. Default: `https://localhost`

The default `deploy/caddy/Caddyfile` serves `WT_DOMAIN=localhost` using Caddy's internal CA.
Browsers show a warning until you trust the certificate. To trust it system-wide:

```sh
docker compose cp caddy:/data/caddy/pki/authorities/local/root.crt ./caddy-root.crt
# Then import caddy-root.crt into your OS/browser trust store.
```

`caddy-root.crt` is gitignored. This mode is convenient for a laptop or a single machine on
localhost, not for other devices on the LAN (the certificate is valid only for localhost).

### 2. Public domain (automatic Let's Encrypt)

1. Point an A/AAAA record (e.g. `wealth.example.com`) at the server's public IP.
2. Forward TCP 80, TCP 443 and UDP 443 to the host; keep `WT_HTTP_PORT=80`,
   `WT_HTTPS_PORT=443`.
3. Set `WT_DOMAIN=wealth.example.com` in `.env`.
4. Run `docker compose up -d caddy` (or `docker compose up -d`).

Caddy obtains and renews the certificate automatically. Certificates persist in the
`caddy_data` volume.

### 3. Private/LAN hostname or IP (internal CA)

For a hostname like `wealth.home.arpa` or `192.168.1.20` where public ACME cannot issue a
certificate:

1. Point local DNS at the host (or use the IP).
2. In `.env`, set:
   ```dotenv
   WT_DOMAIN=wealth.home.arpa
   WT_CADDYFILE=./deploy/caddy/Caddyfile.internal
   ```
3. `docker compose up -d caddy`
4. Trust Caddy's internal root CA on client devices (copy/import `caddy-root.crt` as above)
   or click through the warning once per device.

### 4. Existing reverse proxy (Nginx, Traefik, Nginx Proxy Manager, Tailscale, …)

Skip the bundled Caddy and point your own TLS-terminating proxy at the app's loopback port:

```sh
docker compose up -d app db     # starts app + db only; Caddy and ports 80/443 untouched
```

- Proxy to `http://127.0.0.1:8000` (change `WT_APP_PORT` in `.env` if needed).
- Preserve the original `Host` header and send `X-Forwarded-Proto: https`.
- Uvicorn in the container trusts forwarded headers from the Docker network
  (`FORWARDED_ALLOW_IPS=*`), so HTTPS redirects, HSTS and secure cookies work behind the
  proxy. Do not expose port 8000 to untrusted networks.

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
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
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
> `/mcp` → `/mcp/`). Preserve the `Authorization` header.

## Configuration

Edit `.env` and apply changes with `docker compose up -d` (Compose recreates changed
services). Never commit `.env`. Key options for Compose:

| Variable | Default | Notes |
|---|---|---|
| `WT_DOMAIN` | `localhost` | Caddy site address |
| `WT_HTTP_PORT` / `WT_HTTPS_PORT` | `80` / `443` | Host ports mapped to Caddy |
| `WT_APP_PORT` | `8000` | Loopback-only raw app port |
| `WT_CADDYFILE` | `./deploy/caddy/Caddyfile` | Mounted Caddyfile (`Caddyfile.internal` for LAN CA) |
| `WT_SECRET_KEY` | generated | ≥32 random chars (required in production) |
| `POSTGRES_PASSWORD` | generated | Database password (keep in sync; bootstrap handles it) |
| `WT_MCP_ENABLED` | `true` | Set `false` to disable `/mcp/` and not require a token |
| `WT_MCP_AUTH_TOKEN` | generated | Bearer token for MCP (≥32 chars if enabled) |
| `WT_METAL_SCHEDULER_ENABLED` | `true` | Daily rate refresh at `WT_METAL_RATE_REFRESH_HOUR` IST |
| `WT_APP_NAME` | `Wealth Tracker` | Shown in API metadata/health |

All application and Compose variables are documented in
[`CONFIGURATION.md`](CONFIGURATION.md). If you change `WT_SECRET_KEY` in production,
existing sessions remain valid until expiry (session tokens are stored hashed, not signed
with this key), but rotate it if exposed.

## Data, volumes and backups

Named Docker volumes (prefixed with the Compose project name, `wealth-tracker_`):

| Volume | Contents |
|---|---|
| `wealthtracker_pgdata` | PostgreSQL data — **the only stateful user data** |
| `caddy_data` | TLS certificates and ACME account keys |
| `caddy_config` | Caddy runtime config |

The app container is stateless. `docker compose down` stops services and keeps volumes;
`docker compose down -v` **deletes the database and certificates** (destructive).

### Back up

```sh
./scripts/backup.sh            # or: just backup
```

This runs `pg_dump --clean --if-exists` inside the `db` container and writes
`backups/wealthtracker-YYYYmmdd-HHMMSS.sql.gz` (UTC timestamp). Backups older than
`WT_BACKUP_KEEP_DAYS` (default 30; `0` disables pruning) are removed. `backups/` is
gitignored. Run it before every upgrade and schedule it, for example with cron:

```cron
15 2 * * * cd /opt/wealth-tracker && WT_BACKUP_KEEP_DAYS=30 ./scripts/backup.sh >> backups/backup.log 2>&1
```

Copy backups off the machine (e.g. to another NAS/cloud) — a backup on the same disk is not
a real backup. Back up `.env` and `caddy-root.crt` separately in a password manager or
secret store; they are not part of the database dump. The Caddy certificate volume can be
recreated automatically, though backing it up avoids re-issuing certificates.

### Restore

```sh
./scripts/restore.sh backups/wealthtracker-20261225-020015.sql.gz
# or: just restore backups/wealthtracker-20261225-020015.sql.gz
```

The script asks you to type `restore`, stops the `app` container, restores the dump with
`psql -v ON_ERROR_STOP=1`, then starts the app again (which re-runs migrations if needed).
Set `WT_RESTORE_YES=1` to skip the interactive prompt. If the restore fails, the app stays
stopped so you can inspect the database; fix the error and run `docker compose start app`.
Restoring replaces the current database — take a fresh backup first if it contains data you
want to keep.

## Upgrades

```sh
./scripts/backup.sh
git pull
docker compose up -d --build
docker compose logs -f app
```

- The image is rebuilt locally from the updated source; Caddy/Postgres images update with
  `docker compose pull` before `up`.
- Migrations run automatically on `app` startup (`WT_RUN_MIGRATIONS=true` in
  `compose.yaml`). To run them manually without starting the server:
  ```sh
  docker compose run --rm -e WT_RUN_MIGRATIONS=false app wealth-tracker migrate
  ```
- Wait for `docker compose ps` to show `app` healthy and verify `/health` through HTTPS.
- PostgreSQL is pinned to major version 16. Upgrading to a new Postgres major requires
  dumping/restoring (or `pg_upgrade`); do not just change the image tag against an existing
  volume.

## Operations

- **Logs:** `docker compose logs -f app caddy db` (`just logs` follows app + caddy).
- **Restart:** `docker compose restart app`; recreate after `.env` changes:
  `docker compose up -d app`.
- **Health:** `docker inspect --format '{{.State.Health.Status}}' $(docker compose ps -q app)`
  or open `https://<domain>/health`. The endpoint reports status, app name and environment.
- **Metal rates:** refreshed daily at 10:00 IST when `WT_METAL_SCHEDULER_ENABLED=true`
  (requires outbound HTTPS). You can also click **Refresh live rates now** in the UI or
  `POST /api/v1/metal-rates/refresh`. Disable the scheduler if offline; manual override
  still works. See [`METAL_RATES.md`](METAL_RATES.md).
- **MCP token rotation:** generate a new token (e.g. `openssl rand -hex 32`), update
  `WT_MCP_AUTH_TOKEN` in `.env`, run `docker compose up -d app`, update trusted clients.
- **Disable MCP:** set `WT_MCP_ENABLED=false` in `.env` and run `docker compose up -d app`.
- **Password/account:** after registering, change the password in Settings if needed.
  Additional users are not supported yet (one owner login per household).

## Security checklist for self-hosting

- [ ] `.env` exists with generated secrets, mode `600`, and is not committed or shared.
- [ ] The site is served over HTTPS with a trusted certificate; plain HTTP redirects.
- [ ] Port 8000 is bound to loopback only (default) and not forwarded from the internet.
- [ ] MCP is disabled or protected with a long random token; do not expose it publicly until
      OAuth 2.1 lands.
- [ ] Backups run on a schedule and are copied off-host; restore has been tested once.
- [ ] Host OS, Docker and images receive security updates; rebuild after `git pull`.
- [ ] Household password is at least 12 characters and not reused elsewhere.
- [ ] If using an external reverse proxy, `X-Forwarded-Proto` is set and the proxy is the
      only route to the app.

See [`SECURITY.md`](SECURITY.md) for the full security model and production checklist.

## Troubleshooting

| Symptom | Likely cause / fix |
|---|---|
| `app` exits immediately with `WT_SECRET_KEY must be set...` | Missing or short `WT_SECRET_KEY`; run `scripts/bootstrap.sh` or set a 32+ char random value in `.env`. |
| `app` exits with `WT_MCP_AUTH_TOKEN ...` | MCP is enabled without a 32+ char token; run bootstrap, set `WT_MCP_AUTH_TOKEN`, or set `WT_MCP_ENABLED=false`. |
| `app` exits with `WT_AUTO_CREATE_TABLES=false` | Only in production if variables were overridden; keep it false and run migrations. |
| Browser warns certificate is invalid | Expected on `localhost`/internal CA until `caddy-root.crt` is trusted (see above). |
| Login appears to succeed but returns to sign-in over `http://` | Secure cookies require HTTPS; use the Caddy HTTPS URL or a TLS reverse proxy. |
| `docker compose up` fails: port 80/443 already allocated | Another service owns the port; set `WT_HTTP_PORT`/`WT_HTTPS_PORT` (e.g. `8080`/`8443`) or use an external reverse proxy and start only `app db`. |
| Caddy keeps retrying ACME / no certificate for a domain | DNS not pointing at the host, ports 80/443 not reachable from the internet, or `WT_DOMAIN` typo. For private domains use `Caddyfile.internal` with `tls internal`. |
| `app` unhealthy / DB connection errors | Check `docker compose ps` and `docker compose logs db`; the app waits for a healthy DB. Verify `.env` `POSTGRES_PASSWORD` still matches `WT_DATABASE_URL` if you changed it manually. |
| `502`/`503` from Caddy | App still starting or unhealthy; check `docker compose logs app` and health status. |
| MCP returns `401` | Missing/wrong `Authorization: Bearer <WT_MCP_AUTH_TOKEN>`; check `.env` and restart `app`. |
| MCP returns `404` | `WT_MCP_ENABLED=false`, or request path lacks trailing slash through a strict proxy (`/mcp/`). |
| MCP returns `307` | Request used `/mcp`; follow redirect or use `/mcp/`. |
| Metal rates not updating | Outbound network blocked, GoodReturns page structure changed, or provider error. The last good rate is retained; use the UI manual override. Check `docker compose logs app`. |
| Forgot admin password | No password-reset flow yet. Restore a backup if needed; restoring access generally requires a new database (`docker compose down -v`) which deletes data. Keep backups and a safe password! |
| Need to start fresh | Back up anything you need, then `docker compose down -v` (deletes DB + cert volumes) and `docker compose up -d --build`. |

## Running without Docker

The Python wheel is self-contained. On any host with Python 3.12+ and a PostgreSQL database:

```sh
pip install dist/wealth_tracker-0.1.0-py3-none-any.whl
export WT_ENVIRONMENT=production WT_SECRET_KEY=... WT_DATABASE_URL=postgresql+asyncpg://...
export WT_AUTO_CREATE_TABLES=false WT_MCP_ENABLED=false
wealth-tracker migrate
wealth-tracker serve --host 127.0.0.1 --port 8000
```

Put a TLS reverse proxy in front, keep production guardrails enabled, and manage backups with
`pg_dump` yourself. See [`DEVELOPMENT.md`](DEVELOPMENT.md#packaging-and-release) for building
the wheel.
