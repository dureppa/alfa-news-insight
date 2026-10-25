"""Лента подставляет сохранённый разбор вместо короткой карточки рекомендации."""

from datetime import UTC, datetime
from typing import Literal

from agent.contracts import AudienceRole
from agent.run_records import RunSnapshot
from backend.agent_insights import PublishedInsight, merge_feed, project_snapshot
from backend.models import Insight, InsightPage
from backend.stubs import _stub
from recommendations.models import SourceRecord

pytest_plugins = ["agent.tests.conftest", "agent.tests.test_storage"]


def _card(card_id: str) -> Insight:
    return _stub(
        card_id,
        "Ставка",
        "2026-01-01",
        card_id,
        "Кратко",
        "Факт",
        "Почему",
        "Влияние",
        None,
        "Ограничение",
    )


def _source(source_id: str, kind: Literal["news", "company_csv"]) -> SourceRecord:
    return SourceRecord(
        source_id=source_id,
        kind=kind,
        title="Синтетический источник",
        text="Текст источника для проверки проекции.",
        url="https://example.com/news" if kind == "news" else None,
        published_at=datetime(2026, 10, 21, tzinfo=UTC),
    )


def _with_role(snapshot: RunSnapshot, role: AudienceRole) -> RunSnapshot:
    context = snapshot.input_context.model_copy(update={"audience_role": role})
    return snapshot.model_copy(
        update={
            "input_context": context,
            "result": snapshot.result.model_copy(update={"context": context}),
        }
    )


def test_merge_replaces_only_the_event_that_has_a_saved_run() -> None:
    recommended = [_card("event-1"), _card("event-2")]
    published = PublishedInsight(event_id="event-1", insight=_card("run-1"), sources=())
    assert [item.id for item in merge_feed(recommended, [published])] == ["run-1", "event-2"]


def test_merge_shows_saved_runs_when_recommendations_are_empty() -> None:
    published = PublishedInsight(event_id="event-1", insight=_card("run-1"), sources=())
    assert [item.id for item in merge_feed([], [published])] == ["run-1"]


def test_saved_run_becomes_an_insight_for_the_same_role(snapshot: RunSnapshot) -> None:
    saved = _with_role(snapshot, "finance")

    def read_source(source_id: str) -> SourceRecord:
        kind: Literal["news", "company_csv"] = (
            "news" if source_id == "unit-test-event" else "company_csv"
        )
        return _source(source_id, kind)

    published = project_snapshot(saved, "finance", read_source)
    assert published is not None
    assert published.event_id == "test-event"
    assert published.insight.id == str(saved.run_id)
    assert published.sources


def test_saved_run_is_skipped_without_source_metadata(snapshot: RunSnapshot, caplog) -> None:
    saved = _with_role(snapshot, "finance")

    def read_source(source_id: str) -> SourceRecord:
        raise KeyError(source_id)

    assert project_snapshot(saved, "finance", read_source) is None
    assert "agent_insight_projection_failed" in caplog.text
    assert str(saved.run_id) in caplog.text
    assert "error=KeyError" in caplog.text


def test_saved_run_for_another_role_is_not_shown(snapshot: RunSnapshot) -> None:
    saved = _with_role(snapshot, "risk")
    assert project_snapshot(saved, "finance", lambda source_id: _source(source_id, "news")) is None


def test_event_link_resolves_to_ready_analysis_and_sources(client, monkeypatch, snapshot):
    saved = _with_role(snapshot, "finance")
    company = saved.input_context.company.company_id
    event_id = saved.input_context.event.event_id
    raw = _card(event_id)

    def read_source(source_id):
        return _source(source_id, "news" if source_id == "unit-test-event" else "company_csv")

    def recommendations(company_id, direction_id, cursor=""):
        items = (raw,) if company_id == company and direction_id == "finance" else ()
        return InsightPage(items=items)

    def snapshots(company_id):
        return [saved] if company_id == company else []

    def no_model(*_args, **_kwargs):
        raise AssertionError("Reading a saved analysis must not invoke the model")

    monkeypatch.setattr("backend.app.profile_company", lambda request: (company, "finance"))
    monkeypatch.setattr("backend.app.database_url", lambda: "configured")
    monkeypatch.setattr("backend.agent_insights.recommendation_page", recommendations)
    monkeypatch.setattr("backend.agent_insights.database_url", lambda: "configured")
    monkeypatch.setattr(
        "backend.agent_insights.recommendation_item",
        lambda company_id, role, key: raw
        if company_id == company and role == "finance" and key == event_id
        else None,
    )
    monkeypatch.setattr("backend.agent_insights._snapshots", snapshots)
    monkeypatch.setattr("backend.agent_insights._reader", lambda: read_source)
    monkeypatch.setattr("agent.gateway.LangChainGatewayModel.__init__", no_model)

    projected = project_snapshot(saved, "finance", read_source)
    assert projected is not None
    run_id = projected.insight.id
    expected_impact = next(s.body for s in projected.insight.sections if s.id == "impact")
    assert expected_impact

    feed = client.get("/api/insights", params={"directionId": "finance"})
    assert feed.status_code == 200
    assert feed.json()["cards"][0]["id"] == run_id
    for key in (event_id, run_id):
        # The old event URL must refresh to the same saved analysis as the new card.
        for _ in range(2):
            response = client.get(f"/api/insights/{key}", params={"directionId": "finance"})
            assert response.status_code == 200
            assert response.json()["id"] == run_id
            event_evidence = next(
                s["evidence"] for s in response.json()["sections"] if s["id"] == "whatHappened"
            )
            assert event_evidence["originalUrl"] == "https://example.com/news"
            assert event_evidence["sourceName"] == "example.com"
            assert event_evidence["quote"]
            assert (
                next(s["body"] for s in response.json()["sections"] if s["id"] == "impact")
                == expected_impact
            )
    for source in projected.sources:
        response = client.get(f"/api/sources/{source.id}")
        assert response.status_code == 200
        assert response.json()["excerpt"] == source.excerpt
        assert response.json().get("originalUrl") == source.original_url

    # An analysis remains accessible by its own ID after it leaves the top recommendations.
    monkeypatch.setattr("backend.agent_insights.recommendation_item", lambda *args: None)
    response = client.get(f"/api/insights/{run_id}", params={"directionId": "finance"})
    assert response.status_code == 200 and response.json()["id"] == run_id

    assert client.get(f"/api/insights/{run_id}", params={"directionId": "risk"}).status_code == 404
    monkeypatch.setattr("backend.app.profile_company", lambda request: ("other-company", "finance"))
    assert (
        client.get(f"/api/insights/{run_id}", params={"directionId": "finance"}).status_code == 404
    )
    assert client.get(f"/api/sources/{projected.sources[0].id}").status_code == 404


def test_event_link_keeps_recommendation_when_no_ready_analysis(client, monkeypatch):
    raw = _card("unreviewed-event")
    monkeypatch.setattr("backend.app.profile_company", lambda request: ("test-company", "finance"))
    monkeypatch.setattr("backend.agent_insights.published_insights", lambda *args: [])
    monkeypatch.setattr("backend.agent_insights.recommendation_item", lambda *args: raw)
    response = client.get("/api/insights/unreviewed-event", params={"directionId": "finance"})
    assert response.status_code == 200 and response.json()["id"] == raw.id
