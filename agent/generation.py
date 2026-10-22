"""Bound new LLM outputs while leaving archived run contracts backward compatible."""

from typing import Annotated

from pydantic import Field

from agent.contracts import AnalysisDraft, Claim, Hypothesis
from agent.execution import AnalysisPlan


class CompactAnalysisPlan(AnalysisPlan):
    hypotheses: Annotated[tuple[Hypothesis, ...], Field(max_length=1)] = ()


class CompactAnalysisDraft(AnalysisDraft):
    hypotheses: Annotated[tuple[Hypothesis, ...], Field(min_length=1, max_length=1)]
    claims: Annotated[tuple[Claim, ...], Field(min_length=3, max_length=4)]
