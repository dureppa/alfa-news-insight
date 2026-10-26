"""Execution contracts shared by the controller and future API/tool adapters."""

from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from agent.contracts import (
    AgentContext,
    AgentModel,
    AnalysisDraft,
    GroundingReport,
    Hypothesis,
    NonBlank,
    VerifyAction,
    VerifyDecision,
)

Stage = Literal["PLAN", "FETCH", "ANALYZE", "VERIFY", "FINALIZE"]
ErrorCode = Literal[
    "model_error",
    "model_access",
    "model_unavailable",
    "tool_error",
    "invalid_response",
    "limit_exceeded",
    "timeout",
    "budget_exceeded",
]


class FetchRequest(AgentModel):
    """An optional search and/or opening of already retrieved bank fragments."""

    query: NonBlank | None = None
    limit: Annotated[int, Field(strict=True, ge=1, le=5)] = 5
    fragment_ids: Annotated[tuple[NonBlank, ...], Field(max_length=3)] = ()

    @model_validator(mode="after")
    def validate_ids(self) -> Self:
        if len(self.fragment_ids) != len(set(self.fragment_ids)):
            raise ValueError("Read requests must not repeat fragment IDs")
        return self

    @property
    def has_work(self) -> bool:
        return self.query is not None or bool(self.fragment_ids)


class AnalysisPlan(AgentModel):
    action: Literal["analyze", "not_relevant", "insufficient_data"]
    reason: NonBlank
    hypotheses: Annotated[tuple[Hypothesis, ...], Field(max_length=2)] = ()
    fetch: FetchRequest = Field(default_factory=FetchRequest)

    @model_validator(mode="after")
    def validate_action(self) -> Self:
        if self.action == "analyze" and not self.hypotheses:
            raise ValueError("Analysis requires at least one hypothesis")
        if self.action != "analyze" and (self.hypotheses or self.fetch.has_work):
            raise ValueError("A terminal plan must not request analysis or tools")
        ids = [item.id for item in self.hypotheses]
        if len(ids) != len(set(ids)):
            raise ValueError("Planned hypothesis IDs must be unique")
        return self


class ReviewResult(AgentModel):
    """Substantive assessment; an extra fetch must target a specific gap."""

    decision: VerifyDecision
    fetch: FetchRequest = Field(default_factory=FetchRequest)

    @model_validator(mode="after")
    def validate_fetch(self) -> Self:
        if (self.decision.action == "refine_search") != self.fetch.has_work:
            raise ValueError("Only refine_search requires a nonempty fetch request")
        return self


class RevisionFeedback(AgentModel):
    decision: VerifyDecision
    grounding: GroundingReport


class RunLimits(AgentModel):
    """Trusted application settings, never arguments selected by the model."""

    max_model_calls: Annotated[int, Field(strict=True, ge=1, le=6)] = 5
    max_tool_calls: Annotated[int, Field(strict=True, ge=1, le=8)] = 8
    max_context_chars: Annotated[int, Field(strict=True, ge=1)] = 40_000
    call_timeout_seconds: Annotated[float, Field(gt=0, allow_inf_nan=False)] = 60.0
    run_timeout_seconds: Annotated[float, Field(gt=0, allow_inf_nan=False)] = 240.0


class TraceEvent(AgentModel):
    stage: Stage
    operation: NonBlank
    status: Literal["started", "completed", "failed"]
    evidence_ids: tuple[NonBlank, ...] = ()
    action: VerifyAction | None = None
    issue_codes: tuple[NonBlank, ...] = ()


class RunError(AgentModel):
    code: ErrorCode
    stage: Stage
    operation: NonBlank
    message: NonBlank


class RunResult(AgentModel):
    """Internal result. Only finalized results may expose an analysis draft.

    Finalization here makes a candidate available to the caller; it does not
    publish a frontend card or establish the accuracy of the model's reasoning.
    """

    status: Literal["finalized", "not_relevant", "insufficient_data", "failed"]
    context: AgentContext
    trace: tuple[TraceEvent, ...]
    model_calls: Annotated[int, Field(strict=True, ge=0)]
    tool_calls: Annotated[int, Field(strict=True, ge=0)]
    correction_used: bool
    elapsed_ms: Annotated[int, Field(strict=True, ge=0)]
    draft: AnalysisDraft | None = None
    grounding: GroundingReport | None = None
    decision: VerifyDecision | None = None
    error: RunError | None = None

    @model_validator(mode="after")
    def validate_outcome(self) -> Self:
        if self.status == "failed":
            if self.error is None or self.draft is not None or self.decision is not None:
                raise ValueError("Failed runs require an error and cannot return a draft/decision")
            return self
        if self.error is not None or self.decision is None:
            raise ValueError("Semantic outcomes require a decision and no execution error")
        if self.status == "finalized":
            if (
                self.decision.action != "finalize"
                or self.draft is None
                or self.grounding is None
                or not self.grounding.passed
            ):
                raise ValueError("Finalization requires a verified draft and finalize decision")
        elif self.draft is not None or self.decision.action != self.status:
            raise ValueError("Rejected runs cannot expose a draft and must match their decision")
        return self
