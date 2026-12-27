#!/bin/sh
# Restore a database backup (and optionally the matching uploads archive: images + documents) created by
# scripts/backup.sh.
# Usage: scripts/restore.sh backups/wealthtracker-YYYYmmdd-HHMMSS.sql.gz [uploads.tar.gz]
# If the uploads archive is omitted, a sibling wealthtracker-uploads-<same stamp>.tar.gz
# is restored automatically when present.
# Set WT_RESTORE_YES=1 to skip the interactive confirmation.
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$ROOT"

if [ "$#" -lt 1 ] || [ "$#" -gt 2 ]; then
    echo "Usage: $0 <backup-file.sql.gz> [uploads-archive.tar.gz]" >&2
    exit 2
fi
backup_file=$1
if [ ! -f "$backup_file" ]; then
    echo "Backup file not found: $backup_file" >&2
    exit 1
fi
if [ ! -f .env ]; then
    echo "Missing .env in $ROOT. Run ./scripts/bootstrap.sh first." >&2
    exit 1
fi

uploads_file=${2:-}
if [ -n "$uploads_file" ] && [ ! -f "$uploads_file" ]; then
    echo "Uploads archive not found: $uploads_file" >&2
    exit 1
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
        echo "Uploads archive validation failed; database and current uploads were not changed." >&2
        exit 1
    fi
fi

tmp_sql=$(mktemp "${TMPDIR:-/tmp}/wealthtracker-restore.XXXXXX")
trap 'rm -f "$tmp_sql"' EXIT HUP INT TERM

if ! gzip -dc "$backup_file" > "$tmp_sql"; then
    echo "Failed to decompress $backup_file" >&2
    exit 1
fi

echo "Stopping app container to avoid concurrent writes..."
docker compose stop app >/dev/null

echo "Restoring database..."
if ! docker compose exec -T db sh -c 'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' < "$tmp_sql"; then
    echo "Restore failed. The app container is stopped; fix the error and run 'docker compose start app'." >&2
    exit 1
fi

if [ -n "$uploads_file" ]; then
    echo "Restoring uploaded files (images and documents) from $uploads_file..."
    # Safe extraction to a staging directory + swap; existing uploads are preserved on failure.
    if ! docker compose run --rm --no-deps -T --entrypoint wealth-tracker app \
        uploads-restore --uploads-dir /data/uploads - < "$uploads_file"; then
        echo "Uploads restore failed; previous uploads were preserved. Database was restored but the app container is stopped; fix the archive and retry the uploads restore, then run 'docker compose start app'." >&2
        exit 1
    fi
else
    echo "No uploads archive supplied or found next to the database backup; uploaded files were not changed." >&2
fi

echo "Starting app container..."
docker compose start app >/dev/null
echo "Restore complete."
