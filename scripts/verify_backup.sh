#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

if [[ $# -ne 1 ]]; then
  echo "Usage: bash scripts/verify_backup.sh <backup.dump>" >&2
  exit 2
fi

BACKUP_PATH="$(cd "$(dirname "$1")" && pwd)/$(basename "$1")"
CHECKSUM_PATH="$BACKUP_PATH.sha256"
if [[ ! -s "$BACKUP_PATH" || ! -s "$CHECKSUM_PATH" ]]; then
  echo "Backup or checksum file is missing: $BACKUP_PATH" >&2
  exit 1
fi

(
  cd "$(dirname "$BACKUP_PATH")"
  sha256sum --check "$(basename "$CHECKSUM_PATH")"
)

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

VERIFY_DB="railprs_verify_$(date -u +%s)_$$"
cleanup() {
  docker compose exec -T db sh -ec \
    'dropdb --if-exists --username="$POSTGRES_USER" "$1"' sh "$VERIFY_DB" >/dev/null 2>&1 || true
}
trap cleanup EXIT

echo "Creating isolated restore-verification database: $VERIFY_DB"
docker compose exec -T db sh -ec \
  'createdb --username="$POSTGRES_USER" --template=template0 "$1"' sh "$VERIFY_DB"

echo "Restoring backup into the isolated database..."
docker compose exec -T db sh -ec \
  'pg_restore --clean --if-exists --exit-on-error --no-owner --no-acl --username="$POSTGRES_USER" --dbname="$1"' \
  sh "$VERIFY_DB" < "$BACKUP_PATH"

echo "Checking restored schema and migration metadata..."
migration_rows="$(docker compose exec -T db sh -ec \
  'psql -X -A -t -v ON_ERROR_STOP=1 --username="$POSTGRES_USER" --dbname="$1" --command "SELECT count(*) FROM alembic_version"' \
  sh "$VERIFY_DB" | tr -d '\r')"
required_tables="$(docker compose exec -T db sh -ec \
  'psql -X -A -t -v ON_ERROR_STOP=1 --username="$POSTGRES_USER" --dbname="$1" --command "$2"' \
  sh "$VERIFY_DB" "SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public' AND table_name IN ('bookings','reservations','berth_occupancy','alembic_version')" | tr -d '\r')"

if [[ ! "$migration_rows" =~ ^[1-9][0-9]*$ || "$required_tables" != "4" ]]; then
  echo "Restore verification failed: migration metadata or required tables are missing." >&2
  exit 1
fi

echo "Restore verification PASSED."
echo "Alembic revision rows: $migration_rows"
echo "Required booking/inventory tables present: $required_tables"
echo "The temporary verification database will now be removed."
