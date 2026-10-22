"""Controller tests use scripted adapters, never a paid model or real companies."""

import asyncio

import pytest

from agent.contracts import (
    AgentContext,
    AnalysisDraft,
    AudienceRole,
    Citation,
    Claim,
    CompanyProfile,
    GroundingReport,
    Hypothesis,
    SourceFragment,
    VerifyAction,
    VerifyDecision,
)
from agent.execution import (
    AnalysisPlan,
    FetchRequest,
    ReviewResult,
    RevisionFeedback,
    RunLimits,
)
from agent.runner import run_agent


class ScriptedModel:
    def __init__(
        self,
        plan: AnalysisPlan,
        drafts: tuple[AnalysisDraft, ...],
        reviews: tuple[ReviewResult, ...],
    ) -> None:
        self.plan_result = plan
        self.drafts = drafts
        self.reviews = reviews
        self.plan_calls = 0
        self.analyze_contexts: list[AgentContext] = []
        self.feedbacks: list[RevisionFeedback | None] = []
        self.previous_drafts: list[AnalysisDraft | None] = []
        self.groundings: list[GroundingReport] = []

    async def plan(self, context: AgentContext) -> AnalysisPlan:
        self.plan_calls += 1
        return self.plan_result

    async def analyze(
        self,
        context: AgentContext,
        plan: AnalysisPlan,
        *,
        previous_draft: AnalysisDraft | None,
        feedback: RevisionFeedback | None,
    ) -> AnalysisDraft:
        self.analyze_contexts.append(context)
        self.feedbacks.append(feedback)
        self.previous_drafts.append(previous_draft)
        return self.drafts[len(self.analyze_contexts) - 1]

    async def verify(
        self, context: AgentContext, draft: AnalysisDraft, grounding: GroundingReport
    ) -> ReviewResult:
        self.groundings.append(grounding)
        return self.reviews[len(self.groundings) - 1]


class ScriptedTools:
    def __init__(
        self,
        results: tuple[tuple[SourceFragment, ...], ...] = (),
        opened: tuple[SourceFragment, ...] = (),
    ) -> None:
        self.results = results
        self.opened = {fragment.id: fragment for fragment in opened}
        self.searches: list[FetchRequest] = []
        self.reads: list[str] = []

    async def search_bank_materials(self, request: FetchRequest) -> tuple[SourceFragment, ...]:
        self.searches.append(request)
        return self.results[len(self.searches) - 1] if self.results else ()

    async def get_source_fragment(self, fragment_id: str) -> SourceFragment:
        self.reads.append(fragment_id)
        return self.opened[fragment_id]


def review(action: VerifyAction, fetch: FetchRequest | None = None) -> ReviewResult:
    return ReviewResult(
        decision=VerifyDecision(
            action=action, reason="Synthetic assessment for controller testing"
        ),
        fetch=fetch or FetchRequest(),
    )


def model_for(
    draft: AnalysisDraft,
    *,
    fetch: FetchRequest | None = None,
    reviews: tuple[ReviewResult, ...] | None = None,
    drafts: tuple[AnalysisDraft, ...] | None = None,
) -> ScriptedModel:
    return ScriptedModel(
        AnalysisPlan(
            action="analyze",
            reason="Synthetic plan for controller testing",
            hypotheses=draft.hypotheses,
            fetch=fetch or FetchRequest(),
        ),
        drafts or (draft,),
        reviews or (review("finalize"),),
    )


def bank_fragment(text: str = "Синтетический поисковый фрагмент.") -> SourceFragment:
    return SourceFragment(
        id="bank:test", source_id="unit-test-bank-document", kind="bank_context", text=text, page=1
    )


def test_successful_run_skips_unneeded_tools(context: AgentContext, draft: AnalysisDraft) -> None:
    tools = ScriptedTools()
    result = asyncio.run(run_agent(context, model_for(draft), tools))

    assert result.status == "finalized"
    assert result.draft == draft
    assert result.model_calls == 3
    assert result.tool_calls == 0
    assert not result.correction_used
    assert not tools.searches and not tools.reads
    assert result.trace[-1].stage == "FINALIZE"


@pytest.mark.parametrize("action", ["not_relevant", "insufficient_data"])
def test_plan_can_stop_without_analysis(context: AgentContext, action: str) -> None:
    model = ScriptedModel(
        AnalysisPlan.model_validate({"action": action, "reason": "Synthetic terminal plan"}), (), ()
    )
    result = asyncio.run(run_agent(context, model, ScriptedTools()))

    assert result.status == action
    assert result.model_calls == 1
    assert result.draft is None and result.error is None
    assert not model.analyze_contexts


