"""Local semantic retrieval. Similarity is an ordering signal, never evidence."""

import json
import math
from collections.abc import Sequence
from typing import Protocol

from pydantic import Field, model_validator

from agent.contracts import AgentModel, AudienceRole, NonBlank
from recommendations.models import Article, CompanyRecord, SemanticEvidence, StoredEvent
from recommendations.news import digest

TEXT_VERSION = "company-news-e5-v1"
PRODUCT_LABELS = {
    "CL_PRODUCT_RKO_MARK": "расчётно-кассовое обслуживание",
    "CL_PRODUCT_GAR_MARK": "банковские гарантии",
    "CL_PRODUCT_LOA_MARK": "кредитный продукт, стоимость финансирования",
    "CL_PRODUCT_LEA_MARK": "лизинг, условия финансирования оборудования",
    "CL_PRODUCT_DEP_MARK": "депозитный продукт, условия размещения средств",
    "CL_PRODUCT_ZPP_MARK": "зарплатный проект",
    "FACTORING_MARK": "факторинг",
}
ROLE_QUERIES: dict[AudienceRole, str] = {
    "management": "Интерес аудитории: стратегия, спрос, инвестиции, изменения отрасли.",
    "finance": "Интерес аудитории: стоимость финансирования, ликвидность, депозиты, валютные условия.",
    "risk": "Интерес аудитории: ограничения, регулирование, неопределённость, нарушения операций.",
}


class Encoder(Protocol):
    @property
    def model_id(self) -> str: ...
    @property
    def dimension(self) -> int: ...
    def encode(self, texts: tuple[str, ...]) -> tuple[tuple[float, ...], ...]: ...


