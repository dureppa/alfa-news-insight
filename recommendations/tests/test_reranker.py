from pathlib import Path

import pytest

from recommendations.hybrid import hybrid_candidates
from recommendations.reranker import (
    LocalCrossEncoder,
    company_query,
    document_text,
    rerank_candidates,
)
from recommendations.reranker_models import MemoryPairScores
from recommendations.tests.conftest import NOW, company
from recommendations.tests.test_article_service import article_setup


class Model:
    model_id = "unit-cross-encoder"

    def __init__(self) -> None:
        self.calls: list[tuple[tuple[str, str], ...]] = []

    def score(self, pairs: tuple[tuple[str, str], ...]) -> tuple[float, ...]:
        self.calls.append(pairs)
        # Deliberately aggressive role preference must not admit rejected company pairs.
        return tuple(
            10.0 if "Финансовая аудитория" in q else 2.0 if "отмечены: кредит" in q else -4.0
            for q, _ in pairs
        )


def test_company_gate_precedes_role_and_unchanged_pairs_reuse_scores() -> None:
    repo, _, service = article_setup(3)
    profile = repo.get_company("U_UNIT")
    candidates = hybrid_candidates(profile, repo.list_cards(), service.semantic, NOW, 30)
    model, cache = Model(), MemoryPairScores()
    first = rerank_candidates(profile, "finance", candidates, repo.list_cards(), model, cache)
    assert len(first.articles) == 3 and first.scored_pairs == 6
    repeated = rerank_candidates(profile, "finance", candidates, repo.list_cards(), model, cache)
    assert (
        repeated.articles == first.articles
        and repeated.scored_pairs == 0
        and repeated.cache_hits == 6
    )
    other_role = rerank_candidates(profile, "risk", candidates, repo.list_cards(), model, cache)
    assert other_role.scored_pairs == 3 and other_role.cache_hits == 3
    no_loan = company(CL_PRODUCT_LOA_MARK="0.0").model_copy(update={"company_id": "U_UNIT"})
    rejected = rerank_candidates(no_loan, "finance", candidates, repo.list_cards(), model, cache)
    assert rejected.articles == () and rejected.scored_pairs == 3
    assert all("Финансовая аудитория" not in q for q, _ in model.calls[-1])


def test_input_packing_uses_known_products_without_revenue_or_operating_city() -> None:
    record = company(CL_PRODUCT_DEP_MARK="1.0", CITY="SECRET_CITY", REVENUE_COMPANY="987654321")
    query = company_query(record, "finance")
    assert "депозит" in query and "кредит" in query
    assert "SECRET_CITY" not in query and "987654321" not in query
    repo, _, _ = article_setup(1)
    item = repo.list_cards()[0]
    assert item.article.source.title in document_text(item, item.article.source.text)
    with pytest.raises(ValueError, match="absent"):
        document_text(item, "invented quote")


def test_missing_weights_never_trigger_an_implicit_download(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="download explicitly"):
        LocalCrossEncoder(tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_invalid_predictions_are_not_cached() -> None:
    repo, _, service = article_setup(2)
    profile = repo.get_company("U_UNIT")
    candidates = hybrid_candidates(profile, repo.list_cards(), service.semantic, NOW, 30)

    class Invalid(Model):
        def score(self, pairs: tuple[tuple[str, str], ...]) -> tuple[float, ...]:
            return (float("nan"),) * len(pairs)

    cache = MemoryPairScores()
    with pytest.raises(ValueError, match="invalid output"):
        rerank_candidates(profile, "finance", candidates, repo.list_cards(), Invalid(), cache)
    assert not cache.scores
