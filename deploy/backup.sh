#!/usr/bin/env bash
# Nightly Postgres backup for Social Studio. Run from the repo root on the host:
#   deploy/backup.sh                      # writes ./backups/social-YYYYmmdd-HHMM.sql.gz
# cron:  17 3 * * *  cd /opt/orqelo-social && deploy/backup.sh >> /var/log/social-backup.log 2>&1
# Keeps KEEP_DAYS days. Copy the folder off the host (e.g. to R2) as well: a
# backup on the same disk doesn't survive losing the disk.
set -euo pipefail

KEEP_DAYS="${KEEP_DAYS:-14}"
OUT_DIR="${OUT_DIR:-backups}"
COMPOSE=(docker compose -f deploy/docker-compose.orqelo.yml --env-file deploy/.env.orqelo)

mkdir -p "$OUT_DIR"
file="$OUT_DIR/social-$(date -u +%Y%m%d-%H%M).sql.gz"
tmp="$file.partial"

# -T: no TTY, so the dump isn't mangled. Custom-format would be smaller, but
# plain SQL restores anywhere with psql.
"${COMPOSE[@]}" exec -T social-db pg_dump -U social -d social --no-owner --clean --if-exists \
  | gzip -9 > "$tmp"
gzip -t "$tmp"                      # refuse to keep a corrupt file
[ "$(stat -c %s "$tmp")" -gt 1024 ] || { echo "backup suspiciously small" >&2; exit 1; }
mv "$tmp" "$file"

find "$OUT_DIR" -name 'social-*.sql.gz' -mtime +"$KEEP_DAYS" -delete
echo "$(date -u +%FT%TZ) wrote $file ($(du -h "$file" | cut -f1))"