class VectorRecord(AgentModel):
    key: NonBlank
    model_id: NonBlank
    input_sha256: NonBlank
    values: tuple[float, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_vector(self) -> "VectorRecord":
        if not all(math.isfinite(x) for x in self.values):
            raise ValueError("Embedding must contain finite values")
        norm = math.sqrt(sum(x * x for x in self.values))
        if not math.isclose(norm, 1.0, abs_tol=1e-5):
            raise ValueError("Embedding must be normalized and nonzero")
        return self


class VectorCache(Protocol):
    def get_vectors(self, keys: tuple[str, ...]) -> tuple[VectorRecord, ...]: ...
    def save_vectors(self, records: tuple[VectorRecord, ...]) -> None: ...


class SemanticHit(AgentModel):
    document_id: NonBlank
    evidence: SemanticEvidence


def company_query(company: CompanyRecord, role: AudienceRole | None) -> str:
    if company.ambiguous:
        raise ValueError("Ambiguous company profile")
    if role is not None and role not in ROLE_QUERIES:
        raise ValueError("Unknown audience role")
    lines = ["Новости для бизнеса."]
    for field in ("MAINOKVED_CODE", "MAINOKVED_NAME"):
        fact = next((f for f in company.profile.facts if f.id.endswith(":" + field)), None)
        if fact:
            lines.append(fact.text)
    products = [name for key, name in PRODUCT_LABELS.items() if company.flags.get(key) is True]
    if products:
        lines.append("В банковском наборе отмечены: " + "; ".join(products) + ".")
    if company.flags.get("FTS_FLAG") is True:
        lines.append("Есть сведения ФТС; направление торговли и валюта неизвестны.")
        if company.countries:
            lines.append("Страны в сведениях ФТС: " + ", ".join(company.countries) + ".")
    if role:
        lines.append(ROLE_QUERIES[role])
    # No revenue, registration location, negative product flags or inferred obligations.
    return "query: " + "\n".join(lines)


def passages(text: str) -> tuple[str, ...]:
    """Exact overlapping substrings; bounded input, all parts retained."""
    if not text.strip():
        return ()
    return tuple(
        "passage: " + text[start : start + 700]
        for start in range(0, len(text), 600)
        if text[start : start + 700].strip()
    )


class SemanticSearch:
    def __init__(self, encoder: Encoder, cache: VectorCache) -> None:
        self.encoder = encoder
        self.cache = cache

    def _vectors(self, inputs: tuple[tuple[str, str], ...]) -> tuple[VectorRecord, ...]:
        keys = tuple(
            digest(json.dumps((self.encoder.model_id, TEXT_VERSION, namespace, text)))
            for namespace, text in inputs
        )
        records = {record.key: record for record in self.cache.get_vectors(keys)}
        missing = dict.fromkeys(key for key in keys if key not in records)
        pending = {key: text for key, (_, text) in zip(keys, inputs, strict=True) if key in missing}
        if pending:
            vectors = self.encoder.encode(tuple(pending.values()))
            if len(vectors) != len(pending):
                raise ValueError("Encoder returned a different number of vectors")
            fresh: list[VectorRecord] = []
            for (key, text), vector in zip(pending.items(), vectors, strict=True):
                if len(vector) != self.encoder.dimension:
                    raise ValueError("Encoder returned an invalid dimension")
                norm = math.sqrt(sum(x * x for x in vector))
                if not math.isfinite(norm) or norm <= 0:
                    raise ValueError("Encoder returned an invalid vector")
                fresh.append(
                    VectorRecord(
                        key=key,
                        model_id=self.encoder.model_id,
                        input_sha256=digest(text),
                        values=tuple(x / norm for x in vector),
                    )
                )
            # One transaction after the complete batch validates; failed encoding keeps old cache.
            self.cache.save_vectors(tuple(fresh))
            records.update((record.key, record) for record in fresh)
        result = tuple(records[key] for key in keys)
        for record, (_, text) in zip(result, inputs, strict=True):
            if (
                record.model_id != self.encoder.model_id
                or len(record.values) != self.encoder.dimension
                or record.input_sha256 != digest(text)
            ):
                raise ValueError("Embedding cache provenance mismatch")
        return result

    def search(
        self,
        company: CompanyRecord,
        role: AudienceRole | None,
        documents: Sequence[tuple[str, tuple[str, ...]]],
    ) -> tuple[SemanticHit, ...]:
        query = company_query(company, role)
        # Even identical query text in different snapshots/roles has an isolated cache key.
        namespace = json.dumps((company.company_id, company.source.source_id, role))
        chunks = [
            (doc_id, chunk)
            for doc_id, texts in documents
            for text in texts
            for chunk in passages(text)
        ]
        if not chunks:
            return ()
        vectors = self._vectors(((namespace, query), *(("passage", chunk) for _, chunk in chunks)))
        query_vector = vectors[0]
        best: dict[str, SemanticHit] = {}
        for (doc_id, chunk), vector in zip(chunks, vectors[1:], strict=True):
            score = max(
                -1.0,
                min(
                    1.0, sum(a * b for a, b in zip(query_vector.values, vector.values, strict=True))
                ),
            )
            hit = SemanticHit(
                document_id=doc_id,
                evidence=SemanticEvidence(
                    model_id=self.encoder.model_id,
                    text_version=TEXT_VERSION,
                    score=score,
                    query_sha256=digest(query),
                    passage_sha256=digest(chunk),
                    matched_text=chunk.removeprefix("passage: "),
                ),
            )
            previous = best.get(doc_id)
            if previous is None or score > previous.evidence.score:
                best[doc_id] = hit
        return tuple(sorted(best.values(), key=lambda hit: (-hit.evidence.score, hit.document_id)))

    def score_events(
        self, company: CompanyRecord, role: AudienceRole | None, events: tuple[StoredEvent, ...]
    ) -> dict[str, SemanticEvidence]:
        hits = self.search(
            company,
            role,
            tuple(
                (event.event_id, tuple(fact.text for fact in event.context.facts))
                for event in events
            ),
        )
        return {hit.document_id: hit.evidence for hit in hits}

    def search_articles(
        self, company: CompanyRecord, role: AudienceRole | None, articles: tuple[Article, ...]
    ) -> tuple[SemanticHit, ...]:
        return self.search(
            company,
            role,
            tuple(
                (article.source.source_id, (article.source.title, article.source.text))
                for article in articles
            ),
        )
