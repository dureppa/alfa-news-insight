"""Необработанная рекомендация не выдаёт причину отсутствия анализа за известный факт."""

import pytest

from backend.feed import insight_from_event
from recommendations.tests.conftest import stored


def test_unreviewed_event_does_not_claim_agent_is_disconnected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("backend.feed.publication_name", lambda _event_id: "Банк России")
    insight = insight_from_event(stored())
    impact = next(section for section in insight.sections if section.id == "impact")
    assert impact.body is not None
    assert "проверенный анализ влияния пока недоступен" in impact.body
    assert "Это не позиция банка" in impact.body
    assert "не подключён" not in impact.body
