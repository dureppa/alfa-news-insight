"""Complete one-shot MVP data preparation before starting the HTTP server."""

import json

import psycopg

from agent.bank_rag.bootstrap import main as prepare_bank
from backend.catalog import catalog_is_loaded, ensure_bundled_catalog
from backend.database import ensure_password


def main() -> int:
    ensure_password()
    if prepare_bank() != 0:
        return 1
    try:
        print(json.dumps({"stage": "catalog", "state": "preparing", "llm_calls": 0}), flush=True)
        ensure_bundled_catalog()
        if not catalog_is_loaded():
            print(json.dumps({"stage": "catalog", "state": "not_configured", "llm_calls": 0}))
            return 0
        print(json.dumps({"stage": "catalog", "state": "ready", "llm_calls": 0}), flush=True)
        return 0
    except (OSError, ValueError, psycopg.Error):
        print("MVP catalog initialization failed: check bundled CSV and PostgreSQL. No LLM called.")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
