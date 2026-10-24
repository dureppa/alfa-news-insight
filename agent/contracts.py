"""Internal data exchanged by future tools and the analysis model.

Source records come from application adapters. A model may cite their IDs, but
must not create records or choose the company whose context it receives.
These objects are not the frontend/API response contract.
"""

from datetime import date
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

NonBlank = Annotated[str, Field(min_length=1, pattern=r"\S")]
AudienceRole = Literal["management", "finance", "risk"]
EvidenceKind = Literal["company_fact", "event_fact", "bank_position", "bank_context"]
ClaimKind = Literal["company_fact", "event_fact", "bank_position", "interpretation"]
VerifyAction = Literal[
    "finalize", "refine_search", "revise_analysis", "insufficient_data", "not_relevant"
]


class AgentModel(BaseModel):
    """Reject unexpected fields and keep run inputs immutable."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class LayoutOrigin(AgentModel):
    """Immutable coordinate basis, distinct from offsets in legacy raw page text."""

    layout_sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    block_ids: Annotated[tuple[NonBlank, ...], Field(min_length=1)]
    start: Annotated[int, Field(strict=True, ge=0)]
    end: Annotated[int, Field(strict=True, gt=0)]
    bbox: tuple[float, float, float, float]
    page_width: Annotated[float, Field(gt=0, allow_inf_nan=False)]
    page_height: Annotated[float, Field(gt=0, allow_inf_nan=False)]

    @model_validator(mode="after")
    def validate_region(self) -> Self:
        import math

        if self.end <= self.start or len(set(self.block_ids)) != len(self.block_ids):
            raise ValueError("Invalid block span")
        x0, y0, x1, y1 = self.bbox
        if not all(math.isfinite(v) for v in self.bbox) or not (
            0 <= x0 < x1 <= self.page_width + 0.1 and 0 <= y0 < y1 <= self.page_height + 0.1
        ):
            raise ValueError("Region must be within the source page")
        return self


class SourceFragment(AgentModel):
    """An existing source fragment, supplied by an application adapter.

    Text is preserved, including whitespace. `bank_position` is an explicit
    attribution supplied by the adapter, not inferred from a PDF's filename.
    Quality warnings are retained separately from relevance scores.
    """

    id: NonBlank
    source_id: NonBlank
    kind: EvidenceKind
    text: NonBlank
    company_id: NonBlank | None = None
    published_at: date | None = None
    page: Annotated[int, Field(strict=True, ge=1)] | None = None
    quality_warnings: tuple[NonBlank, ...] = ()
    origin: LayoutOrigin | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode="after")
    def validate_company_scope(self) -> Self:
        if self.kind == "company_fact" and self.company_id is None:
            raise ValueError("A company fact requires company_id")
        if self.kind != "company_fact" and self.company_id is not None:
            raise ValueError("Only company facts carry company_id in this contract")
        if self.origin is not None and (
            self.kind not in {"bank_context", "bank_position"}
            or self.page is None
            or self.origin.end - self.origin.start != len(self.text)
        ):
            raise ValueError("Layout origin must describe exactly this bank fragment")
        return self


class CompanyProfile(AgentModel):
    """Known facts only; missing or invalid fields are named explicitly."""

    company_id: NonBlank
    facts: tuple[SourceFragment, ...] = ()
    missing_fields: tuple[NonBlank, ...] = ()

    @model_validator(mode="after")
    def validate_facts(self) -> Self:
        for fact in self.facts:
            if fact.kind != "company_fact" or fact.company_id != self.company_id:
                raise ValueError("Profile facts must belong to this company")
        return self


class EventContext(AgentModel):
    """Prepared event facts; publication and occurrence dates are distinct."""

    event_id: NonBlank
    facts: Annotated[tuple[SourceFragment, ...], Field(min_length=1)]
    published_at: date | None = None
    occurred_at: date | None = None

    @model_validator(mode="after")
    def validate_facts(self) -> Self:
        if any(fact.kind != "event_fact" for fact in self.facts):
            raise ValueError("Event facts must have kind event_fact")
        return self


class AgentContext(AgentModel):
    """One company/event pair and the evidence actually retrieved for it."""

    company: CompanyProfile
    event: EventContext
    bank_materials: tuple[SourceFragment, ...] = ()
    relevance_reasons: tuple[NonBlank, ...] = ()
    audience_role: AudienceRole | None = None

    @model_validator(mode="after")
    def validate_sources(self) -> Self:
        if any(
            fragment.kind not in {"bank_position", "bank_context"}
            for fragment in self.bank_materials
        ):
            raise ValueError("Bank materials must have a bank evidence kind")
        fragments = (*self.company.facts, *self.event.facts, *self.bank_materials)
        ids = [fragment.id for fragment in fragments]
        if len(ids) != len(set(ids)):
            raise ValueError("Evidence IDs must be unique within a run")
        return self


class Hypothesis(AgentModel):
    """A proposed mechanism with explicit links to company and event facts."""

    id: NonBlank
    mechanism: NonBlank
    company_fact_ids: Annotated[tuple[NonBlank, ...], Field(min_length=1)]
    event_fact_ids: Annotated[tuple[NonBlank, ...], Field(min_length=1)]
    conditions: tuple[NonBlank, ...] = ()
    missing_company_fields: tuple[NonBlank, ...] = ()


class Citation(AgentModel):
    evidence_id: NonBlank
    quote: NonBlank


class Claim(AgentModel):
    """A draft statement. References alone do not prove its interpretation."""

    id: NonBlank
    kind: ClaimKind
    text: NonBlank
    citations: Annotated[tuple[Citation, ...], Field(min_length=1)]
    hypothesis_id: NonBlank | None = None

    @model_validator(mode="after")
    def validate_hypothesis_reference(self) -> Self:
        if self.kind == "interpretation" and self.hypothesis_id is None:
            raise ValueError("An interpretation requires hypothesis_id")
        if self.kind != "interpretation" and self.hypothesis_id is not None:
            raise ValueError("Only interpretations refer to hypotheses")
        return self


class AnalysisDraft(AgentModel):
    """Grounded statements before rendering into the existing API model."""

    hypotheses: Annotated[tuple[Hypothesis, ...], Field(min_length=1, max_length=2)]
    claims: Annotated[tuple[Claim, ...], Field(min_length=1)]

    @model_validator(mode="after")
    def validate_ids(self) -> Self:
        for items in (self.hypotheses, self.claims):
            ids = [item.id for item in items]
            if len(ids) != len(set(ids)):
                raise ValueError("Hypothesis and claim IDs must be unique in their collections")
        return self


class GroundingIssue(AgentModel):
    code: Literal[
        "unknown_evidence",
        "wrong_evidence_kind",
        "quote_mismatch",
        "unknown_hypothesis",
        "missing_hypothesis_evidence",
        "missing_claim_kind",
        "ocr_warning",
        "unsupported_contract_invariance",
    ]
    location: NonBlank
    message: NonBlank


class GroundingReport(AgentModel):
    issues: tuple[GroundingIssue, ...] = ()
    warnings: tuple[GroundingIssue, ...] = ()

    @property
    def passed(self) -> bool:
        """Reference and narrow publication checks passed; this is not full semantic approval."""
        return not self.issues


class VerifyDecision(AgentModel):
    """A proposed semantic decision, subject to the programmatic gate.

    Technical failures belong to execution error handling, not to a verdict
    about relevance or sufficiency of evidence.
    """

    action: VerifyAction
    reason: NonBlank
