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
- **Check for updates** (with a loading state): fetches the server version and checks whether a
  service worker update is already waiting on this device.
- **Update available**: shown when the server version differs from the client version, or when
  a waiting service worker is present (including one detected when the section loads).
- **Up to date**: shown when both versions match and no waiting service worker exists.
- **Error with retry**: shown when the version request fails; **Try again** retries the check.
- **Update now / Reload**: **Update now** sends `SKIP_WAITING` to a waiting service worker and
  reloads the page once after the new worker takes control. When only the server version
  differs, **Reload** reloads the page to fetch the new SPA shell and assets.

The in-app update banner (`UpdateBanner`) also surfaces a waiting service worker on any page,
with a per-tab dismissal remembered for that worker version. Both surfaces share the same
update helpers in `apps/web/src/appUpdate.ts`.

## Version endpoint

`GET /api/v1/version` is a small public endpoint for the update check. It requires no login,
returns `{"version": "<wealthtracker package version>"}`, and is marked `Cache-Control:
no-store` with the normal security headers.

```sh
curl -fsS https://localhost:8443/api/v1/version
```

## What this page does not do

The browser cannot pull a new Docker image, restart the app container, run migrations or update
the host. It only compares versions, detects a waiting service worker and reloads the web app
once the server has already been updated. No automatic background image pull, release-feed
request or telemetry is added.
