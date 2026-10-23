"""Regressions for the U_92 fact-link and U_264 nested-fetch failure shapes."""

import pytest
from pydantic import ValidationError

from agent.contracts import AgentContext, AnalysisDraft, SourceFragment
from agent.execution import AnalysisPlan, ReviewResult, RevisionFeedback
from agent.generation import InterpretationOutput, ReviewOutput, assemble_draft
from agent.verification import verify_grounding


def test_builder_owns_fact_links_and_verbatim_quotes(
    context: AgentContext, draft: AnalysisDraft
) -> None:
    plan = AnalysisPlan(action="analyze", reason="Test", hypotheses=draft.hypotheses)
    output = InterpretationOutput(
        mechanism="Conditional mechanism", text="Conditional interpretation"
    )
    built = assemble_draft(context, plan, output)
    assert verify_grounding(context, built).passed
    assert built.claims[0].text == context.event.facts[0].text
    assert built.claims[1].text == context.company.facts[0].text
    assert all(c.hypothesis_id is None for c in built.claims[:2])
    assert built.claims[2].hypothesis_id == plan.hypotheses[0].id
    assert AnalysisDraft.model_validate_json(built.model_dump_json()) == built
    # U_92: fact hypothesis_id is no longer a field the generator can set.
    with pytest.raises(ValidationError):
        InterpretationOutput.model_validate(output.model_dump() | {"hypothesis_id": "h1"})


def test_review_is_flat_and_does_not_repair_legacy_nested_fetch() -> None:
    bad = {
        "decision": {"action": "revise_analysis", "reason": "Unsupported guarantee", "fetch": {}}
    }
    with pytest.raises(ValidationError):
        ReviewResult.model_validate(bad)
    with pytest.raises(ValidationError):
        ReviewOutput.model_validate(bad)
    result = ReviewOutput(action="revise_analysis", reason="Unsupported guarantee").assemble()
    assert result.decision.action == "revise_analysis" and not result.fetch.has_work
    with pytest.raises(ValidationError):
        ReviewOutput(action="refine_search", reason="Missing source").assemble()


@pytest.mark.parametrize("ids", [("unknown",), ("bank:1", "bank:1")])
def test_builder_rejects_unknown_and_duplicate_bank_ids(
    context: AgentContext, draft: AnalysisDraft, ids: tuple[str, ...]
) -> None:
    with pytest.raises(ValueError):
        assemble_draft(
            context,
            AnalysisPlan(action="analyze", reason="Test", hypotheses=draft.hypotheses),
            InterpretationOutput(mechanism="Test", text="Test", bank_evidence_ids=ids),
        )


def test_bank_context_does_not_become_bank_position(
    context: AgentContext, draft: AnalysisDraft
) -> None:
    source = SourceFragment(
        id="bank:1",
        source_id="pdf",
        kind="bank_context",
        text="Context only",
        quality_warnings=("OCR warning",),
    )
    context = context.model_copy(update={"bank_materials": (source,)})
    plan = AnalysisPlan(action="analyze", reason="Test", hypotheses=draft.hypotheses)
    output = InterpretationOutput(mechanism="Test", text="Test", bank_evidence_ids=(source.id,))
    result = assemble_draft(context, plan, output)
    assert len(result.claims) == 3
    assert verify_grounding(context, result).warnings
    context = context.model_copy(
        update={"bank_materials": (source.model_copy(update={"kind": "bank_position"}),)}
    )
    result = assemble_draft(context, plan, output)
    assert result.claims[-1].kind == "bank_position"
    assert verify_grounding(context, result).passed


@pytest.mark.parametrize("length", [600, 647, 1200])
def test_review_preserves_diagnostic_and_final_action(
    context: AgentContext, draft: AnalysisDraft, length: int
) -> None:
    # A modest overrun must not lose the final action or trigger a paid repair call.
    action = " Действие: удалить неподтверждённую гарантию, сохранив неизвестные условия."
    reason = "Н" * (length - len(action)) + action
    review = ReviewOutput(action="revise_analysis", reason=reason).assemble()
    feedback = RevisionFeedback(
        decision=review.decision, grounding=verify_grounding(context, draft)
    )
    assert len(reason) == length
    assert feedback.decision.reason == reason
    assert feedback.decision.action == "revise_analysis"


def test_bounded_review_wire_does_not_invalidate_archived_feedback() -> None:
    # New outputs fail closed, but historical reviews retain their original text.
    long_reason = "x" * 1201
    with pytest.raises(ValidationError):
        ReviewOutput(action="revise_analysis", reason=long_reason)
    archived = ReviewResult.model_validate(
        {
            "decision": {"action": "revise_analysis", "reason": long_reason},
        }
    )
    assert archived.decision.reason == long_reason
