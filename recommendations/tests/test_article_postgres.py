import asyncio
import os
from datetime import UTC, datetime, timedelta

import psycopg

from recommendations.article_recommendations import ArticleRecommendationService
from recommendations.collection_models import FetchState
from recommendations.diagnostics import pipeline_status
from recommendations.impact import assess_company_article
from recommendations.pipeline import (
    PIPELINE_LOCK,
    PipelineReport,
    PipelineSettings,
    locked_cycle,
    prepare_cycle,
)
from recommendations.preview import PREPARATION_VERSION
from recommendations.semantic import SemanticSearch
from recommendations.storage import PostgresRepository
from recommendations.tests.conftest import NOW, article, company
from recommendations.tests.test_article_service import TopicEncoder

pytest_plugins = ["recommendations.tests.test_postgres"]


def test_personal_impact_cache_survives_restart_and_separates_profiles(
    postgres: PostgresRepository,
) -> None:
    source = article("Банк России повысил ключевую ставку до 15%.")
    source = source.model_copy(
        update={
            "source": source.source.model_copy(
                update={"title": "Банк России повысил ключевую ставку до 15%."}
            )
        }
    )
    postgres.save_article(source)
    first = assess_company_article(company().profile, source.source, postgres)
    assert first.kind == "risk"
    restarted = PostgresRepository(os.environ["RECOMMENDATIONS_TEST_DATABASE_URL"])
    assert restarted.get_assessment(first.key) == first
    assert restarted.get_article_features(source.source.source_id) is not None
    assert assess_company_article(company().profile, source.source, restarted) == first
    changed = company(CL_PRODUCT_LOA_MARK="0.0", CL_PRODUCT_DEP_MARK="1.0").profile
    second = assess_company_article(changed, source.source, restarted)
    assert second.kind == "opportunity" and second.key != first.key
    restarted.initialize()
    assert restarted.get_assessment(first.key) == first


def test_postgres_backlog_preparation_repeat_and_source_context(
    postgres: PostgresRepository,
) -> None:
    postgres.save_companies("one", (company(),))
    item = article("Кредитные ставки для бизнеса. Полный текст материала.")
    assert postgres.insert_article(item)
    assert not postgres.insert_article(item)
    encoder = TopicEncoder()
    search = SemanticSearch(encoder, postgres)
    report = asyncio.run(prepare_cycle(postgres, search, PipelineSettings()))
    assert report.prepared == 1 and report.llm_calls == 0
    saved = postgres.get_card(item.source.source_id)
    assert saved.card.preview and saved.card.preparation_version == PREPARATION_VERSION
    count = len(encoder.calls)
    assert asyncio.run(prepare_cycle(postgres, search, PipelineSettings())).prepared == 0
    assert len(encoder.calls) == count
    service = ArticleRecommendationService(postgres, search)
    result = service.recommend_articles("U_UNIT", "finance", as_of=NOW)
    assert result.articles[0].source_id == item.source.source_id
    context = service.build_agent_context("U_UNIT", item.source.source_id, "finance", as_of=NOW)
    assert all(f.text in item.source.text for f in context.event.facts)
    postgres.initialize()
    assert postgres.get_card(item.source.source_id) == saved


def test_postgres_worker_lock_prevents_duplicate_cycles(postgres: PostgresRepository) -> None:
    dsn = os.environ["RECOMMENDATIONS_TEST_DATABASE_URL"]
    search = SemanticSearch(TopicEncoder(), postgres)
    with psycopg.connect(dsn, autocommit=True) as c:
        c.execute("SELECT pg_advisory_lock(%s)", (PIPELINE_LOCK,))
        report = asyncio.run(locked_cycle(dsn, postgres, search, PipelineSettings(), None))
        assert report.state == "locked" and report.prepared == 0
        c.execute("SELECT pg_advisory_unlock(%s)", (PIPELINE_LOCK,))
    report = asyncio.run(locked_cycle(dsn, postgres, search, PipelineSettings(), None))
    assert report.state == "completed"


def test_failed_article_backoff_does_not_hide_other_backlog(postgres: PostgresRepository) -> None:
    bad = article("Первый текст.", url="https://www.cbr.ru/press/bad")
    good = article("Другой текст.", url="https://www.cbr.ru/press/good")
    postgres.save_article(bad)
    postgres.save_article(good)
    postgres.save_card_failure(bad.source.source_id, PREPARATION_VERSION, "model", "ValueError")
    assert postgres.pending_cards(PREPARATION_VERSION, "model", 10) == (good,)
    assert len(postgres.pending_cards(PREPARATION_VERSION, "new-model", 10)) == 2


