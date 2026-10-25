"""Bound new LLM outputs while leaving archived run contracts backward compatible."""

import logging
from typing import Annotated

from pydantic import Field, ValidationInfo, field_validator

from agent.contracts import (
    AgentContext,
    AgentModel,
    AnalysisDraft,
    Citation,
    Claim,
    Hypothesis,
    NonBlank,
    VerifyAction,
    VerifyDecision,
)
from agent.execution import AnalysisPlan, FetchRequest, ReviewResult
from agent.verification import verify_hypotheses

logger = logging.getLogger(__name__)


class CompactAnalysisPlan(AnalysisPlan):
    hypotheses: Annotated[tuple[Hypothesis, ...], Field(max_length=1)] = ()

    @field_validator("fetch")
    @classmethod
    def discard_unused_terminal_fetch(
        cls, fetch: FetchRequest, info: ValidationInfo
    ) -> FetchRequest:
        # Parse FETCH strictly first. Only a valid but unused request can be
        # discarded; conflicting hypotheses and malformed fields still fail.
        action = info.data.get("action")
        if (
            action in {"insufficient_data", "not_relevant"}
            and info.data.get("hypotheses") == ()
            and fetch.has_work
        ):
            logger.info("[PLAN] terminal_fetch_ignored action=%s", action)
            return FetchRequest()
        return fetch


class CompactAnalysisDraft(AnalysisDraft):
    hypotheses: Annotated[tuple[Hypothesis, ...], Field(min_length=1, max_length=1)]
    claims: Annotated[tuple[Claim, ...], Field(min_length=3, max_length=4)]


class InterpretationOutput(AgentModel):
    """LLM writes meaning; the adapter owns fact claims, quotes and identifiers."""

    mechanism: Annotated[NonBlank, Field(max_length=1200)]
    text: Annotated[NonBlank, Field(max_length=2000)]
    conditions: Annotated[tuple[NonBlank, ...], Field(max_length=5)] = ()
    missing_company_fields: Annotated[tuple[NonBlank, ...], Field(max_length=8)] = ()
    bank_evidence_ids: Annotated[tuple[NonBlank, ...], Field(max_length=3)] = ()


class ReviewOutput(AgentModel):
    """Flat wire format, distinct from the archived ReviewResult."""

    action: VerifyAction
    # Preserve the complete diagnostic, including its final requested action.
    # Conciseness is a prompt target; the wire still has a hard size bound.
    reason: Annotated[NonBlank, Field(max_length=1200)]
    fetch: FetchRequest = Field(default_factory=FetchRequest)

    def assemble(self) -> ReviewResult:
        return ReviewResult(
            decision=VerifyDecision(action=self.action, reason=self.reason), fetch=self.fetch
        )


def assemble_draft(
    context: AgentContext, plan: AnalysisPlan, output: InterpretationOutput
) -> AnalysisDraft:
    """Resolve only supplied sources; never repair or invent model evidence."""
    if plan.action != "analyze" or len(plan.hypotheses) != 1:
        raise ValueError("One planned hypothesis is required")
    if verify_hypotheses(context, plan.hypotheses):
        raise ValueError("Invalid planned evidence")
    if len(set(output.bank_evidence_ids)) != len(output.bank_evidence_ids):
        raise ValueError("Duplicate bank evidence")
    bank = {source.id: source for source in context.bank_materials}
    if any(source_id not in bank for source_id in output.bank_evidence_ids):
        raise ValueError("Bank evidence is not available")
    hypothesis = Hypothesis.model_validate(
        plan.hypotheses[0].model_dump()
        | {
            "mechanism": output.mechanism,
            "conditions": output.conditions,
            "missing_company_fields": output.missing_company_fields,
        }
    )
    sources = {
        source.id: source
        for source in (*context.company.facts, *context.event.facts, *context.bank_materials)
    }

    def citations(ids: tuple[str, ...]) -> tuple[Citation, ...]:
        return tuple(
            Citation(evidence_id=key, quote=sources[key].text) for key in dict.fromkeys(ids)
        )

    claims = [
        Claim(
            id="claim:event",
            kind="event_fact",
            text="\n".join(sources[key].text for key in hypothesis.event_fact_ids),
            citations=citations(hypothesis.event_fact_ids),
        ),
        Claim(
            id="claim:company",
            kind="company_fact",
            text="\n".join(sources[key].text for key in hypothesis.company_fact_ids),
            citations=citations(hypothesis.company_fact_ids),
        ),
        Claim(
            id="claim:interpretation",
            kind="interpretation",
            text=output.text,
            hypothesis_id=hypothesis.id,
            citations=citations(
                (
                    *hypothesis.company_fact_ids,
                    *hypothesis.event_fact_ids,
                    *output.bank_evidence_ids,
                )
            ),
        ),
    ]
    positions = tuple(key for key in output.bank_evidence_ids if bank[key].kind == "bank_position")
    if positions:
        claims.append(
            Claim(
                id="claim:bank",
                kind="bank_position",
                text="\n".join(bank[key].text for key in positions),
                citations=citations(positions),
            )
        )
    return AnalysisDraft(hypotheses=(hypothesis,), claims=tuple(claims))
