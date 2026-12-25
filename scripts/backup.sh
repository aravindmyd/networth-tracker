#!/bin/sh
# Back up the Docker Compose Postgres database to backups/wealthtracker-<UTC timestamp>.sql.gz
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$ROOT"

if [ ! -f .env ]; then
    echo "Missing .env in $ROOT. Run ./scripts/bootstrap.sh first." >&2
    exit 1
fi

mkdir -p backups
stamp=$(date -u +%Y%m%d-%H%M%S)
out="backups/wealthtracker-$stamp.sql.gz"
tmp_sql="$out.tmp.sql"
tmp_gz="$out.tmp"
trap 'rm -f "$tmp_sql" "$tmp_gz"' EXIT HUP INT TERM

echo "Dumping database..."
if ! docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists' > "$tmp_sql"; then
    echo "Backup failed: pg_dump returned an error (is the db container running?)." >&2
    exit 1
fi

gzip -c "$tmp_sql" > "$tmp_gz"
mv "$tmp_gz" "$out"
rm -f "$tmp_sql"

keep_days=${WT_BACKUP_KEEP_DAYS:-30}
case "$keep_days" in
    ''|*[!0-9]*)
        echo "Invalid WT_BACKUP_KEEP_DAYS: $keep_days" >&2
        exit 1
        ;;
esac
if [ "$keep_days" -gt 0 ]; then
    find backups -type f -name 'wealthtracker-*.sql.gz' -mtime +"$keep_days" -delete
fi

echo "Backup written to $out"
