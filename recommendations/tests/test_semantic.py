"""Synthetic vectors check mechanics only; retrieval quality uses the real frozen corpus."""

import math
from datetime import timedelta

import pytest

from recommendations.models import SemanticEvidence
from recommendations.semantic import SemanticSearch, VectorRecord, company_queries, passages
from recommendations.semantic_evaluation import evaluate_semantic, score_ranking
from recommendations.service import RecommendationService, rank_events
from recommendations.tests.conftest import (
    NOW,
    MemoryRepository,
    article,
    company,
    extracted,
    stored,
)
from recommendations.tests.test_benchmark import control, profiles, save


class TestEncoder:
    __test__ = False
    model_id = "test-only-v1"
    dimension = 3

    def __init__(self) -> None:
        self.calls: list[tuple[str, ...]] = []

    def encode(self, texts: tuple[str, ...]) -> tuple[tuple[float, ...], ...]:
        self.calls.append(texts)
        return tuple((1.0, float("ставк" in text), float("ограничени" in text)) for text in texts)


class MemoryCache:
    def __init__(self) -> None:
        self.records: dict[str, VectorRecord] = {}

    def get_vectors(self, keys: tuple[str, ...]) -> tuple[VectorRecord, ...]:
        return tuple(self.records[key] for key in set(keys) if key in self.records)

    def save_vectors(self, records: tuple[VectorRecord, ...]) -> None:
        self.records.update((record.key, record) for record in records)


def evidence(score: float) -> SemanticEvidence:
    return SemanticEvidence(
        model_id="unit",
        text_version="v1",
        score=score,
        query_sha256="query",
        passage_sha256="passage",
        matched_text="Точная цитата",
    )


def test_query_uses_known_positive_flags_and_keeps_audience_separate() -> None:
    record = company(
        CL_PRODUCT_DEP_MARK="1.0",
        CL_PRODUCT_LEA_MARK="",
        REGION="Секретный регион",
        REVENUE_COMPANY="99999999",
    )
    queries = company_queries(record, "finance")
    text = "\n".join(queries)
    assert all(query.startswith("query: ") for query in queries)
    assert (
        "Строительство" in text
        and "стоимость финансирования" in text
        and "депозитам юридических лиц" in text
    )
    assert "КИТАЙ" in text
    assert "Секретный регион" not in text and "99999999" not in text
    assert "Аудитория" in text and "нет кредита" not in text
    assert all("Аудитория" not in query for query in company_queries(record, None))
    no_products = company(
        CL_PRODUCT_LOA_MARK="0.0",
        CL_PRODUCT_LEA_MARK="",
        CL_PRODUCT_DEP_MARK="0.0",
        FTS_FLAG="0.0",
        FTS_COUNTRY_NAME="",
    )
    questions = "\n".join(company_queries(no_products, "finance"))
    assert (
        "стоимость финансирования" not in questions
        and "депозитам" not in questions
        and "валютные курсы" not in questions
    )
    assert company_queries(no_products.model_copy(update={"sector": None}), "finance") == ()


def test_conflicting_fts_is_not_in_query_and_ambiguous_profile_is_rejected() -> None:
    record = company(FTS_FLAG="0.0", FTS_COUNTRY_NAME="КИТАЙ")
    assert "fts_conflict" in record.warnings
    assert "КИТАЙ" not in "\n".join(company_queries(record, "risk"))
    with pytest.raises(ValueError, match="Ambiguous"):
        company_queries(record.model_copy(update={"ambiguous": True}), "finance")


def test_passages_retain_tail_and_exact_substrings() -> None:
    text = "начало " + "длинная новость " * 160 + " конец"
    chunks = passages(text)
    assert all(chunk.startswith("passage: ") and chunk[9:] in text for chunk in chunks)
    assert chunks[-1].endswith("конец")
    assert all(len(chunk[9:]) <= 700 for chunk in chunks)
    assert passages("   ") == ()


def test_cache_reuses_passages_and_isolates_query_role_snapshot_and_model() -> None:
    encoder, cache = TestEncoder(), MemoryCache()
    search = SemanticSearch(encoder, cache)
    record = company()
    documents = (("a", ("Ставки банков", "Ставки банков")),)
    first = search.search(record, "finance", documents)
    assert (
        len(encoder.calls) == 1 and len(encoder.calls[0]) == 5
    )  # Four questions + one distinct passage.
    assert search.search(record, "finance", documents) == first
    assert len(encoder.calls) == 1
    search.search(record, "management", documents)
    assert len(encoder.calls[-1]) == 4 and all(
        text.startswith("query: ") for text in encoder.calls[-1]
    )
    other_source = record.source.model_copy(update={"source_id": "another-snapshot"})
    search.search(record.model_copy(update={"source": other_source}), "finance", documents)
    assert len(encoder.calls) == 3
    encoder.model_id = "test-only-v2"
    search.search(record, "finance", documents)
    assert len(encoder.calls[-1]) == 5
    assert len(cache.records) == 18


