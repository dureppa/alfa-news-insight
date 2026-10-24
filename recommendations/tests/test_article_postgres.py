import asyncio
import os

import psycopg

from recommendations.article_recommendations import ArticleRecommendationService
from recommendations.pipeline import PIPELINE_LOCK, PipelineSettings, locked_cycle, prepare_cycle
from recommendations.preview import PREPARATION_VERSION
from recommendations.semantic import SemanticSearch
from recommendations.storage import PostgresRepository
from recommendations.tests.conftest import NOW, article, company
from recommendations.tests.test_article_service import TopicEncoder

pytest_plugins = ["recommendations.tests.test_postgres"]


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
