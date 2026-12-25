#!/bin/sh
# Restore a database backup created by scripts/backup.sh.
# Usage: scripts/restore.sh backups/wealthtracker-YYYYmmdd-HHMMSS.sql.gz
# Set WT_RESTORE_YES=1 to skip the interactive confirmation.
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$ROOT"

if [ "$#" -ne 1 ]; then
    echo "Usage: $0 <backup-file.sql.gz>" >&2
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

if [ "${WT_RESTORE_YES:-}" != "1" ]; then
    printf "This will REPLACE the current Wealth Tracker database. Type 'restore' to continue: "
    read -r answer
    if [ "$answer" != "restore" ]; then
        echo "Aborted."
        exit 1
    fi
fi

tmp_sql=$(mktemp "${TMPDIR:-/tmp}/wealthtracker-restore.XXXXXX.sql")
trap 'rm -f "$tmp_sql"' EXIT HUP INT TERM

if ! gzip -dc "$backup_file" > "$tmp_sql"; then
    echo "Failed to decompress $backup_file" >&2
    exit 1
fi

echo "Stopping app container to avoid concurrent writes..."
docker compose stop app >/dev/null

echo "Restoring database..."
if docker compose exec -T db sh -c 'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' < "$tmp_sql"; then
    echo "Starting app container..."
    docker compose start app >/dev/null
    echo "Restore complete."
else
    echo "Restore failed. The app container is stopped; fix the error and run 'docker compose start app'." >&2
    exit 1
fi
