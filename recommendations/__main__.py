"""Explicit CLI actions; --help and imports never access the network or database."""

import argparse
import asyncio
import json
import os
import sys
from datetime import UTC, datetime, timedelta
from itertools import zip_longest
from pathlib import Path

import httpx2
import psycopg
from dotenv import load_dotenv
from pydantic import TypeAdapter, ValidationError

from agent.bank_rag import bank_database_url
from agent.contracts import AudienceRole
from agent.gateway import LangChainGatewayModel
from recommendations.article_recommendations import article_service
from recommendations.benchmark import Benchmark, collect_benchmark, evaluate_benchmark
from recommendations.card_evaluation import evaluate_card_review
from recommendations.companies import read_companies
from recommendations.diagnostics import pipeline_status
from recommendations.encoder import DEFAULT_ENCODER_DIR, LocalE5Encoder, download_encoder
from recommendations.evaluation import EvaluationCase, evaluate
from recommendations.extraction import GatewayEventExtractor, update_articles
from recommendations.models import Article
from recommendations.news import FEEDS, NewsCollector
from recommendations.pdf_news import PdfCollection, collect_pdf_news
from recommendations.pipeline import PipelineSettings, run_pipeline
from recommendations.semantic import SemanticSearch
from recommendations.semantic_evaluation import evaluate_semantic
from recommendations.service import AmbiguousProfileError, RecommendationService, check_time
from recommendations.settings import extraction_model, gateway_settings
from recommendations.storage import PostgresRepository


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(
        description="Рекомендации для компании и роли; команда запускается явно."
    )
    result.add_argument(
        "--env-file", type=Path, help="Явно загрузить локальный dotenv; окружение имеет приоритет"
    )
    commands = result.add_subparsers(dest="command", required=True)
    commands.add_parser("init-db", help="Создать изолированную схему recommendations")
    commands.add_parser("pipeline-status", help="Состояние сбора, ошибки и размер БД; без LLM")
    review = commands.add_parser(
        "evaluate-card-review", help="Метрики размеченных первых пяти карточек; без БД и LLM"
    )
    review.add_argument("input", type=Path)
    review.add_argument("--reviewer", choices=("author", "human"), required=True)
    pipeline = commands.add_parser(
        "run-news-pipeline", help="Сбор, превью и локальные эмбеддинги по расписанию; без LLM"
    )
    pipeline.add_argument("--once", action="store_true")
    pipeline.add_argument("--prepare-only", action="store_true")
    pipeline.add_argument(
        "--download-model",
        action="store_true",
        help="Явно скачать закреплённые E5-веса при отсутствии",
    )
    local = commands.add_parser(
        "recommend-articles", help="Локальные кандидаты по готовым статьям; без LLM"
    )
    local.add_argument("--company-id", required=True)
    local.add_argument("--role", choices=("management", "finance", "risk"))
    local.add_argument("--limit", type=int, default=10)
    local.add_argument("--cursor")
    local.add_argument("--as-of", type=datetime.fromisoformat)
    local.add_argument("--min-score", type=float, default=0.80)
    local.add_argument("--encoder-dir", type=Path, default=None)
    encoder = commands.add_parser(
        "download-encoder", help="Явно скачать закреплённую локальную E5, без ключа и БД"
    )
    encoder.add_argument("--encoder-dir", type=Path, default=DEFAULT_ENCODER_DIR)
    company = commands.add_parser("import-companies")
    company.add_argument("input", type=Path)
    for name in ("collect-news", "update-news"):
        news = commands.add_parser(name)
        news.add_argument("--sources", nargs="+", choices=(*FEEDS, "pdf"), default=list(FEEDS))
        news.add_argument("--limit", type=int, default=30)
        news.add_argument(
            "--articles-file", type=Path, help="Использовать сохранённый JSON статей вместо сети"
        )
        news.add_argument(
            "--output",
            type=Path,
            help="Сохранить снимок статей; существующий файл не перезаписывается",
        )
        if name == "update-news":
            news.add_argument("--retry-failed", action="store_true")
            news.add_argument(
                "--revalidate-failed",
                action="store_true",
                help="Перепроверить сохранённые ответы без новых LLM-вызовов",
            )
            news.add_argument("--max-llm-calls", type=int, default=5)
            news.add_argument(
                "--extract-only",
                action="store_true",
                help="Кешировать опыт без переключения активных событий",
            )
    for name in ("recommend", "export-context"):
        selection = commands.add_parser(name)
        selection.add_argument("--company-id", required=True)
        selection.add_argument("--role", choices=("management", "finance", "risk"))
        selection.add_argument("--as-of", type=datetime.fromisoformat)
        if name == "recommend":
            selection.add_argument("--limit", type=int, default=10)
            selection.add_argument(
                "--cursor", help="Продолжить выдачу по next_cursor предыдущей порции"
            )
            selection.add_argument("--window-days", type=int, default=30)
            selection.add_argument("--ranking", choices=("rules", "hybrid"), default="rules")
            selection.add_argument("--encoder-dir", type=Path, default=DEFAULT_ENCODER_DIR)
        else:
            selection.add_argument("--event-id", required=True)
            selection.add_argument("--output", type=Path)
    source = commands.add_parser("source")
    source.add_argument("source_id")
    evaluation = commands.add_parser("evaluate")
    evaluation.add_argument("input", type=Path)
    evaluation.add_argument("--as-of", type=datetime.fromisoformat, required=True)
    control = commands.add_parser(
        "collect-benchmark", help="Получить проверенные версии статей по манифесту"
    )
    control.add_argument("input", type=Path)
    control.add_argument("--output", type=Path, required=True)
    scored = commands.add_parser(
        "evaluate-benchmark", help="Оценить извлечение и отбор на размеченном корпусе"
    )
    scored.add_argument("input", type=Path)
    scored.add_argument("--articles-file", type=Path, required=True)
    scored.add_argument("--model")
    scored.add_argument("--role", choices=("management", "finance", "risk"))
    scored.add_argument("--split", choices=("development", "holdout"))
    semantic = commands.add_parser(
        "evaluate-semantic", help="Сравнить поиск, правила, hybrid и хронологию без LLM"
    )
    semantic.add_argument("input", type=Path)
    semantic.add_argument("--articles-file", type=Path, required=True)
    semantic.add_argument("--role", choices=("management", "finance", "risk"))
    semantic.add_argument(
        "--model", help="Разрешённая модель ранее сохранённого извлечения; новых вызовов нет"
    )
    semantic.add_argument("--k", type=int, default=5)
    semantic.add_argument("--encoder-dir", type=Path, default=DEFAULT_ENCODER_DIR)
    search = commands.add_parser(
        "search-news", help="Смысловые кандидаты перед извлечением; это ещё не рекомендации"
    )
    search.add_argument("--company-id", required=True)
    search.add_argument("--role", choices=("management", "finance", "risk"))
    search.add_argument("--articles-file", type=Path, required=True)
    search.add_argument("--as-of", type=datetime.fromisoformat, required=True)
    search.add_argument("--limit", type=int, default=20)
    search.add_argument("--window-days", type=int, default=30)
    search.add_argument(
        "--include-archive",
        action="store_true",
        help="Искать также старые материалы и документы без даты; не делает их свежими рекомендациями",
    )
    search.add_argument("--encoder-dir", type=Path, default=DEFAULT_ENCODER_DIR)
    search.add_argument(
        "--output",
        type=Path,
        help="Сохранить выбранные статьи для update-news; не перезаписывает файл",
    )
    return result


