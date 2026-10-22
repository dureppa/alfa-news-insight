from datetime import timedelta

import pytest
from pydantic import ValidationError

from agent.contracts import AgentContext, AudienceRole
from recommendations.evaluation import EvaluationCase, evaluate
from recommendations.service import RecommendationService
from recommendations.tests.conftest import NOW, MemoryRepository, company, stored


@pytest.mark.parametrize(
    ("role", "first"), [("management", "strategy"), ("finance", "rate"), ("risk", "risk")]
)
def test_company_and_role_determine_order_and_grounded_reasons(
    repository: MemoryRepository, role: AudienceRole, first: str
) -> None:
    service = RecommendationService(repository)
    result = service.recommend_events("U_UNIT", role, as_of=NOW)
    assert result.events[0].event_id == stored(first).event_id
    assert stored("irrelevant").event_id not in {event.event_id for event in result.events}
    assert [event.rank for event in result.events] == [1, 2, 3]
    company_ids = {fact.id for fact in service.get_company_profile("U_UNIT").facts}
    for event in result.events:
        assert event.company_reasons and event.role_reasons
        for reason in (*event.company_reasons, *event.role_reasons):
            assert set(reason.company_fact_ids) <= company_ids
            assert reason.event_fact_ids
    context = service.build_agent_context(
        "U_UNIT", result.events[0].event_id, result.audience_role, as_of=NOW
    )
    assert context.audience_role == role
    assert context.bank_materials == ()
    assert any("предпочтение аудитории" in reason for reason in context.relevance_reasons)


def test_all_roles_may_return_the_same_feed_and_repeated_calls_do_not_leak_roles(
    repository: MemoryRepository,
) -> None:
    repository.events = {
        key: event
        for key, event in repository.events.items()
        if event.event_id == stored("rate").event_id
    }
    service = RecommendationService(repository)
    ids = []
    for role in ("finance", "management", "risk", None, "finance"):
        result = service.recommend_events("U_UNIT", role, as_of=NOW)
        ids.append([event.event_id for event in result.events])
        assert result.audience_role == role
        assert bool(result.events[0].role_reasons) == (role is not None)
    assert all(value == ids[0] for value in ids)


def test_no_role_can_promote_an_unrelated_event(repository: MemoryRepository) -> None:
    service = RecommendationService(repository)
    with pytest.raises(ValueError, match="not relevant"):
        service.build_agent_context(
            "U_UNIT", stored("irrelevant").event_id, "management", as_of=NOW
        )


def test_retail_deposit_news_is_not_applied_to_corporate_deposits(
    repository: MemoryRepository,
) -> None:
    from recommendations.extraction import materialize
    from recommendations.models import ExtractedBatch
    from recommendations.tests.conftest import extracted

    record = company(CL_PRODUCT_DEP_MARK="1.0")
    repository.companies[record.company_id] = record
    item, batch = extracted()
    event = batch.events[0].model_copy(update={"scope": "retail", "scope_quote": item.source.text})
    repository.events = {}
    repository.publish_events(item, "unit", materialize(item, ExtractedBatch(events=(event,))))
    assert (
        not RecommendationService(repository)
        .recommend_events(record.company_id, "finance", as_of=NOW)
        .events
    )


def test_unknown_role_is_invalid_and_missing_role_uses_company_only(
    repository: MemoryRepository,
) -> None:
    service = RecommendationService(repository)
    with pytest.raises(ValidationError):
        service.recommend_events("U_UNIT", "admin", as_of=NOW)  # type: ignore[arg-type]
    result = service.recommend_events("U_UNIT", as_of=NOW)
    assert result.audience_role is None
    assert all(not event.role_reasons for event in result.events)


def test_no_foreign_trade_or_loan_is_invented_for_contrast_company(
    repository: MemoryRepository,
) -> None:
    record = company(
        "U_CONTRAST",
        MAINOKVED_CODE="62.01",
        MAINOKVED_NAME="Разработка ПО",
        CL_PRODUCT_LOA_MARK="0.0",
        CL_PRODUCT_DEP_MARK="1.0",
        FTS_FLAG="0.0",
        FTS_COUNTRY_NAME="",
    )
    repository.companies[record.company_id] = record
    result = RecommendationService(repository).recommend_events(
        record.company_id, "risk", as_of=NOW
    )
    assert stored("risk").event_id not in {event.event_id for event in result.events}
    rate = next(event for event in result.events if event.event_id == stored("rate").event_id)
    assert all("rate.loan" not in reason.rule_id for reason in rate.company_reasons)
    assert any("rate.deposit" in reason.rule_id for reason in rate.company_reasons)


def test_old_future_and_undated_events_are_not_current_feed(repository: MemoryRepository) -> None:
    service = RecommendationService(repository)
    assert not service.recommend_events("U_UNIT", as_of=NOW - timedelta(days=1)).events
    assert not service.recommend_events("U_UNIT", as_of=NOW + timedelta(days=31)).events
    with pytest.raises(ValueError, match="timezone"):
        service.recommend_events("U_UNIT", as_of=NOW.replace(tzinfo=None))
    with pytest.raises(ValueError):
        service.recommend_events("U_UNIT", limit=0)


def test_source_resolves_and_previous_context_json_is_compatible(
    repository: MemoryRepository,
) -> None:
    service = RecommendationService(repository)
    context = service.build_agent_context("U_UNIT", stored("rate").event_id, as_of=NOW)
    previous = context.model_dump(exclude={"audience_role"})
    assert AgentContext.model_validate(previous).audience_role is None
    fact = context.event.facts[0]
    assert fact.text in service.get_source(fact.source_id).text


def test_evaluation_counts_ten_judged_pairs_and_role_expectations(
    repository: MemoryRepository,
) -> None:
    pairs: tuple[tuple[AudienceRole, str], ...] = (
        ("finance", "rate"),
        ("management", "strategy"),
        ("risk", "risk"),
        ("finance", "rate"),
        ("management", "strategy"),
    )
    cases = tuple(
        EvaluationCase(
            company_id="U_UNIT",
            role=role,
            relevant_event_ids=(stored(first).event_id,),
            irrelevant_event_ids=(stored("irrelevant").event_id,),
            expected_first=stored(first).event_id,
        )
        for role, first in pairs
    )
    result = evaluate(RecommendationService(repository), cases, NOW)
    assert result.cases == 5
    assert result.expected_total == result.expected_found == 5
    assert result.irrelevant_returned == 0
    assert result.first_correct == result.first_total == 5
    assert result.unjudged_at_5 == 10
