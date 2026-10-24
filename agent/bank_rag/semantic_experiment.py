"""Bounded local E5 ranking experiment; never enabled as an agent retrieval fallback."""

import math
import re
from typing import Protocol

from agent.bank_rag.periods import matches_period
from agent.contracts import SourceFragment


class Encoder(Protocol):
    def encode(self, texts: tuple[str, ...]) -> tuple[tuple[float, ...], ...]: ...


def unit_vector(values: tuple[float, ...]) -> tuple[float, ...]:
    if not values or not all(math.isfinite(v) for v in values):
        raise ValueError("Embedding must be nonempty and finite")
    norm = math.sqrt(sum(v * v for v in values))
    if norm == 0:
        raise ValueError("Embedding must have nonzero norm")
    return tuple(v / norm for v in values)


def product_matches(query: str, text: str) -> bool:
    for query_pattern, document_pattern in (
        (r"\bлизинг\w*", r"\bлизинг\w*"),
        (r"\b(?:депозит|вклад)\w*", r"\b(?:депозит|вклад)\w*"),
    ):
        if re.search(query_pattern, query, re.I) and not re.search(document_pattern, text, re.I):
            return False
    return True


class SemanticIndex:
    """Vectors are bound directly to ordered immutable fragments, never to DB positions.

    Top-K is diagnostic ranking only. There is deliberately no confidence threshold
    calibrated on the evaluation queries and no automatic publication of results.
    """

    def __init__(self, fragments: tuple[SourceFragment, ...], encoder: Encoder) -> None:
        if not fragments or len({f.id for f in fragments}) != len(fragments):
            raise ValueError("Unique nonempty fragments required")
        vectors = encoder.encode(tuple("passage: " + f.text for f in fragments))
        if len(vectors) != len(fragments):
            raise ValueError("Embedding/fragment count mismatch")
        normalized = tuple(unit_vector(v) for v in vectors)
        self.dimension = len(normalized[0])
        if any(len(v) != self.dimension for v in normalized):
            raise ValueError("Embedding dimensions disagree")
        self._rows = tuple(zip(fragments, normalized, strict=True))
        self._encoder = encoder

    def search(self, query: str, limit: int = 5) -> tuple[tuple[SourceFragment, float], ...]:
        if not query.strip() or len(query) > 2000 or not 1 <= limit <= 5:
            raise ValueError("Invalid semantic request")
        encoded = self._encoder.encode(("query: " + query,))
        if len(encoded) != 1:
            raise ValueError("Expected one query vector")
        vector = unit_vector(encoded[0])
        if len(vector) != self.dimension:
            raise ValueError("Query dimension disagrees with corpus")
        ranked = [
            (f, sum(a * b for a, b in zip(vector, values, strict=True)))
            for f, values in self._rows
            if matches_period(query, f.text) and product_matches(query, f.text)
        ]
        ranked.sort(key=lambda row: (-row[1], row[0].id))
        # Identical text in multiple sources cannot crowd out distinct passages.
        found: list[tuple[SourceFragment, float]] = []
        texts: set[str] = set()
        for row in ranked:
            normalized = " ".join(row[0].text.casefold().split())
            if normalized not in texts:
                found.append(row)
                texts.add(normalized)
            if len(found) == limit:
                break
        return tuple(found)
