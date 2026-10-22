import asyncio
from datetime import timedelta
from pathlib import Path

import httpx2
import pytest

from recommendations.benchmark import Benchmark, collect_benchmark, evaluate_benchmark, match_corpus
from recommendations.evaluation import EvaluationCase, evaluate
from recommendations.extraction import PROMPT_VERSION, update_articles
from recommendations.models import Article, ExtractedBatch
from recommendations.news import NewsCollector, parse_article
from recommendations.service import RecommendationService
from recommendations.settings import extraction_model, gateway_settings
from recommendations.tests.conftest import NOW, MemoryRepository, company, extracted, stored
from recommendations.tests.test_extraction import Extractor


def control(item: Article) -> Benchmark:
    return Benchmark.model_validate(
        {
            "version": "unit",
            "company_snapshot": "a" * 64,
            "annotated_at": NOW,
            "annotation_note": "Controlled unit judgments, not real company data",
            "as_of": NOW,
            "articles": [
                {
                    "key": "rate",
                    "url": item.source.url,
                    "title": item.source.title,
                    "content_sha256": item.content_sha256,
                    "published_at": item.source.published_at,
                    "note": "Loan and deposit relevance",
                    "expected_events": [
                        {
                            "topic": "interest_rate",
                            "status": "occurred",
                            "scope": "general",
                            "coverage": "market",
                            "anchor": "ключевую ставку",
                        }
                    ],
                }
            ],
            "cases": [
                {
                    "company_id": "U_UNIT",
                    "article_key": "rate",
                    "relevant": True,
                    "reason": "Credit product",
                },
                {
                    "company_id": "U_NEG",
                    "article_key": "rate",
                    "relevant": False,
                    "reason": "No known product",
                },
            ],
        }
    )


def profiles() -> MemoryRepository:
    repo = MemoryRepository()
    for record in (company(), company("U_NEG", CL_PRODUCT_LOA_MARK="0.0")):
        repo.companies[record.company_id] = record
    return repo


def save(repo: MemoryRepository, item: Article, batch: ExtractedBatch) -> None:
    extractor = Extractor(batch)
    extractor.prompt_version = PROMPT_VERSION
    asyncio.run(update_articles(repo, extractor, (item,)))


def test_no_extraction_and_empty_extraction_cannot_pass_positive_judgments() -> None:
    item, _ = extracted()
    repo = profiles()
    benchmark = control(item)
    missing = evaluate_benchmark(repo, benchmark, (item,), "unit-model")
    assert missing.positive_pairs == 1 and missing.positive_found == 0
    assert missing.extraction[0].state == "pending"
    # The baseline sees the raw article even when the extractor discovers no events.
    assert missing.chronological_relevant_at_5 == 1
    save(repo, item, ExtractedBatch())
    empty = evaluate_benchmark(repo, benchmark, (item,), "unit-model")
    assert empty.extraction[0].state == "completed"
    assert empty.extraction[0].expected == 1 and empty.extraction[0].matched == 0
    assert empty.positive_found == 0 and empty.irrelevant_returned == 0


def test_benchmark_evaluates_semantics_and_pairs_without_model_event_ids() -> None:
    item, batch = extracted()
    repo = profiles()
    save(repo, item, batch)
    result = evaluate_benchmark(repo, control(item), (item,), "unit-model", "finance")
    assert result.distinct_company_article_pairs == 2
    assert result.positive_found == result.positive_pairs == 1
    assert result.irrelevant_returned == result.unjudged_at_5 == 0
    assert result.extraction[0].matched == 1
    wrong = batch.events[0].model_copy(update={"status": "forecast"})
    save(repo, item, ExtractedBatch(events=(wrong,)))  # completed cache is intentionally reused
    extractor = Extractor(ExtractedBatch(events=(wrong,)))
    extractor.prompt_version = PROMPT_VERSION
    repo.extractions.clear()
    asyncio.run(update_articles(repo, extractor, (item,)))
    result = evaluate_benchmark(repo, control(item), (item,), "unit-model")
    assert result.extraction[0].matched == 0 and result.extraction[0].unexpected == 1


def test_benchmark_rejects_changed_sources_profiles_and_invalid_splits() -> None:
    item, batch = extracted()
    repo = profiles()
    with pytest.raises(ValueError, match="content hash"):
        match_corpus(control(item), (item.model_copy(update={"content_sha256": "wrong"}),))
    with pytest.raises(ValueError, match="Empty benchmark split"):
        evaluate_benchmark(repo, control(item), (item,), "unit-model", split="development")
    wrong_snapshot = control(item).model_copy(update={"company_snapshot": "b" * 64})
    save(repo, item, batch)
    with pytest.raises(ValueError, match="snapshot"):
        evaluate_benchmark(repo, wrong_snapshot, (item,), "unit-model")


def test_committed_manifest_has_fifty_unique_real_pairs_and_disjoint_splits() -> None:
    benchmark = Benchmark.model_validate_json(
        Path("recommendations/benchmarks/mvp-20261022.json").read_text()
    )
    assert len(benchmark.articles) == 10 and len(benchmark.cases) == 50
    assert sum(case.relevant for case in benchmark.cases) > 0
    assert {article.split for article in benchmark.articles} == {"development", "holdout"}
    assert all(article.url.startswith("https://") for article in benchmark.articles)


def test_chronological_event_baseline_does_not_use_personalized_candidates() -> None:
    repo = profiles()
    rate = stored().model_copy(update={"published_at": NOW - timedelta(days=1)})
    unrelated = stored("irrelevant")
    for i in range(5):
        event = unrelated.model_copy(update={"event_id": f"unrelated:{i}"})
        repo.events[(event.event_id, str(i))] = event
    repo.events[(rate.event_id, "rate")] = rate
    result = evaluate(
        RecommendationService(repo),
        (
            EvaluationCase(
                company_id="U_UNIT",
                relevant_event_ids=(rate.event_id,),
            ),
        ),
        NOW,
    )
    assert result.expected_found == 1
    assert result.chronological_relevant_at_5 == 0


def test_extraction_model_is_validated_without_key_and_independent_from_agent() -> None:
    assert (
        extraction_model({"ALFA_LLM_MODEL": "deepseek/deepseek-v4.1-flash"})
        == "google/gemma-4-26b-a4b-it"
    )
    settings = gateway_settings(
        {"ALFA_LLM_API_KEY": "sk-unit-only", "ALFA_LLM_MODEL": "deepseek/deepseek-v4.1-flash"}
    )
    assert settings.model == "google/gemma-4-26b-a4b-it"
    with pytest.raises(ValueError):
        extraction_model({"RECOMMENDATIONS_LLM_MODEL": "unknown"})


@pytest.mark.parametrize("changed", [False, True])
def test_collect_benchmark_accepts_only_the_annotated_source_version(changed: bool) -> None:
    html = "<h1>Ставка</h1><article>Банк сохранил ключевую ставку 14%.</article>"
    item = parse_article(html, "https://www.cbr.ru/press/unit", NOW, NOW)

    async def scenario() -> None:
        def handler(request: httpx2.Request) -> httpx2.Response:
            assert str(request.url) == item.source.url
            return httpx2.Response(200, text=html.replace("14%", "15%") if changed else html)

        async with httpx2.AsyncClient(transport=httpx2.MockTransport(handler)) as client:
            articles, errors = await collect_benchmark(NewsCollector(client), control(item), NOW)
        if changed:
            assert not articles and errors == ("rate:content_changed",)
        else:
            assert articles == (item,) and not errors

    asyncio.run(scenario())
