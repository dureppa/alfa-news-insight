"""Лента подставляет сохранённый разбор вместо короткой карточки рекомендации."""

from datetime import UTC, datetime
from typing import Literal

from agent.contracts import AudienceRole
from agent.run_records import RunSnapshot
from backend.agent_insights import PublishedInsight, merge_feed, project_snapshot
from backend.models import Insight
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


def test_saved_run_is_skipped_without_source_metadata(snapshot: RunSnapshot) -> None:
    saved = _with_role(snapshot, "finance")

    def read_source(source_id: str) -> SourceRecord:
        raise KeyError(source_id)

    assert project_snapshot(saved, "finance", read_source) is None


def test_saved_run_for_another_role_is_not_shown(snapshot: RunSnapshot) -> None:
    saved = _with_role(snapshot, "risk")
    assert project_snapshot(saved, "finance", lambda source_id: _source(source_id, "news")) is None
