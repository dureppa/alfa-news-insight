"""Synthetic technical fixtures; not a demonstration of business insight quality."""

import pytest
from pydantic import ValidationError

from agent.contracts import (
    AgentContext,
    AnalysisDraft,
    Citation,
    Claim,
    CompanyProfile,
    EventContext,
    GroundingIssue,
    GroundingReport,
    Hypothesis,
    SourceFragment,
    VerifyAction,
    VerifyDecision,
)
from agent.verification import decide_after_verify, verify_grounding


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


def replace_claim(draft: AnalysisDraft, claim: Claim) -> AnalysisDraft:
    return AnalysisDraft(
        hypotheses=draft.hypotheses,
        claims=tuple(claim if item.id == claim.id else item for item in draft.claims),
    )


def test_personalized_draft_can_pass_without_bank_materials(
    context: AgentContext, draft: AnalysisDraft
) -> None:
    report = verify_grounding(context, draft)

    assert report.passed
    assert report.warnings == ()


def test_unknown_source_is_rejected_instead_of_fabricated(
    context: AgentContext, draft: AnalysisDraft
) -> None:
    claim = Claim(
        id="claim:event",
        kind="event_fact",
        text="Тестовое утверждение.",
        citations=(Citation(evidence_id="not-retrieved", quote="Текст"),),
    )

    report = verify_grounding(context, replace_claim(draft, claim))

    assert not report.passed
    assert any(issue.code == "unknown_evidence" for issue in report.issues)


def test_company_scope_cannot_be_changed_by_reusing_another_profile(
    context: AgentContext,
) -> None:
    with pytest.raises(ValidationError, match="must belong to this company"):
        CompanyProfile(company_id="another-company", facts=context.company.facts)


def test_duplicate_source_id_cannot_overwrite_a_company_fact(context: AgentContext) -> None:
    duplicate_event = SourceFragment(
        id="company:1",
        source_id="unit-test-event",
        kind="event_fact",
        text="Другой синтетический фрагмент с повторным ID.",
    )

    with pytest.raises(ValidationError, match="Evidence IDs must be unique"):
        AgentContext(
            company=context.company,
            event=EventContext(event_id="test-event", facts=(duplicate_event,)),
        )


def test_matching_text_from_the_wrong_source_kind_is_not_bank_position(
    context: AgentContext, draft: AnalysisDraft
) -> None:
    fragment = SourceFragment(
        id="bank:context",
        source_id="unit-test-document",
        kind="bank_context",
        text="Технический текст для проверки типа основания.",
        page=2,
    )
    context = AgentContext(company=context.company, event=context.event, bank_materials=(fragment,))
    bank_claim = Claim(
        id="claim:bank",
        kind="bank_position",
        text="Тестовое присвоение позиции.",
        citations=(Citation(evidence_id=fragment.id, quote=fragment.text),),
    )
    draft = AnalysisDraft(hypotheses=draft.hypotheses, claims=(*draft.claims, bank_claim))

    report = verify_grounding(context, draft)

    assert not report.passed
    assert any(issue.code == "wrong_evidence_kind" for issue in report.issues)


def test_explicit_bank_position_can_be_cited(context: AgentContext, draft: AnalysisDraft) -> None:
    fragment = SourceFragment(
        id="bank:position",
        source_id="unit-test-document",
        kind="bank_position",
        text="Синтетический текст для проверки явной атрибуции.",
    )
    context = AgentContext(company=context.company, event=context.event, bank_materials=(fragment,))
    bank_claim = Claim(
        id="claim:bank",
        kind="bank_position",
        text="Тестовое утверждение.",
        citations=(Citation(evidence_id=fragment.id, quote=fragment.text),),
    )

    report = verify_grounding(
        context, AnalysisDraft(hypotheses=draft.hypotheses, claims=(*draft.claims, bank_claim))
    )

    assert report.passed


def test_quote_check_preserves_unicode_and_line_breaks(
    context: AgentContext, draft: AnalysisDraft
) -> None:
    original = "💼 Синтетический\r\nтекст 12,5."
    event = SourceFragment(
        id="event:1", source_id="unit-test-event", kind="event_fact", text=original
    )
    context = AgentContext(
        company=context.company,
        event=EventContext(event_id="test-event", facts=(event,)),
    )
    modified_claim = Claim(
        id="claim:event",
        kind="event_fact",
        text="Тестовое утверждение.",
        citations=(Citation(evidence_id="event:1", quote="Синтетический\nтекст 12,5."),),
    )
    report = verify_grounding(context, replace_claim(draft, modified_claim))

    assert not report.passed
    assert any(issue.code == "quote_mismatch" for issue in report.issues)
    assert context.event.facts[0].text == original


