"""Prepare -> explicitly bounded API run -> inspect -> publish; no automatic LLM jobs."""

import argparse
import asyncio
import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from time import perf_counter

import psycopg
from psycopg.conninfo import make_conninfo
from pydantic import TypeAdapter

from agent.contracts import AudienceRole
from agent.gateway import LangChainGatewayModel
from agent.ports import ModelBudgetExceededError
from agent.settings import GatewaySettings
from recommendations.article_models import ArticleRecommendationResult
from recommendations.encoder import DEFAULT_ENCODER_DIR, LocalE5Encoder
from recommendations.llm_selection import (
    MODEL,
    PROMPT_VERSION,
    SelectionCase,
    SelectionResult,
    judge,
    prepare_case,
    selected_articles,
)
from recommendations.news import digest
from recommendations.quality_suite import FrozenCorpus
from recommendations.ranker_benchmark import Vectors
from recommendations.refresh import feed_key
from recommendations.refresh_models import FeedCache
from recommendations.refresh_settings import RefreshSettings
from recommendations.semantic import SemanticSearch
from recommendations.storage import PostgresRepository

ROLES: tuple[AudienceRole, ...] = ("management", "finance", "risk")


def write_private(path: Path, payload: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # Exclusive creation and restricted mode before writing profile/source text.
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w") as stream:
        stream.write(payload + "\n")


def prepare(args: argparse.Namespace) -> None:
    corpus = FrozenCorpus.model_validate_json(args.input.read_bytes())
    companies = {c.company_id: c for c in corpus.companies}
    if not 1 <= len(args.company) <= 3 or len(set(args.company)) != len(args.company):
        raise ValueError("Prepare 1..3 distinct companies")
    search = SemanticSearch(LocalE5Encoder(args.encoder_dir, threads=1), Vectors(args.vectors))
    cases = tuple(
        prepare_case(companies[c], corpus.cards, search, corpus.as_of) for c in args.company
    )
    write_private(
        args.output,
        TypeAdapter[tuple[SelectionCase, ...]](tuple[SelectionCase, ...]).dump_json(cases).decode(),
    )
    manifest = {
        "model": MODEL,
        "prompt_version": PROMPT_VERSION,
        "companies": [
            {
                "company_id": c.company.company_id,
                "facts": len(c.company.facts),
                "payload_characters": len(json.dumps(c.payload(), ensure_ascii=False)),
                "sha256": c.key(),
                "articles": [
                    {"title": a.prepared.article.source.title, "url": a.prepared.article.source.url}
                    for a in c.articles
                ],
            }
            for c in cases
        ],
        "roles": ROLES,
        "maximum_calls": len(cases),
        "maximum_output_tokens_per_call": 4096,
        "llm_calls": 0,
    }
    write_private(
        args.output.with_suffix(".manifest.json"),
        json.dumps(manifest, ensure_ascii=False, indent=2),
    )
    print(
        json.dumps(
            {
                "prepared": len(cases),
                "llm_calls": 0,
                "manifest": str(args.output.with_suffix(".manifest.json")),
            }
        )
    )


def snapshot(args: argparse.Namespace) -> None:
    if not 1 <= len(args.company) <= 3 or len(set(args.company)) != len(args.company):
        raise ValueError("Snapshot 1..3 distinct companies")
    if args.output.exists() or args.vectors.exists():
        raise FileExistsError("Do not overwrite an input snapshot")
    dsn = make_conninfo(
        os.environ["RECOMMENDATIONS_DATABASE_URL"],
        options="-c default_transaction_read_only=on",
    )
    repository = PostgresRepository(dsn)
    corpus = FrozenCorpus(
        as_of=datetime.now(UTC),
        companies=tuple(repository.get_company(c) for c in args.company),
        cards=repository.list_cards(),
    )
    with psycopg.connect(dsn) as connection:
        vectors = connection.execute(
            "SELECT payload::text FROM recommendations.embeddings"
        ).fetchall()
    write_private(args.output, corpus.model_dump_json())
    write_private(args.vectors, "\n".join(row[0] for row in vectors))
    print(
        json.dumps(
            {"companies": len(corpus.companies), "articles": len(corpus.cards), "llm_calls": 0}
        )
    )


async def run(args: argparse.Namespace) -> None:
    cases: tuple[SelectionCase, ...] = TypeAdapter[tuple[SelectionCase, ...]](
        tuple[SelectionCase, ...]
    ).validate_json(args.input.read_bytes())
    if not 1 <= len(cases) <= 3 or len({c.company.company_id for c in cases}) != len(cases):
        raise ValueError("Use 1..3 distinct prepared companies")
    if not 0 <= args.max_llm_calls <= 3:
        raise ValueError("Call budget must be 0..3")
    if any(len(json.dumps(c.payload(), ensure_ascii=False)) > 36000 for c in cases):
        raise ValueError("Input exceeds the explicit per-call character budget")
    report: dict[str, object] = {
        "model": MODEL,
        "prompt_version": PROMPT_VERSION,
        "calls_attempted": 0,
    }
    rows: list[dict[str, object]] = []
    report["cases"] = rows
    write_private(args.output, json.dumps(report))
    calls, budget = 0, args.max_llm_calls
    for case in cases:
        started = perf_counter()
        cache = args.output.parent / "selection-cache" / (case.key() + ".json")
        row: dict[str, object] = {
            "company_id": case.company.company_id,
            "input_sha256": case.key(),
            "state": "budget_not_started",
            "cached": cache.exists(),
        }
        try:
            if cache.exists():
                result = SelectionResult.model_validate_json(cache.read_bytes())
                if result.case.key() != case.key():
                    raise ValueError("cache_input_mismatch")
            elif calls < budget:
                calls += 1
                report["calls_attempted"] = calls
                # Record a reserved attempt before network I/O; no automatic retries.
                args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
                settings = GatewaySettings.from_env().model_copy(
                    update={
                        "model": MODEL,
                        "debug_llm": False,
                        "usage_dir": args.output.parent / "usage",
                    }
                )
                async with LangChainGatewayModel(settings) as model:
                    batch = await judge(model, case)
                write_private(
                    args.output.parent / (case.key() + ".response.json"), batch.model_dump_json()
                )
                result = SelectionResult(case=case, batch=batch)
                write_private(cache, result.model_dump_json())
            else:
                result = None
            if result is not None:
                row.update(
                    state="completed",
                    result_file=str(cache),
                    proposed={
                        role: [a.source_id for a in selected_articles(result, role)]
                        for role in ROLES
                    },
                    judgments=result.batch.model_dump(mode="json"),
                )
        except ModelBudgetExceededError:
            row.update(state="gateway_budget_exceeded")
            budget = 0
        except Exception as error:
            row.update(state="failed", error_type=type(error).__name__)
            if type(error) is ValueError:
                row["error_code"] = str(error)[:80]
        row["elapsed_ms"] = round((perf_counter() - started) * 1000)
        rows.append(row)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(
        json.dumps(
            {
                "calls_attempted": calls,
                "states": [r["state"] for r in rows],
                "output": str(args.output),
            }
        )
    )


def publish(
    result: SelectionResult, repository: PostgresRepository, now: datetime, ttl: int
) -> int:
    if not 60 <= ttl <= 3600 or not timedelta(0) <= now - result.case.as_of <= timedelta(hours=1):
        raise ValueError("Use a snapshot less than an hour old and TTL 60..3600")
    company = repository.get_company(result.case.company.company_id)
    if company.ambiguous or company.profile != result.case.company:
        raise ValueError("Company profile changed")
    for article in result.case.articles:
        stored = repository.get_card(article.candidate.source_id)
        if stored.article.content_sha256 != article.prepared.article.content_sha256:
            raise ValueError("Article version changed")
    settings = RefreshSettings(engine="llm", serve_cache=True)
    for role in ROLES:
        cache = FeedCache(
            key=feed_key(company, role, result.case.key()),
            profile_sha256=digest(company.profile.model_dump_json()),
            revision=result.case.key(),
            expires_at=now + timedelta(seconds=ttl),
            result=ArticleRecommendationResult(
                company_id=company.company_id,
                audience_role=role,
                as_of=result.case.as_of,
                ranking_version=settings.version(result.case.encoder_id),
                embedding_model=result.case.encoder_id,
                min_score=-1,
                articles=selected_articles(result, role),
            ),
        )
        repository.save_feed_cache(cache)
    return len(ROLES)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    freeze = commands.add_parser("snapshot")
    freeze.add_argument("--company", action="append", required=True)
    freeze.add_argument("--output", type=Path, required=True)
    freeze.add_argument("--vectors", type=Path, required=True)
    prep = commands.add_parser("prepare")
    prep.add_argument("--input", type=Path, required=True)
    prep.add_argument("--output", type=Path, required=True)
    prep.add_argument("--company", action="append", required=True)
    prep.add_argument("--vectors", type=Path, required=True)
    prep.add_argument(
        "--encoder-dir",
        type=Path,
        default=Path(os.environ.get("RECOMMENDATIONS_ENCODER_DIR", str(DEFAULT_ENCODER_DIR))),
    )
    execute = commands.add_parser("run")
    execute.add_argument("--input", type=Path, required=True)
    execute.add_argument("--output", type=Path, required=True)
    execute.add_argument("--max-llm-calls", type=int, choices=range(4), default=0)
    save = commands.add_parser("publish")
    save.add_argument("--input", type=Path, required=True)
    save.add_argument("--ttl-seconds", type=int, default=3600)
    args = parser.parse_args()
    if args.command == "snapshot":
        snapshot(args)
    elif args.command == "prepare":
        prepare(args)
    elif args.command == "run":
        asyncio.run(run(args))
    else:
        result = SelectionResult.model_validate_json(args.input.read_bytes())
        repository = PostgresRepository(os.environ["RECOMMENDATIONS_DATABASE_URL"])
        print(
            json.dumps(
                {
                    "published_roles": publish(
                        result, repository, datetime.now(UTC), args.ttl_seconds
                    ),
                    "llm_calls": 0,
                }
            )
        )


if __name__ == "__main__":
    main()
