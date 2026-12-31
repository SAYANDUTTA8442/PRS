#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

BACKUP_DIR="${BACKUP_DIR:-$ROOT_DIR/backups}"
mkdir -p "$BACKUP_DIR"
chmod 700 "$BACKUP_DIR"

STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
TEMP_DUMP="$(mktemp "$BACKUP_DIR/.rail-prs-$STAMP.XXXXXX.dump")"
TEMP_CHECKSUM="$TEMP_DUMP.sha256"
# Reuse mktemp's random suffix so backups taken in the same second never collide.
UNIQUE="${TEMP_DUMP%.dump}"
OUTPUT="$BACKUP_DIR/rail-prs-$STAMP-${UNIQUE##*.}.dump"
trap 'rm -f "$TEMP_DUMP" "$TEMP_CHECKSUM"' EXIT

echo "Creating PostgreSQL custom-format backup..."
docker compose exec -T db sh -ec \
  'pg_dump --format=custom --no-owner --no-acl --username="$POSTGRES_USER" --dbname="$POSTGRES_DB"' \
  > "$TEMP_DUMP"

if [[ ! -s "$TEMP_DUMP" ]]; then
  echo "Backup failed: pg_dump produced an empty archive." >&2
  exit 1
fi

echo "Validating archive structure..."
docker compose exec -T db pg_restore --list < "$TEMP_DUMP" > /dev/null

chmod 600 "$TEMP_DUMP"
mv "$TEMP_DUMP" "$OUTPUT"
(
  cd "$BACKUP_DIR"
  sha256sum "$(basename "$OUTPUT")" > "$(basename "$OUTPUT").sha256"
)
chmod 600 "$OUTPUT" "$OUTPUT.sha256"
trap - EXIT

echo "Backup created: $OUTPUT"
echo "Checksum: $OUTPUT.sha256"
echo "Run: bash scripts/verify_backup.sh \"$OUTPUT\""
