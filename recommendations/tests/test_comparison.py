"""Evaluation arithmetic and the lexical control, not measurements of retrieval quality."""

import math

import pytest
from pydantic import ValidationError

from recommendations.benchmark import AudienceGrades, CompanyArticleJudgment
from recommendations.lexical import BM25Search, terms
from recommendations.semantic import SemanticSearch
from recommendations.semantic_evaluation import evaluate_semantic, score_ranking
from recommendations.tests.conftest import article, company, extracted
from recommendations.tests.test_benchmark import control, profiles, save
from recommendations.tests.test_semantic import MemoryCache, TestEncoder


def test_graded_ndcg_distinguishes_order_when_binary_relevance_is_identical() -> None:
    labels = {"high": True, "low": True, "negative": False}
    grades = {"high": 3, "low": 1, "negative": 0}
    ideal = score_ranking("c", "test", ("high", "low"), labels, 5, grades=grades)
    reversed_order = score_ranking("c", "test", ("low", "high"), labels, 5, grades=grades)
    assert ideal.ndcg_at_k == reversed_order.ndcg_at_k == 1
    assert ideal.graded_ndcg_at_k == 1
    assert reversed_order.graded_ndcg_at_k == pytest.approx(
        (1 + 7 / math.log2(3)) / (7 + 1 / math.log2(3))
    )
    assert ideal.precision_at_k == 2 / 5


@pytest.mark.parametrize(
    "grades", [{"a": 4}, {"a": -1}, {"a": True}, {"a": 0}, {"a": 1, "extra": 0}, {}]
)
def test_invalid_or_incomplete_graded_judgments_are_rejected(grades: dict[str, int]) -> None:
    with pytest.raises(ValueError, match="graded"):
        score_ranking("c", "test", ("a",), {"a": True}, 5, grades=grades)


def test_legacy_binary_judgments_remain_readable_and_do_not_invent_role_scores() -> None:
    case = CompanyArticleJudgment(company_id="c", article_key="a", relevant=True, reason="unit")
    assert case.audience_grades is None
    result = score_ranking("c", "test", ("a",), {"a": True}, 5)
    assert result.graded_ndcg_at_k is None


def test_role_priorities_cannot_change_company_applicability() -> None:
    with pytest.raises(ValidationError, match="applicability"):
        CompanyArticleJudgment(
            company_id="c",
            article_key="a",
            relevant=True,
            reason="unit",
            audience_grades=AudienceGrades(management=1, finance=0, risk=2),
        )
    with pytest.raises(ValidationError, match="applicability"):
        CompanyArticleJudgment(
            company_id="c",
            article_key="a",
            relevant=False,
            reason="unit",
            audience_grades=AudienceGrades(management=1, finance=1, risk=1),
        )


def test_bm25_prefers_literal_query_terms_over_unrelated_text_without_a_model() -> None:
    rate = article("Изменение ключевой ставки влияет на стоимость финансирования компаний.")
    unrelated = article("Встреча футбольных команд закончилась ничьей.")
    search = BM25Search((unrelated, rate))
    first = search.search(company(), "finance")
    assert first[0] == rate.source.source_id
    assert set(first) == {rate.source.source_id, unrelated.source.source_id}
    assert search.search(company(), "finance") == first


def test_bm25_normalization_empty_inputs_and_ties_are_deterministic() -> None:
    assert terms("ЁЖ, ёж_Ёлка 2026") == ("еж", "еж", "елка", "2026")
    first = article("Кинематограф").model_copy(
        update={"source": article("Кинематограф").source.model_copy(update={"source_id": "z"})}
    )
    second = article("Космос").model_copy(
        update={"source": article("Космос").source.model_copy(update={"source_id": "a"})}
    )
    assert BM25Search((first, second)).search(company(), None) == ("a", "z")
    assert BM25Search(()).search(company(), "risk") == ()
    empty = company(
        CL_PRODUCT_LOA_MARK="0.0", FTS_FLAG="0.0", FTS_COUNTRY_NAME="", MAINOKVED_CODE=""
    )
    assert BM25Search((first,)).search(empty, "finance") == ()


def test_comparison_uses_graded_judgments_for_role_and_includes_bm25() -> None:
    item, batch = extracted()
    benchmark = control(item)
    cases = tuple(
        case.model_copy(
            update={
                "audience_grades": AudienceGrades(
                    management=1 if case.relevant else 0,
                    finance=3 if case.relevant else 0,
                    risk=2 if case.relevant else 0,
                )
            }
        )
        for case in benchmark.cases
    )
    benchmark = benchmark.model_copy(update={"cases": cases, "evaluation_scope": "business"})
    repo = profiles()
    save(repo, item, batch)
    result = evaluate_semantic(
        repo,
        SemanticSearch(TestEncoder(), MemoryCache()),
        benchmark,
        (item,),
        "finance",
        extraction_model="unit-model",
    )
    assert result.evaluation_scope == "business" and result.lexical_version is not None
    methods = {method.method: method for method in result.methods}
    assert methods["hybrid"].mean_graded_ndcg_at_k == 1
    assert methods["bm25_candidates"].relevant == 1
    assert methods["bm25_candidates"].irrelevant == 1
