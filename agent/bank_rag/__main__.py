"""Explicit migration, corpus preparation and retrieval; never calls an LLM."""

import argparse
import json
import os
from collections.abc import Sequence
from pathlib import Path

import psycopg
from dotenv import dotenv_values
from pydantic import TypeAdapter, ValidationError

from agent.bank_rag import bank_database_url
from agent.bank_rag.evaluation import EvalCase, evaluate
from agent.bank_rag.models import CorpusManifest, SearchUnavailableError
from agent.bank_rag.storage import BankRepository
from agent.execution import FetchRequest


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Поиск по обработанным банковским PDF без LLM")
    parser.add_argument("command", choices=("init-db", "prepare", "search", "read", "evaluate"))
    parser.add_argument("--env-file", type=Path)
    parser.add_argument("--corpus")
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--query")
    parser.add_argument("--fragment-id")
    parser.add_argument("--cases", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--limit", type=int, default=5)
    args = parser.parse_args(argv)
    values = (
        {k: v for k, v in dotenv_values(args.env_file).items() if v is not None}
        if args.env_file
        else {}
    )
    values.update(os.environ)
    if args.command != "init-db" and not args.corpus:
        parser.error("--corpus обязателен")
    if args.command == "prepare" and not args.manifest:
        parser.error("prepare требует --manifest")
    if args.command == "search" and not args.query:
        parser.error("search требует --query")
    if args.command == "read" and not args.fragment_id:
        parser.error("read требует --fragment-id")
    try:
        repository = BankRepository(bank_database_url(values))
        if args.command == "init-db":
            repository.initialize()
            print("Схема bank_rag готова. LLM не вызывалась.")
        elif args.command == "prepare":
            count = repository.prepare(
                args.corpus, CorpusManifest.model_validate_json(args.manifest.read_text())
            )
            print(json.dumps({"corpus_id": args.corpus, "fragments": count}, ensure_ascii=False))
        elif args.command == "search":
            fragments = repository.search(
                args.corpus, FetchRequest(query=args.query, limit=args.limit)
            )
            print(
                json.dumps(
                    [f.model_dump(mode="json") for f in fragments], ensure_ascii=False, indent=2
                )
            )
        elif args.command == "evaluate":
            if args.cases is None or args.output is None:
                raise ValueError("evaluate requires --cases and --output")
            cases: tuple[EvalCase, ...] = TypeAdapter(tuple[EvalCase, ...]).validate_json(
                args.cases.read_text()
            )
            report = evaluate(repository, args.corpus, cases)
            args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
            print(f"Report: {args.output}")
        else:
            print(repository.get_fragment(args.corpus, args.fragment_id).model_dump_json(indent=2))
    except (psycopg.Error, ValueError, ValidationError, SearchUnavailableError, OSError, KeyError):
        print("Ошибка RAG: проверьте PostgreSQL, миграцию, корпус и параметры. LLM не вызывалась.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
