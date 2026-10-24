#!/usr/bin/env bash
# Restore only into a new or empty target. Never drop existing data.
set -euo pipefail
task_archive="${1:?Usage: bash ops/restore-db.sh archive.dump new_or_empty_database}"
task_target="${2:?Specify a new or empty target database}"
task_container="${POSTGRES_CONTAINER:-$(docker compose --env-file "${ENV_FILE:-.env}" ps -q postgres)}"
task_user="${DB_USER:-pdf_ingestion}"
if [[ ! "$task_target" =~ ^[a-z][a-z0-9_]{0,62}$ || "$task_target" == postgres || "$task_target" == template* ]]; then
  echo 'Invalid or system target database.' >&2
  exit 1
fi
[[ -n "$task_container" && -s "$task_archive" ]]
if [[ -f "$task_archive.sha256" ]]; then
  task_expected="$(cut -d ' ' -f 1 "$task_archive.sha256")"
  task_actual="$(sha256sum -- "$task_archive")"
  [[ "${task_actual%% *}" == "$task_expected" ]] || { echo 'Backup checksum mismatch.' >&2; exit 1; }
fi
docker exec -i "$task_container" pg_restore --list < "$task_archive" > /dev/null
task_exists="$(docker exec "$task_container" psql -X -U "$task_user" -d postgres -Atc "SELECT count(*) FROM pg_database WHERE datname='$task_target'")"
if [[ "$task_exists" == 0 ]]; then
  docker exec "$task_container" createdb -U "$task_user" --template=template0 --encoding=UTF8 "$task_target"
else
  task_objects="$(docker exec "$task_container" psql -X -U "$task_user" -d "$task_target" -Atc "SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname NOT LIKE 'pg_%' AND n.nspname <> 'information_schema' AND c.relkind IN ('r','v','m','S','f')")"
  [[ "$task_objects" == 0 ]] || { echo 'Target database is not empty. Restore refused.' >&2; exit 1; }
fi
docker exec -i "$task_container" pg_restore --username="$task_user" --dbname="$task_target" \
  --no-owner --no-acl --exit-on-error --single-transaction < "$task_archive"
printf 'Restored into database: %s\n' "$task_target"
