from agent.contracts import (
    AgentContext,
    AnalysisDraft,
    Citation,
    Claim,
    CompanyProfile,
    EventContext,
    GroundingReport,
    Hypothesis,
    SourceFragment,
    VerifyDecision,
)
from agent.execution import RunResult, TraceEvent
from backend.agent_bridge import agent_enabled, explain_selection, explanation_from_result


def _context() -> AgentContext:
    return AgentContext(
        company=CompanyProfile(
            company_id="U_TEST",
            facts=(
                SourceFragment(
                    id="company:1",
                    source_id="unit",
                    kind="company_fact",
                    text="Признак компании.",
                    company_id="U_TEST",
                ),
            ),
        ),
        event=EventContext(
            event_id="event-1",
            facts=(
                SourceFragment(
                    id="event:1",
                    source_id="unit-event",
                    kind="event_fact",
                    text="Факт события.",
                ),
            ),
        ),
    )


def _final(claims: tuple[Claim, ...]) -> RunResult:
    return RunResult(
        status="finalized",
        context=_context(),
        trace=(TraceEvent(stage="PLAN", operation="plan", status="completed"),),
        model_calls=1,
        tool_calls=0,
        correction_used=False,
        elapsed_ms=1,
        draft=AnalysisDraft(
            hypotheses=(
                Hypothesis(
                    id="hypothesis:1",
                    mechanism="Проверка структуры.",
                    company_fact_ids=("company:1",),
                    event_fact_ids=("event:1",),
                ),
            ),
            claims=claims,
        ),
        grounding=GroundingReport(),
        decision=VerifyDecision(action="finalize", reason="Проверка"),
    )


def test_agent_stays_off_until_it_is_explicitly_enabled(monkeypatch):
    monkeypatch.delenv("AGENT_ENABLED", raising=False)

    def fail_run(context: AgentContext) -> RunResult:
        raise AssertionError(context.event.event_id)

    monkeypatch.setattr("backend.agent_bridge.run_prepared", fail_run)
    assert agent_enabled() is False
    text = explain_selection("ключевую ставку", "U_67", "event-1", "finance")
    assert text.count("ключевую ставку") == 1
    assert "не подключён" in text


def test_final_answer_skips_the_bank_position():
    citation = Citation(evidence_id="event:1", quote="Факт события.")
    result = _final(
        (
            Claim(
                id="claim:event",
                kind="event_fact",
                text="Ставка изменилась.",
                citations=(citation,),
            ),
            Claim(
                id="claim:bank",
                kind="bank_position",
                text="Это нельзя выдавать за позицию банка.",
                citations=(citation,),
            ),
        )
    )
    text = explanation_from_result("ставку", result)
    assert "Ставка изменилась." in text
    assert "нельзя выдавать" not in text
    assert text.endswith("Это не позиция банка.")


def test_missing_result_stays_the_stub():
    text = explanation_from_result("ставку", None)
    assert "не подключён" in text
    assert "ставку" in text


def test_a_rejected_run_does_not_invent_an_analysis():
    result = RunResult(
        status="not_relevant",
        context=_context(),
        trace=(TraceEvent(stage="PLAN", operation="plan", status="completed"),),
        model_calls=1,
        tool_calls=0,
        correction_used=False,
        elapsed_ms=1,
        decision=VerifyDecision(action="not_relevant", reason="Не относится к компании"),
    )
    text = explanation_from_result("ставку", result)
    assert "не нашёл связи" in text
    assert "ставку" in text
