"""Output bounds and request glossary; scripted reviews do not evaluate real LLM quality."""

import asyncio
import json
from pathlib import Path

import httpx2
import pytest
from pydantic import SecretStr, ValidationError

from agent.contracts import AgentContext, AnalysisDraft, SourceFragment, VerifyDecision
from agent.execution import AnalysisPlan, ReviewResult
from agent.gateway import LangChainGatewayModel
from agent.generation import (
    CompactAnalysisDraft,
    CompactAnalysisPlan,
    InterpretationOutput,
    ReviewOutput,
    assemble_draft,
)
from agent.ports import ModelOutputError
from agent.product_codes import PRODUCT_CODE_SOURCE, agent_context_payload
from agent.runner import run_agent
from agent.settings import GatewaySettings
from agent.tests.test_gateway import response
from agent.tests.test_runner import ScriptedTools, model_for
from agent.verification import verify_grounding


def test_new_plan_and_draft_reject_second_hypothesis_but_archives_still_read(
    draft: AnalysisDraft,
) -> None:
    extra = draft.hypotheses[0].model_copy(update={"id": "second"})
    payload = draft.model_dump() | {"hypotheses": (*draft.hypotheses, extra)}
    legacy = AnalysisDraft.model_validate(payload)
    assert AnalysisDraft.model_validate_json(legacy.model_dump_json()) == legacy
    with pytest.raises(ValidationError):
        CompactAnalysisDraft.model_validate(payload)
    with pytest.raises(ValidationError):
        CompactAnalysisPlan(action="analyze", reason="Test", hypotheses=legacy.hypotheses)
    assert CompactAnalysisPlan(action="not_relevant", reason="Test").hypotheses == ()


@pytest.mark.parametrize("count", [2, 5])
def test_new_draft_requires_three_to_four_claims(draft: AnalysisDraft, count: int) -> None:
    claims = tuple(
        draft.claims[index % 3].model_copy(update={"id": f"claim:{index}"})
        for index in range(count)
    )
    with pytest.raises(ValidationError):
        CompactAnalysisDraft.model_validate(draft.model_dump() | {"claims": claims})
    assert CompactAnalysisDraft.model_validate(draft.model_dump()).hypotheses == draft.hypotheses


def product_context(context: AgentContext) -> AgentContext:
    fields = ("CL_PRODUCT_LOA_MARK", "CL_PRODUCT_LEA_MARK", "CL_PRODUCT_DEP_MARK", "UNKNOWN_MARK")
    facts = context.company.facts + tuple(
        SourceFragment(
            id=f"unit:{code}",
            source_id="unit-csv",
            kind="company_fact",
            company_id=context.company.company_id,
            text=f"{code}: 1.0; отметка продукта в предоставленном банковском наборе",
        )
        for code in fields
    )
    return context.model_copy(
        update={"company": context.company.model_copy(update={"facts": facts})}
    )


def test_glossary_does_not_mutate_or_create_company_evidence(context: AgentContext) -> None:
    enriched = product_context(context)
    original = enriched.model_dump_json()
    payload = agent_context_payload(enriched)
    assert payload["context"] == enriched.model_dump(mode="json")
    assert payload["product_code_definitions"] == {
        "CL_PRODUCT_LOA_MARK": "наличие кредитных продуктов",
        "CL_PRODUCT_LEA_MARK": "наличие лизинговых продуктов",
        "CL_PRODUCT_DEP_MARK": "наличие депозитных продуктов",
    }
    assert payload["product_code_definitions_source"] == PRODUCT_CODE_SOURCE
    assert "page-15:sha256=" in PRODUCT_CODE_SOURCE
    assert enriched.model_dump_json() == original


@pytest.mark.parametrize("stage", ["PLAN", "ANALYZE"])
def test_gateway_rejects_two_hypotheses_without_silently_truncating(
    context: AgentContext,
    draft: AnalysisDraft,
    tmp_path: Path,
    stage: str,
) -> None:
    hypotheses = (*draft.hypotheses, draft.hypotheses[0].model_copy(update={"id": "second"}))
    plan = AnalysisPlan(action="analyze", reason="Test", hypotheses=hypotheses)
    invalid_draft = AnalysisDraft(hypotheses=hypotheses, claims=draft.claims)
    calls: list[httpx2.Request] = []

    def handle(request: httpx2.Request) -> httpx2.Response:
        calls.append(request)
        return response(
            plan.model_dump_json() if stage == "PLAN" else invalid_draft.model_dump_json()
        )

    async def exercise() -> None:
        settings = GatewaySettings(api_key=SecretStr("sk-offline-test"), usage_dir=tmp_path)
        async with LangChainGatewayModel(settings, transport=httpx2.MockTransport(handle)) as model:
            with pytest.raises(ModelOutputError):
                if stage == "PLAN":
                    await model.plan(context)
                else:
                    await model.analyze(context, plan, previous_draft=None, feedback=None)

    asyncio.run(exercise())
    assert len(calls) == 1


