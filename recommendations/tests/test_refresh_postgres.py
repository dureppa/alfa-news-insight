import os
from datetime import UTC, datetime, timedelta

import psycopg
import pytest

from recommendations.article_recommendations import ARTICLE_RANKING_VERSION
from recommendations.refresh import CachedArticleService, RefreshProcessor, input_revision
from recommendations.refresh_settings import RefreshSettings
from recommendations.semantic import SemanticSearch
from recommendations.storage import PostgresRepository
from recommendations.tests.test_article_service import TopicEncoder, article_setup

pytest_plugins = ["recommendations.tests.test_postgres"]


@pytest.fixture(autouse=True)
def fixed_clock(monkeypatch: pytest.MonkeyPatch) -> datetime:
    stamp = datetime.now(UTC)
    monkeypatch.setattr("recommendations.refresh.utcnow", lambda: stamp)
    monkeypatch.setattr("recommendations.pagination.utcnow", lambda: stamp)
    return stamp


def seed(postgres: PostgresRepository, as_of: datetime) -> SemanticSearch:
    repo, _, _ = article_setup(4, as_of=as_of)
    postgres.save_companies("test", (repo.get_company("U_UNIT"),))
    for item in repo.list_cards():
        postgres.save_article(item.article)
        postgres.save_card(item.card)
    return SemanticSearch(TopicEncoder(), postgres)


def test_explicit_llm_cache_all_roles_expiry_context_and_no_automatic_calls(
    postgres: PostgresRepository, fixed_clock: datetime, monkeypatch: pytest.MonkeyPatch
) -> None:
    from recommendations.llm_selection import SelectionResult, prepare_case
    from recommendations.llm_selection_cli import publish
    from recommendations.tests.test_llm_selection import judgments

    search = seed(postgres, fixed_clock)
    # Keep this diagnostic batch at three candidates for the shared fixture.
    case = prepare_case(
        postgres.get_company("U_UNIT"), postgres.list_cards()[:3], search, fixed_clock
    )
    result = SelectionResult(case=case, batch=judgments(case))
    settings = RefreshSettings(engine="llm", serve_cache=True)
    service = CachedArticleService(postgres, search, settings)
    assert (
        service.recommend_articles("U_UNIT", "finance").ranking_version == ARTICLE_RANKING_VERSION
    )
    processor = RefreshProcessor(postgres, search, settings)
    processor.enqueue_active(fixed_clock)
    assert not processor.run_one(os.environ["RECOMMENDATIONS_TEST_DATABASE_URL"])
    assert publish(result, postgres, fixed_clock, 3600) == 3
    first = service.recommend_articles("U_UNIT", "finance", limit=1)
    assert first.ranking_version.startswith("llm:") and first.next_cursor
    second = service.recommend_articles("U_UNIT", "finance", limit=1, cursor=first.next_cursor)
    assert first.articles[0].source_id != second.articles[0].source_id
    context = service.build_agent_context("U_UNIT", first.articles[0].source_id, "finance")
    assert all(
        q in {f.text for f in context.event.facts} for q in first.articles[0].applicability_evidence
    )
    risk = service.recommend_articles("U_UNIT", "risk")
    assert risk.ranking_version == first.ranking_version and risk.audience_role == "risk"
    shadow = CachedArticleService(
        postgres, search, settings.model_copy(update={"serve_cache": False})
    )
    assert shadow.recommend_articles("U_UNIT", "finance").ranking_version == ARTICLE_RANKING_VERSION
    monkeypatch.setattr("recommendations.refresh.utcnow", lambda: fixed_clock + timedelta(hours=2))
    assert (
        service.recommend_articles("U_UNIT", "finance").ranking_version == ARTICLE_RANKING_VERSION
    )
    with pytest.raises(ValueError, match="less than an hour"):
        publish(result, postgres, fixed_clock + timedelta(hours=2), 3600)


def test_background_cache_fallback_roles_and_immutable_pages(
    postgres: PostgresRepository, fixed_clock: datetime
) -> None:
    search = seed(postgres, fixed_clock)
    settings = RefreshSettings(engine="hybrid", serve_cache=True)
    service = CachedArticleService(postgres, search, settings)
    first = service.recommend_articles("U_UNIT", "finance", limit=1)
    assert first.ranking_version == ARTICLE_RANKING_VERSION
    processor = RefreshProcessor(postgres, search, settings)
    assert processor.run_one(os.environ["RECOMMENDATIONS_TEST_DATABASE_URL"])
    ready = service.recommend_articles("U_UNIT", "finance", limit=1)
    assert ready.ranking_version == settings.version(search.encoder.model_id)
    assert ready.next_cursor and ready.next_cursor.startswith("rec4.")
    risk = service.recommend_articles("U_UNIT", "risk", limit=1)
    assert risk.ranking_version == ARTICLE_RANKING_VERSION
    # A new corpus revision invalidates fresh requests, but not an existing snapshot.
    with psycopg.connect(os.environ["RECOMMENDATIONS_TEST_DATABASE_URL"]) as c:
        c.execute(
            "UPDATE recommendations.article_cards SET payload=jsonb_set(payload,'{embedding_model}','\"other-model\"') WHERE source_id=%s",
            (ready.articles[0].source_id,),
        )
    page = service.recommend_articles("U_UNIT", "finance", limit=1, cursor=ready.next_cursor)
    assert page.ranking_version == ready.ranking_version
    assert page.articles[0].source_id != ready.articles[0].source_id
    assert (
        service.recommend_articles("U_UNIT", "finance", limit=1).ranking_version
        == ARTICLE_RANKING_VERSION
    )


