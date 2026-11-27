"""Check an explicitly configured private corpus; never distribute or import seed data."""

import json
import os

import psycopg

from agent.bank_rag import bank_database_url
from agent.bank_rag.models import SearchUnavailableError
from agent.bank_rag.storage import BankRepository


def main() -> int:
    corpus = os.environ.get("BANK_RAG_CORPUS", "").strip()
    if not corpus:
        print(json.dumps({"bank_rag": "disabled", "llm_calls": 0}))
        return 0
    try:
        repository = BankRepository(bank_database_url(os.environ))
        repository.check_ready(corpus)
        print(json.dumps({"bank_rag": "existing_custom_corpus", "corpus": corpus, "llm_calls": 0}))
        return 0
    except (OSError, ValueError, psycopg.Error, KeyError, SearchUnavailableError):
        print(
            "Bank RAG unavailable: prepare the configured private corpus before startup. No LLM called."
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
