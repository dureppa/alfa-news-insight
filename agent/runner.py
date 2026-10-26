"""A bounded PLAN–FETCH–ANALYZE–VERIFY–FINALIZE controller.

State belongs to one invocation, not to model output or a global object. The
controller only receives already scoped company/event facts. Bank retrieval
cannot replace them. No live provider or database adapter is implemented here.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from functools import partial
from time import perf_counter
from typing import Literal

from pydantic import ValidationError

from agent.contracts import (
    AgentContext,
    AgentModel,
    AnalysisDraft,
    GroundingReport,
    SourceFragment,
    VerifyDecision,
)
from agent.execution import (
    AnalysisPlan,
    ErrorCode,
    FetchRequest,
    ReviewResult,
    RevisionFeedback,
    RunError,
    RunLimits,
    RunResult,
    Stage,
    TraceEvent,
)
from agent.failures import model_failure_code
from agent.ports import (
    AnalysisModel,
    BankTools,
    ModelBudgetExceededError,
    ModelOutputError,
    ModelTruncatedOutputError,
)
from agent.publication_checks import publication_checks
from agent.verification import decide_after_verify, verify_hypotheses

logger = logging.getLogger(__name__)


class _RunError(Exception):
    def __init__(self, code: ErrorCode, *, truncated: bool = False) -> None:
        self.code = code
        self.truncated = truncated
        super().__init__(code)


@dataclass
class _State:
    context: AgentContext
    limits: RunLimits
    started: float = field(default_factory=perf_counter)
    stage: Stage = "PLAN"
    operation: str = "validate_context"
    model_calls: int = 0
    tool_calls: int = 0
    correction_used: bool = False
    verify_recovery_used: bool = False
    trace: list[TraceEvent] = field(default_factory=list)


async def run_agent(
    context: AgentContext,
    model: AnalysisModel,
    tools: BankTools,
    *,
    limits: RunLimits | None = None,
) -> RunResult:
    """Execute one pair; surface sanitized errors and propagate cancellation."""
    state = _State(context=context, limits=limits or RunLimits())
    try:
        async with asyncio.timeout(state.limits.run_timeout_seconds):
            return await _execute(state, model, tools)
    except TimeoutError:
        logger.info(
            "[%s] timeout scope=run seconds=%s", state.stage, state.limits.run_timeout_seconds
        )
        return _failed(state, "timeout")
    except _RunError as error:
        return _failed(state, error.code)
    except (ValidationError, TypeError, AttributeError):
        return _failed(state, "invalid_response")


async def _execute(state: _State, model: AnalysisModel, tools: BankTools) -> RunResult:
    _check_size(state, state.context)
    if not state.context.company.facts:
        return _finish(
            state,
            VerifyDecision(
                action="insufficient_data", reason="No confirmed company facts are available"
            ),
        )

    raw_plan = await _invoke(state, "PLAN", "plan", "model", lambda: model.plan(state.context))
    plan = AnalysisPlan.model_validate(raw_plan.model_dump())
    _check_size(state, plan)
    if plan.action != "analyze":
        return _finish(state, VerifyDecision(action=plan.action, reason=plan.reason))
    if verify_hypotheses(state.context, plan.hypotheses):
        raise _RunError("invalid_response")

    await _fetch(state, tools, plan.fetch)
    draft = await _analyze(state, model, plan, previous_draft=None, feedback=None)
    for _ in range(2):
        state.stage, state.operation = "VERIFY", "verify_grounding"
        grounding = publication_checks(state.context, draft)
        logger.info(
            "[VERIFY] grounding issues=%s",
            ",".join(issue.code for issue in grounding.issues) or "none",
        )
        state.trace.append(
            TraceEvent(
                stage="VERIFY",
                operation="verify_grounding",
                status="completed",
                issue_codes=tuple(issue.code for issue in grounding.issues),
            )
        )
        _check_size(state, state.context, draft, grounding)
        raw_review = await _verify(state, model, draft, grounding)
        review = ReviewResult.model_validate(raw_review.model_dump())
        _check_size(state, review)
        decision = decide_after_verify(
            grounding, review.decision, correction_used=state.correction_used
        )
        logger.info(
            "[VERIFY] decision=%s grounding_issues=%d correction_used=%s",
            decision.action,
            len(grounding.issues),
            state.correction_used,
        )
        state.trace.append(
            TraceEvent(
                stage="VERIFY",
                operation="decide_after_verify",
                status="completed",
                action=decision.action,
            )
        )
        if decision.action in {"finalize", "not_relevant", "insufficient_data"}:
            return _finish(state, decision, draft=draft, grounding=grounding)

        state.correction_used = True
        if decision.action == "refine_search":
            await _fetch(state, tools, review.fetch)
        draft = await _analyze(
            state,
            model,
            plan,
            previous_draft=draft,
            feedback=RevisionFeedback(decision=decision, grounding=grounding),
        )
    raise RuntimeError("The verification gate allowed more than one correction")


async def _verify(
    state: _State, model: AnalysisModel, draft: AnalysisDraft, grounding: GroundingReport
) -> ReviewResult:
    try:
        return await _invoke(
            state,
            "VERIFY",
            "verify",
            "model",
            partial(model.verify, state.context, draft, grounding),
        )
    except _RunError as error:
        if (
            not error.truncated
            or state.verify_recovery_used
            or state.model_calls >= state.limits.max_model_calls
        ):
            raise
        state.verify_recovery_used = True
        state.trace.append(
            TraceEvent(
                stage="VERIFY",
                operation="verify",
                status="failed",
                issue_codes=("truncated_output",),
            )
        )
        logger.info("[VERIFY] truncated_output retry=1 same_draft=true operation=verify_recovery")
        return await _invoke(
            state,
            "VERIFY",
            "verify_recovery",
            "model",
            partial(model.verify, state.context, draft, grounding, retry_after_truncation=True),
        )


async def _analyze(
    state: _State,
    model: AnalysisModel,
    plan: AnalysisPlan,
    *,
    previous_draft: AnalysisDraft | None,
    feedback: RevisionFeedback | None,
) -> AnalysisDraft:
    state.stage, state.operation = "ANALYZE", "analyze"
    _check_size(state, state.context, plan, previous_draft, feedback)
    raw_draft = await _invoke(
        state,
        "ANALYZE",
        "analyze",
        "model",
        lambda: model.analyze(
            state.context, plan, previous_draft=previous_draft, feedback=feedback
        ),
    )
    draft = AnalysisDraft.model_validate(raw_draft.model_dump())
    _check_size(state, draft)
    return draft


async def _fetch(state: _State, tools: BankTools, request: FetchRequest) -> None:
    if not request.has_work:
        return
    state.stage, state.operation = "FETCH", "validate_fetch"
    _check_size(state, request)
    if request.query is not None:
        found = await _invoke(
            state,
            "FETCH",
            "search_bank_materials",
            "tool",
            lambda: tools.search_bank_materials(request),
        )
        if len(found) > request.limit:
            raise _RunError("invalid_response")
        for raw_fragment in found:
            fragment = SourceFragment.model_validate(raw_fragment.model_dump())
            _merge_fragment(state, fragment, opened=False)

    for fragment_id in request.fragment_ids:
        if not any(fragment.id == fragment_id for fragment in state.context.bank_materials):
            raise _RunError("invalid_response")
        raw_fragment = await _invoke(
            state,
            "FETCH",
            "get_source_fragment",
            "tool",
            partial(tools.get_source_fragment, fragment_id),
        )
        fragment = SourceFragment.model_validate(raw_fragment.model_dump())
        if fragment.id != fragment_id:
            raise _RunError("invalid_response")
        _merge_fragment(state, fragment, opened=True)


def _merge_fragment(state: _State, fragment: SourceFragment, *, opened: bool) -> None:
    if fragment.kind not in {"bank_context", "bank_position"}:
        raise _RunError("invalid_response")
    bank_sources = {item.id: item for item in state.context.bank_materials}
    old = bank_sources.get(fragment.id)
    # Opening may extend context, but must preserve document/page, attribution,
    # date, warnings and the original retrieved text.
    if (
        old is not None
        and old != fragment
        and (
            not opened
            or old.model_dump(exclude={"text"}) != fragment.model_dump(exclude={"text"})
            or old.text not in fragment.text
        )
    ):
        raise _RunError("invalid_response")
    bank_sources[fragment.id] = fragment
    # Replace only bank evidence: role and all other scoped input fields survive FETCH.
    # Revalidate instead of model_copy(update=...), which bypasses Pydantic validation.
    updated = AgentContext.model_validate(
        state.context.model_dump() | {"bank_materials": tuple(bank_sources.values())}
    )
    _check_size(state, updated)
    state.context = updated
    state.trace.append(
        TraceEvent(
            stage="FETCH",
            operation="accept_fragment",
            status="completed",
            evidence_ids=(fragment.id,),
        )
    )


async def _invoke[T](
    state: _State,
    stage: Stage,
    operation: str,
    kind: Literal["model", "tool"],
    call: Callable[[], Awaitable[T]],
) -> T:
    state.stage, state.operation = stage, operation
    logger.info("[%s] %s started", stage, operation)
    if kind == "model":
        if state.model_calls >= state.limits.max_model_calls:
            raise _RunError("limit_exceeded")
        state.model_calls += 1
    else:
        if state.tool_calls >= state.limits.max_tool_calls:
            raise _RunError("limit_exceeded")
        state.tool_calls += 1
    state.trace.append(TraceEvent(stage=stage, operation=operation, status="started"))
    try:
        async with asyncio.timeout(state.limits.call_timeout_seconds):
            result = await call()
    except TimeoutError:
        logger.info("[%s] timeout scope=call seconds=%s", stage, state.limits.call_timeout_seconds)
        raise _RunError("timeout") from None
    except ModelBudgetExceededError:
        raise _RunError("budget_exceeded") from None
    except ModelTruncatedOutputError:
        raise _RunError("invalid_response", truncated=True) from None
    except (ValidationError, ModelOutputError):
        raise _RunError("invalid_response") from None
    except Exception as error:
        if kind == "model" and (code := model_failure_code(error)) is not None:
            raise _RunError(code) from None
        # Do not expose adapter exceptions: they may contain credentials/URLs.
        # asyncio.CancelledError derives from BaseException and propagates.
        raise _RunError("model_error" if kind == "model" else "tool_error") from None
    state.trace.append(TraceEvent(stage=stage, operation=operation, status="completed"))
    logger.info("[%s] %s completed", stage, operation)
    return result


def _check_size(state: _State, *inputs: AgentModel | None) -> None:
    size = sum(len(item.model_dump_json()) for item in inputs if item is not None)
    if size > state.limits.max_context_chars:
        raise _RunError("limit_exceeded")


def _finish(
    state: _State,
    decision: VerifyDecision,
    *,
    draft: AnalysisDraft | None = None,
    grounding: GroundingReport | None = None,
) -> RunResult:
    status: Literal["finalized", "not_relevant", "insufficient_data"]
    if decision.action == "finalize":
        status = "finalized"
    elif decision.action == "not_relevant":
        status = "not_relevant"
    elif decision.action == "insufficient_data":
        status = "insufficient_data"
    else:
        raise RuntimeError("A corrective action cannot terminate a run")
    state.trace.append(
        TraceEvent(stage="FINALIZE", operation="finish", status="completed", action=decision.action)
    )
    logger.info(
        "[FINALIZE] status=%s model_calls=%d tool_calls=%d",
        status,
        state.model_calls,
        state.tool_calls,
    )
    return RunResult(
        status=status,
        context=state.context,
        draft=draft if status == "finalized" else None,
        grounding=grounding,
        decision=decision,
        trace=tuple(state.trace),
        model_calls=state.model_calls,
        tool_calls=state.tool_calls,
        correction_used=state.correction_used,
        elapsed_ms=max(0, round((perf_counter() - state.started) * 1000)),
    )


def _failed(state: _State, code: ErrorCode) -> RunResult:
    logger.warning("[%s] %s failed code=%s", state.stage, state.operation, code)
    messages: dict[ErrorCode, str] = {
        "model_error": "The model adapter failed",
        "model_access": "Model service authentication or authorization failed",
        "model_unavailable": "The model service is temporarily unavailable",
        "tool_error": "The tool adapter failed",
        "invalid_response": "An adapter response violated the execution contract",
        "limit_exceeded": "An execution limit was reached",
        "timeout": "An operation or the run exceeded its time limit",
        "budget_exceeded": "The shared gateway budget is exhausted; reset is at 03:00 Moscow time",
    }
    state.trace.append(TraceEvent(stage=state.stage, operation=state.operation, status="failed"))
    return RunResult(
        status="failed",
        context=state.context,
        error=RunError(
            code=code, stage=state.stage, operation=state.operation, message=messages[code]
        ),
        trace=tuple(state.trace),
        model_calls=state.model_calls,
        tool_calls=state.tool_calls,
        correction_used=state.correction_used,
        elapsed_ms=max(0, round((perf_counter() - state.started) * 1000)),
    )
