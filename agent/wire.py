"""Small, strict model messages; original evidence and public contracts stay intact."""

from collections.abc import Callable
from datetime import date
from typing import Annotated

from pydantic import Field

from agent.contracts import (
    AgentContext,
    AgentModel,
    AnalysisDraft,
    AudienceRole,
    Citation,
    Claim,
    ClaimKind,
    EvidenceKind,
    Hypothesis,
    NonBlank,
    SourceFragment,
    VerifyAction,
    VerifyDecision,
)
from agent.execution import AnalysisPlan, FetchRequest, ReviewResult
from agent.ports import ModelOutputError


class WireEvidence(AgentModel):
    id: NonBlank
    kind: EvidenceKind
    text: NonBlank
    published_at: date | None
    page: int | None
    quality_warnings: tuple[str, ...]


class WireCompany(AgentModel):
    company_id: NonBlank
    facts: tuple[WireEvidence, ...]
    missing_fields: tuple[str, ...]


class WireEvent(AgentModel):
    facts: tuple[WireEvidence, ...]
    published_at: date | None
    occurred_at: date | None


class WireContext(AgentModel):
    company: WireCompany
    event: WireEvent
    bank_materials: tuple[WireEvidence, ...]
    relevance_reasons: tuple[str, ...]
    audience_role: AudienceRole | None


class WireClaim(AgentModel):
    id: NonBlank
    kind: ClaimKind
    text: NonBlank
    evidence_ids: Annotated[tuple[NonBlank, ...], Field(min_length=1)]
    hypothesis_id: NonBlank | None = None


class WireDraft(AgentModel):
    hypotheses: Annotated[tuple[Hypothesis, ...], Field(min_length=1, max_length=2)]
    claims: Annotated[tuple[WireClaim, ...], Field(min_length=1)]


class WireReview(AgentModel):
    action: VerifyAction
    reason: NonBlank
    fetch: FetchRequest = Field(default_factory=FetchRequest)


def _hypothesis(value: Hypothesis, translate: Callable[[str], str]) -> Hypothesis:
    return value.model_copy(
        update={
            "company_fact_ids": tuple(map(translate, value.company_fact_ids)),
            "event_fact_ids": tuple(map(translate, value.event_fact_ids)),
        }
    )


class EvidenceCatalog:
    """A fresh bijection for one context, never shared across companies or calls."""

    def __init__(self, context: AgentContext) -> None:
        self._context = context
        self._by_ref = {
            f"{prefix}{index}": source
            for prefix, sources in (
                ("C", context.company.facts),
                ("E", context.event.facts),
                ("B", context.bank_materials),
            )
            for index, source in enumerate(sources, start=1)
        }
        self._by_id = {source.id: ref for ref, source in self._by_ref.items()}

    def _source(self, ref: str) -> SourceFragment:
        try:
            return self._by_ref[ref]
        except KeyError:
            raise ModelOutputError("Unknown evidence reference in model response") from None

    def original(self, ref: str) -> str:
        return self._source(ref).id

    def reference(self, source_id: str) -> str:
        # Unknown references in an existing draft remain visibly unknown to VERIFY.
        return self._by_id.get(source_id, f"UNAVAILABLE:{source_id}")

    def context(self) -> WireContext:
        def evidence(source: SourceFragment) -> WireEvidence:
            return WireEvidence(
                id=self.reference(source.id),
                kind=source.kind,
                text=source.text,
                published_at=source.published_at,
                page=source.page,
                quality_warnings=source.quality_warnings,
            )

        context = self._context
        return WireContext(
            company=WireCompany(
                company_id=context.company.company_id,
                facts=tuple(map(evidence, context.company.facts)),
                missing_fields=context.company.missing_fields,
            ),
            event=WireEvent(
                facts=tuple(map(evidence, context.event.facts)),
                published_at=context.event.published_at,
                occurred_at=context.event.occurred_at,
            ),
            bank_materials=tuple(map(evidence, context.bank_materials)),
            relevance_reasons=tuple(dict.fromkeys(context.relevance_reasons)),
            audience_role=context.audience_role,
        )

    def _fetch(self, request: FetchRequest, translate: Callable[[str], str]) -> FetchRequest:
        return request.model_copy(
            update={"fragment_ids": tuple(map(translate, request.fragment_ids))}
        )

    def encode_plan(self, plan: AnalysisPlan) -> AnalysisPlan:
        return plan.model_copy(
            update={
                "hypotheses": tuple(_hypothesis(item, self.reference) for item in plan.hypotheses),
                "fetch": self._fetch(plan.fetch, self.reference),
            }
        )

    def decode_plan(self, plan: AnalysisPlan) -> AnalysisPlan:
        return plan.model_copy(
            update={
                "hypotheses": tuple(_hypothesis(item, self.original) for item in plan.hypotheses),
                "fetch": self._fetch(plan.fetch, self.original),
            }
        )

    def encode_draft(self, draft: AnalysisDraft) -> WireDraft:
        return WireDraft(
            hypotheses=tuple(_hypothesis(item, self.reference) for item in draft.hypotheses),
            claims=tuple(
                WireClaim(
                    id=claim.id,
                    kind=claim.kind,
                    text=claim.text,
                    evidence_ids=tuple(self.reference(c.evidence_id) for c in claim.citations),
                    hypothesis_id=claim.hypothesis_id,
                )
                for claim in draft.claims
            ),
        )

    def decode_draft(self, draft: WireDraft) -> AnalysisDraft:
        return AnalysisDraft(
            hypotheses=tuple(_hypothesis(item, self.original) for item in draft.hypotheses),
            claims=tuple(
                Claim(
                    id=claim.id,
                    kind=claim.kind,
                    text=claim.text,
                    citations=tuple(
                        Citation(evidence_id=self.original(ref), quote=self._source(ref).text)
                        for ref in claim.evidence_ids
                    ),
                    hypothesis_id=claim.hypothesis_id,
                )
                for claim in draft.claims
            ),
        )

    def decode_review(self, review: WireReview) -> ReviewResult:
        return ReviewResult(
            decision=VerifyDecision(action=review.action, reason=review.reason),
            fetch=self._fetch(review.fetch, self.original),
        )
