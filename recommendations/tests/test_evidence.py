import asyncio

import pytest
from pydantic import ValidationError

from recommendations.evidence import (
    EvidenceError,
    MentionReference,
    ReferencedBatch,
    ReferencedEvent,
    fragment_text,
    resolve_references,
)
from recommendations.extraction import materialize, update_articles, validate_batch
from recommendations.models import ExtractedBatch
from recommendations.service import RecommendationService
from recommendations.tests.conftest import NOW, MemoryRepository, article, company, extracted
from recommendations.tests.test_extraction import Extractor


def reference(**changes: object) -> ReferencedEvent:
    return ReferencedEvent.model_validate(
        {
            "topic": "interest_rate",
            "kind": "policy_rate",
            "status": "forecast",
            "scope": "general",
            "coverage": "market",
            "subject": {"value": "ЦБ", "fragment": 1},
            "facts": [1],
            "status_fragment": 1,
            "coverage_fragment": 1,
            "rate_fragment": 1,
            **changes,
        }
    )


def test_fragments_preserve_exact_source_spans_footnotes_and_nbsp() -> None:
    text = "  Вклады физических\u00a0лиц:\n1\nI\u00a0декада – 13,06%.\n" + "Слово " * 100
    fragments = fragment_text(text, max_chars=100)
    assert all(fragment.text == text[fragment.start : fragment.end] for fragment in fragments)
    assert all(len(fragment.text) <= 100 for fragment in fragments)
    assert [fragment.text for fragment in fragments[:3]] == [
        "Вклады физических\u00a0лиц:",
        "1",
        "I\u00a0декада – 13,06%.",
    ]
    assert "".join(fragment.text for fragment in fragments).replace(" ", "") == text.replace(
        " ", ""
    ).replace("\n", "")


def test_references_supply_exact_quotes_without_model_copying_them() -> None:
    item = article("ЦБ, по прогнозу аналитика, сохранит ключевую\u00a0ставку 14%.")
    batch = resolve_references(
        ReferencedBatch(events=(reference(),)), fragment_text(item.source.text)
    )
    event = validate_batch(batch, item).events[0]
    assert event.facts == (item.source.text,)
    assert event.status_quote == item.source.text
    assert event.rate_kind == "policy"
    assert event.channels == ("financing", "liquidity")
    assert event.status == "forecast" and event.occurred_at is None


def test_unknown_reference_and_inconsistent_topic_are_rejected() -> None:
    fragments = fragment_text("ЦБ сохранит ключевую ставку.")
    with pytest.raises(EvidenceError, match="unknown_fragment"):
        resolve_references(ReferencedBatch(events=(reference(facts=[99]),)), fragments)
    with pytest.raises(EvidenceError, match="topic_kind"):
        resolve_references(ReferencedBatch(events=(reference(topic="fx"),)), fragments)


def test_empty_response_must_explain_absence_of_events() -> None:
    with pytest.raises(ValidationError):
        ReferencedBatch(events=())
    assert ReferencedBatch(events=(), empty_reason="out_of_scope").events == ()
    with pytest.raises(ValidationError):
        ReferencedBatch(events=(reference(),), empty_reason="out_of_scope")
    with pytest.raises(ValidationError):
        MentionReference(value="ЦБ", fragment=True)


def test_policy_kind_cannot_be_assigned_to_a_deposit_quote() -> None:
    item = article("ЦБ опубликовал прогноз ставок по вкладам.")
    batch = resolve_references(
        ReferencedBatch(events=(reference(),)), fragment_text(item.source.text)
    )
    with pytest.raises(EvidenceError, match="rate_kind_evidence"):
        validate_batch(batch, item)


def test_rate_evidence_can_use_selected_scope_when_a_footnote_separates_numbers() -> None:
    item = article("Вклады физических\u00a0лиц:\n1\nI декада – 13,06%.")
    event = reference(
        kind="deposit_rate",
        status="occurred",
        scope="retail",
        subject={"value": "Вклады", "fragment": 1},
        facts=[3],
        scope_fragment=1,
        rate_fragment=3,
        status_fragment=3,
    )
    batch = resolve_references(ReferencedBatch(events=(event,)), fragment_text(item.source.text))
    validated = validate_batch(batch, item).events[0]
    assert validated.channels == ("liquidity",)
    assert validated.rate_kind_quote == "Вклады физических\u00a0лиц:"


@pytest.mark.parametrize(
    ("kind", "text", "channels"),
    [
        ("loan_rate", "ЦБ прогнозирует снижение кредитных ставок.", ("financing",)),
        ("deposit_rate", "ЦБ прогнозирует снижение депозитных ставок.", ("liquidity",)),
    ],
)
def test_product_rate_kinds_do_not_acquire_unrelated_channels(
    kind: str,
    text: str,
    channels: tuple[str, ...],
) -> None:
    item = article(text)
    batch = resolve_references(ReferencedBatch(events=(reference(kind=kind),)), fragment_text(text))
    assert validate_batch(batch, item).events[0].channels == channels


def test_policy_forecast_reaches_both_credit_and_deposit_profiles() -> None:
    item = article("ЦБ, по прогнозу аналитика, сохранит ключевую ставку 14%.")
    batch = validate_batch(
        resolve_references(ReferencedBatch(events=(reference(),)), fragment_text(item.source.text)),
        item,
    )
    repo = MemoryRepository()
    for record in (
        company("credit"),
        company("deposit", CL_PRODUCT_LOA_MARK="0.0", CL_PRODUCT_DEP_MARK="1.0"),
    ):
        repo.companies[record.company_id] = record
    repo.publish_events(item, "unit", materialize(item, batch))
    service = RecommendationService(repo)
    for company_id, rule in (("credit", "rate.loan"), ("deposit", "rate.deposit")):
        result = service.recommend_events(company_id, "finance", as_of=NOW)
        assert len(result.events) == 1
        assert any(reason.rule_id.endswith(rule) for reason in result.events[0].company_reasons)