def test_all_three_requests_receive_glossary_and_unchanged_context(
    context: AgentContext,
    draft: AnalysisDraft,
    tmp_path: Path,
) -> None:
    context = product_context(context)
    plan = AnalysisPlan(action="analyze", reason="Test", hypotheses=draft.hypotheses)
    review = ReviewResult(decision=VerifyDecision(action="finalize", reason="Scripted review"))
    wire = InterpretationOutput(
        mechanism=draft.hypotheses[0].mechanism,
        text=draft.claims[-1].text,
        conditions=draft.hypotheses[0].conditions,
        missing_company_fields=draft.hypotheses[0].missing_company_fields,
    )
    draft = assemble_draft(context, plan, wire)
    outputs = [
        plan.model_dump_json(),
        wire.model_dump_json(),
        ReviewOutput(
            action=review.decision.action, reason=review.decision.reason
        ).model_dump_json(),
    ]
    calls: list[httpx2.Request] = []

    def handle(request: httpx2.Request) -> httpx2.Response:
        data = json.loads(json.loads(request.content)["messages"][1]["content"])
        assert data["context"] == context.model_dump(mode="json")
        assert (
            data["product_code_definitions"]["CL_PRODUCT_DEP_MARK"]
            == "наличие депозитных продуктов"
        )
        assert data["product_code_definitions_source"] == PRODUCT_CODE_SOURCE
        calls.append(request)
        return response(outputs[len(calls) - 1])

    async def exercise() -> None:
        settings = GatewaySettings(api_key=SecretStr("sk-offline-test"), usage_dir=tmp_path)
        async with LangChainGatewayModel(settings, transport=httpx2.MockTransport(handle)) as model:
            result = await run_agent(context, model, ScriptedTools())
        assert result.status == "finalized" and result.draft == draft
        assert result.context == context

    asyncio.run(exercise())
    assert len(calls) == 3


def contract_draft(
    context: AgentContext, draft: AnalysisDraft, code: str
) -> tuple[AgentContext, AnalysisDraft]:
    company_fact = context.company.facts[0].model_copy(
        update={
            "text": f"{code}: 1.0; отметка продукта в банковском наборе; условия договора неизвестны"
        }
    )
    event_fact = context.event.facts[0].model_copy(
        update={
            "text": "Синтетический пример: аналитики прогнозируют неизменную ключевую ставку; решение ещё не принято."
        }
    )
    context = context.model_copy(
        update={
            "company": context.company.model_copy(
                update={
                    "facts": (company_fact,),
                    "missing_fields": ("profile_as_of", "contract_terms"),
                }
            ),
            "event": context.event.model_copy(update={"facts": (event_fact,)}),
        }
    )
    good = (
        "Прогноз важен для доходности размещения при пролонгации, если условия зависят от ключевой ставки; неизменность договорных условий не установлена."
        if code == "CL_PRODUCT_DEP_MARK"
        else "Прогноз важен для стоимости финансирования при пересмотре, если договорная ставка зависит от ключевой; неизменность остальных договорных условий не установлена."
    )
    facts = {company_fact.id: company_fact, event_fact.id: event_fact}
    claims = tuple(
        claim.model_copy(
            update={
                "text": good
                if claim.kind == "interpretation"
                else (company_fact.text if claim.kind == "company_fact" else event_fact.text),
                "citations": tuple(
                    citation.model_copy(update={"quote": facts[citation.evidence_id].text})
                    for citation in claim.citations
                ),
            }
        )
        for claim in draft.claims
    )
    result = AnalysisDraft(
        hypotheses=(
            draft.hypotheses[0].model_copy(
                update={
                    "mechanism": good,
                    "missing_company_fields": ("contract_terms", "profile_as_of"),
                }
            ),
        ),
        claims=claims,
    )
    return context, result


