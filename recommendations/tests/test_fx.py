"""Regression for commodity prices misclassified as FX, including old cached events."""

import asyncio
import json

import pytest

from recommendations.benchmark import evaluate_benchmark
from recommendations.evidence import (
    EVIDENCE_VERSION,
    EvidenceError,
    MentionReference,
    ReferencedBatch,
    fragment_text,
    resolve_references,
)
from recommendations.extraction import PROMPT_VERSION, materialize, update_articles, validate_batch
from recommendations.models import ExtractedBatch, ExtractionRecord
from recommendations.news import digest
from recommendations.semantic import SemanticSearch
from recommendations.semantic_evaluation import evaluate_semantic
from recommendations.service import RecommendationService
from recommendations.tests.conftest import NOW, MemoryRepository, article, company, extracted
from recommendations.tests.test_benchmark import control, profiles
from recommendations.tests.test_evidence import reference
from recommendations.tests.test_extraction import Extractor
from recommendations.tests.test_semantic import MemoryCache, TestEncoder


def fx_batch(subject: str, text: str, *, forecast: bool = False) -> ExtractedBatch:
    event = reference(
        topic="fx",
        kind="fx_move",
        subject=MentionReference(value=subject, fragment=1),
        status="forecast" if forecast else "occurred",
        rate_fragment=None,
    )
    return resolve_references(ReferencedBatch(events=(event,)), fragment_text(text))


@pytest.mark.parametrize(
    ("subject", "text"),
    [
        ("Brent", "Фьючерсы Brent подорожали на 2,87%, до $111,94 за баррель."),
        ("WTI", "Нефть WTI подорожала на 2,29%, до $99,37 за баррель."),
        ("золото", "На торгах золото выросло в цене до 4000 долларов за унцию."),
        ("Акции", "Акции компании выросли на 3%, до 100 долларов."),
        ("рублей", "Выручка компании составила 2 млрд рублей."),
        ("долларах", "Стоимость нефти в долларах составила 100 за баррель."),
    ],
)
def test_asset_price_or_currency_denomination_is_not_an_exchange_rate(
    subject: str, text: str
) -> None:
    with pytest.raises(EvidenceError, match="fx_evidence_mismatch"):
        validate_batch(fx_batch(subject, text), article(text))


@pytest.mark.parametrize(
    ("subject", "text", "forecast"),
    [
        ("Рубль", "Рубль укрепился к мировым валютам на фоне высоких цен на нефть.", False),
        ("Китайский юань", "Китайский юань умеренно снизился на Московской бирже.", False),
        ("юаня", "Стоимость юаня составила 12,2255 рубля.", False),
        ("USD/RUB", "USD/RUB — 90,15.", False),
        ("рубля", "По прогнозу аналитиков, курс рубля может снизиться к доллару.", True),
    ],
)
def test_currency_moves_rates_and_forecasts_keep_exact_evidence(
    subject: str, text: str, forecast: bool
) -> None:
    result = validate_batch(fx_batch(subject, text, forecast=forecast), article(text))
    assert result.events[0].facts == (text,)
    assert result.events[0].status == ("forecast" if forecast else "occurred")


def test_unrelated_currency_paragraph_cannot_validate_a_commodity_event() -> None:
    quote = "Фьючерсы Brent подорожали до $111,94 за баррель."
    item = article(quote + "\nРубль укрепился к доллару.")
    with pytest.raises(EvidenceError, match="fx_evidence_mismatch"):
        validate_batch(fx_batch("Brent", quote), item)


def test_old_materialized_commodity_event_is_excluded_for_every_role_and_context() -> None:
    text = "Фьючерсы Brent подорожали до $111,94 за баррель."
    item = article(text)
    repo = MemoryRepository()
    record = company()
    repo.companies[record.company_id] = record
    # Simulate the previously accepted event, bypassing today's extraction validator.
    events = materialize(item, fx_batch("Brent", text))
    repo.publish_events(item, "legacy", events)
    service = RecommendationService(repo)
    for role in ("finance", "management", "risk", None):
        assert not service.recommend_events(record.company_id, role, as_of=NOW).events
        with pytest.raises(ValueError, match="not relevant"):
            service.build_agent_context(record.company_id, events[0].event_id, role, as_of=NOW)


@pytest.mark.parametrize("keep_primary", [False, True])
def test_old_extraction_is_revalidated_without_llm_and_bad_active_events_are_removed(
    keep_primary: bool,
) -> None:
    primary_article, primary = extracted()
    quote = "Фьючерсы Brent подорожали до $111,94 за баррель."
    item = article(primary_article.source.text + "\n" + quote)
    bad = fx_batch("Brent", quote)
    raw = ExtractedBatch(events=(*primary.events, *bad.events) if keep_primary else bad.events)
    repo = MemoryRepository()
    extractor = Extractor(raw)
    key = digest(json.dumps((item.content_sha256, extractor.model, extractor.prompt_version)))
    repo.save_extraction(
        key,
        ExtractionRecord(
            state="completed",
            model=extractor.model,
            prompt_version=extractor.prompt_version,
            batch=raw,
            raw_batch=raw,
        ),
    )
    repo.publish_events(item, key, materialize(item, raw))
    report = asyncio.run(update_articles(repo, extractor, (item,), max_calls=0))
    assert report.llm_calls == extractor.calls == 0
    assert report.rejected_events == 1
    assert len(repo.events) == int(keep_primary)
    saved = repo.extractions[key]
    assert saved.raw_batch == raw
    assert saved.state == ("completed" if keep_primary else "failed")
    assert saved.rejected_event_codes[-1].endswith("fx_evidence_mismatch")


@pytest.mark.parametrize("keep_primary", [False, True])
def test_evaluations_revalidate_old_cache_without_mutating_it_or_hiding_good_events(
    keep_primary: bool,
) -> None:
    primary_article, primary = extracted()
    quote = "Фьючерсы Brent подорожали до $111,94 за баррель."
    item = article(primary_article.source.text + "\n" + quote)
    bad = fx_batch("Brent", quote)
    raw = ExtractedBatch(events=(*primary.events, *bad.events) if keep_primary else bad.events)
    repo = profiles()
    key = digest(json.dumps((item.content_sha256, "unit-model", PROMPT_VERSION)))
    record = ExtractionRecord(
        state="completed",
        model="unit-model",
        prompt_version=PROMPT_VERSION,
        batch=raw,
        raw_batch=raw,
    )
    repo.save_extraction(key, record)
    report = evaluate_semantic(
        repo,
        SemanticSearch(TestEncoder(), MemoryCache()),
        control(item),
        (item,),
        "finance",
        extraction_model="unit-model",
    )
    assert report.evidence_version == EVIDENCE_VERSION
    assert report.events_rejected == 1 and report.extractions_failed == int(not keep_primary)
    assert next(m for m in report.methods if m.method == "rules").irrelevant == 0
    benchmark = evaluate_benchmark(repo, control(item), (item,), "unit-model")
    assert benchmark.positive_found == int(keep_primary) and benchmark.irrelevant_returned == 0
    assert benchmark.extraction[0].state == ("partial" if keep_primary else "failed")
    assert benchmark.extraction[0].rejected == 1
    assert benchmark.evidence_version == EVIDENCE_VERSION
    assert repo.get_extraction(key) == record