@pytest.mark.parametrize("coverage", ["named_entities", "unknown"])
def test_named_or_unknown_measure_cannot_be_promoted_by_country_or_role(coverage: str) -> None:
    item, batch = extracted("risk")
    event = batch.events[0].model_copy(update={"coverage": coverage})
    repo = MemoryRepository()
    record = company()
    repo.companies[record.company_id] = record
    repo.publish_events(item, "unit", materialize(item, ExtractedBatch(events=(event,))))
    service = RecommendationService(repo)
    for role in ("management", "finance", "risk", None):
        assert not service.recommend_events(record.company_id, role, as_of=NOW).events


def test_legacy_event_loads_but_unknown_coverage_does_not_establish_relevance() -> None:
    _, batch = extracted()
    payload = batch.events[0].model_dump(
        exclude={"coverage", "coverage_quote", "rate_kind", "rate_kind_quote"}
    )
    from recommendations.models import ExtractedEvent

    assert ExtractedEvent.model_validate(payload).coverage == "unknown"


def test_call_cap_persists_articles_and_a_second_run_only_extracts_pending() -> None:
    item, batch = extracted()
    second = article(item.source.text + " Дополнение.")
    repo = MemoryRepository()
    extractor = Extractor(batch)
    first = asyncio.run(update_articles(repo, extractor, (item, second), max_calls=1))
    assert first.llm_calls == first.extracted == first.pending == 1
    assert first.events_extracted == 1 and len(repo.articles) == 2
    repeated = asyncio.run(update_articles(repo, extractor, (item, second), max_calls=1))
    assert repeated.llm_calls == repeated.reused == repeated.extracted == 1
    assert repeated.pending == 0 and extractor.calls == 2


def test_empty_extraction_is_reported_separately_from_discovered_events() -> None:
    item, _ = extracted()
    result = asyncio.run(update_articles(MemoryRepository(), Extractor(ExtractedBatch()), (item,)))
    assert result.extracted == result.empty_articles == 1
    assert result.events_extracted == 0


def test_model_experiment_does_not_replace_active_events_and_can_be_published_from_cache() -> None:
    item, batch = extracted()
    repo = MemoryRepository()
    extractor = Extractor(batch)
    first = asyncio.run(update_articles(repo, extractor, (item,), publish=False))
    assert first.extracted == 1 and repo.extractions and not repo.events
    second = asyncio.run(update_articles(repo, extractor, (item,), max_calls=0))
    assert second.reused == 1 and second.llm_calls == 0
    assert repo.events and extractor.calls == 1


def test_invalid_secondary_event_does_not_hide_valid_primary_and_is_not_silently_accepted() -> None:
    item, batch = extracted()
    wrong = batch.events[0].model_copy(
        update={
            "subject": batch.events[0].subject.model_copy(update={"value": "Неизвестный участник"})
        }
    )
    repo = MemoryRepository()
    extractor = Extractor(ExtractedBatch(events=(batch.events[0], wrong)))
    report = asyncio.run(update_articles(repo, extractor, (item,)))
    assert report.extracted == report.events_extracted == 1
    assert report.partial_articles == report.rejected_events == 1
    assert report.errors == ("event:2:subject_not_in_evidence",)
    assert len(repo.events) == 1
    cached = next(iter(repo.extractions.values()))
    assert cached.raw_batch is not None and len(cached.raw_batch.events) == 2
    assert cached.batch is not None and len(cached.batch.events) == 1
    repeated = asyncio.run(update_articles(repo, extractor, (item,)))
    assert repeated.reused == repeated.partial_articles == 1
    assert repeated.llm_calls == 0 and extractor.calls == 1


def test_historical_partial_date_is_not_published_as_a_fresh_event() -> None:
    item = article("Банк России 11 сентября сохранил ключевую ставку 14%.")
    event = reference(
        status="occurred", subject={"value": "Банк России", "fragment": 1}, date_fragment=1
    )
    batch = resolve_references(ReferencedBatch(events=(event,)), fragment_text(item.source.text))
    with pytest.raises(EvidenceError, match="partial_occurrence_date"):
        validate_batch(batch, item)


def test_license_deadline_is_not_mistaken_for_date_of_occurrence() -> None:
    item = article("OFAC продлило лицензию компании до 21 ноября.")
    event = reference(
        topic="trade_restriction",
        kind="trade_measure",
        status="occurred",
        coverage="named_entities",
        subject={"value": "OFAC", "fragment": 1},
        rate_fragment=None,
        date_fragment=1,
    )
    batch = resolve_references(ReferencedBatch(events=(event,)), fragment_text(item.source.text))
    accepted = validate_batch(batch, item).events[0]
    assert accepted.occurred_at is None and accepted.date_quote is None
    assert accepted.facts == (item.source.text,)


def test_failed_structured_response_can_be_revalidated_without_new_call() -> None:
    item, batch = extracted()
    wrong = batch.events[0].model_copy(
        update={"subject": batch.events[0].subject.model_copy(update={"value": "Unknown"})}
    )
    repo = MemoryRepository()
    extractor = Extractor(ExtractedBatch(events=(wrong,)))
    first = asyncio.run(update_articles(repo, extractor, (item,)))
    assert first.failed == first.rejected_events == 1
    assert next(iter(repo.extractions.values())).raw_batch is not None
    second = asyncio.run(
        update_articles(repo, extractor, (item,), revalidate_failed=True, max_calls=0)
    )
    assert second.failed == 1 and second.llm_calls == 0 and extractor.calls == 1