@pytest.mark.parametrize(
    ("code", "guarantee"),
    [
        (
            "CL_PRODUCT_LOA_MARK",
            "Ключевая ставка не изменится, поэтому стоимость фондирования банка не снизится и кредитные ставки клиента не получат смягчения.",
        ),
        (
            "CL_PRODUCT_LEA_MARK",
            "При неизменной ключевой ставке условия действующих и новых лизинговых сделок останутся на текущем уровне.",
        ),
        (
            "CL_PRODUCT_DEP_MARK",
            "При неизменной ключевой ставке доходность депозитов компании не снизится.",
        ),
    ],
)
def test_scripted_verify_can_revise_contract_guarantees_despite_valid_quotes(
    context: AgentContext,
    draft: AnalysisDraft,
    code: str,
    guarantee: str,
) -> None:
    # This checks correction plumbing on new cases, not real-model detection accuracy.
    context, corrected = contract_draft(context, draft, code)
    claims = tuple(
        claim.model_copy(update={"text": guarantee}) if claim.kind == "interpretation" else claim
        for claim in corrected.claims
    )
    bad = AnalysisDraft(
        hypotheses=(corrected.hypotheses[0].model_copy(update={"mechanism": guarantee}),),
        claims=claims,
    )
    assert verify_grounding(context, bad).passed
    review = ReviewResult(
        decision=VerifyDecision(
            action="revise_analysis",
            reason="claim:interpretation: убрать гарантию неизменности неизвестных договорных условий",
        )
    )
    model = model_for(
        bad,
        drafts=(bad, corrected),
        reviews=(
            review,
            ReviewResult(decision=VerifyDecision(action="finalize", reason="Scripted approval")),
        ),
    )
    tools = ScriptedTools()
    result = asyncio.run(run_agent(context, model, tools))
    assert result.status == "finalized" and result.draft == corrected
    assert result.correction_used and result.model_calls == 5
    assert model.feedbacks[1] is not None and model.feedbacks[1].decision == review.decision
    assert not tools.searches


def test_scripted_verify_keeps_valid_conditional_channel(
    context: AgentContext,
    draft: AnalysisDraft,
) -> None:
    context, conditional = contract_draft(context, draft, "CL_PRODUCT_DEP_MARK")
    result = asyncio.run(run_agent(context, model_for(conditional), ScriptedTools()))
    assert result.status == "finalized" and result.draft == conditional
    assert not result.correction_used and result.model_calls == 3


@pytest.mark.parametrize("error_persists", [False, True])
@pytest.mark.parametrize(
    ("code", "bad_text"),
    [
        (
            "CL_PRODUCT_LOA_MARK",
            "Новые кредитные предложения — условия размещения средств компании.",
        ),
        (
            "CL_PRODUCT_DEP_MARK",
            "Доходность нового депозита может быть ниже доходности действующего договора компании.",
        ),
    ],
)
def test_semantic_text_error_does_not_hide_behind_correct_mechanism(
    context: AgentContext, draft: AnalysisDraft, error_persists: bool, code: str, bad_text: str
) -> None:
    # Scripted semantics: grounding cannot detect these saved ANALYZE failure shapes.
    context, corrected = contract_draft(context, draft, code)
    claims = tuple(
        claim.model_copy(update={"text": bad_text}) if claim.kind == "interpretation" else claim
        for claim in corrected.claims
    )
    bad = AnalysisDraft(hypotheses=corrected.hypotheses, claims=claims)
    assert verify_grounding(context, bad).passed
    diagnostic = VerifyDecision(
        action="revise_analysis",
        reason="claim:interpretation: убрать подмену стороны сделки или неизвестной базы сравнения.",
    )
    model = model_for(
        bad,
        drafts=(bad, bad if error_persists else corrected),
        reviews=(
            ReviewResult(decision=diagnostic),
            ReviewResult(
                decision=diagnostic
                if error_persists
                else VerifyDecision(action="finalize", reason="Scripted approval")
            ),
        ),
    )
    result = asyncio.run(run_agent(context, model, ScriptedTools()))
    assert result.correction_used and result.model_calls == 5 and result.tool_calls == 0
    assert model.feedbacks[1] is not None and model.feedbacks[1].decision == diagnostic
    assert result.status == ("insufficient_data" if error_persists else "finalized")
    assert result.draft == (None if error_persists else corrected)
