"""Counts on explicitly judged examples, including a chronological baseline."""

from datetime import datetime
from time import perf_counter

from agent.contracts import AgentModel, AudienceRole
from recommendations.service import RecommendationService


class EvaluationCase(AgentModel):
    company_id: str
    role: AudienceRole | None = None
    relevant_event_ids: tuple[str, ...] = ()
    irrelevant_event_ids: tuple[str, ...] = ()
    expected_first: str | None = None


class EvaluationResult(AgentModel):
    cases: int
    expected_found: int
    expected_total: int
    irrelevant_returned: int
    judged_at_5: int
    relevant_at_5: int
    unjudged_at_5: int
    chronological_relevant_at_5: int
    chronological_judged_at_5: int
    first_correct: int
    first_total: int
    elapsed_ms: int


def evaluate(
    service: RecommendationService, cases: tuple[EvaluationCase, ...], as_of: datetime
) -> EvaluationResult:
    started = perf_counter()
    found = expected = wrong = judged = relevant = unjudged = baseline_hits = baseline_judged = (
        first_correct
    ) = first_total = 0
    for case in cases:
        result = service.recommend_events(case.company_id, case.role, as_of=as_of, limit=100)
        ids = [event.event_id for event in result.events]
        positive, negative = set(case.relevant_event_ids), set(case.irrelevant_event_ids)
        found += len(positive.intersection(ids))
        expected += len(positive)
        wrong += len(negative.intersection(ids))
        top = set(ids[:5])
        relevant += len(top & positive)
        judged += len(top & (positive | negative))
        unjudged += len(top - positive - negative)
        dated = [
            (service.repository.get_event(event_id, as_of).published_at, event_id)
            for event_id in ids
        ]
        chronological = set(
            event_id
            for _, event_id in sorted(
                dated,
                key=lambda pair: (pair[0].timestamp() if pair[0] else 0, pair[1]),
                reverse=True,
            )[:5]
        )
        baseline_hits += len(chronological & positive)
        baseline_judged += len(chronological & (positive | negative))
        if case.expected_first is not None:
            first_total += 1
            first_correct += bool(ids and ids[0] == case.expected_first)
    return EvaluationResult(
        cases=len(cases),
        expected_found=found,
        expected_total=expected,
        irrelevant_returned=wrong,
        judged_at_5=judged,
        relevant_at_5=relevant,
        unjudged_at_5=unjudged,
        chronological_relevant_at_5=baseline_hits,
        chronological_judged_at_5=baseline_judged,
        first_correct=first_correct,
        first_total=first_total,
        elapsed_ms=round((perf_counter() - started) * 1000),
    )
