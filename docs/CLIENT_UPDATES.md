# Client and server updates

Wealth Tracker is a self-hosted web app. The FastAPI server serves the REST API, MCP endpoint
and the built React single-page app (SPA); in production the browser also installs a service
worker for the PWA/offline shell. Updating the server image and updating the browser client are
two separate steps, and the browser cannot pull or update its own container.

## 1. Update the server on the host

For Docker Compose installs, update the container image from the host:

```sh
./scripts/backup.sh
docker compose pull && docker compose up -d
docker compose logs -f app
```

`docker compose up -d` starts the new image, which runs database migrations on startup when
`WT_RUN_MIGRATIONS=true`. Wait for the app to become healthy and verify `/ready` and `/health`
through HTTPS. Source builds (`docker-compose.build.yml`) update with `git pull` followed by
`docker compose -f docker-compose.yml -f docker-compose.build.yml up -d --build`. See
[DEPLOYMENT.md](DEPLOYMENT.md#upgrades) for the full upgrade and rollback guidance.

## 2. Reload the web app in the browser

Once the new server is running, open **Settings → App → App updates** (or reload the browser
tab). The page shows:

- **Client version**: the version compiled into the browser app (`__APP_VERSION__`).
- **Server version**: the package version reported by `GET /api/v1/version`.
- **Latest release**: the latest published GitHub release fetched server-side by
  `GET /api/v1/version` (cached in memory; `?refresh=1` bypasses the cache).
- **Check for updates** (with a loading state): calls `GET /api/v1/version?refresh=1` and checks
  whether a service worker update is already waiting on this device.
- **Update available**: shown when a newer GitHub release exists (with a **View release notes**
  link and host Docker upgrade command), when the server version differs from the client
  version, or when a waiting service worker is present.
- **Up to date**: shown when client and server versions match, no waiting service worker exists,
  and no newer release is reported.
- **Unavailable / Error with retry**: when the upstream GitHub Releases check is disabled,
  offline, or rate-limited, the endpoint still returns `200` with `release_check_status` set to
  `"disabled"` or `"unavailable"` and a short reason. When the version request itself fails,
  **Try again** retries the check.
- **Update now / Reload**: **Update now** sends `SKIP_WAITING` to a waiting service worker and
  reloads the page once after the new worker takes control. When only the server version
  differs, **Reload** reloads the page to fetch the new SPA shell and assets. (Reloading does
  not upgrade the server container.)

The in-app update banner (`UpdateBanner`) also surfaces a waiting service worker on any page,
with a per-tab dismissal remembered for that worker version. Both surfaces share the same
update helpers in `apps/web/src/appUpdate.ts`.

## Version endpoint

`GET /api/v1/version` is a small public endpoint for the update check. It requires no login,
is marked `Cache-Control: no-store` with the normal security headers, and accepts an optional
`?refresh=1` query parameter to bypass the in-memory release-check cache.

Response fields (`VersionOut`):

- `version`: running `wealthtracker` package version.
- `latest_version`: latest published release tag (normalized), or `null` when unavailable.
- `release_url`: validated release page URL, or `null`.
- `update_available`: `true` when `latest_version` is newer than `version` (SemVer 2.0).
- `release_check_status`: `"ok"`, `"disabled"`, `"unavailable"`, or `null`.
- `release_check_error`: concise reason when unavailable, or `null`.
- `checked_at`: ISO timestamp of the release check, or `null`.

```sh
curl -fsS "https://localhost:8443/api/v1/version?refresh=1"
```

## Configuration

| Variable | Default | Notes |
| --- | --- | --- |
| `WT_UPDATE_CHECK_ENABLED` | `true` | Set `false` to disable outbound GitHub Releases checks. |
| `WT_UPDATE_CHECK_RELEASES_URL` | GitHub Releases API (`latest`) | Must be an `http(s)` URL (`https` in production); blank disables checks. |
| `WT_UPDATE_CHECK_TIMEOUT_SECONDS` | `5.0` | Request timeout (`0.5` to `15.0` seconds). |
| `WT_UPDATE_CHECK_CACHE_TTL_SECONDS` | `1800` | In-memory cache TTL (`60` to `86400` seconds); failures cache for 60s. |

## What this page does not do

The browser cannot pull a new Docker image, restart the app container, run migrations or update
the host. It only compares versions, surfaces a newer published release with upgrade guidance,
detects a waiting service worker, and reloads the web app once the server has already been
updated. No automatic background image pull or telemetry is performed.