@pytest.mark.parametrize("role", [None, "management", "finance", "risk"])
def test_empty_profile_does_not_spend_model_calls(
    context: AgentContext, draft: AnalysisDraft, role: AudienceRole | None
) -> None:
    context = AgentContext(
        company=CompanyProfile(
            company_id=context.company.company_id, missing_fields=("test-field",)
        ),
        event=context.event,
        audience_role=role,
    )
    result = asyncio.run(run_agent(context, model_for(draft), ScriptedTools()))

    assert result.status == "insufficient_data"
    assert result.model_calls == 0
    assert result.draft is None


def test_refined_search_updates_evidence_then_stops_after_second_verify(
    context: AgentContext, draft: AnalysisDraft
) -> None:
    fragment = bank_fragment()
    model = model_for(
        draft,
        fetch=FetchRequest(query="initial test query"),
        drafts=(draft, draft),
        reviews=(
            review("refine_search", FetchRequest(query="specific test gap")),
            review("revise_analysis"),
        ),
    )
    tools = ScriptedTools(results=((), (fragment,)))

    result = asyncio.run(run_agent(context, model, tools))

    assert result.status == "insufficient_data"
    assert result.correction_used
    assert result.model_calls == 5 and result.tool_calls == 2
    assert [request.query for request in tools.searches] == [
        "initial test query",
        "specific test gap",
    ]
    assert model.analyze_contexts[1].bank_materials == (fragment,)
    assert model.previous_drafts == [None, draft]
    assert model.feedbacks[1] is not None
    assert result.draft is None


def test_revision_uses_existing_evidence_without_extra_search(
    context: AgentContext, draft: AnalysisDraft
) -> None:
    model = model_for(
        draft, drafts=(draft, draft), reviews=(review("revise_analysis"), review("finalize"))
    )
    result = asyncio.run(run_agent(context, model, ScriptedTools()))

    assert result.status == "finalized"
    assert result.correction_used and result.tool_calls == 0
    assert result.model_calls == 5
    assert model.feedbacks[1] is not None
    assert model.feedbacks[1].decision.action == "revise_analysis"


def test_model_approval_cannot_publish_broken_references(
    context: AgentContext, draft: AnalysisDraft
) -> None:
    bad_claim = Claim(
        id="claim:event",
        kind="event_fact",
        text="Синтетическое утверждение с неизвестным основанием.",
        citations=(Citation(evidence_id="never-retrieved", quote="Тестовая цитата"),),
    )
    broken = AnalysisDraft(hypotheses=draft.hypotheses, claims=(bad_claim, *draft.claims[1:]))
    model = model_for(
        broken, drafts=(broken, broken), reviews=(review("finalize"), review("finalize"))
    )

    result = asyncio.run(run_agent(context, model, ScriptedTools()))

    assert result.status == "insufficient_data" and result.draft is None
    assert result.grounding is not None and not result.grounding.passed
    assert result.model_calls == 5


def test_unknown_planned_company_fact_is_rejected_before_search(
    context: AgentContext, draft: AnalysisDraft
) -> None:
    model = model_for(draft, fetch=FetchRequest(query="must not execute"))
    model.plan_result = AnalysisPlan(
        action="analyze",
        reason="Synthetic invalid plan",
        fetch=model.plan_result.fetch,
        hypotheses=(
            Hypothesis(
                id="test-hypothesis",
                mechanism="Тестовый механизм.",
                company_fact_ids=("another-company-fact",),
                event_fact_ids=("event:1",),
            ),
        ),
    )
    tools = ScriptedTools()

    result = asyncio.run(run_agent(context, model, tools))

    assert result.status == "failed" and result.error is not None
    assert result.error.code == "invalid_response"
    assert result.model_calls == 1 and not tools.searches


def test_empty_search_is_a_successful_tool_result(
    context: AgentContext, draft: AnalysisDraft
) -> None:
    result = asyncio.run(
        run_agent(
            context, model_for(draft, fetch=FetchRequest(query="test query")), ScriptedTools()
        )
    )

    assert result.status == "finalized"
    assert result.tool_calls == 1
    assert result.context.bank_materials == ()


