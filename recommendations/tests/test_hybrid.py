import pytest

from agent.contracts import AudienceRole
from recommendations.hybrid import (
    CANDIDATE_LIMIT,
    HYBRID_VERSION,
    HybridArticleService,
    hybrid_candidates,
)
from recommendations.lexical import BM25Search
from recommendations.semantic import SemanticSearch
from recommendations.tests.conftest import NOW, article, company
from recommendations.tests.test_article_service import TopicEncoder, article_setup


def test_positive_lexical_retrieval_does_not_fill_zero_match_results() -> None:
    relevant = article("Кредитные ставки для компаний.")
    unrelated = article("Футбольный матч.")
    search = BM25Search((relevant, unrelated))
    hits = search.search_queries(("query: Кредитные ставки для бизнеса",))
    assert tuple(h.document_id for h in hits) == (relevant.source.source_id,)
    assert search.search_queries(("query: новости для компании",)) == ()


def test_hybrid_reuses_one_role_free_pool_caps_and_separates_pagination_versions() -> None:
    repo, _, legacy = article_setup(45)
    service = HybridArticleService(repo, legacy.semantic)
    pool = hybrid_candidates(
        repo.get_company("U_UNIT"), repo.list_cards(), legacy.semantic, NOW, 30
    )
    assert len(pool) == CANDIDATE_LIMIT
    assert all(c.rrf_score > 0 and c.ranked.company_fact_ids for c in pool)
    first = service.recommend_articles("U_UNIT", "finance", as_of=NOW, limit=10)
    assert first.ranking_version == HYBRID_VERSION and first.min_score == -1
    assert first.next_cursor
    audiences: tuple[AudienceRole, ...] = ("finance", "management", "risk")
    roles = [service.recommend_articles("U_UNIT", role, as_of=NOW, limit=100) for role in audiences]
    assert all(
        {r.source_id for r in result.articles} == {c.ranked.source_id for c in pool}
        for result in roles
    )
    from recommendations.pagination import InvalidCursorError

    with pytest.raises(InvalidCursorError):
        legacy.recommend_articles("U_UNIT", "finance", as_of=NOW, cursor=first.next_cursor)


def test_role_alone_cannot_make_a_query_or_admit_explicitly_wrong_audiences() -> None:
    repo, _, _ = article_setup(1)
    empty = company(
        MAINOKVED_NAME="",
        MAINOKVED_CODE="",
        CL_PRODUCT_LOA_MARK="0.0",
        FTS_FLAG="0.0",
        FTS_COUNTRY_NAME="",
    )
    search = SemanticSearch(TopicEncoder(), repo)
    assert not hybrid_candidates(empty, repo.list_cards(), search, NOW, 30)
    from recommendations.hybrid import outside_company_scope

    item = repo.list_cards()[0]
    for title in (
        "Индексы МосБиржи и РТС начали рост",
        "NRF прогнозирует рост розничных продаж в США",
        "Программу льготной ИТ-ипотеки могут завершить",
    ):
        other = item.model_copy(
            update={
                "article": item.article.model_copy(
                    update={"source": item.article.source.model_copy(update={"title": title})}
                )
            }
        )
        assert outside_company_scope(
            company(MAINOKVED_CODE="46.51", MAINOKVED_NAME="Торговля оптовая компьютерами"), other
        )
