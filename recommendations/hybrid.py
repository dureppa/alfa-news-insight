"""Role-independent hybrid candidates. Experimental until measured and promoted."""

import re
from datetime import datetime

from agent.contracts import AgentModel, AudienceRole
from recommendations.article_filters import (
    FILTER_VERSION,
    activity_text,
    facet_strength,
    is_roundup,
    normalized,
)
from recommendations.article_models import PreparedArticle, RankedArticle
from recommendations.article_ordering import order_articles
from recommendations.article_recommendations import (
    ROLE_PATTERNS,
    ArticleRecommendationService,
    article_queries,
    current_articles,
)
from recommendations.lexical import HYBRID_LEXICAL_VERSION, BM25Search
from recommendations.models import CompanyRecord
from recommendations.semantic import SemanticSearch

HYBRID_VERSION = "article-hybrid-rrf-v1:" + HYBRID_LEXICAL_VERSION + ":" + FILTER_VERSION
RETRIEVER_LIMIT = 40
CANDIDATE_LIMIT = 30
RRF_K = 60


class HybridCandidate(AgentModel):
    ranked: RankedArticle
    rrf_score: float
    e5_rank: int | None = None
    lexical_rank: int | None = None


def outside_company_scope(company: CompanyRecord, item: PreparedArticle) -> bool:
    """Only explicit audience mismatches; a country mention alone is not jurisdiction."""
    source = item.article.source
    if is_roundup(source.title):
        return True
    focus = normalized(source.title + " " + item.card.preview)
    activity = normalized(activity_text(company))
    # A leasing company is not a bank, broker or confirmed securities investor.
    if re.search(
        r"индекс\w*\s+(?:мосбирж|ртс)|рын\w*\s+акци|инсайдер|манипулирован\w*\s+рынком|\bipo\b",
        focus,
    ) and not re.search(r"ценн\w*\s+бумаг|брокер|инвестиционн\w*\s+фонд", activity):
        return True
    if (
        re.search(
            r"российск\w*\s+банк\w*|банкам\s+с\s+\w*\s*лиценз|кредитн\w*\s+организац\w*.{0,40}инвестиц",
            focus,
        )
        and re.search(r"зарубежн\w*\s+инвестиц|базов\w*\s+лиценз", focus)
        and not re.search(r"банковск|денежн\w*\s+посреднич", activity)
    ):
        return True
    if re.search(
        r"ипотек|вклад\w*.{0,25}населени|потребительск\w*\s+кредит|максимальн\w*.{0,40}ставк\w*.{0,40}вклад",
        focus,
    ) and not re.search(r"ипотек|застрой|кредитовани\w*\s+физическ", activity):
        return True
    if re.search(r"розничн\w*\s+продаж\w*\s+в\s+сша|потребительск\w*\s+цен\w*\s+в\s+япони", focus):
        return True
    if (
        company.sector in {"retail", "wholesale"}
        and re.search(r"экспорт|импорт|товарооборот", focus)
        and not (
            company.flags.get("FTS_FLAG") is True
            and any(normalized(c)[:5] in focus for c in company.countries)
        )
    ):
        return True
    if (
        re.search(r"налог\w*.{0,50}маркетплейс", focus)
        and not re.search(r"маркетплейс", activity)
        and not re.search(r"продавц|селлер", focus)
    ):
        return True
    return "пвз" in focus and not re.search(r"пункт\w*\s+выдач|маркетплейс", activity)


