#!/usr/bin/env bash
# Run a fresh checkout without installing Python/Node on the host.
set -euo pipefail
umask 077
project_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$project_root"
command -v docker >/dev/null || { echo 'Install Docker with Compose first.' >&2; exit 1; }
docker compose version >/dev/null
docker info >/dev/null 2>&1 || { echo 'Start Docker or run this command with Docker permissions.' >&2; exit 1; }
task_env="${ENV_FILE:-.env}"
if [[ ! -e "$task_env" ]]; then
    task_api_key="${ALFA_LLM_API_KEY:-}"
    if [[ -z "$task_api_key" && -t 0 && -t 1 ]]; then
        read -r -s -p 'LLM API key (hidden; Enter starts without new analyses): ' task_api_key || task_api_key=""
        printf '\n'
    fi
    if [[ -n "$task_api_key" && ( "$task_api_key" != sk-* || "$task_api_key" =~ [[:space:]] ) ]]; then
        echo 'Expected a gateway key starting with sk- and without whitespace.' >&2; exit 1
    fi
    task_temporary="$(mktemp "${task_env}.bootstrap.XXXXXX")"
    trap 'rm -f -- "$task_temporary"' EXIT
    task_password="$(od -An -N32 -tx1 /dev/urandom | tr -d ' \n')"
    task_session="$(od -An -N32 -tx1 /dev/urandom | tr -d ' \n')"
    while IFS= read -r task_line || [[ -n "$task_line" ]]; do
        case "$task_line" in
            PDF_DB_PASSWORD=*) printf 'PDF_DB_PASSWORD=%s\n' "$task_password" ;;
            APP_SESSION_SECRET=*) printf 'APP_SESSION_SECRET=%s\n' "$task_session" ;;
            ALFA_LLM_API_KEY=*) printf 'ALFA_LLM_API_KEY=%s\n' "$task_api_key" ;;
            AGENT_ENABLED=*)
                if [[ -n "$task_api_key" ]]; then printf 'AGENT_ENABLED=true\n'; else printf '%s\n' "$task_line"; fi ;;
            *) printf '%s\n' "$task_line" ;;
        esac
    done < .env.example > "$task_temporary"
    # Concurrent starts must not replace another process's generated secrets.
    if ln "$task_temporary" "$task_env" 2>/dev/null; then
        printf 'Created %s with local database/session secrets.\n' "$task_env"
    elif [[ ! -e "$task_env" ]]; then
        echo 'Cannot create the environment file.' >&2; exit 1
    fi
fi
# No credentials are printed or sent to the one-shot bank initializer.
docker compose --env-file "$task_env" up -d --build --wait --wait-timeout "${START_TIMEOUT_SECONDS:-900}"
task_address="$(docker compose --env-file "$task_env" port frontend 80)"
printf '\nMVP started. Open http://%s\n' "$task_address"
printf '\nPrepared bank corpus and news collector:\n'
docker compose --env-file "$task_env" exec -T backend python -c 'import os; print("BANK_RAG_CORPUS=" + os.environ.get("BANK_RAG_CORPUS", "")); print("LLM key: " + ("configured" if os.environ.get("ALFA_LLM_API_KEY", "").strip() else "missing: add ALFA_LLM_API_KEY to .env for new analyses"))'
docker compose --env-file "$task_env" exec -T news-worker python -m backend.readiness
