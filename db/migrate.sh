#!/bin/sh
set -eu

psql_args="-h db -U queuebrew -d queuebrew -v ON_ERROR_STOP=1"
psql $psql_args -c "CREATE TABLE IF NOT EXISTS schema_migrations (version TEXT PRIMARY KEY, applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW())"

for migration in /migrations/[0-9][0-9][0-9]_*.sql; do
  [ -f "$migration" ] || continue
  version=$(basename "$migration")
  applied=$(psql $psql_args -Atc "SELECT 1 FROM schema_migrations WHERE version = '$version'")
  if [ "$applied" = "1" ]; then
    continue
  fi
  echo "Applying $version"
  psql $psql_args -f "$migration"
  psql $psql_args -c "INSERT INTO schema_migrations (version) VALUES ('$version')"
done
