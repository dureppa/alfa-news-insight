"""An explicit lexical baseline, using the same queries and passages as E5."""

import math
import re
from collections import Counter

from pydantic import Field

from agent.contracts import AgentModel, AudienceRole
from recommendations.models import Article, CompanyRecord
from recommendations.semantic import company_queries, passages

LEXICAL_VERSION = "bm25-exact-v1:k1=1.2:b=0.75:passage700:step600"
HYBRID_LEXICAL_VERSION = "bm25-positive-v1:stopwords:k1=1.2:b=0.75"
QUERY_STOPWORDS = frozenset(
    [
        "новости",
        "изменения",
        "изменение",
        "для",
        "бизнеса",
        "предприятий",
        "компании",
        "компаний",
        "как",
        "влияет",
        "какие",
        "и",
        "или",
        "в",
        "на",
        "по",
        "из",
        "о",
        "об",
        "от",
        "к",
        "с",
        "со",
        "условия",
        "условий",
        "деятельности",
        "деятельности",
        "предоставление",
        "прочих",
        "прочие",
        "кроме",
        "специализированных",
    ]
)


class LexicalHit(AgentModel):
    document_id: str
    query_text: str
    matched_text: str
    score: float = Field(gt=0, allow_inf_nan=False)


def terms(text: str) -> tuple[str, ...]:
    return tuple(re.findall(r"[^\W_]+", text.casefold().replace("ё", "е")))


class BM25Search:
    """Positive IDF BM25, exact word matching; no stemming or trained weights."""

    def __init__(self, articles: tuple[Article, ...]) -> None:
        chunks = tuple(
            (article.source.source_id, chunk.removeprefix("passage: "))
            for article in articles
            for text in (article.source.title, article.source.text)
            for chunk in passages(text)
        )
        self._documents = tuple((key, Counter(terms(text))) for key, text in chunks)
        self._texts = tuple(text for _, text in chunks)
        self._lengths = tuple(sum(counts.values()) for _, counts in self._documents)
        self._average = sum(self._lengths) / len(self._lengths) if self._lengths else 1.0
        self._frequency = Counter(term for _, counts in self._documents for term in counts)

    def search_queries(self, queries: tuple[str, ...]) -> tuple[LexicalHit, ...]:
        """Hybrid retrieval excludes zero matches; the historical baseline stays intact."""
        best: dict[str, LexicalHit] = {}
        total = len(self._documents)
        for query in queries:
            query_terms = set(terms(query.removeprefix("query: "))) - QUERY_STOPWORDS
            for (key, counts), length, text in zip(
                self._documents, self._lengths, self._texts, strict=True
            ):
                score = 0.0
                for term in query_terms.intersection(counts):
                    idf = math.log1p(
                        (total - self._frequency[term] + 0.5) / (self._frequency[term] + 0.5)
                    )
                    tf = counts[term]
                    score += idf * tf * 2.2 / (tf + 1.2 * (0.25 + 0.75 * length / self._average))
                if score > 0 and (key not in best or score > best[key].score):
                    best[key] = LexicalHit(
                        document_id=key, query_text=query, matched_text=text, score=score
                    )
        return tuple(sorted(best.values(), key=lambda hit: (-hit.score, hit.document_id)))

    def search(self, company: CompanyRecord, role: AudienceRole | None) -> tuple[str, ...]:
        queries = company_queries(company, role)
        if not queries or not self._documents:
            return ()
        best: dict[str, float] = {}
        total = len(self._documents)
        for query in queries:
            query_terms = set(terms(query.removeprefix("query: ")))
            for (key, counts), length in zip(self._documents, self._lengths, strict=True):
                score = 0.0
                for term in query_terms.intersection(counts):
                    frequency = self._frequency[term]
                    idf = math.log1p((total - frequency + 0.5) / (frequency + 0.5))
                    tf = counts[term]
                    score += idf * tf * 2.2 / (tf + 1.2 * (0.25 + 0.75 * length / self._average))
                best[key] = max(best.get(key, 0.0), score)
        return tuple(sorted(best, key=lambda key: (-best[key], key)))
