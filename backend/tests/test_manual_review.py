"""Explicit selection opens public articles to analysis in the current profile scope."""

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from agent.contracts import AudienceRole
from agent.ports import AnalysisProgress
from backend.live_review import analysis_status, iter_card_review
from backend.manual_review import manual_article_context
from backend.models import Insight, Section
from recommendations.tests.test_article_service import article_setup


def test_manual_context_preserves_evidence_without_ranking(monkeypatch: pytest.MonkeyPatch) -> None:
    repo, encoder, _service = article_setup(1)
    source_id = next(iter(repo.cards))
    item = repo.get_card(source_id)
    encoder.calls.clear()
    monkeypatch.setattr("backend.manual_review.database_url", lambda: "configured")
    monkeypatch.setattr("backend.manual_review.PostgresRepository", lambda *_: repo)
    for role in ("finance", "management", "risk"):
        context = manual_article_context("U_UNIT", source_id, role)
        assert context.company == repo.companies["U_UNIT"].profile
        assert context.audience_role == role
        assert context.event.event_id == source_id
        fact = context.event.facts[0]
        assert fact.source_id == source_id
        assert (
            fact.text == item.article.source.text[item.card.excerpt_start : item.card.excerpt_end]
        )
        assert fact.kind == "event_fact"
        assert "Связь с компанией не подтверждена" in context.relevance_reasons[0]
    assert encoder.calls == []
    with pytest.raises(KeyError):
        manual_article_context("U_OTHER", source_id, "finance")
    repo.companies["U_UNIT"] = repo.companies["U_UNIT"].model_copy(update={"ambiguous": True})
    with pytest.raises(ValueError, match="ambiguous"):
        manual_article_context("U_UNIT", source_id, "finance")
    repo.companies["U_UNIT"] = repo.companies["U_UNIT"].model_copy(update={"ambiguous": False})
    repo.articles[source_id] = item.article.model_copy(
        update={
            "source": item.article.source.model_copy(
                update={"published_at": datetime.now(UTC) + timedelta(days=1)}
            )
        }
    )
    with pytest.raises(ValueError, match="not public"):
        manual_article_context("U_UNIT", source_id, "finance")
    with pytest.raises(ValueError, match="prepared public"):
        manual_article_context("U_UNIT", "private-run-id", "finance")


def test_manual_live_uses_public_article_and_returns_saved_projection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    article = Insight(
        id="news:manual",
        fields=(),
        sections=(Section(id="whatHappened", body="Исходный факт."),),
        followups=(),
    )
    ready = article.model_copy(update={"id": "saved-manual"})
    calls = []
    monkeypatch.setattr("backend.live_review.get_insight", lambda *_: None)
    monkeypatch.setattr("backend.live_review.published_insights", lambda *_: [])
    monkeypatch.setattr("backend.live_review.recommendation_item", lambda *_: None)
    monkeypatch.setattr("backend.live_review.catalog_item", lambda *_: article)
    monkeypatch.setattr("backend.live_review.insight_for", lambda *_: ready)

    async def review(
        company_id: str,
        role: AudienceRole,
        event_id: str,
        progress: AnalysisProgress,
        *,
        manual: bool = False,
    ) -> None:
        calls.append((company_id, role, event_id, manual))
        return None

    monkeypatch.setattr("backend.live_review.review_event", review)

    async def scenario() -> None:
        blocked = [event async for event in iter_card_review("U_UNIT", "risk", article.id, "Риски")]
        assert blocked == [{"type": "error", "message": "Такой карточки нет."}]
        events = [
            event
            async for event in iter_card_review("U_UNIT", "risk", article.id, "Риски", manual=True)
        ]
        final = events[-1]
        assert final is not None and final["type"] == "ready"
        projected = final["insight"]
        assert isinstance(projected, dict) and projected["id"] == ready.id
        assert calls == [("U_UNIT", "risk", article.id, True)]

    asyncio.run(scenario())


@pytest.mark.parametrize("outcome", ["not_relevant", "insufficient_data"])
def test_manual_saved_abstention_is_reused_outside_recommendations(
    monkeypatch: pytest.MonkeyPatch,
    outcome: str,
) -> None:
    monkeypatch.setattr("backend.live_review.get_insight", lambda *_: None)
    monkeypatch.setattr("backend.live_review.insight_for", lambda *_: None)
    monkeypatch.setattr("backend.live_review.published_insights", lambda *_: [])
    monkeypatch.setattr("backend.live_review.saved_semantic_outcome", lambda *_: outcome)
    assert analysis_status("U_UNIT", "risk", "news:manual", "Риски") == outcome


