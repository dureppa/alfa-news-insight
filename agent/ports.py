"""Narrow asynchronous ports; no provider SDK, SQL or arbitrary code execution.

Adapters must use nonblocking I/O (or move blocking work to a worker thread),
respect cancellation and avoid hidden LLM retries outside the controller budget.
The application supplies the authorized company/event context before execution.
"""

from typing import Protocol

from agent.contracts import AgentContext, AnalysisDraft, GroundingReport, SourceFragment
from agent.execution import AnalysisPlan, FetchRequest, ReviewResult, RevisionFeedback


class AnalysisModel(Protocol):
    async def plan(self, context: AgentContext) -> AnalysisPlan: ...

    async def analyze(
        self,
        context: AgentContext,
        plan: AnalysisPlan,
        *,
        previous_draft: AnalysisDraft | None,
        feedback: RevisionFeedback | None,
    ) -> AnalysisDraft: ...

    async def verify(
        self, context: AgentContext, draft: AnalysisDraft, grounding: GroundingReport
    ) -> ReviewResult: ...


class BankTools(Protocol):
    async def search_bank_materials(self, request: FetchRequest) -> tuple[SourceFragment, ...]: ...

    async def get_source_fragment(self, fragment_id: str) -> SourceFragment: ...


class ModelBudgetExceededError(RuntimeError):
    """The shared provider budget is exhausted; no automatic retries are allowed."""


class ModelOutputError(ValueError):
    """The model returned an unusable structured result, without exposing it."""
