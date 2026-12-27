#!/bin/sh
# Back up the Docker Compose Postgres database and uploaded files (images and documents).
# Produces backups/wealthtracker-<UTC timestamp>.sql.gz and
# backups/wealthtracker-uploads-<UTC timestamp>.tar.gz (uploads volume /data/uploads,
# including images/ and documents/).
# The app container is briefly stopped (if running) for a consistent DB + uploads snapshot
# and restarted automatically afterwards.
# Optional failure alert: WT_ALERT_WEBHOOK_URL/TIMEOUT_SECONDS from env or .env via
# scripts/alert.sh (URL never printed). Delivery is best-effort and never masks backup errors.
set -eu
umask 077

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$ROOT"
. "$ROOT/scripts/alert.sh"

tmp_sql=""
tmp_gz=""
tmp_uploads=""
app_was_running=0
app_stopped=0
failure_summary="Backup failed."
alerted=0

send_failure_alert() {
    if [ "$alerted" = "0" ]; then
        alerted=1
        wt_alert_send backup backup_failed "$failure_summary"
    fi
}

cleanup() {
    status=$?
    if [ -n "$tmp_sql" ] || [ -n "$tmp_gz" ] || [ -n "$tmp_uploads" ]; then
        rm -f "$tmp_sql" "$tmp_gz" "$tmp_uploads"
    fi
    if [ "$app_stopped" = "1" ] && [ "$app_was_running" = "1" ]; then
        docker compose start app >/dev/null 2>&1 || true
    fi
    if [ "$status" -ne 0 ]; then
        send_failure_alert
    fi
    return "$status"
}

fail() {
    echo "$1" >&2
    failure_summary=${2:-"Backup failed."}
    exit 1
}

trap cleanup EXIT
trap 'failure_summary="Backup failed: interrupted."; exit 1' HUP INT TERM

if [ ! -f .env ]; then
    fail "Missing .env in $ROOT. Run ./scripts/bootstrap.sh first." "Backup failed: missing .env configuration."
fi

mkdir -p backups
chmod 700 backups
stamp=$(date -u +%Y%m%d-%H%M%S)
out="backups/wealthtracker-$stamp.sql.gz"
uploads_out="backups/wealthtracker-uploads-$stamp.tar.gz"
tmp_sql="$out.tmp.sql"
tmp_gz="$out.tmp"
tmp_uploads="$uploads_out.tmp"

if docker compose ps --services --filter status=running 2>/dev/null | grep -qx app; then
    app_was_running=1
    echo "Stopping app briefly for a consistent database + uploads snapshot..."
    if ! docker compose stop app >/dev/null; then
        fail "Backup failed: could not stop the app container." "Backup failed while stopping the app."
    fi
    app_stopped=1
fi

echo "Dumping database..."
if ! docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists' > "$tmp_sql"; then
    fail "Backup failed: pg_dump returned an error (is the db container running?)." "Backup failed while dumping the database."
fi
gzip -c "$tmp_sql" > "$tmp_gz"

echo "Backing up uploaded images and documents..."
if ! docker compose run --rm --no-deps -T --entrypoint sh app -c 'mkdir -p /data/uploads && tar -C /data/uploads -czf - .' > "$tmp_uploads"; then
    fail "Backup failed: could not archive /data/uploads." "Backup failed while archiving uploads."
fi

chmod 600 "$tmp_gz" "$tmp_uploads"
mv "$tmp_gz" "$out"
mv "$tmp_uploads" "$uploads_out"
rm -f "$tmp_sql"

keep_days=${WT_BACKUP_KEEP_DAYS:-30}
case "$keep_days" in
    ''|*[!0-9]*)
        fail "Invalid WT_BACKUP_KEEP_DAYS: $keep_days" "Backup failed: invalid retention setting."
        ;;
esac
if [ "$keep_days" -gt 0 ]; then
    find backups -type f \( -name 'wealthtracker-*.sql.gz' -o -name 'wealthtracker-uploads-*.tar.gz' \) -mtime +"$keep_days" -delete
fi

if [ "$app_stopped" = "1" ] && [ "$app_was_running" = "1" ]; then
    echo "Restarting app container..."
    if ! docker compose start app >/dev/null; then
        fail "Backup completed, but restarting the app container failed." "Backup failed while restarting the app."
    fi
    app_stopped=0
fi

echo "Backup written to $out"
echo "Uploaded images and documents archived to $uploads_out"
