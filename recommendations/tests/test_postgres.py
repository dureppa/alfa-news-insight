"""Use only an explicitly named *_test database; no application data is touched."""

import asyncio
import json
import os
from collections.abc import Iterator
from datetime import timedelta

import psycopg
import pytest

from recommendations.extraction import update_articles
from recommendations.models import ExtractedBatch
from recommendations.news import digest
from recommendations.semantic import SemanticSearch, VectorRecord
from recommendations.service import RecommendationService
from recommendations.storage import PostgresRepository
from recommendations.tests.conftest import NOW, article, company, extracted, populate_events, stored
from recommendations.tests.test_extraction import Extractor
from recommendations.tests.test_semantic import TestEncoder


@pytest.fixture
def postgres() -> Iterator[PostgresRepository]:
    dsn = os.environ.get("RECOMMENDATIONS_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("Set RECOMMENDATIONS_TEST_DATABASE_URL for PostgreSQL integration tests")
    with psycopg.connect(dsn) as connection:
        name = connection.execute("SELECT current_database()").fetchone()
        if name is None or not str(name[0]).endswith("_test"):
            pytest.fail("Integration database name must end in _test")
        connection.execute("DROP SCHEMA IF EXISTS recommendations CASCADE")
    repo = PostgresRepository(dsn)
    repo.initialize()
    yield repo
    with psycopg.connect(dsn) as connection:
        connection.execute("DROP SCHEMA recommendations CASCADE")


def test_atomic_profile_import_snapshot_switch_and_original_source(
    postgres: PostgresRepository,
) -> None:
    record = company()
    postgres.save_companies("one", (record,))
    postgres.save_companies("one", (record,))
    assert postgres.get_company(record.company_id) == record
    assert postgres.get_source(record.source.source_id) == record.source
    second = company("U_SECOND")
    postgres.save_companies("two", (second,))
    with pytest.raises(KeyError):
        postgres.get_company(record.company_id)
    assert postgres.get_source(record.source.source_id) == record.source


def test_embedding_cache_roundtrip_and_repeated_search_reuse(postgres: PostgresRepository) -> None:
    record = VectorRecord(
        key="unit-key", model_id="unit-model", input_sha256="input", values=(1.0, 0.0, 0.0)
    )
    postgres.save_vectors((record,))
    postgres.save_vectors((record,))
    assert postgres.get_vectors(("unit-key", "absent")) == (record,)
    assert postgres.get_vectors(()) == ()
    encoder = TestEncoder()
    search = SemanticSearch(encoder, postgres)
    first = search.search(company(), "finance", (("a", ("Ключевая ставка",)),))
    assert len(encoder.calls) == 1
    assert search.search(company(), "finance", (("a", ("Ключевая ставка",)),)) == first
    assert len(encoder.calls) == 1
    search.search(company(), "risk", (("a", ("Ключевая ставка",)),))
    assert len(encoder.calls[-1]) == 4


def test_profile_import_rolls_back_on_database_error(postgres: PostgresRepository) -> None:
    first = company()
    postgres.save_companies("one", (first,))
    # Reusing one source ID for another company violates provenance uniqueness.
    invalid = first.model_copy(update={"company_id": "U_OTHER"})
    with pytest.raises(psycopg.errors.UniqueViolation):
        postgres.save_companies("two", (invalid,))
    assert postgres.get_company(first.company_id) == first


def test_roundtrip_deduplicates_sources_and_reuses_cached_extraction(
    postgres: PostgresRepository,
) -> None:
    item, batch = extracted()
    second = article(
        item.source.text, "https://www.interfax.ru/business/second", NOW + timedelta(hours=1)
    )
    extractor = Extractor(batch)
    asyncio.run(update_articles(postgres, extractor, (item, second)))
    assert extractor.calls == 1
    events = postgres.list_events(NOW - timedelta(days=30), NOW + timedelta(hours=2))
    assert len(events) == 1
    event = postgres.get_event(events[0].event_id, NOW + timedelta(hours=2))
    assert len({fact.source_id for fact in event.context.facts}) == 2
    assert postgres.get_source(item.source.source_id) == item.source
    assert event.published_at == NOW


def test_as_of_never_adds_future_source_facts(postgres: PostgresRepository) -> None:
    item, batch = extracted()
    future = article(
        item.source.text, "https://www.interfax.ru/business/future", NOW + timedelta(days=1)
    )
    asyncio.run(update_articles(postgres, Extractor(batch), (item, future)))
    event = postgres.get_event(stored().event_id, NOW)
    assert {fact.source_id for fact in event.context.facts} == {item.source.source_id}


def test_republication_does_not_refresh_old_event(postgres: PostgresRepository) -> None:
    item, batch = extracted()
    old = article(item.source.text, "https://www.cbr.ru/press/old", NOW - timedelta(days=31))
    asyncio.run(update_articles(postgres, Extractor(batch), (old, item)))
    assert not postgres.list_events(NOW - timedelta(days=30), NOW)


def test_new_extractor_result_replaces_old_event_view(postgres: PostgresRepository) -> None:
    item, batch = extracted()
    extractor = Extractor(batch)
    asyncio.run(update_articles(postgres, extractor, (item,)))
    assert postgres.list_events(NOW - timedelta(days=30), NOW)
    extractor.prompt_version = "unit-v2"
    extractor.batch = ExtractedBatch()
    asyncio.run(update_articles(postgres, extractor, (item,)))
    assert not postgres.list_events(NOW - timedelta(days=30), NOW)


def test_role_order_roundtrip(postgres: PostgresRepository) -> None:
    postgres.save_companies("one", (company(),))
    for kind in ("rate", "strategy", "risk", "irrelevant"):
        item, batch = extracted(kind)
        asyncio.run(update_articles(postgres, Extractor(batch), (item,)))
    service = RecommendationService(postgres)
    assert (
        service.recommend_events("U_UNIT", "finance", as_of=NOW).events[0].event_id
        == stored("rate").event_id
    )
    assert (
        service.recommend_events("U_UNIT", "management", as_of=NOW).events[0].event_id
        == stored("strategy").event_id
    )
    assert (
        service.recommend_events("U_UNIT", "risk", as_of=NOW).events[0].event_id
        == stored("risk").event_id
    )
    context = service.build_agent_context("U_UNIT", stored("rate").event_id, "finance", as_of=NOW)
    assert context.audience_role == "finance"


def test_page_snapshot_survives_a_new_connection_and_initialization(
    postgres: PostgresRepository,
) -> None:
    postgres.save_companies("one", (company(),))
    ids = populate_events(postgres, 25)
    first = RecommendationService(postgres).recommend_event_page("U_UNIT", "finance", as_of=NOW)
    assert first.next_cursor
    # Idempotent schema updates must preserve an in-progress feed.
    postgres.initialize()
    restarted = PostgresRepository(os.environ["RECOMMENDATIONS_TEST_DATABASE_URL"])
    second = RecommendationService(restarted).recommend_event_page(
        "U_UNIT", "finance", cursor=first.next_cursor
    )
    assert tuple(event.event_id for event in second.events) == ids[10:20]
    assert second.next_cursor
    third = RecommendationService(restarted).recommend_event_page(
        "U_UNIT", "finance", cursor=second.next_cursor
    )
    assert tuple(event.event_id for event in third.events) == ids[20:]
    assert third.next_cursor is None


def test_revalidation_of_same_cache_key_removes_rejected_materialized_events(
    postgres: PostgresRepository,
) -> None:
    item, batch = extracted()
    extractor = Extractor(batch)
    asyncio.run(update_articles(postgres, extractor, (item,)))
    key = digest(json.dumps((item.content_sha256, extractor.model, extractor.prompt_version)))
    assert postgres.list_events(NOW - timedelta(days=30), NOW)
    postgres.publish_events(item, key, ())
    assert not postgres.list_events(NOW - timedelta(days=30), NOW)
    assert postgres.get_extraction(key) is not None


def test_experiment_cache_does_not_switch_active_publication(postgres: PostgresRepository) -> None:
    item, batch = extracted()
    asyncio.run(update_articles(postgres, Extractor(batch), (item,)))
    trial = Extractor(ExtractedBatch())
    trial.model = "other-unit-model"
    asyncio.run(update_articles(postgres, trial, (item,), publish=False))
    assert len(postgres.list_events(NOW - timedelta(days=30), NOW)) == 1


def test_revalidating_failed_trial_keeps_the_valid_active_model(
    postgres: PostgresRepository,
) -> None:
    item, batch = extracted()
    asyncio.run(update_articles(postgres, Extractor(batch), (item,)))
    invalid = batch.events[0].model_copy(
        update={"subject": batch.events[0].subject.model_copy(update={"value": "Unknown"})}
    )
    trial = Extractor(ExtractedBatch(events=(invalid,)))
    trial.model = "failed-unit-trial"
    asyncio.run(update_articles(postgres, trial, (item,), publish=False))
    failed = asyncio.run(
        update_articles(postgres, trial, (item,), revalidate_failed=True, max_calls=0)
    )
    assert failed.failed == 1 and failed.llm_calls == 0
    assert len(postgres.list_events(NOW - timedelta(days=30), NOW)) == 1


def test_invalidating_one_active_view_preserves_other_sources_and_raw_inputs(
    postgres: PostgresRepository,
) -> None:
    item, batch = extracted()
    other = article(item.source.text + " Подробнее.")
    extractor = Extractor(batch)
    asyncio.run(update_articles(postgres, extractor, (item, other)))
    key = digest(json.dumps((item.content_sha256, extractor.model, extractor.prompt_version)))
    postgres.invalidate_events(item, key)
    events = postgres.list_events(NOW - timedelta(days=30), NOW)
    assert len(events) == 1
    assert {fact.source_id for fact in events[0].context.facts} == {other.source.source_id}
    assert postgres.get_source(item.source.source_id) == item.source
    assert postgres.get_extraction(key) is not None
