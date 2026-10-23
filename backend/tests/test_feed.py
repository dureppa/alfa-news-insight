"""Необработанная рекомендация не выдаёт причину отсутствия анализа за известный факт."""

from backend.feed import insight_from_event
from recommendations.tests.conftest import extracted, stored


def test_unreviewed_event_does_not_claim_agent_is_disconnected() -> None:
    article, _ = extracted()
    insight = insight_from_event(stored(), source=article.source)
    impact = next(section for section in insight.sections if section.id == "impact")
    assert impact.body is not None
    assert "проверенный анализ влияния пока недоступен" in impact.body
    assert "Это не позиция банка" in impact.body
    assert "не подключён" not in impact.body


def test_headline_is_the_full_article_title_not_the_first_quote() -> None:
    article, _ = extracted()
    title = "Результаты мониторинга максимальных процентных ставок кредитных организаций"
    source = article.source.model_copy(update={"title": title})
    insight = insight_from_event(stored(), source=source)
    fields = {field.id: field.value for field in insight.fields}
    assert fields["title"] == title
    assert fields["sourceName"] == "Банк России"
    assert fields["title"] != stored().context.facts[0].text
    assert next(s for s in insight.sections if s.id == "whatHappened").body == " ".join(
        f.text for f in stored().context.facts
    )


def test_unrelated_source_cannot_supply_the_headline() -> None:
    import pytest

    article, _ = extracted()
    source = article.source.model_copy(update={"source_id": "unrelated"})
    with pytest.raises(ValueError, match="does not belong"):
        insight_from_event(stored(), source=source)
