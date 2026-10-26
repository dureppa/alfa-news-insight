import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from backend.agent_insights import PublishedInsight
from backend.live_prepare import _event_context
from backend.live_review import LiveBuffer, iter_card_review
from backend.models import CompanyHit, Insight
from backend.shared_news import shared_article_context
from recommendations.article_recommendations import ArticleRecommendationService
from recommendations.service import RecommendationService
from recommendations.tests.conftest import company
from recommendations.tests.test_article_service import (
    ArticleMemoryRepository,
    TopicEncoder,
    article_setup,
)


def setup_articles(
    monkeypatch: pytest.MonkeyPatch, count: int = 1
) -> tuple[ArticleMemoryRepository, TopicEncoder, ArticleRecommendationService]:
    repo, encoder, service = article_setup(count)
    monkeypatch.setenv("NEWS_FEED_MODE", "articles")
    monkeypatch.setattr("backend.app.database_url", lambda: "configured")
    monkeypatch.setattr("backend.feed.database_url", lambda: "configured")
    monkeypatch.setattr("backend.feed.PostgresRepository", lambda *_args: repo)
    monkeypatch.setattr("backend.feed._local_service", lambda: service)
    monkeypatch.setattr("backend.app.profile_company", lambda _request: ("U_UNIT", "finance"))
    monkeypatch.setattr("backend.agent_insights.published_insights", lambda *_args: [])
    return repo, encoder, service


def create_profile(
    client: TestClient, direction: str = "risk", company_id: str | None = None
) -> None:
    response = client.post(
        "/api/profile",
        json={"name": "Получатель", "directionId": direction, "companyId": company_id},
    )
    assert response.status_code == 200


@pytest.mark.parametrize("suffix", ["/share", "?shared=true", "/live?shared=true"])
def test_shared_news_requires_recipient_profile(client: TestClient, suffix: str) -> None:
    response = client.get("/api/insights/news:public" + suffix)
    assert response.status_code == 404
    assert response.json()["error"] == "Пользователь ещё не создан."


def test_shared_link_uses_public_source_and_keeps_sender_analysis_private(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "backend.app.find_company", lambda key: CompanyHit(id=key, name=key, roles=())
    )
    create_profile(client, "finance", "U_UNIT")
    repo, _, _ = setup_articles(monkeypatch, 1)
    source_id = next(iter(repo.cards))
    saved = Insight(id="sender-run", fields=(), sections=(), followups=())
    published = PublishedInsight(
        event_id="sender-event", news_source_id=source_id, insight=saved, sources=()
    )

    def runs(company_id: str | None, role: str) -> list[PublishedInsight]:
        return [published] if (company_id, role) == ("U_UNIT", "finance") else []

    monkeypatch.setattr("backend.agent_insights.published_insights", runs)
    monkeypatch.setattr("backend.app.published_insights", runs)
    shared = client.get("/api/insights/sender-run/share")
    assert shared.status_code == 200
    assert shared.json() == {"path": f"/insights/{source_id.replace(':', '%3A')}?shared=1"}
    for recipient in (("U_OTHER", "finance"), ("U_UNIT", "risk")):
        create_profile(client, recipient[1], recipient[0])
        monkeypatch.setattr("backend.app.profile_company", lambda _request, scope=recipient: scope)
        assert (
            client.get("/api/insights/sender-run", params={"directionId": recipient[1]}).status_code
            == 404
        )
        public = client.get(f"/api/insights/{source_id}?shared=true")
        assert public.status_code == 200
        assert public.json()["id"] == source_id
        assert public.headers["X-Analysis"] == "pending"


def test_shared_context_uses_recipient_facts_and_role_without_ranking(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo, encoder, _ = setup_articles(monkeypatch, 1)
    repo.companies["U_OTHER"] = company("U_OTHER", MAINOKVED_NAME="Деятельность ресторанов")
    source_id = next(iter(repo.cards))
    monkeypatch.setattr("backend.live_prepare._article_repository", lambda: repo)
    calls_before = len(encoder.calls)
    context = _event_context(RecommendationService(repo), "U_OTHER", source_id, "risk", shared=True)
    assert context.company == repo.get_company("U_OTHER").profile
    assert context.audience_role == "risk"
    assert context.event.event_id == source_id
    assert context.event.facts[0].text in repo.get_source(source_id).text
    assert all(f.company_id == "U_OTHER" for f in context.company.facts)
    assert "не подтверждена" in context.relevance_reasons[0]
    assert len(encoder.calls) == calls_before


def test_shared_context_rejects_future_or_unknown_articles(monkeypatch: pytest.MonkeyPatch) -> None:
    repo, _, _ = setup_articles(monkeypatch, 1)
    source_id = next(iter(repo.cards))
    article = repo.articles[source_id]
    repo.articles[source_id] = article.model_copy(
        update={
            "source": article.source.model_copy(
                update={"published_at": datetime.now(UTC) + timedelta(days=1)}
            )
        }
    )
    for invalid in (source_id, "news:missing"):
        with pytest.raises(KeyError):
            shared_article_context(repo, "U_UNIT", invalid, "finance")


def test_shared_stream_starts_personal_review_for_article_outside_feed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo, _, _ = setup_articles(monkeypatch, 1)
    source_id = next(iter(repo.cards))
    monkeypatch.setattr("backend.live_review.published_insights", lambda *_args: [])

    async def start(
        company_id: str, role: str, event_id: str, happened: str | None, *, shared: bool = False
    ) -> LiveBuffer:
        assert (company_id, role, event_id, shared) == ("U_OTHER", "risk", source_id, True)
        assert happened and happened in repo.get_source(source_id).text
        buffer = LiveBuffer()
        await buffer.add({"type": "unavailable", "status": "not_relevant"})
        return buffer

    monkeypatch.setattr("backend.live_review._start_review", start)

    async def scenario() -> list[dict[str, object] | None]:
        return [
            event
            async for event in iter_card_review("U_OTHER", "risk", source_id, "Риски", shared=True)
        ]

    assert asyncio.run(scenario()) == [{"type": "unavailable", "status": "not_relevant"}]


def test_shared_live_route_uses_profile_direction(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    create_profile(client, "risk")

    async def stream(
        company: str | None, role: str, insight_id: str, direction: str, *, shared: bool = False
    ) -> AsyncIterator[dict[str, object]]:
        assert role == "risk" and direction == "Риски" and shared
        yield {"type": "unavailable", "status": "not_relevant"}

    monkeypatch.setattr("backend.app.iter_card_review", stream)
    response = client.get("/api/insights/news:public/live?directionId=finance&shared=true")
    assert response.status_code == 200
    assert '"status": "not_relevant"' in response.text
    assert client.get("/api/insights/foreign-run/live?shared=true").status_code == 404