def hybrid_candidates(
    company: CompanyRecord,
    items: tuple[PreparedArticle, ...],
    search: SemanticSearch,
    now: datetime,
    days: int,
) -> tuple[HybridCandidate, ...]:
    queries = article_queries(company)
    if not queries:
        return ()
    selected = tuple(
        item
        for item in current_articles(items, now, days, search.encoder.model_id)
        if not outside_company_scope(company, item)
    )
    by_id = {item.article.source.source_id: item for item in selected}
    documents = tuple(
        (
            key,
            (
                *(
                    (item.article.source.title,)
                    if item.article.source.title in item.article.source.text
                    else ()
                ),
                item.article.source.text,
            ),
        )
        for key, item in by_id.items()
    )
    hits = search.search(company, None, documents, queries=tuple(q.text for q in queries))
    semantic = {hit.document_id: hit for hit in hits}
    lexical = BM25Search(tuple(item.article for item in selected)).search_queries(
        tuple(q.text for q in queries)
    )
    e5_ranks = {hit.document_id: rank for rank, hit in enumerate(hits[:RETRIEVER_LIMIT], 1)}
    lexical_ranks = {hit.document_id: rank for rank, hit in enumerate(lexical[:RETRIEVER_LIMIT], 1)}
    scores = {
        key: sum(1 / (RRF_K + ranks[key]) for ranks in (e5_ranks, lexical_ranks) if key in ranks)
        for key in e5_ranks.keys() | lexical_ranks.keys()
    }
    query_map = {q.text: q for q in queries}
    results: list[HybridCandidate] = []
    for key in sorted(scores, key=lambda k: (-scores[k], k))[:CANDIDATE_LIMIT]:
        hit = semantic[key]
        query = query_map[hit.evidence.query_text or ""]
        item = by_id[key]
        strengths = [
            (
                q,
                facet_strength(
                    company,
                    q,
                    item.article.source.text,
                    focus=item.article.source.title + " " + item.card.preview,
                ),
            )
            for q in queries
        ]
        matched = tuple(q for q, strength in strengths if strength > 0)
        # Rule support is a feature; semantic-only candidates retain explicit uncertainty.
        evidence_queries = matched or (query,)
        results.append(
            HybridCandidate(
                ranked=RankedArticle(
                    source_id=key,
                    rank=0,
                    semantic=hit.evidence,
                    company_reason="Материал найден по известным признакам компании; применимость и конкретные операции требуют проверки.",
                    company_fact_ids=tuple(
                        sorted({f for q in evidence_queries for f in q.company_fact_ids})
                    ),
                    role_priority=0,
                    connection_strength=max(
                        1, max((strength for _, strength in strengths), default=0)
                    ),
                    matched_facets=tuple(q.label for q in matched),
                ),
                rrf_score=scores[key],
                e5_rank=e5_ranks.get(key),
                lexical_rank=lexical_ranks.get(key),
            )
        )
    return tuple(results)


def audience_priority(item: PreparedArticle, role: AudienceRole | None) -> int:
    if role is None:
        return 0
    return (
        3
        if re.search(
            ROLE_PATTERNS[role], item.article.source.title + " " + item.card.preview, re.IGNORECASE
        )
        else 1
    )


class HybridArticleService(ArticleRecommendationService):
    ranking_version = HYBRID_VERSION

    def _minimum_score(self, requested: float) -> float:
        # Kept as an API compatibility parameter, not a hybrid relevance probability.
        return -1.0

    def _rank(
        self,
        company: CompanyRecord,
        role: AudienceRole | None,
        items: tuple[PreparedArticle, ...],
        now: datetime,
        days: int,
        min_score: float,
    ) -> tuple[RankedArticle, ...]:
        candidates = hybrid_candidates(company, items, self.semantic, now, days)
        by_id = {item.article.source.source_id: item for item in items}
        ordered = sorted(
            candidates,
            key=lambda c: (
                -c.rrf_score,
                -audience_priority(by_id[c.ranked.source_id], role),
                -(by_id[c.ranked.source_id].article.source.published_at or now).timestamp(),
                c.ranked.source_id,
            ),
        )
        ranked = tuple(
            c.ranked.model_copy(
                update={
                    "role_priority": audience_priority(by_id[c.ranked.source_id], role),
                    "role_reason": f"Приоритет аудитории {role}; роль не создаёт применимость."
                    if role
                    else None,
                }
            )
            for c in ordered
        )
        return tuple(
            r.model_copy(update={"rank": rank})
            for rank, r in enumerate(order_articles(ranked, by_id, macro_limit=1), 1)
        )
