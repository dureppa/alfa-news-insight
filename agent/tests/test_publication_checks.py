import asyncio
from pathlib import Path

import pytest

from agent.contracts import AgentContext, AnalysisDraft, GroundingReport, SourceFragment
from agent.execution import AnalysisPlan, ReviewResult, RevisionFeedback
from agent.local_run import PreparedContextTools
from agent.publication_checks import publication_checks
from agent.quality_eval import QualitySuite
from agent.runner import run_agent


def counterexample() -> tuple[AgentContext, AnalysisDraft]:
    suite = QualitySuite.model_validate_json(
        Path("agent/evaluations/quality-regressions.json").read_text()
    )
    case = suite.cases[-1]
    hypothesis = case.draft.hypotheses[0].model_copy(
        update={
            "mechanism": "Если ставка по договору размещения средств компании привязана к ключевой ставке или регулярно пересматривается, её значение по такому договору в этот раз не меняется; при фиксированной ставке связи с решением нет."
        }
    )
    return case.context, case.draft.model_copy(update={"hypotheses": (hypothesis,)})


def test_real_conditional_invariance_is_blocked_and_unknown_conditions_do_not_excuse_it() -> None:
    context, draft = counterexample()
    report = publication_checks(context, draft)
    assert not report.passed
    assert any(i.code == "unsupported_contract_invariance" for i in report.issues)


@pytest.mark.parametrize(
    "text",
    [
        "Неизменная ключевая ставка не гарантирует, что ставка по договору не изменится.",
        "Если компания продлит депозит, условия нужно уточнить; доходность пока неизвестна.",
        "Стоимость кредита может измениться при пересмотре договора, параметры которого неизвестны.",
    ],
)
def test_uncertainty_and_standard_conditional_channels_remain_allowed(text: str) -> None:
    context, draft = counterexample()
    h = draft.hypotheses[0].model_copy(update={"mechanism": text})
    claims = tuple(
        c.model_copy(update={"text": text}) if c.kind == "interpretation" else c
        for c in draft.claims
    )
    assert publication_checks(
        context, draft.model_copy(update={"hypotheses": (h,), "claims": claims})
    ).passed


def test_programmatic_gate_cannot_be_overridden_by_a_model_finalize() -> None:
    context, draft = counterexample()

    class AcceptingModel:
        async def plan(self, context: AgentContext) -> AnalysisPlan:
            return AnalysisPlan(action="analyze", reason="Scripted", hypotheses=draft.hypotheses)

        async def analyze(
            self,
            context: AgentContext,
            plan: AnalysisPlan,
            *,
            previous_draft: AnalysisDraft | None,
            feedback: RevisionFeedback | None,
        ) -> AnalysisDraft:
            return draft

        async def verify(
            self,
            context: AgentContext,
            draft: AnalysisDraft,
            grounding: GroundingReport,
            *,
            retry_after_truncation: bool = False,
        ) -> ReviewResult:
            return ReviewResult.model_validate(
                {"decision": {"action": "finalize", "reason": "Incorrect scripted approval"}}
            )

    result = asyncio.run(run_agent(context, AcceptingModel(), PreparedContextTools(context)))
    assert result.status == "insufficient_data"
    assert result.correction_used


def test_explicit_contract_evidence_is_left_for_semantic_verification() -> None:
    context, draft = counterexample()
    contract = SourceFragment(
        id="contract",
        source_id="contract",
        kind="company_fact",
        company_id=context.company.company_id,
        text="Тестовый действующий договор: ставка зависит только от ключевой ставки, остальные условия фиксированы.",
    )
    context = context.model_copy(
        update={
            "company": context.company.model_copy(
                update={"facts": (*context.company.facts, contract)}
            )
        }
    )
    h = draft.hypotheses[0].model_copy(
        update={"company_fact_ids": (*draft.hypotheses[0].company_fact_ids, contract.id)}
    )
    updated = draft.model_copy(update={"hypotheses": (h,)})
    assert not any(
        i.code == "unsupported_contract_invariance"
        for i in publication_checks(context, updated).issues
    )
