"""Pair scoring contracts without inference/storage imports."""

from typing import Protocol

from pydantic import Field

from agent.contracts import AgentModel, AudienceRole


class PairReranker(Protocol):
    @property
    def model_id(self) -> str: ...
    def score(self, pairs: tuple[tuple[str, str], ...]) -> tuple[float, ...]: ...


class PairScore(AgentModel):
    key: str
    model_id: str
    company_id: str
    profile_sha256: str
    source_id: str
    role: AudienceRole | None
    query_sha256: str
    document_sha256: str
    score: float = Field(allow_inf_nan=False)


class PairScoreStore(Protocol):
    def get_pair_scores(self, keys: tuple[str, ...]) -> tuple[PairScore, ...]: ...
    def save_pair_scores(self, scores: tuple[PairScore, ...]) -> None: ...


class MemoryPairScores:
    def __init__(self) -> None:
        self.scores: dict[str, PairScore] = {}

    def get_pair_scores(self, keys: tuple[str, ...]) -> tuple[PairScore, ...]:
        return tuple(self.scores[k] for k in keys if k in self.scores)

    def save_pair_scores(self, scores: tuple[PairScore, ...]) -> None:
        self.scores.update((s.key, s) for s in scores)