def search_news(repository: PostgresRepository, args: argparse.Namespace) -> None:
    if not 1 <= args.limit <= 100 or not 1 <= args.window_days <= 365:
        raise ValueError("Invalid search limit/window")
    now = check_time(args.as_of)
    role = TypeAdapter[AudienceRole | None](AudienceRole | None).validate_python(args.role)
    company = repository.get_company(args.company_id)
    if company.ambiguous:
        raise AmbiguousProfileError("Ambiguous company profile")
    items: tuple[Article, ...] = TypeAdapter(tuple[Article, ...]).validate_json(
        args.articles_file.read_text()
    )
    unique = {
        item.content_sha256: item
        for item in items
        if (
            (
                args.include_archive
                and (item.source.published_at is None or item.source.published_at <= now)
            )
            or (
                item.source.published_at is not None
                and now - timedelta(days=args.window_days) <= item.source.published_at <= now
            )
        )
    }
    articles = tuple(unique.values())
    search = SemanticSearch(LocalE5Encoder(args.encoder_dir), repository)
    hits = search.search_articles(company, role, articles)[: args.limit]
    if args.output:
        indexed = {article.source.source_id: article for article in articles}
        with args.output.open("x", encoding="utf-8") as output:
            output.write(
                TypeAdapter[tuple[Article, ...]](tuple[Article, ...])
                .dump_json(tuple(indexed[hit.document_id] for hit in hits), indent=2)
                .decode()
                + "\n"
            )
    print(
        json.dumps(
            {
                "kind": "unverified_candidates",
                "company_id": company.company_id,
                "audience_role": role,
                "as_of": now.isoformat(),
                "include_archive": args.include_archive,
                "hits": [hit.model_dump(mode="json") for hit in hits],
            },
            ensure_ascii=False,
            indent=2,
        )
    )


