#!/bin/sh
# One database and one login role per service. Each role can connect only to its own database.
#
# Safe to run again; also resets the role passwords to the values given. Runs by itself on an empty Postgres volume
# (mounted into /docker-entrypoint-initdb.d); on an existing volume run it by hand:
#   docker compose exec postgres sh /docker-entrypoint-initdb.d/create_databases.sh
#
# PG_ADMIN: a superuser (default: POSTGRES_USER, the superuser of a volume made by this Compose file).
set -eu
ADMIN="${PG_ADMIN:-$POSTGRES_USER}"

for service in identity study learning practice index; do
  name="asa_$service"
  eval "password=\${$(echo "$service" | tr '[:lower:]' '[:upper:]')_DB_PASSWORD:-}"
  if [ -z "$password" ]; then
    echo "Missing the password of $name" >&2
    exit 1
  fi
  psql -v ON_ERROR_STOP=1 -q -U "$ADMIN" -d postgres -v name="$name" -v password="$password" <<'SQL'
SELECT format('CREATE ROLE %I LOGIN', :'name') WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = :'name') \gexec
ALTER ROLE :"name" WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD :'password';
SELECT format('CREATE DATABASE %I OWNER %I', :'name', :'name')
 WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = :'name') \gexec
REVOKE ALL ON DATABASE :"name" FROM PUBLIC;
SQL
  echo "ready: $name"
done
