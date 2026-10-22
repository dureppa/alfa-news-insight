"""Model references resolve against one trusted snapshot, never against model text."""

import json
from datetime import date

import pytest
from pydantic import ValidationError

from agent.contracts import AgentContext, AnalysisDraft, SourceFragment
from agent.execution import AnalysisPlan
from agent.ports import ModelOutputError
from agent.verification import verify_grounding, verify_hypotheses
from agent.wire import EvidenceCatalog, WireDraft, WireReview


def test_wire_restores_original_ids_and_exact_unicode_text(
    context: AgentContext, wire_outputs: tuple[str, str, str]
) -> None:
    source = context.event.facts[0].model_copy(
        update={"text": "Два\u00a0слова.\nСноска¹ и 14%.", "published_at": date(2026, 10, 21)}
    )
    context = context.model_copy(
        update={"event": context.event.model_copy(update={"facts": (source,)})}
    )
    catalog = EvidenceCatalog(context)
    wire = catalog.context()
    assert wire.event.facts[0].text == source.text
    assert wire.event.facts[0].published_at == source.published_at
    assert "unit-test-event" not in wire.model_dump_json()
    assert "test-event" not in wire.model_dump_json()
    plan = catalog.decode_plan(AnalysisPlan.model_validate_json(wire_outputs[0]))
    assert plan.hypotheses[0].company_fact_ids == (context.company.facts[0].id,)
    assert plan.hypotheses[0].event_fact_ids == (source.id,)
    decoded = catalog.decode_draft(WireDraft.model_validate_json(wire_outputs[1]))
    assert decoded.claims[0].citations[0].evidence_id == source.id
    assert decoded.claims[0].citations[0].quote == source.text
    assert verify_grounding(context, decoded).passed
    assert catalog.encode_plan(plan).hypotheses[0].event_fact_ids == ("E1",)


def test_wire_round_trip_does_not_change_claim_text_or_context(
    context: AgentContext, draft: AnalysisDraft
) -> None:
    catalog = EvidenceCatalog(context)
    decoded = catalog.decode_draft(catalog.encode_draft(draft))
    assert decoded == draft
    assert context.company.facts[0].id == "company:1"
    assert context.event.facts[0].id == "event:1"


@pytest.mark.parametrize("reference", ["C99", "claim:company", "company:1", "E99"])
def test_unknown_or_original_id_cannot_bypass_reference_catalog(
    context: AgentContext, wire_outputs: tuple[str, str, str], reference: str
) -> None:
    raw = json.loads(wire_outputs[1])
    raw["claims"][1]["evidence_ids"] = [reference]
    with pytest.raises(ModelOutputError, match="Unknown evidence"):
        EvidenceCatalog(context).decode_draft(WireDraft.model_validate(raw))


def test_known_reference_of_wrong_kind_is_still_rejected(
    context: AgentContext, wire_outputs: tuple[str, str, str]
) -> None:
    raw = json.loads(wire_outputs[1])
    raw["hypotheses"][0]["company_fact_ids"] = ["E1"]
    raw["claims"][0]["kind"] = "bank_position"
    decoded = EvidenceCatalog(context).decode_draft(WireDraft.model_validate(raw))
    assert verify_hypotheses(context, decoded.hypotheses)[0].code == "wrong_evidence_kind"
    assert not verify_grounding(context, decoded).passed


def test_matching_quotes_do_not_prove_claim_semantics(
    context: AgentContext, wire_outputs: tuple[str, str, str]
) -> None:
    raw = json.loads(wire_outputs[1])
    raw["claims"][2]["text"] = "Неподтверждённое следствие для содержательного VERIFY."
    decoded = EvidenceCatalog(context).decode_draft(WireDraft.model_validate(raw))
    # This is intentionally only a structural pass, never a semantic verdict.
    assert verify_grounding(context, decoded).passed
    assert decoded.claims[2].text == raw["claims"][2]["text"]


def test_aliases_are_local_to_company_and_bank_snapshot(context: AgentContext) -> None:
    original = EvidenceCatalog(context)
    other = context.model_copy(
        update={
            "company": context.company.model_copy(
                update={
                    "company_id": "another-company",
                    "facts": (
                        context.company.facts[0].model_copy(
                            update={"id": "another:fact", "company_id": "another-company"}
                        ),
                    ),
                }
            )
        }
    )
    assert original.original("C1") == "company:1"
    assert EvidenceCatalog(other).original("C1") == "another:fact"
    bank = SourceFragment(
        id="bank:long-original-id",
        source_id="bank:source",
        kind="bank_context",
        text="Дословный банковский контекст.",
        published_at=date(2025, 1, 1),
        page=7,
        quality_warnings=("ocr_number",),
    )
    extended = context.model_copy(update={"bank_materials": (bank,), "audience_role": "risk"})
    updated = EvidenceCatalog(extended)
    assert updated.original("C1") == original.original("C1")
    assert updated.context().audience_role == "risk"
    assert updated.context().bank_materials[0].kind == "bank_context"
    assert updated.context().bank_materials[0].page == 7
    assert updated.context().bank_materials[0].quality_warnings == ("ocr_number",)
    review = updated.decode_review(
        WireReview.model_validate(
            {"action": "refine_search", "reason": "Read", "fetch": {"fragment_ids": ["B1"]}}
        )
    )
    assert review.fetch.fragment_ids == (bank.id,)
    with pytest.raises(ModelOutputError):
        original.original("B1")


@pytest.mark.parametrize(
    "raw",
    [
        {"decision": {"action": "finalize", "reason": "Wrong shape", "fetch": {}}},
        {"action": "finalize", "reason": "Test", "made_up": 1},
    ],
)
def test_wrong_review_shape_remains_an_error(raw: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        WireReview.model_validate(raw)


def test_flat_review_keeps_tool_and_semantic_decision_constraints(context: AgentContext) -> None:
    catalog = EvidenceCatalog(context)
    good = catalog.decode_review(WireReview(action="finalize", reason="Test"))
    assert good.decision.action == "finalize" and not good.fetch.has_work
    with pytest.raises(ValidationError):
        catalog.decode_review(WireReview(action="refine_search", reason="Missing fetch"))
    with pytest.raises(ValidationError):
        catalog.decode_review(
            WireReview.model_validate(
                {"action": "finalize", "reason": "Unexpected tool", "fetch": {"query": "bad"}}
            )
        )
