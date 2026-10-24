#!/usr/bin/env bash
# Run from the repository root. Archive data never enters Git.
set -euo pipefail
umask 077
task_archive="${1:-backups/alfa-news-$(date -u +%Y%m%dT%H%M%SZ).dump}"
task_container="${POSTGRES_CONTAINER:-$(docker compose --env-file "${ENV_FILE:-.env}" ps -q postgres)}"
if [[ -z "$task_container" ]]; then
  echo 'PostgreSQL container is not running.' >&2
  exit 1
fi
if [[ -e "$task_archive" || -e "$task_archive.sha256" ]]; then
  echo 'Backup destination already exists; choose a new filename.' >&2
  exit 1
fi
mkdir -p -- "$(dirname -- "$task_archive")"
task_partial="$(mktemp "$task_archive.partial.XXXXXX")"
trap 'rm -f -- "$task_partial"' EXIT
docker exec "$task_container" pg_dump --username="${DB_USER:-pdf_ingestion}" \
  --dbname="${DB_NAME:-alfa_pdf}" --format=custom --no-owner --no-acl > "$task_partial"
docker exec -i "$task_container" pg_restore --list < "$task_partial" > /dev/null
# Atomic publication without overwriting another backup created concurrently.
ln -- "$task_partial" "$task_archive"
(set -o noclobber; sha256sum -- "$task_archive" > "$task_archive.sha256")
printf 'Backup ready: %s\n' "$task_archive"
