#!/bin/sh
# Move the data of the old single database into the databases of the services. docs/architecture.md has the whole
# procedure (backup, order, going back).
#
#   sh ops/split_database/run.sh --dry-run
#   sh ops/split_database/run.sh
#
# SOURCE_DB: the old database (default: POSTGRES_DB of .env). PG_ADMIN: a superuser of this Postgres (default:
# POSTGRES_USER of .env; `postgres` on a volume that was not made by this Compose file).
set -eu
cd "$(dirname "$0")/../.."
COMPOSE="${COMPOSE:-docker compose}"
export MSYS_NO_PATHCONV=1       # Git Bash on Windows would rewrite the container paths below

$COMPOSE up -d --wait postgres minio
running="$($COMPOSE ps --services --status running | grep -E '^(gateway|identity|study|study-worker|learning|practice|practice-worker|document-index|document-index-worker)$' || true)"
if [ -n "$running" ]; then
  echo "Stop the services first: docker compose stop $(echo $running)" >&2
  exit 1
fi

admin() { $COMPOSE exec -T -e PG_ADMIN="${PG_ADMIN:-}" postgres sh -c "$1"; }
admin 'PG_ADMIN="${PG_ADMIN:-$POSTGRES_USER}" sh /docker-entrypoint-initdb.d/create_databases.sh'

# A login that can read everything and write nothing, for the time of the copy.
password="$(od -An -N24 -tx1 /dev/urandom | tr -d ' \n')"
drop_reader() { admin 'psql -q -U "${PG_ADMIN:-$POSTGRES_USER}" -d postgres -c "DROP ROLE IF EXISTS asa_split_reader"' || true; }
trap drop_reader EXIT
drop_reader
admin "psql -q -v ON_ERROR_STOP=1 -U \"\${PG_ADMIN:-\$POSTGRES_USER}\" -d postgres -c \"CREATE ROLE asa_split_reader LOGIN PASSWORD '$password' IN ROLE pg_read_all_data\" -c \"ALTER ROLE asa_split_reader SET default_transaction_read_only = on\""
source_db="${SOURCE_DB:-$(admin 'printf %s "$POSTGRES_DB"')}"
echo "Old database: $source_db"

$COMPOSE run --rm -T -e SOURCE_DSN="host=postgres user=asa_split_reader password=$password dbname='$source_db'" \
  split-database python /ops/split_database/split.py "$@"