async def collect_control(repository: PostgresRepository, args: argparse.Namespace) -> int:
    benchmark = Benchmark.model_validate_json(args.input.read_text())
    async with httpx2.AsyncClient(
        headers={"User-Agent": "AlfaNewsInsight-Hackathon/1.0"}, trust_env=False
    ) as client:
        articles, errors = await collect_benchmark(
            NewsCollector(client), benchmark, datetime.now(UTC)
        )
    with args.output.open("x", encoding="utf-8") as stream:
        stream.write(
            TypeAdapter[tuple[Article, ...]](tuple[Article, ...])
            .dump_json(articles, indent=2)
            .decode()
            + "\n"
        )
    for article in articles:
        repository.save_article(article)
    print(json.dumps({"articles": len(articles), "errors": errors}))
    return int(bool(errors))


async def update(repository: PostgresRepository, args: argparse.Namespace) -> int:
    errors: tuple[str, ...] = ()
    pdf_details: dict[str, object] | None = None
    articles: tuple[Article, ...]
    if not 1 <= args.limit <= 500:
        raise ValueError("News limit must be 1..500")
    if args.articles_file:
        articles = TypeAdapter(tuple[Article, ...]).validate_json(args.articles_file.read_text())[
            : args.limit
        ]
    else:
        web_sources = tuple(source for source in args.sources if source != "pdf")
        articles = ()
        if web_sources:
            async with httpx2.AsyncClient(
                headers={"User-Agent": "AlfaNewsInsight-Hackathon/1.0"}, trust_env=False
            ) as client:
                articles, errors = await NewsCollector(client).collect(web_sources, args.limit)
        if "pdf" in args.sources:
            try:
                # Share the existing bank-PDF connection policy; do not create another RAG.
                dsn = bank_database_url(os.environ).get_secret_value()
                pdf = await asyncio.to_thread(collect_pdf_news, dsn, args.limit, datetime.now(UTC))
            except (psycopg.Error, OSError):
                pdf = PdfCollection(errors=("pdf:unavailable",))
            errors += pdf.errors
            selected = tuple(
                item
                for pair in zip_longest(articles, pdf.articles)
                for item in pair
                if item is not None
            )[: args.limit]
            pdf_details = {
                **pdf.model_dump(mode="json", exclude={"articles"}),
                "units_total": len(pdf.articles),
                "units_selected": sum(item.source.pdf is not None for item in selected),
            }
            articles = selected
    if args.output:
        with args.output.open("x", encoding="utf-8") as output:
            output.write(
                TypeAdapter[tuple[Article, ...]](tuple[Article, ...])
                .dump_json(articles, indent=2)
                .decode()
                + "\n"
            )
    if args.command == "collect-news":
        for article in articles:
            repository.save_article(article)
        print(json.dumps({"articles": len(articles), "errors": errors, "pdf": pdf_details}))
        return int(bool(errors) or not articles)
    settings = gateway_settings()
    async with LangChainGatewayModel(settings) as gateway:
        report = await update_articles(
            repository,
            GatewayEventExtractor(gateway, settings.model),
            articles,
            retry_failed=args.retry_failed,
            max_calls=0 if args.revalidate_failed else args.max_llm_calls,
            publish=not args.extract_only,
            revalidate_failed=args.revalidate_failed,
        )
    print(
        json.dumps(
            {
                "report": report.model_dump(mode="json"),
                "collection_errors": errors,
                "pdf": pdf_details,
            },
            ensure_ascii=False,
        )
    )
    return int(
        bool(errors)
        or report.failed > 0
        or report.pending > 0
        or report.partial_articles > 0
        or report.budget_exceeded
        or not articles
    )


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        if args.env_file:
            load_dotenv(args.env_file, override=False)
        if args.command == "evaluate-card-review":
            print(evaluate_card_review(args.input, args.reviewer).model_dump_json(indent=2))
            return 0
        if args.command == "download-encoder":
            with httpx2.Client(timeout=60, follow_redirects=True, trust_env=False) as client:
                downloaded = download_encoder(args.encoder_dir, client)
            print(json.dumps({"downloaded_assets": downloaded}))
            return 0
        dsn = os.environ.get("RECOMMENDATIONS_DATABASE_URL", "")
        if not dsn:
            raise ValueError("Set RECOMMENDATIONS_DATABASE_URL")
        repository = PostgresRepository(dsn)
        service = RecommendationService(repository)
        if args.command == "pipeline-status":
            print(
                pipeline_status(dsn, PipelineSettings.from_env().interval_seconds).model_dump_json(
                    indent=2
                )
            )
            return 0
        if args.command == "run-news-pipeline":
            return asyncio.run(
                run_pipeline(
                    dsn,
                    PipelineSettings.from_env(),
                    once=args.once,
                    prepare_only=args.prepare_only,
                    download_model=args.download_model,
                )
            )
        if args.command == "recommend-articles":
            model_dir = str(
                args.encoder_dir
                or os.environ.get("RECOMMENDATIONS_ENCODER_DIR", DEFAULT_ENCODER_DIR)
            )
            print(
                article_service(dsn, model_dir)
                .recommend_articles(
                    args.company_id,
                    args.role,
                    limit=args.limit,
                    cursor=args.cursor,
                    as_of=args.as_of,
                    min_score=args.min_score,
                )
                .model_dump_json(indent=2)
            )
            return 0
        if args.command == "init-db":
            repository.initialize()
            print('{"initialized": true}')
        elif args.command == "import-companies":
            digest, records = read_companies(args.input)
            repository.save_companies(digest, records)
            print(
                json.dumps(
                    {
                        "snapshot": digest,
                        "companies": len(records),
                        "ambiguous": sum(record.ambiguous for record in records),
                        "fts_conflicts": sum(
                            "fts_conflict" in record.warnings for record in records
                        ),
                    }
                )
            )
        elif args.command in {"collect-news", "update-news"}:
            return asyncio.run(update(repository, args))
        elif args.command == "collect-benchmark":
            return asyncio.run(collect_control(repository, args))
        elif args.command == "evaluate-benchmark":
            benchmark = Benchmark.model_validate_json(args.input.read_text())
            articles: tuple[Article, ...] = TypeAdapter(tuple[Article, ...]).validate_json(
                args.articles_file.read_text()
            )
            model = (
                extraction_model({"RECOMMENDATIONS_LLM_MODEL": args.model})
                if args.model
                else extraction_model()
            )
            role = TypeAdapter[AudienceRole | None](AudienceRole | None).validate_python(args.role)
            print(
                evaluate_benchmark(
                    repository, benchmark, articles, model, role, split=args.split
                ).model_dump_json(indent=2)
            )
        elif args.command == "evaluate-semantic":
            benchmark = Benchmark.model_validate_json(args.input.read_text())
            articles = TypeAdapter(tuple[Article, ...]).validate_json(
                args.articles_file.read_text()
            )
            role = TypeAdapter[AudienceRole | None](AudienceRole | None).validate_python(args.role)
            search = SemanticSearch(LocalE5Encoder(args.encoder_dir), repository)
            model = (
                extraction_model({"RECOMMENDATIONS_LLM_MODEL": args.model})
                if args.model
                else extraction_model()
            )
            print(
                evaluate_semantic(
                    repository, search, benchmark, articles, role, extraction_model=model, k=args.k
                ).model_dump_json(indent=2)
            )
        elif args.command == "search-news":
            search_news(repository, args)
        elif args.command == "source":
            print(service.get_source(args.source_id).model_dump_json(indent=2))
        elif args.command == "evaluate":
            cases: tuple[EvaluationCase, ...] = TypeAdapter(
                tuple[EvaluationCase, ...]
            ).validate_json(args.input.read_text())
            print(evaluate(service, cases, check_time(args.as_of)).model_dump_json(indent=2))
        else:
            role = TypeAdapter[AudienceRole | None](AudienceRole | None).validate_python(args.role)
            if args.command == "recommend":
                if args.ranking == "hybrid" and not args.cursor:
                    service = RecommendationService(
                        repository, SemanticSearch(LocalE5Encoder(args.encoder_dir), repository)
                    )
                print(
                    service.recommend_event_page(
                        args.company_id,
                        role,
                        as_of=args.as_of,
                        limit=args.limit,
                        window_days=args.window_days,
                        ranking=args.ranking,
                        cursor=args.cursor,
                    ).model_dump_json(indent=2)
                )
            else:
                context = service.build_agent_context(
                    args.company_id, args.event_id, role, as_of=args.as_of
                )
                if args.output:
                    with args.output.open("x", encoding="utf-8") as output:
                        output.write(context.model_dump_json(indent=2) + "\n")
                else:
                    print(context.model_dump_json(indent=2))
        return 0
    except KeyboardInterrupt:
        return 130
    except (ValueError, KeyError, OSError, RuntimeError, psycopg.Error, httpx2.HTTPError) as error:
        code = "invalid_input" if isinstance(error, ValidationError) else "operation_failed"
        if isinstance(error, AmbiguousProfileError):
            code = "ambiguous_profile"
        # Never print SDK/DSN exceptions, credentials or raw model responses.
        print(json.dumps({"error": code, "type": type(error).__name__}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