def test_content_change_reencodes_only_changed_text_and_changes_provenance() -> None:
    encoder = TestEncoder()
    search = SemanticSearch(encoder, MemoryCache())
    first = search.search(company(), None, (("a", ("Ставки",)),))[0]
    second = search.search(company(), None, (("a", ("Ставки изменились",)),))[0]
    assert encoder.calls[-1] == ("passage: Ставки изменились",)
    assert first.evidence.passage_sha256 != second.evidence.passage_sha256
    assert first.evidence.query_sha256 == second.evidence.query_sha256


def test_semantic_ties_use_document_id_and_matching_text_is_exact() -> None:
    search = SemanticSearch(TestEncoder(), MemoryCache())
    hits = search.search(company(), None, (("z", ("одинаково",)), ("a", ("одинаково",))))
    assert [hit.document_id for hit in hits] == ["a", "z"]
    assert all(hit.evidence.matched_text == "одинаково" for hit in hits)
    assert search.search(company(), None, ()) == ()


@pytest.mark.parametrize(
    "vector", [(0.0, 0.0, 0.0), (math.nan, 1.0, 0.0), (1.0,), (math.inf, 0.0, 0.0)]
)
def test_bad_encoder_output_leaves_cache_untouched(vector: tuple[float, ...]) -> None:
    class BadEncoder(TestEncoder):
        def encode(self, texts: tuple[str, ...]) -> tuple[tuple[float, ...], ...]:
            return tuple(vector for _ in texts)

    cache = MemoryCache()
    with pytest.raises(ValueError):
        SemanticSearch(BadEncoder(), cache).search(company(), None, (("a", ("новость",)),))
    assert cache.records == {}


def test_incomplete_encoder_output_and_corrupt_cache_are_rejected() -> None:
    class ShortEncoder(TestEncoder):
        def encode(self, texts: tuple[str, ...]) -> tuple[tuple[float, ...], ...]:
            return ()

    with pytest.raises(ValueError, match="number"):
        SemanticSearch(ShortEncoder(), MemoryCache()).search(
            company(), None, (("a", ("новость",)),)
        )
    cache = MemoryCache()
    search = SemanticSearch(TestEncoder(), cache)
    search.search(company(), None, (("a", ("новость",)),))
    key = next(iter(cache.records))
    cache.records[key] = cache.records[key].model_copy(update={"input_sha256": "wrong"})
    with pytest.raises(ValueError, match="provenance"):
        search.search(company(), None, (("a", ("новость",)),))


def test_hybrid_similarity_cannot_promote_ineligible_events_or_override_role() -> None:
    events = (stored("rate"), stored("strategy"), stored("risk"), stored("irrelevant"))
    scores = {event.event_id: evidence(1.0 if event == events[-1] else 0.2) for event in events}
    management = rank_events(company(), events, "management", as_of=NOW, semantic_scores=scores)
    assert management[0].event_id == stored("strategy").event_id
    assert stored("irrelevant").event_id not in {item.event_id for item in management}
    finance = rank_events(company(), events, "finance", as_of=NOW, semantic_scores=scores)
    assert finance[0].event_id == stored("rate").event_id


def test_similarity_breaks_rule_ties_before_freshness_but_never_filters() -> None:
    old = stored().model_copy(update={"event_id": "old", "published_at": NOW - timedelta(days=5)})
    new = stored().model_copy(update={"event_id": "new"})
    scores = {"old": evidence(0.9), "new": evidence(-0.5)}
    assert rank_events(company(), (new, old), None, as_of=NOW)[0].event_id == "new"
    hybrid = rank_events(company(), (new, old), None, as_of=NOW, semantic_scores=scores)
    assert [item.event_id for item in hybrid] == ["old", "new"]
    assert hybrid[0].semantic == scores["old"]


def test_hybrid_service_and_context_keep_original_company_and_role(
    repository: MemoryRepository,
) -> None:
    search = SemanticSearch(TestEncoder(), MemoryCache())
    service = RecommendationService(repository, search)
    result = service.recommend_events("U_UNIT", "finance", as_of=NOW, ranking="hybrid")
    assert (
        result.ranking_version == "hybrid-e5-v1"
        and result.embedding_model == search.encoder.model_id
    )
    assert all(item.semantic is not None for item in result.events)
    context = service.build_agent_context("U_UNIT", result.events[0].event_id, "finance", as_of=NOW)
    assert context.audience_role == "finance" and context.company == company().profile
    assert service.recommend_events("U_UNIT", as_of=NOW).events[0].semantic is None
    with pytest.raises(ValueError, match="encoder"):
        RecommendationService(repository).recommend_events("U_UNIT", as_of=NOW, ranking="hybrid")