def test_shadow_mode_and_failed_refresh_keep_served_v3_and_previous_cache(
    postgres: PostgresRepository,
    fixed_clock: datetime,
) -> None:
    search = seed(postgres, fixed_clock)
    settings = RefreshSettings(engine="hybrid", serve_cache=False)
    service = CachedArticleService(postgres, search, settings)
    service.recommend_articles("U_UNIT", "finance")
    processor = RefreshProcessor(postgres, search, settings)
    assert processor.run_one(os.environ["RECOMMENDATIONS_TEST_DATABASE_URL"])
    old = postgres.get_feed_cache("U_UNIT", "finance")
    assert old is not None
    assert (
        service.recommend_articles("U_UNIT", "finance").ranking_version == ARTICLE_RANKING_VERSION
    )

    class Broken:
        model_id = "unit-broken"

        def score(self, pairs: tuple[tuple[str, str], ...]) -> tuple[float, ...]:
            raise RuntimeError("controlled model outage")

    ce_settings = RefreshSettings(engine="cross_encoder", serve_cache=True)
    revision = input_revision(postgres, ce_settings, search.encoder.model_id, fixed_clock)
    postgres.enqueue_refresh("U_UNIT", "finance", revision)
    failing = RefreshProcessor(postgres, search, ce_settings, Broken())
    assert failing.run_one(os.environ["RECOMMENDATIONS_TEST_DATABASE_URL"])
    assert postgres.get_feed_cache("U_UNIT", "finance") == old
    with psycopg.connect(os.environ["RECOMMENDATIONS_TEST_DATABASE_URL"]) as c:
        state = c.execute(
            "SELECT state FROM recommendations.refresh_jobs WHERE company_id='U_UNIT' AND role='finance'"
        ).fetchone()
        assert state == ("failed",)


def test_coalescing_and_lease_guard_do_not_publish_obsolete_work(
    postgres: PostgresRepository,
) -> None:
    postgres.enqueue_refresh("U_UNIT", "finance", "old")
    postgres.enqueue_refresh("U_UNIT", "finance", "old")
    job = postgres.claim_refresh(datetime.now(UTC))
    assert job is not None
    postgres.enqueue_refresh("U_UNIT", "finance", "new")
    postgres.finish_refresh(job)
    new = postgres.claim_refresh(datetime.now(UTC))
    assert new is not None and new.revision == "new" and new.lease != job.lease
    postgres.finish_refresh(job, failed=True)
    with psycopg.connect(os.environ["RECOMMENDATIONS_TEST_DATABASE_URL"]) as c:
        assert c.execute(
            "SELECT state,lease FROM recommendations.refresh_jobs WHERE company_id='U_UNIT'"
        ).fetchone() == ("running", new.lease)


def test_profile_change_invalidates_cache_and_single_worker_lock(
    postgres: PostgresRepository, fixed_clock: datetime
) -> None:
    search = seed(postgres, fixed_clock)
    settings = RefreshSettings(engine="hybrid", serve_cache=True)
    service = CachedArticleService(postgres, search, settings)
    service.recommend_articles("U_UNIT", "finance")
    processor = RefreshProcessor(postgres, search, settings)
    dsn = os.environ["RECOMMENDATIONS_TEST_DATABASE_URL"]
    from recommendations.refresh import RANKING_LOCK

    with psycopg.connect(dsn, autocommit=True) as c:
        c.execute("SELECT pg_advisory_lock(%s)", (RANKING_LOCK,))
        assert not processor.run_one(dsn)
        c.execute("SELECT pg_advisory_unlock(%s)", (RANKING_LOCK,))
    assert processor.run_one(dsn)
    assert (
        service.recommend_articles("U_UNIT", "finance").ranking_version != ARTICLE_RANKING_VERSION
    )
    company = postgres.get_company("U_UNIT")
    changed = company.model_copy(
        update={"profile": company.profile.model_copy(update={"missing_fields": ("new_field",)})}
    )
    postgres.save_companies("test", (changed,))
    assert (
        service.recommend_articles("U_UNIT", "finance").ranking_version == ARTICLE_RANKING_VERSION
    )