def test_opening_a_known_fragment_may_extend_its_context(
    context: AgentContext, draft: AnalysisDraft
) -> None:
    fragment = bank_fragment()
    extended = bank_fragment("Контекст до. " + fragment.text + " Контекст после.")
    context = AgentContext(company=context.company, event=context.event, bank_materials=(fragment,))
    tools = ScriptedTools(opened=(extended,))

    result = asyncio.run(
        run_agent(context, model_for(draft, fetch=FetchRequest(fragment_ids=(fragment.id,))), tools)
    )

    assert result.status == "finalized"
    assert result.context.bank_materials == (extended,)
    assert tools.reads == [fragment.id]
    assert context.bank_materials == (fragment,)  # Input was not mutated.


@pytest.mark.parametrize("role", [None, "management", "finance", "risk"])
def test_fetch_and_refinement_preserve_audience_and_company(
    context: AgentContext, draft: AnalysisDraft, role: AudienceRole | None
) -> None:
    context = context.model_copy(update={"audience_role": role})
    fragment = bank_fragment()
    extended = bank_fragment("До. " + fragment.text + " После.")
    model = model_for(
        draft,
        fetch=FetchRequest(query="synthetic search"),
        drafts=(draft, draft),
        reviews=(
            review("refine_search", FetchRequest(fragment_ids=(fragment.id,))),
            review("finalize"),
        ),
    )
    tools = ScriptedTools(results=((fragment,),), opened=(extended,))

    result = asyncio.run(run_agent(context, model, tools))

    assert result.status == "finalized" and result.correction_used
    assert result.model_calls == 5 and result.tool_calls == 2
    assert [item.bank_materials for item in model.analyze_contexts] == [
        (fragment,),
        (extended,),
    ]
    for item in (*model.analyze_contexts, result.context):
        assert item.audience_role == role
        assert item.company == context.company
        assert item.event == context.event
        assert item.relevance_reasons == context.relevance_reasons
    assert context.bank_materials == ()


def test_unknown_fragment_cannot_be_opened_by_guessing_an_id(
    context: AgentContext, draft: AnalysisDraft
) -> None:
    tools = ScriptedTools()
    result = asyncio.run(
        run_agent(context, model_for(draft, fetch=FetchRequest(fragment_ids=("unknown",))), tools)
    )

    assert result.status == "failed" and result.error is not None
    assert result.error.code == "invalid_response"
    assert not tools.reads and result.tool_calls == 0


def test_search_cannot_overwrite_company_evidence(
    context: AgentContext, draft: AnalysisDraft
) -> None:
    collision = SourceFragment(
        id="company:1",
        source_id="unit-test-document",
        kind="bank_context",
        text="Тестовая подмена.",
    )
    result = asyncio.run(
        run_agent(
            context,
            model_for(draft, fetch=FetchRequest(query="test query")),
            ScriptedTools(results=((collision,),)),
        )
    )

    assert result.status == "failed" and result.error is not None
    assert result.error.code == "invalid_response"
    assert result.context.company == context.company
    assert result.context.bank_materials == ()


def test_search_cannot_silently_replace_a_known_bank_source(
    context: AgentContext, draft: AnalysisDraft
) -> None:
    context = AgentContext(
        company=context.company, event=context.event, bank_materials=(bank_fragment(),)
    )
    changed = bank_fragment("Синтетический изменённый текст под прежним ID.")
    result = asyncio.run(
        run_agent(
            context,
            model_for(draft, fetch=FetchRequest(query="test query")),
            ScriptedTools(results=((changed,),)),
        )
    )

    assert result.status == "failed"
    assert result.context == context


def test_duplicate_unchanged_search_hit_does_not_duplicate_evidence(
    context: AgentContext, draft: AnalysisDraft
) -> None:
    fragment = bank_fragment()
    context = AgentContext(company=context.company, event=context.event, bank_materials=(fragment,))
    result = asyncio.run(
        run_agent(
            context,
            model_for(draft, fetch=FetchRequest(query="test query")),
            ScriptedTools(results=((fragment,),)),
        )
    )

    assert result.status == "finalized"
    assert result.context.bank_materials == (fragment,)


def test_adapter_failure_is_technical_and_does_not_leak_secrets(
    context: AgentContext, draft: AnalysisDraft
) -> None:
    class FailingTools(ScriptedTools):
        async def search_bank_materials(self, request: FetchRequest) -> tuple[SourceFragment, ...]:
            raise RuntimeError("Synthetic failure with secret=must-not-appear")

    result = asyncio.run(
        run_agent(context, model_for(draft, fetch=FetchRequest(query="test query")), FailingTools())
    )

    assert result.status == "failed" and result.error is not None
    assert result.error.code == "tool_error"
    assert "must-not-appear" not in result.model_dump_json()
    assert result.draft is None