def test_fetch_metadata_and_diagnostics_survive_repository_restart(
    postgres: PostgresRepository,
) -> None:
    now = datetime.now(UTC)
    published = now - timedelta(hours=6)
    item = article("Кредитные ставки для бизнеса.", published=published)
    item = item.model_copy(
        update={"source": item.source.model_copy(update={"fetched_at": published})}
    )
    postgres.save_article(item)
    url = item.source.url
    assert url is not None
    postgres.bootstrap_fetch_states(21600)
    initial = postgres.get_fetch_state(url)
    assert initial is not None and initial.source_id == item.source.source_id
    assert initial.next_check_at == now
    state = FetchState(
        url=url,
        kind="article",
        source_id=item.source.source_id,
        checked_at=published,
        next_check_at=now - timedelta(seconds=1),
        published_at=published,
        etag='"one"',
    )
    postgres.save_fetch_state(state)
    restored = PostgresRepository(os.environ["RECOMMENDATIONS_TEST_DATABASE_URL"])
    assert restored.get_fetch_state(url) == state
    assert restored.latest_article_reference(url).source_id == item.source.source_id  # type: ignore[union-attr]
    assert restored.due_article_states(now, 10) == (state,)
    first = pipeline_status(os.environ["RECOMMENDATIONS_TEST_DATABASE_URL"])
    assert first.articles == first.pending_cards == 1 and first.prepared_cards == 0
    assert first.collection_stale and first.latest_run is None and not first.worker_active
    restored.bootstrap_fetch_states(21600)
    assert restored.get_fetch_state(url) == state
    completed = PipelineReport(started_at=now, http_requests=2, article_requests=0)
    restored.save_pipeline_run(completed.run_id, completed.model_dump_json())
    status = pipeline_status(os.environ["RECOMMENDATIONS_TEST_DATABASE_URL"])
    assert not status.collection_stale and status.last_success_at == now
    assert status.database_bytes > status.article_bytes > 0
    with psycopg.connect(os.environ["RECOMMENDATIONS_TEST_DATABASE_URL"], autocommit=True) as c:
        c.execute("SELECT pg_advisory_lock(%s)", (PIPELINE_LOCK,))
        assert pipeline_status(os.environ["RECOMMENDATIONS_TEST_DATABASE_URL"]).worker_active
        c.execute("SELECT pg_advisory_unlock(%s)", (PIPELINE_LOCK,))


def test_retail_articles_bootstrap_incremental_revalidation(postgres: PostgresRepository) -> None:
    item = article("Новое отраслевое правило.", url="https://www.retail.ru/news/example-26/")
    postgres.save_article(item)
    postgres.bootstrap_fetch_states(21600)
    assert item.source.url
    state = postgres.get_fetch_state(item.source.url)
    assert state is not None and state.source_id == item.source.source_id


def test_parser_upgrade_marks_only_stale_retail_metadata_due(postgres: PostgresRepository) -> None:
    from recommendations.news import RETAIL_PARSER_VERSION

    stamp = datetime.now(UTC)
    item = article("Текст статьи.", url="https://www.retail.ru/news/versioned/")
    postgres.save_article(item)
    old = FetchState(
        url=item.source.url or "",
        kind="article",
        checked_at=stamp,
        next_check_at=stamp + timedelta(hours=6),
        source_id=item.source.source_id,
    )
    postgres.save_fetch_state(old)
    postgres.bootstrap_fetch_states(21600)
    due = postgres.get_fetch_state(old.url)
    assert due is not None and due.next_check_at < old.next_check_at
    current = old.model_copy(update={"parser_version": RETAIL_PARSER_VERSION})
    postgres.save_fetch_state(current)
    postgres.bootstrap_fetch_states(21600)
    assert postgres.get_fetch_state(old.url) == current
    failed = old.model_copy(update={"error_code": "HTTPStatusError", "failures": 1})
    postgres.save_fetch_state(failed)
    postgres.bootstrap_fetch_states(21600)
    assert postgres.get_fetch_state(old.url) == failed
