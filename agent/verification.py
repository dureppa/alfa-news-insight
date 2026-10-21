"""Reference checks and the shared one-correction rule.

No LLM, network, OCR or database access. The checks cannot establish economic
causality, accuracy of OCR numbers, or whether a quote entails a draft claim.
"""

from agent.contracts import (
    AgentContext,
    AnalysisDraft,
    ClaimKind,
    EvidenceKind,
    GroundingIssue,
    GroundingReport,
    Hypothesis,
    SourceFragment,
    VerifyDecision,
)

_EXPECTED_KINDS: dict[ClaimKind, frozenset[EvidenceKind]] = {
    "event_fact": frozenset({"event_fact"}),
    "company_fact": frozenset({"company_fact"}),
    "bank_position": frozenset({"bank_position"}),
    "interpretation": frozenset({"event_fact", "company_fact", "bank_position", "bank_context"}),
}


def verify_grounding(context: AgentContext, draft: AnalysisDraft) -> GroundingReport:
    """Check references against the exact evidence supplied for this run."""
    sources = {
        source.id: source
        for source in (*context.company.facts, *context.event.facts, *context.bank_materials)
    }
    hypotheses = {hypothesis.id: hypothesis for hypothesis in draft.hypotheses}
    issues: list[GroundingIssue] = []
    warnings: list[GroundingIssue] = []
    warned_sources: set[str] = set()

    issues.extend(verify_hypotheses(context, draft.hypotheses))

    for claim in draft.claims:
        location = f"claim:{claim.id}"
        for citation in claim.citations:
            issues.extend(
                _check_reference(
                    sources, citation.evidence_id, _EXPECTED_KINDS[claim.kind], location
                )
            )
            source = sources.get(citation.evidence_id)
            if source is None:
                continue
            if citation.quote not in source.text:
                issues.append(
                    GroundingIssue(
                        code="quote_mismatch",
                        location=location,
                        message=f"Quote does not occur verbatim in {source.id}",
                    )
                )
            if source.quality_warnings and source.id not in warned_sources:
                warnings.append(
                    GroundingIssue(
                        code="ocr_warning",
                        location=f"evidence:{source.id}",
                        message="; ".join(source.quality_warnings),
                    )
                )
                warned_sources.add(source.id)

        if claim.kind != "interpretation":
            continue
        linked_hypothesis = hypotheses.get(claim.hypothesis_id or "")
        if linked_hypothesis is None:
            issues.append(
                GroundingIssue(
                    code="unknown_hypothesis",
                    location=location,
                    message="Interpretation refers to a hypothesis outside this draft",
                )
            )
            continue
        required_sources = {*linked_hypothesis.company_fact_ids, *linked_hypothesis.event_fact_ids}
        cited_sources = {citation.evidence_id for citation in claim.citations}
        missing_sources = required_sources - cited_sources
        if missing_sources:
            issues.append(
                GroundingIssue(
                    code="missing_hypothesis_evidence",
                    location=location,
                    message="Interpretation must cite its company and event facts: "
                    + ", ".join(sorted(missing_sources)),
                )
            )

    kinds = {claim.kind for claim in draft.claims}
    for required_kind in ("event_fact", "company_fact", "interpretation"):
        if required_kind not in kinds:
            issues.append(
                GroundingIssue(
                    code="missing_claim_kind",
                    location="draft",
                    message=f"Personalized analysis requires {required_kind}",
                )
            )

    return GroundingReport(issues=tuple(issues), warnings=tuple(warnings))


def verify_hypotheses(
    context: AgentContext, hypotheses: tuple[Hypothesis, ...]
) -> tuple[GroundingIssue, ...]:
    """Validate planned company/event links before any retrieval is attempted."""
    sources = {
        source.id: source
        for source in (*context.company.facts, *context.event.facts, *context.bank_materials)
    }
    issues: list[GroundingIssue] = []
    for hypothesis in hypotheses:
        for source_id in hypothesis.company_fact_ids:
            issues.extend(
                _check_reference(
                    sources, source_id, frozenset({"company_fact"}), f"hypothesis:{hypothesis.id}"
                )
            )
        for source_id in hypothesis.event_fact_ids:
            issues.extend(
                _check_reference(
                    sources, source_id, frozenset({"event_fact"}), f"hypothesis:{hypothesis.id}"
                )
            )

    return tuple(issues)


def _check_reference(
    sources: dict[str, SourceFragment],
    source_id: str,
    expected_kinds: frozenset[EvidenceKind],
    location: str,
) -> tuple[GroundingIssue, ...]:
    source = sources.get(source_id)
    if source is None:
        return (
            GroundingIssue(
                code="unknown_evidence",
                location=location,
                message=f"Evidence is not available in this run: {source_id}",
            ),
        )
    if source.kind not in expected_kinds:
        return (
            GroundingIssue(
                code="wrong_evidence_kind",
                location=location,
                message=f"Evidence kind {source.kind} cannot support this reference: {source_id}",
            ),
        )
    return ()


def decide_after_verify(
    report: GroundingReport,
    proposed: VerifyDecision,
    *,
    correction_used: bool,
) -> VerifyDecision:
    """Gate a semantic decision; both correction routes share one budget.

    The caller must supply a substantive assessment. Passing reference checks
    alone never creates a finalize decision. OCR warnings still require that
    assessment; this function does not validate numeric claims or dates.
    """
    if proposed.action == "finalize" and not report.passed:
        return VerifyDecision(
            action="insufficient_data" if correction_used else "revise_analysis",
            reason="Reference checks failed; "
            + ("the shared correction is exhausted" if correction_used else "revise the draft"),
        )
    if correction_used and proposed.action in {"refine_search", "revise_analysis"}:
        return VerifyDecision(
            action="insufficient_data",
            reason="The single shared correction has already been used",
        )
    return proposed