def test_model_budget_stops_before_an_extra_provider_call(
    context: AgentContext, draft: AnalysisDraft
) -> None:
    model = model_for(draft)
    result = asyncio.run(
        run_agent(context, model, ScriptedTools(), limits=RunLimits(max_model_calls=2))
    )

    assert result.status == "failed" and result.error is not None
    assert result.error.code == "limit_exceeded"
    assert result.model_calls == 2 and not model.groundings


def test_tool_budget_stops_before_an_extra_read(
    context: AgentContext, draft: AnalysisDraft
) -> None:
    fragment = bank_fragment()
    tools = ScriptedTools(results=((fragment,),), opened=(fragment,))
    result = asyncio.run(
        run_agent(
            context,
            model_for(draft, fetch=FetchRequest(query="test query", fragment_ids=(fragment.id,))),
            tools,
            limits=RunLimits(max_tool_calls=1),
        )
    )

    assert result.status == "failed" and result.error is not None
    assert result.error.code == "limit_exceeded" and result.tool_calls == 1
    assert not tools.reads


def test_oversized_retrieval_stops_before_analysis(
    context: AgentContext, draft: AnalysisDraft
) -> None:
    model = model_for(draft, fetch=FetchRequest(query="test query"))
    tools = ScriptedTools(results=((bank_fragment("Синтетический текст. " * 1000),),))
    result = asyncio.run(
        run_agent(context, model, tools, limits=RunLimits(max_context_chars=10_000))
    )

    assert result.status == "failed" and result.error is not None
    assert result.error.code == "limit_exceeded"
    assert not model.analyze_contexts


@pytest.mark.parametrize("overall_timeout", [False, True])
def test_hung_model_is_cancelled_by_call_or_run_timeout(
    context: AgentContext, draft: AnalysisDraft, overall_timeout: bool
) -> None:
    class WaitingModel(ScriptedModel):
        async def plan(self, context: AgentContext) -> AnalysisPlan:
            await asyncio.Event().wait()
            raise AssertionError("The waiting model must be cancelled")

    base = model_for(draft)
    model = WaitingModel(base.plan_result, base.drafts, base.reviews)
    limits = RunLimits(
        call_timeout_seconds=1.0 if overall_timeout else 0.01,
        run_timeout_seconds=0.01 if overall_timeout else 1.0,
    )

    result = asyncio.run(run_agent(context, model, ScriptedTools(), limits=limits))

    assert result.status == "failed" and result.error is not None
    assert result.error.code == "timeout"
    assert result.draft is None


def test_caller_cancellation_is_not_relabelled_as_insufficient_data(
    context: AgentContext, draft: AnalysisDraft
) -> None:
    async def scenario() -> None:
        entered = asyncio.Event()

        class WaitingModel(ScriptedModel):
            async def plan(self, context: AgentContext) -> AnalysisPlan:
                entered.set()
                await asyncio.Event().wait()
                raise AssertionError("The waiting model must be cancelled")

        base = model_for(draft)
        model = WaitingModel(base.plan_result, base.drafts, base.reviews)
        task = asyncio.create_task(run_agent(context, model, ScriptedTools()))
        await entered.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(scenario())


def test_model_failure_is_not_a_semantic_rejection(
    context: AgentContext, draft: AnalysisDraft
) -> None:
    class FailingModel(ScriptedModel):
        async def plan(self, context: AgentContext) -> AnalysisPlan:
            raise RuntimeError("Synthetic provider error: token=must-not-appear")

    base = model_for(draft)
    result = asyncio.run(
        run_agent(
            context, FailingModel(base.plan_result, base.drafts, base.reviews), ScriptedTools()
        )
    )

    assert result.status == "failed" and result.error is not None
    assert result.error.code == "model_error"
    assert "must-not-appear" not in result.model_dump_json()


def test_malformed_model_output_is_revalidated(context: AgentContext, draft: AnalysisDraft) -> None:
    model = model_for(draft)
    model.plan_result = AnalysisPlan.model_construct(
        action="analyze", reason="Malformed synthetic output", hypotheses=()
    )

    result = asyncio.run(run_agent(context, model, ScriptedTools()))

    assert result.status == "failed" and result.error is not None
    assert result.error.code == "invalid_response"
    assert result.model_calls == 1


