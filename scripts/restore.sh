#!/bin/sh
# Restore a database backup (and optionally the matching uploads archive: images + documents) created by
# scripts/backup.sh.
# Usage: scripts/restore.sh backups/wealthtracker-YYYYmmdd-HHMMSS.sql.gz [uploads.tar.gz]
# If the uploads archive is omitted, a sibling wealthtracker-uploads-<same stamp>.tar.gz
# is restored automatically when present.
# Set WT_RESTORE_YES=1 to skip the interactive confirmation.
# Optional failure alert: WT_ALERT_WEBHOOK_URL/TIMEOUT_SECONDS from env or .env via
# scripts/alert.sh (URL never printed). Delivery is best-effort and never masks restore errors.
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$ROOT"
. "$ROOT/scripts/alert.sh"

tmp_sql=""
failure_summary="Restore failed."
alert_enabled=1

cleanup() {
    status=$?
    if [ -n "$tmp_sql" ]; then
        rm -f "$tmp_sql"
    fi
    if [ "$status" -ne 0 ] && [ "$alert_enabled" = "1" ]; then
        wt_alert_send restore restore_failed "$failure_summary"
    fi
    return "$status"
}

fail() {
    echo "$1" >&2
    failure_summary=${2:-"Restore failed."}
    exit 1
}

trap cleanup EXIT
trap 'fail "Restore interrupted." "Restore failed: interrupted."' HUP INT TERM

if [ "$#" -lt 1 ] || [ "$#" -gt 2 ]; then
    alert_enabled=0
    echo "Usage: $0 <backup-file.sql.gz> [uploads-archive.tar.gz]" >&2
    exit 2
fi
backup_file=$1
if [ ! -f "$backup_file" ]; then
    fail "Backup file not found: $backup_file" "Restore failed: backup file not found."
fi
if [ ! -f .env ]; then
    fail "Missing .env in $ROOT. Run ./scripts/bootstrap.sh first." "Restore failed: missing .env configuration."
fi

uploads_file=${2:-}
if [ -n "$uploads_file" ] && [ ! -f "$uploads_file" ]; then
    fail "Uploads archive not found: $uploads_file" "Restore failed: uploads archive not found."
fi
if [ -z "$uploads_file" ]; then
    derived=$(printf '%s' "$backup_file" | sed 's#wealthtracker-\([0-9][0-9]*-[0-9][0-9]*\)\.sql\.gz#wealthtracker-uploads-\1.tar.gz#')
    if [ "$derived" != "$backup_file" ] && [ -f "$derived" ]; then
        uploads_file=$derived
    fi
fi

if [ "${WT_RESTORE_YES:-}" != "1" ]; then
    if [ -n "$uploads_file" ]; then
        printf "This will REPLACE the current Wealth Tracker database AND uploaded files (images and documents) from %s. Type 'restore' to continue: " "$uploads_file"
    else
        printf "This will REPLACE the current Wealth Tracker database (no uploads archive found; uploaded files will be left unchanged). Type 'restore' to continue: "
    fi
    read -r answer
    if [ "$answer" != "restore" ]; then
        alert_enabled=0
        echo "Aborted."
        exit 1
    fi
fi

# Validate the uploads archive BEFORE touching the database or stopping the app, so a
# corrupt/tar-slip archive leaves the current database and uploads untouched.
if [ -n "$uploads_file" ]; then
    echo "Validating uploads archive..."
    if ! docker compose run --rm --no-deps -T --entrypoint wealth-tracker app \
        uploads-restore --verify-only - < "$uploads_file"; then
        fail "Uploads archive validation failed; database and current uploads were not changed." "Restore failed: uploads archive validation failed."
    fi
fi

tmp_sql=$(mktemp "${TMPDIR:-/tmp}/wealthtracker-restore.XXXXXX")

if ! gzip -dc "$backup_file" > "$tmp_sql"; then
    fail "Failed to decompress $backup_file" "Restore failed: could not decompress database backup."
fi

echo "Stopping app container to avoid concurrent writes..."
if ! docker compose stop app >/dev/null; then
    fail "Restore failed: could not stop the app container." "Restore failed while stopping the app."
fi

echo "Restoring database..."
if ! docker compose exec -T db sh -c 'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' < "$tmp_sql"; then
    fail "Restore failed. The app container is stopped; fix the error and run 'docker compose start app'." "Restore failed while restoring the database."
fi

if [ -n "$uploads_file" ]; then
    echo "Restoring uploaded files (images and documents) from $uploads_file..."
    # Safe extraction to a staging directory + swap; existing uploads are preserved on failure.
    if ! docker compose run --rm --no-deps -T --entrypoint wealth-tracker app \
        uploads-restore --uploads-dir /data/uploads - < "$uploads_file"; then
        fail "Uploads restore failed; previous uploads were preserved. Database was restored but the app container is stopped; fix the archive and retry the uploads restore, then run 'docker compose start app'." "Restore failed while restoring uploads."
    fi
else
    echo "No uploads archive supplied or found next to the database backup; uploaded files were not changed." >&2
fi

echo "Starting app container..."
if ! docker compose start app >/dev/null; then
    fail "Restore completed, but restarting the app container failed." "Restore failed while restarting the app."
fi
echo "Restore complete."
