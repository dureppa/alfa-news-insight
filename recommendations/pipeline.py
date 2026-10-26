"""Periodic public article ingestion and local card preparation. No LLM calls."""

import asyncio
import os
import signal
from collections.abc import Mapping
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter
from typing import Protocol
from uuid import uuid4

import httpx2
import psycopg
from pydantic import Field, SecretStr

from agent.contracts import AgentModel
from recommendations.article_models import CardPresentation
from recommendations.encoder import DEFAULT_ENCODER_DIR, LocalE5Encoder, download_encoder
from recommendations.impact import ArticleFeatures, extract_features
from recommendations.incremental import IncrementalCollector
from recommendations.models import Article
from recommendations.news import FEEDS, NewsCollector
from recommendations.preview import PREPARATION_VERSION, preview_span
from recommendations.semantic import SemanticSearch
from recommendations.storage import PostgresRepository

PIPELINE_LOCK = 0x414C46414E455753


class CardWriter(Protocol):
    def insert_article(self, article: Article) -> bool: ...
    def pending_cards(self, version: str, model: str, limit: int) -> tuple[Article, ...]: ...
    def save_card(self, card: CardPresentation) -> None: ...
    def save_card_failure(self, source_id: str, version: str, model: str, code: str) -> None: ...
    def pending_article_features(self, limit: int) -> tuple[Article, ...]: ...
    def save_article_features(self, features: ArticleFeatures) -> None: ...


class PipelineSettings(AgentModel):
    interval_seconds: int = Field(default=300, ge=60, le=86400)
    article_refresh_seconds: int = Field(default=21600, ge=300, le=604800)
    listing_refresh_seconds: int = Field(default=3600, ge=300, le=86400)
    article_limit: int = Field(default=200, ge=1, le=500)
    preparation_limit: int = Field(default=500, ge=1, le=2000)
    listing_pages: int = Field(default=3, ge=0, le=5)
    sources: tuple[str, ...] = ("cbr", "interfax", "retail")
    encoder_dir: Path = DEFAULT_ENCODER_DIR
    http_proxy: SecretStr | None = None

    @classmethod
    def from_env(cls, values: Mapping[str, str] | None = None) -> "PipelineSettings":
        values = os.environ if values is None else values
        settings = cls.model_validate(
            {
                "interval_seconds": values.get("NEWS_PIPELINE_INTERVAL_SECONDS", "300"),
                "article_refresh_seconds": values.get(
                    "NEWS_PIPELINE_ARTICLE_REFRESH_SECONDS", "21600"
                ),
                "listing_refresh_seconds": values.get(
                    "NEWS_PIPELINE_LISTING_REFRESH_SECONDS", "3600"
                ),
                "article_limit": values.get("NEWS_PIPELINE_ARTICLE_LIMIT", "200"),
                "preparation_limit": values.get("NEWS_PIPELINE_PREPARATION_LIMIT", "500"),
                "listing_pages": values.get("NEWS_PIPELINE_LISTING_PAGES", "3"),
                "sources": tuple(
                    values.get("NEWS_PIPELINE_SOURCES", "cbr interfax retail").split()
                ),
                "encoder_dir": values.get("RECOMMENDATIONS_ENCODER_DIR", str(DEFAULT_ENCODER_DIR)),
                "http_proxy": values.get("NEWS_HTTP_PROXY") or None,
            }
        )
        if (
            not settings.sources
            or len(set(settings.sources)) != len(settings.sources)
            or not set(settings.sources) <= set(FEEDS)
        ):
            raise ValueError("Unknown or duplicate news pipeline source")
        return settings


class PipelineReport(AgentModel):
    run_id: str = Field(default_factory=lambda: str(uuid4()))
    started_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    state: str = "completed"
    fetched: int = 0
    inserted: int = 0
    reused: int = 0
    prepared: int = 0
    features_prepared: int = 0
    preparation_failed: int = 0
    errors: tuple[str, ...] = ()
    elapsed_ms: int = 0
    llm_calls: int = 0
    http_requests: int = 0
    article_requests: int = 0
    downloaded_bytes: int = 0
    skipped_recent: int = 0
    not_modified: int = 0
    cached_discoveries: int = 0
    mode: str = "collection"


async def prepare_cycle(
    repository: CardWriter,
    search: SemanticSearch,
    settings: PipelineSettings,
    collector: NewsCollector | None = None,
) -> PipelineReport:
    started = perf_counter()
    report = PipelineReport()
    errors: list[str] = []
    inserted = reused = prepared = failed = fetched = 0
    if collector is not None:
        articles, collection_errors = await collector.collect(
            settings.sources, settings.article_limit
        )
        fetched = len(articles)
        errors.extend(collection_errors)
        for article in articles:
            if await asyncio.to_thread(repository.insert_article, article):
                inserted += 1
            else:
                reused += 1
            if isinstance(collector, IncrementalCollector):
                await collector.acknowledge(article)
    # Read the saved backlog, including articles no longer present in the current RSS.
    pending = await asyncio.to_thread(
        repository.pending_cards,
        PREPARATION_VERSION,
        search.encoder.model_id,
        settings.preparation_limit,
    )
    for article in pending:
        try:
            preview, start, end = preview_span(article.source)
            await asyncio.to_thread(search.index_articles, (article,))
            card = CardPresentation(
                source_id=article.source.source_id,
                content_sha256=article.content_sha256,
                preparation_version=PREPARATION_VERSION,
                embedding_model=search.encoder.model_id,
                prepared_at=datetime.now(UTC),
                preview=preview,
                excerpt_start=start,
                excerpt_end=end,
            )
            await asyncio.to_thread(repository.save_card, card)
            prepared += 1
        except (ValueError, OSError, RuntimeError) as error:
            failed += 1
            errors.append("prepare:" + type(error).__name__)
            await asyncio.to_thread(
                repository.save_card_failure,
                article.source.source_id,
                PREPARATION_VERSION,
                search.encoder.model_id,
                type(error).__name__,
            )
    feature_articles = await asyncio.to_thread(
        repository.pending_article_features, settings.preparation_limit
    )
    for article in feature_articles:
        await asyncio.to_thread(repository.save_article_features, extract_features(article.source))
    return report.model_copy(
        update={
            "state": "partial" if errors else "completed",
            "fetched": fetched,
            "inserted": inserted,
            "reused": reused,
            "prepared": prepared,
            "features_prepared": len(feature_articles),
            "preparation_failed": failed,
            "errors": tuple(errors),
            "elapsed_ms": round((perf_counter() - started) * 1000),
            "mode": "collection" if collector is not None else "prepare",
            **(collector.stats.model_dump() if isinstance(collector, IncrementalCollector) else {}),
        }
    )