@pytest.mark.parametrize("role", ["finance", "management", "risk", None])
def test_empty_applicability_stays_empty_with_semantics(
    repository: MemoryRepository, role: str | None
) -> None:
    record = company(
        CL_PRODUCT_LOA_MARK="0.0", FTS_FLAG="0.0", FTS_COUNTRY_NAME="", MAINOKVED_CODE="86.1"
    )
    repository.companies[record.company_id] = record
    encoder = TestEncoder()
    service = RecommendationService(repository, SemanticSearch(encoder, MemoryCache()))
    from pydantic import TypeAdapter

    from agent.contracts import AudienceRole

    selected_role = TypeAdapter[AudienceRole | None](AudienceRole | None).validate_python(role)
    assert (
        service.recommend_events(
            record.company_id, selected_role, as_of=NOW, ranking="hybrid"
        ).events
        == ()
    )
    assert encoder.calls == []


def test_fixed_precision_recall_and_binary_ndcg_do_not_reward_short_feeds() -> None:
    score = score_ranking(
        "c",
        "unit",
        ("negative", "positive"),
        {"positive": True, "negative": False, "missed": True},
        5,
    )
    assert score.precision_at_k == 1 / 5
    assert score.recall_at_k == 1 / 2
    assert score.ndcg_at_k == pytest.approx((1 / math.log2(3)) / (1 + 1 / math.log2(3)))
    assert score.irrelevant == 1 and score.unjudged == 0
    empty = score_ranking("c", "unit", (), {"negative": False}, 5)
    assert empty.precision_at_k == 0 and empty.recall_at_k is None and empty.ndcg_at_k is None
    unknown = score_ranking("c", "unit", ("unknown",), {"positive": True}, 5)
    assert unknown.unjudged == 1 and unknown.irrelevant == 0 and unknown.precision_at_k == 0


def test_article_search_is_explicitly_ungated_candidate_retrieval() -> None:
    item = article("Ограничения бизнеса")
    hits = SemanticSearch(TestEncoder(), MemoryCache()).search_articles(company(), "risk", (item,))
    assert hits[0].document_id == item.source.source_id


def test_evaluation_compares_raw_candidate_retrieval_and_gated_feed() -> None:
    item, batch = extracted()
    repo = profiles()
    save(repo, item, batch)
    search = SemanticSearch(TestEncoder(), MemoryCache())
    report = evaluate_semantic(
        repo, search, control(item), (item,), "finance", extraction_model="unit-model", k=5
    )
    assert report.companies == 2 and report.corpus_articles == 1
    methods = {method.method: method for method in report.methods}
    assert methods["semantic_candidates"].irrelevant == 1
    assert methods["hybrid"].irrelevant == methods["rules"].irrelevant == 0
    assert methods["hybrid"].precision_at_k == methods["rules"].precision_at_k == 1 / 10
    assert methods["hybrid"].recall_at_k == methods["rules"].recall_at_k == 1.0
    with pytest.raises(ValueError, match="snapshot"):
        evaluate_semantic(
            repo,
            search,
            control(item).model_copy(update={"company_snapshot": "changed"}),
            (item,),
            None,
            extraction_model="unit-model",
        )


def test_live_events_cannot_enrich_frozen_evaluation_and_missing_extractions_are_counted() -> None:
    item, batch = extracted()
    repo = profiles()
    save(repo, item, batch)
    assert repo.events
    repo.extractions.clear()
    result = evaluate_semantic(
        repo,
        SemanticSearch(TestEncoder(), MemoryCache()),
        control(item),
        (item,),
        None,
        extraction_model="unit-model",
    )
    assert result.extractions_missing == 1 and result.extractions_failed == 0
    metrics = {method.method: method for method in result.methods}
    assert metrics["rules"].relevant == metrics["hybrid"].relevant == 0
    assert metrics["semantic_candidates"].relevant == 1
    with pytest.raises(ValueError, match="content hash"):
        evaluate_semantic(
            repo,
            SemanticSearch(TestEncoder(), MemoryCache()),
            control(item),
            (item.model_copy(update={"content_sha256": "changed"}),),
            None,
            extraction_model="unit-model",
        )
