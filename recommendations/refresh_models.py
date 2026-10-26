"""Small versioned recommendation jobs and caches in the existing PostgreSQL."""

from datetime import datetime
from typing import Literal

from pydantic import AwareDatetime

from agent.contracts import AgentModel, AudienceRole
from recommendations.article_models import ArticleRecommendationResult


class RefreshJob(AgentModel):
    company_id: str
    role: AudienceRole
    revision: str
    lease: str


class FeedCache(AgentModel):
    key: str
    profile_sha256: str
    revision: str
    expires_at: AwareDatetime
    result: ArticleRecommendationResult


class RankingRun(AgentModel):
    run_id: str
    started_at: datetime
    company_id: str
    role: AudienceRole
    state: Literal["completed", "failed", "stale"]
    engine_version: str
    elapsed_ms: int
    candidates: int = 0
    selected: int = 0
    scored_pairs: int = 0
    pair_cache_hits: int = 0
    error_code: str | None = None
    llm_calls: int = 0
    model_id: str | None = None
    company_cutoff: float | None = None