async def locked_cycle(
    dsn: str,
    repository: PostgresRepository,
    search: SemanticSearch,
    settings: PipelineSettings,
    collector: NewsCollector | None,
) -> PipelineReport:
    # Session-level lock, autocommit: no transaction is held during HTTP or inference.
    with psycopg.connect(dsn, autocommit=True) as connection:
        acquired = connection.execute(
            "SELECT pg_try_advisory_lock(%s)", (PIPELINE_LOCK,)
        ).fetchone()
        if not acquired or not acquired[0]:
            report = PipelineReport(state="locked")
        else:
            try:
                report = await prepare_cycle(repository, search, settings, collector)
            finally:
                connection.execute("SELECT pg_advisory_unlock(%s)", (PIPELINE_LOCK,))
    await asyncio.to_thread(repository.save_pipeline_run, report.run_id, report.model_dump_json())
    return report


async def run_pipeline(
    dsn: str,
    settings: PipelineSettings,
    *,
    once: bool = False,
    prepare_only: bool = False,
    download_model: bool = False,
) -> int:
    from backend.telemetry import initialize as initialize_telemetry
    from recommendations.monitoring import tick
    from recommendations.refresh import RefreshProcessor
    from recommendations.refresh_settings import RefreshSettings

    if download_model:
        with httpx2.Client(
            timeout=60,
            follow_redirects=True,
            trust_env=False,
            proxy=settings.http_proxy.get_secret_value() if settings.http_proxy else None,
        ) as client:
            await asyncio.to_thread(download_encoder, settings.encoder_dir, client)
    repository = PostgresRepository(dsn)
    await asyncio.to_thread(repository.initialize)
    monitoring = os.environ.get("NEWS_QUALITY_MONITORING", "true").lower() in {"true", "1"}
    if monitoring:
        await asyncio.to_thread(initialize_telemetry, dsn)
    await asyncio.to_thread(repository.bootstrap_fetch_states, settings.article_refresh_seconds)
    search = SemanticSearch(LocalE5Encoder(settings.encoder_dir, threads=1), repository)
    refresh_settings = RefreshSettings.from_env()
    processor = RefreshProcessor(repository, search, refresh_settings)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    if not once:
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, stop.set)
    async with httpx2.AsyncClient(
        headers={"User-Agent": "AlfaNewsInsight-Hackathon/1.0"},
        trust_env=False,
        proxy=settings.http_proxy.get_secret_value() if settings.http_proxy else None,
    ) as client:
        while not stop.is_set():
            started = perf_counter()
            try:
                report = await locked_cycle(
                    dsn,
                    repository,
                    search,
                    settings,
                    None
                    if prepare_only
                    else IncrementalCollector(
                        client,
                        repository,
                        listing_pages=settings.listing_pages,
                        interval_seconds=settings.interval_seconds,
                        article_refresh_seconds=settings.article_refresh_seconds,
                        listing_refresh_seconds=settings.listing_refresh_seconds,
                    ),
                )
            except (psycopg.Error, httpx2.HTTPError, OSError, ValueError, RuntimeError) as error:
                # Do not print SDK/connection exceptions: they may contain credentials.
                report = PipelineReport(state="error", errors=(type(error).__name__,))
                with suppress(psycopg.Error):
                    await asyncio.to_thread(
                        repository.save_pipeline_run, report.run_id, report.model_dump_json()
                    )
            print(report.model_dump_json(), flush=True)
            if refresh_settings.engine != "v3":
                with suppress(psycopg.Error):
                    await asyncio.to_thread(processor.enqueue_active, datetime.now(UTC))
            if monitoring:
                try:
                    await asyncio.to_thread(tick, dsn)
                except (psycopg.Error, OSError, ValueError) as failure:
                    print('{"quality_monitor_error":"' + type(failure).__name__ + '"}', flush=True)
            if once:
                return int(report.state not in {"completed", "locked"})
            deadline = started + settings.interval_seconds
            while not stop.is_set() and perf_counter() < deadline:
                worked = False
                if refresh_settings.engine != "v3":
                    try:
                        worked = await asyncio.to_thread(processor.run_one, dsn)
                    except (psycopg.Error, ValueError, RuntimeError) as error:
                        print('{"ranking_worker_error":"' + type(error).__name__ + '"}', flush=True)
                if not worked:
                    with suppress(TimeoutError):
                        await asyncio.wait_for(
                            stop.wait(),
                            timeout=max(
                                1,
                                min(
                                    10
                                    if refresh_settings.engine != "v3"
                                    else settings.interval_seconds,
                                    deadline - perf_counter(),
                                ),
                            ),
                        )
    return 0