@pytest.mark.parametrize("change", ["source_id", "page", "quality_warnings"])
def test_opening_cannot_replace_document_provenance(
    context: AgentContext, draft: AnalysisDraft, change: str
) -> None:
    fragment = SourceFragment(
        id="bank:test",
        source_id="unit-test-bank-document",
        kind="bank_context",
        text="Синтетический поисковый фрагмент.",
        page=1,
        quality_warnings=("Synthetic OCR warning",),
    )
    replacement = SourceFragment(
        id=fragment.id,
        source_id="another-document" if change == "source_id" else fragment.source_id,
        kind=fragment.kind,
        text=fragment.text,
        page=2 if change == "page" else fragment.page,
        quality_warnings=() if change == "quality_warnings" else fragment.quality_warnings,
    )
    context = AgentContext(company=context.company, event=context.event, bank_materials=(fragment,))
    result = asyncio.run(
        run_agent(
            context,
            model_for(draft, fetch=FetchRequest(fragment_ids=(fragment.id,))),
            ScriptedTools(opened=(replacement,)),
        )
    )

    assert result.status == "failed"
    assert result.context.bank_materials == (fragment,)


def test_concurrent_runs_do_not_share_their_correction_budget(
    context: AgentContext, draft: AnalysisDraft
) -> None:
    async def scenario() -> None:
        corrected = model_for(
            draft, drafts=(draft, draft), reviews=(review("revise_analysis"), review("finalize"))
        )
        direct = model_for(draft)
        first, second = await asyncio.gather(
            run_agent(context, corrected, ScriptedTools()),
            run_agent(context, direct, ScriptedTools()),
        )
        assert first.status == second.status == "finalized"
        assert first.model_calls == 5 and first.correction_used
        assert second.model_calls == 3 and not second.correction_used

    asyncio.run(scenario())


@pytest.mark.parametrize("fixed", [True, False])
def test_semantic_review_can_block_correctly_cited_funding_claim(
    context: AgentContext, draft: AnalysisDraft, fixed: bool
) -> None:
    """A scripted verdict tests routing, not the LLM's economic understanding."""
    fact = context.company.facts[0].model_copy(
        update={"text": "Синтетический тест: в профиле отмечен депозитный продукт."}
    )
    context = context.model_copy(
        update={"company": context.company.model_copy(update={"facts": (fact,)})}
    )
    hypothesis = draft.hypotheses[0].model_copy(
        update={
            "mechanism": "Синтетический ошибочный вывод: депозит изменит структуру фондирования."
        }
    )
    claims = tuple(
        claim.model_copy(
            update={
                "citations": tuple(
                    citation.model_copy(update={"quote": fact.text})
                    if citation.evidence_id == fact.id
                    else citation
                    for citation in claim.citations
                ),
                "text": "Синтетический ошибочный вывод: депозит изменит структуру фондирования."
                if claim.kind == "interpretation"
                else claim.text,
            }
        )
        for claim in draft.claims
    )
    bad = draft.model_copy(update={"hypotheses": (hypothesis,), "claims": claims})
    good = bad.model_copy(
        update={
            "hypotheses": (
                hypothesis.model_copy(
                    update={
                        "mechanism": "Синтетический условный канал изменения доходности депозита."
                    }
                ),
            ),
            "claims": tuple(
                claim.model_copy(
                    update={
                        "text": "Синтетический условный вывод о доходности при пролонгации; срок неизвестен."
                    }
                )
                if claim.kind == "interpretation"
                else claim
                for claim in claims
            ),
        }
    )
    revision = ReviewResult(
        decision=VerifyDecision(
            action="revise_analysis",
            reason="claim:interpretation и hypothesis:1: депозит не доказывает изменение фондирования; сузить вывод до доходности при пролонгации.",
        )
    )
    model = model_for(
        bad,
        drafts=(bad, good if fixed else bad),
        reviews=(revision, review("finalize") if fixed else revision),
    )
    tools = ScriptedTools()
    result = asyncio.run(run_agent(context, model, tools))

    # Both drafts cite valid text. The semantic verdict must still control release.
    assert all(report.passed for report in model.groundings)
    assert model.previous_drafts == [None, bad]
    feedback = model.feedbacks[1]
    assert feedback is not None and feedback.decision == revision.decision
    assert feedback.grounding.passed
    assert result.correction_used and result.model_calls == 5
    assert result.tool_calls == 0 and not tools.searches
    if fixed:
        assert result.status == "finalized" and result.draft == good
    else:
        assert result.status == "insufficient_data" and result.draft is None