def test_manual_route_requires_company_and_profile_direction(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = "/api/insights/news:manual/live?directionId=finance&manual=true"
    response = client.get(path)
    assert response.status_code == 401
    assert response.json()["error"] == "Создайте профиль и выберите компанию для разбора."
    monkeypatch.setattr("backend.app.profile_company", lambda *_: ("U_UNIT", "risk"))
    response = client.get(path)
    assert response.status_code == 403
    assert response.json()["error"] == "Направление разбора не совпадает с профилем."
    monkeypatch.setattr("backend.app.profile_company", lambda *_: ("U_UNIT", "finance"))
    monkeypatch.setattr("backend.app.catalog_item", lambda *_: None)
    response = client.get(path)
    assert response.status_code == 404
    assert response.json()["error"] == "Такой публичной статьи нет."


def test_manual_route_passes_current_scope_to_stream(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = []
    monkeypatch.setattr("backend.app.profile_company", lambda *_: ("U_UNIT", "finance"))
    monkeypatch.setattr("backend.app.catalog_item", lambda *_: object())

    async def stream(
        company_id: str, role: str, source_id: str, direction: str, *, manual: bool = False
    ) -> AsyncIterator[dict[str, object]]:
        calls.append((company_id, role, source_id, manual))
        yield {"type": "unavailable", "status": "not_relevant"}

    monkeypatch.setattr("backend.app.iter_card_review", stream)
    response = client.get("/api/insights/news:manual/live?directionId=finance&manual=true")
    assert response.status_code == 200
    assert '"status": "not_relevant"' in response.text
    assert calls == [("U_UNIT", "finance", "news:manual", True)]
    response = client.get("/api/insights/private-run-id/live?directionId=finance&manual=true")
    assert response.status_code == 404
    assert len(calls) == 1


def test_manual_launch_from_shared_link_uses_recipient_direction(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    profile = client.post("/api/profile", json={"name": "Получатель", "directionId": "risk"})
    assert profile.status_code == 200
    monkeypatch.setattr("backend.app.profile_company", lambda *_: ("U_RECIPIENT", "risk"))
    monkeypatch.setattr("backend.app.catalog_item", lambda *_: object())
    calls = []

    async def stream(
        company: str | None, role: str, source_id: str, direction: str, *, manual: bool = False
    ) -> AsyncIterator[dict[str, object]]:
        calls.append((company, role, source_id, direction, manual))
        yield {"type": "unavailable", "status": "not_relevant"}

    monkeypatch.setattr("backend.app.iter_card_review", stream)
    response = client.get(
        "/api/insights/news:manual/live?directionId=finance&shared=true&manual=true"
    )
    assert response.status_code == 200
    assert '"status": "not_relevant"' in response.text
    assert calls == [("U_RECIPIENT", "risk", "news:manual", "Риски", True)]


def test_manual_and_shared_launch_share_an_active_review(monkeypatch: pytest.MonkeyPatch) -> None:
    from backend.live_review import LiveBuffer, _start_review

    monkeypatch.setattr("backend.live_review._runs", {})

    async def scenario() -> None:
        gate = asyncio.Event()
        calls = []

        async def produce(
            key: str, buffer: LiveBuffer, *_args: object, shared: bool = False, manual: bool = False
        ) -> None:
            calls.append((key, shared, manual))
            await gate.wait()
            await buffer.add({"type": "unavailable", "status": "not_relevant"})

        monkeypatch.setattr("backend.live_review._produce", produce)
        manual, shared = await asyncio.gather(
            _start_review("U_RECIPIENT", "risk", "news:manual", "Факт.", manual=True),
            _start_review("U_RECIPIENT", "risk", "news:manual", "Факт.", shared=True),
        )
        assert manual is shared
        gate.set()
        events = [event async for event in manual.follow()]
        assert len(calls) == 1
        assert calls[0] == ("U_RECIPIENT:risk:news:manual", False, True)
        assert events[-1] == {"type": "unavailable", "status": "not_relevant"}

    asyncio.run(scenario())
