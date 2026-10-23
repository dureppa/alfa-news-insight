"""An explicit lexical baseline, using the same queries and passages as E5."""

import math
import re
from collections import Counter

from agent.contracts import AudienceRole
from recommendations.models import Article, CompanyRecord
from recommendations.semantic import company_queries, passages

LEXICAL_VERSION = "bm25-exact-v1:k1=1.2:b=0.75:passage700:step600"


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
        self._lengths = tuple(sum(counts.values()) for _, counts in self._documents)
        self._average = sum(self._lengths) / len(self._lengths) if self._lengths else 1.0
        self._frequency = Counter(term for _, counts in self._documents for term in counts)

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
