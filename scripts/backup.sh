#!/bin/sh
# Back up the Docker Compose Postgres database and uploaded files (images and documents).
# Produces backups/wealthtracker-<UTC timestamp>.sql.gz and
# backups/wealthtracker-uploads-<UTC timestamp>.tar.gz (uploads volume /data/uploads,
# including images/ and documents/).
# The app container is briefly stopped (if running) for a consistent DB + uploads snapshot
# and restarted automatically afterwards.
set -eu
umask 077

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$ROOT"

if [ ! -f .env ]; then
    echo "Missing .env in $ROOT. Run ./scripts/bootstrap.sh first." >&2
    exit 1
fi

mkdir -p backups
chmod 700 backups
stamp=$(date -u +%Y%m%d-%H%M%S)
out="backups/wealthtracker-$stamp.sql.gz"
uploads_out="backups/wealthtracker-uploads-$stamp.tar.gz"
tmp_sql="$out.tmp.sql"
tmp_gz="$out.tmp"
tmp_uploads="$uploads_out.tmp"
app_was_running=0
app_stopped=0

cleanup() {
    status=$?
    rm -f "$tmp_sql" "$tmp_gz" "$tmp_uploads"
    if [ "$app_stopped" = "1" ] && [ "$app_was_running" = "1" ]; then
        docker compose start app >/dev/null 2>&1 || true
    fi
    return "$status"
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM

if docker compose ps --services --filter status=running 2>/dev/null | grep -qx app; then
    app_was_running=1
    echo "Stopping app briefly for a consistent database + uploads snapshot..."
    if ! docker compose stop app >/dev/null; then
        echo "Backup failed: could not stop the app container." >&2
        exit 1
    fi
    app_stopped=1
fi

echo "Dumping database..."
if ! docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists' > "$tmp_sql"; then
    echo "Backup failed: pg_dump returned an error (is the db container running?)." >&2
    exit 1
fi
gzip -c "$tmp_sql" > "$tmp_gz"

echo "Backing up uploaded images and documents..."
if ! docker compose run --rm --no-deps -T --entrypoint sh app -c 'mkdir -p /data/uploads && tar -C /data/uploads -czf - .' > "$tmp_uploads"; then
    echo "Backup failed: could not archive /data/uploads." >&2
    exit 1
fi

chmod 600 "$tmp_gz" "$tmp_uploads"
mv "$tmp_gz" "$out"
mv "$tmp_uploads" "$uploads_out"
rm -f "$tmp_sql"

keep_days=${WT_BACKUP_KEEP_DAYS:-30}
case "$keep_days" in
    ''|*[!0-9]*)
        echo "Invalid WT_BACKUP_KEEP_DAYS: $keep_days" >&2
        exit 1
        ;;
esac
if [ "$keep_days" -gt 0 ]; then
    find backups -type f \( -name 'wealthtracker-*.sql.gz' -o -name 'wealthtracker-uploads-*.tar.gz' \) -mtime +"$keep_days" -delete
fi

if [ "$app_stopped" = "1" ] && [ "$app_was_running" = "1" ]; then
    echo "Restarting app container..."
    docker compose start app >/dev/null
    app_stopped=0
fi

echo "Backup written to $out"
echo "Uploaded images and documents archived to $uploads_out"
