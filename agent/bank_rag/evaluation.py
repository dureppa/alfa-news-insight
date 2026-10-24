"""Small explicitly labelled retrieval benchmark, not a claim of general recall."""

from time import perf_counter
from typing import Self

from pydantic import model_validator

from agent.bank_rag.models import SEARCH_VERSION
from agent.bank_rag.storage import BankRepository
from agent.contracts import AgentModel, NonBlank
from agent.execution import FetchRequest


class EvalCase(AgentModel):
    query: NonBlank
    positive: bool
    expected_fragment_ids: tuple[str, ...] = ()
    note: NonBlank

    @model_validator(mode="after")
    def validate_label(self) -> Self:
        if self.positive != bool(self.expected_fragment_ids):
            raise ValueError(
                "Positive cases require expected fragments, negative cases forbid them"
            )
        return self


def evaluate(
    repository: BankRepository, corpus_id: str, cases: tuple[EvalCase, ...]
) -> dict[str, object]:
    if not 5 <= len(cases) <= 10 or sum(not c.positive for c in cases) < 2:
        raise ValueError("Use 5-10 cases including at least two negatives")
    rows: list[dict[str, object]] = []
    hits = false_positives = 0
    positive_count = sum(c.positive for c in cases)
    for case in cases:
        # A stale label must fail explicitly, rather than masquerade as a retrieval miss.
        for fragment_id in case.expected_fragment_ids:
            repository.get_fragment(corpus_id, fragment_id)
        started = perf_counter()
        found = repository.search(corpus_id, FetchRequest(query=case.query, limit=5))
        elapsed = (perf_counter() - started) * 1000
        hit = any(f.id in case.expected_fragment_ids for f in found)
        if case.positive:
            hits += hit
        else:
            false_positives += bool(found)
        rows.append(
            dict(
                query=case.query,
                positive=case.positive,
                hit=hit,
                elapsed_ms=round(elapsed, 2),
                characters=sum(len(f.text) for f in found),
                results=[
                    dict(
                        fragment_id=f.id,
                        source_id=f.source_id,
                        page=f.page,
                        labelled_relevant=f.id in case.expected_fragment_ids,
                    )
                    for f in found
                ],
                note=case.note,
            )
        )
    return dict(
        corpus_id=corpus_id,
        corpus=repository.corpus_info(corpus_id),
        search_version=SEARCH_VERSION,
        positive_queries=positive_count,
        negative_queries=len(cases) - positive_count,
        hit_at_5=hits / positive_count if positive_count else None,
        false_positive_negatives=false_positives,
        cases=rows,
    )
