"""Synthetic technical fixtures shared by reference and execution tests."""

import pytest

from agent.contracts import (
    AgentContext,
    AnalysisDraft,
    Citation,
    Claim,
    CompanyProfile,
    EventContext,
    Hypothesis,
    SourceFragment,
)


@pytest.fixture
def context() -> AgentContext:
    return AgentContext(
        company=CompanyProfile(
            company_id="test-company",
            facts=(
                SourceFragment(
                    id="company:1",
                    source_id="unit-test-profile",
                    kind="company_fact",
                    text="Синтетический признак для проверки ссылок.",
                    company_id="test-company",
                ),
            ),
            missing_fields=("unknown_test_field",),
        ),
        event=EventContext(
            event_id="test-event",
            facts=(
                SourceFragment(
                    id="event:1",
                    source_id="unit-test-event",
                    kind="event_fact",
                    text="Синтетическое событие для проверки ссылок.",
                ),
            ),
        ),
    )


@pytest.fixture
def draft(context: AgentContext) -> AnalysisDraft:
    company_citation = Citation(evidence_id="company:1", quote=context.company.facts[0].text)
    event_citation = Citation(evidence_id="event:1", quote=context.event.facts[0].text)
    return AnalysisDraft(
        hypotheses=(
            Hypothesis(
                id="hypothesis:1",
                mechanism="Синтетический механизм: проверяется только структура оснований.",
                company_fact_ids=("company:1",),
                event_fact_ids=("event:1",),
            ),
        ),
        claims=(
            Claim(
                id="claim:event",
                kind="event_fact",
                text="Тестовое утверждение о событии.",
                citations=(event_citation,),
            ),
            Claim(
                id="claim:company",
                kind="company_fact",
                text="Тестовое утверждение о компании.",
                citations=(company_citation,),
            ),
            Claim(
                id="claim:interpretation",
                kind="interpretation",
                text="Тестовая интерпретация; бизнес-корректность здесь не оценивается.",
                hypothesis_id="hypothesis:1",
                citations=(company_citation, event_citation),
            ),
        ),
    )