def test_interpretation_must_cite_its_company_fact(
    context: AgentContext, draft: AnalysisDraft
) -> None:
    claim = Claim(
        id="claim:interpretation",
        kind="interpretation",
        text="Тестовое утверждение без основания о клиенте.",
        hypothesis_id="hypothesis:1",
        citations=(Citation(evidence_id="event:1", quote=context.event.facts[0].text),),
    )

    report = verify_grounding(context, replace_claim(draft, claim))

    assert not report.passed
    assert any(issue.code == "missing_hypothesis_evidence" for issue in report.issues)


def test_generic_event_summary_is_not_personalized_analysis(
    context: AgentContext, draft: AnalysisDraft
) -> None:
    report = verify_grounding(
        context, AnalysisDraft(hypotheses=draft.hypotheses, claims=(draft.claims[0],))
    )

    assert not report.passed
    assert sum(issue.code == "missing_claim_kind" for issue in report.issues) == 2


def test_unknown_hypothesis_is_rejected(context: AgentContext, draft: AnalysisDraft) -> None:
    original = draft.claims[2]
    claim = Claim(
        id=original.id,
        kind=original.kind,
        text=original.text,
        citations=original.citations,
        hypothesis_id="not-planned",
    )

    report = verify_grounding(context, replace_claim(draft, claim))

    assert not report.passed
    assert any(issue.code == "unknown_hypothesis" for issue in report.issues)


def test_hypothesis_cannot_use_a_news_fact_as_a_company_feature(
    context: AgentContext, draft: AnalysisDraft
) -> None:
    hypothesis = Hypothesis(
        id="hypothesis:1",
        mechanism="Тестовый механизм с неверным типом основания.",
        company_fact_ids=("event:1",),
        event_fact_ids=("event:1",),
    )

    report = verify_grounding(context, AnalysisDraft(hypotheses=(hypothesis,), claims=draft.claims))

    assert not report.passed
    assert any(issue.code == "wrong_evidence_kind" for issue in report.issues)


def test_ocr_warning_is_retained_separately_from_reference_validation(
    context: AgentContext, draft: AnalysisDraft
) -> None:
    fragment = SourceFragment(
        id="bank:position",
        source_id="unit-test-document",
        kind="bank_position",
        text="Технический OCR-фрагмент.",
        quality_warnings=("Тестовое предупреждение о числе.",),
    )
    context = AgentContext(company=context.company, event=context.event, bank_materials=(fragment,))
    bank_claim = Claim(
        id="claim:bank",
        kind="bank_position",
        text="Тестовое утверждение.",
        citations=(Citation(evidence_id=fragment.id, quote=fragment.text),),
    )

    report = verify_grounding(
        context, AnalysisDraft(hypotheses=draft.hypotheses, claims=(*draft.claims, bank_claim))
    )

    assert report.passed  # Verbatim text does not establish numeric correctness.
    assert len(report.warnings) == 1
    assert report.warnings[0].code == "ocr_warning"
    assert report.warnings[0].message == fragment.quality_warnings[0]


@pytest.mark.parametrize("correction_used", [False, True])
def test_failed_reference_check_blocks_publication(correction_used: bool) -> None:
    report = GroundingReport(
        issues=(
            GroundingIssue(code="unknown_evidence", location="claim:test", message="Test failure"),
        )
    )

    decision = decide_after_verify(
        report,
        VerifyDecision(action="finalize", reason="Synthetic proposed approval"),
        correction_used=correction_used,
    )

    assert decision.action == ("insufficient_data" if correction_used else "revise_analysis")


@pytest.mark.parametrize("action", ["refine_search", "revise_analysis"])
def test_search_and_revision_share_one_correction(action: VerifyAction) -> None:
    decision = decide_after_verify(
        GroundingReport(),
        VerifyDecision(action=action, reason="Synthetic correction request"),
        correction_used=True,
    )

    assert decision.action == "insufficient_data"


@pytest.mark.parametrize("action", ["not_relevant", "insufficient_data"])
def test_valid_references_do_not_force_a_card(action: VerifyAction) -> None:
    proposed = VerifyDecision(action=action, reason="Synthetic substantive decision")

    decision = decide_after_verify(GroundingReport(), proposed, correction_used=False)

    assert decision == proposed


def test_available_correction_and_valid_approval_remain_possible() -> None:
    for action in ("finalize", "refine_search", "revise_analysis"):
        proposed = VerifyDecision(action=action, reason="Synthetic substantive decision")
        assert decide_after_verify(GroundingReport(), proposed, correction_used=False) == proposed


def test_evidence_and_drafts_roundtrip_without_changing_raw_text(
    context: AgentContext, draft: AnalysisDraft
) -> None:
    assert AgentContext.model_validate_json(context.model_dump_json()) == context
    assert AnalysisDraft.model_validate_json(draft.model_dump_json()) == draft
