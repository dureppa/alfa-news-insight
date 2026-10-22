import asyncio
from datetime import date

import pytest

from agent.ports import ModelBudgetExceededError
from recommendations.extraction import materialize, update_articles, validate_batch
from recommendations.models import Article, ExtractedBatch, ExtractedEvent
from recommendations.storage import merge_events
from recommendations.tests.conftest import MemoryRepository, article, extracted


class Extractor:
    model = "unit-model"
    prompt_version = "unit-prompt-v1"

    def __init__(self, batch: ExtractedBatch, error: Exception | None = None) -> None:
        self.batch = batch
        self.error = error
        self.calls = 0

    async def extract(self, item: Article) -> ExtractedBatch:
        self.calls += 1
        if self.error is not None:
            raise self.error
        return self.batch


def test_one_extraction_for_same_text_across_sources_and_repeated_updates() -> None:
    first, batch = extracted()
    second = article(first.source.text, "https://www.interfax.ru/business/unit")
    repo = MemoryRepository()
    extractor = Extractor(batch)
    report = asyncio.run(update_articles(repo, extractor, (first, second, first)))
    assert extractor.calls == report.extracted == 1
    assert report.reused == 2
    events = merge_events(tuple(repo.events.values()))
    assert len(events) == 1
    assert len({fact.source_id for fact in events[0].context.facts}) == 2


def test_model_or_prompt_change_invalidates_extraction_cache() -> None:
    item, batch = extracted()
    repo = MemoryRepository()
    extractor = Extractor(batch)
    asyncio.run(update_articles(repo, extractor, (item,)))
    extractor.prompt_version = "unit-prompt-v2"
    asyncio.run(update_articles(repo, extractor, (item,)))
    assert extractor.calls == 2


def test_changed_article_version_requires_new_extraction() -> None:
    item, batch = extracted()
    changed = article(item.source.text + " Дополнение.")
    repo = MemoryRepository()
    extractor = Extractor(batch)
    asyncio.run(update_articles(repo, extractor, (item, changed)))
    assert extractor.calls == 2


def test_matching_dated_decisions_merge_but_distinct_numeric_values_do_not() -> None:
    first, batch = extracted()
    second = article(first.source.text + " Подробнее.", "https://www.interfax.ru/business/unit")
    a = materialize(first, batch)[0]
    b = materialize(second, batch)[0]
    assert a.event_id == b.event_id
    changed = batch.events[0].model_dump()
    changed["key_values"] = [{"value": "15%", "quote": "15%"}]
    different = materialize(
        article(first.source.text.replace("14%", "15%")),
        ExtractedBatch(events=(ExtractedEvent.model_validate(changed),)),
    )[0]
    assert different.event_id != a.event_id


def test_unknown_dates_do_not_cause_fuzzy_merging() -> None:
    first, batch = extracted()
    undated = ExtractedBatch(
        events=(batch.events[0].model_copy(update={"occurred_at": None, "date_quote": None}),)
    )
    second = article(first.source.text + " Подробнее.")
    assert materialize(first, undated)[0].event_id != materialize(second, undated)[0].event_id


@pytest.mark.parametrize(
    "field",
    ["facts", "status_quote", "date_quote", "subject", "key_values", "sectors", "countries"],
)
def test_invented_evidence_is_rejected(field: str) -> None:
    item, batch = extracted()
    payload = batch.events[0].model_dump()
    if field == "facts":
        payload[field] = ["Несуществующая цитата"]
    elif field in {"status_quote", "date_quote"}:
        payload[field] = "Несуществующая цитата"
    elif field == "subject":
        payload[field] = {"value": "Банк", "quote": "Несуществующая цитата"}
    elif field == "sectors":
        payload[field] = [{"value": "it", "quote": "Несуществующая цитата"}]
    else:
        payload[field] = [{"value": "14%", "quote": "Несуществующая цитата"}]
    with pytest.raises(ValueError):
        validate_batch(ExtractedBatch(events=(ExtractedEvent.model_validate(payload),)), item)


def test_forecast_is_preserved_and_cannot_be_labelled_occurred() -> None:
    _, batch = extracted()
    text = "Банк прогнозирует ставку 14% 20 октября 2026."
    payload = batch.events[0].model_dump()
    payload.update(
        {
            "facts": (text,),
            "status_quote": text,
            "date_quote": text,
            "subject": {"value": "Банк", "quote": text},
            "key_values": [{"value": "14%", "quote": text}],
        }
    )
    with pytest.raises(ValueError, match="forecast"):
        validate_batch(
            ExtractedBatch(events=(ExtractedEvent.model_validate(payload),)), article(text)
        )
    payload["status"] = "forecast"
    result = validate_batch(
        ExtractedBatch(events=(ExtractedEvent.model_validate(payload),)), article(text)
    )
    assert result.events[0].status == "forecast"


def test_publication_date_cannot_be_used_as_unquoted_occurrence_date() -> None:
    item, batch = extracted()
    changed = batch.events[0].model_copy(update={"occurred_at": date(2026, 10, 22)})
    with pytest.raises(ValueError, match="date"):
        validate_batch(ExtractedBatch(events=(changed,)), item)


def test_failed_extraction_is_recorded_and_only_explicitly_retried() -> None:
    item, batch = extracted()
    repo = MemoryRepository()
    extractor = Extractor(batch, ValueError("secret provider detail"))
    first = asyncio.run(update_articles(repo, extractor, (item,)))
    second = asyncio.run(update_articles(repo, extractor, (item,)))
    assert first.failed == second.failed == 1
    assert extractor.calls == 1
    assert first.errors == ("ValueError",)
    assert not repo.events
    extractor.error = None
    recovered = asyncio.run(update_articles(repo, extractor, (item,), retry_failed=True))
    assert recovered.extracted == 1 and extractor.calls == 2


def test_budget_stops_calls_and_keeps_existing_corpus() -> None:
    item, batch = extracted()
    repo = MemoryRepository()
    good = Extractor(batch)
    asyncio.run(update_articles(repo, good, (item,)))
    failing = Extractor(batch, ModelBudgetExceededError("budget"))
    new = article(item.source.text + " new")
    report = asyncio.run(update_articles(repo, failing, (new, article("another"))))
    assert report.budget_exceeded and failing.calls == 1
    assert repo.events
