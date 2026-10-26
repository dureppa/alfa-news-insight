"""Explicit, immutable deployment choices for background recommendation refresh."""

import os
from pathlib import Path
from typing import Literal

from pydantic import Field

from agent.contracts import AgentModel
from recommendations.hybrid import HYBRID_VERSION
from recommendations.impact import FEATURE_VERSION, IMPACT_VERSION
from recommendations.news import digest
from recommendations.reranker import DEFAULT_RERANKER_DIR, MODEL_ID, QUERY_VERSION

Engine = Literal["v3", "hybrid", "cross_encoder", "llm"]


class RefreshSettings(AgentModel):
    engine: Engine = "v3"
    serve_cache: bool = False
    reranker_dir: Path = DEFAULT_RERANKER_DIR
    min_company_score: float = Field(default=0.0, ge=-100, le=100, allow_inf_nan=False)
    ttl_seconds: int = Field(default=300, ge=60, le=3600)

    @classmethod
    def from_env(cls) -> "RefreshSettings":
        return cls.model_validate(
            {
                "engine": os.environ.get("NEWS_ARTICLE_RANKING", "v3"),
                "serve_cache": os.environ.get("NEWS_RANKING_SERVE_CACHE", "false"),
                "reranker_dir": os.environ.get(
                    "RECOMMENDATIONS_RERANKER_DIR", str(DEFAULT_RERANKER_DIR)
                ),
                "min_company_score": os.environ.get("NEWS_COMPANY_CE_MIN_SCORE", "0"),
                "ttl_seconds": os.environ.get("NEWS_RECOMMENDATION_TTL_SECONDS", "300"),
            }
        )

    def version(self, encoder_id: str) -> str:
        if self.engine == "llm":
            from recommendations.llm_selection import CANDIDATE_VERSION, MODEL, PROMPT_VERSION

            return "llm:" + digest(
                "|".join(
                    (
                        MODEL,
                        PROMPT_VERSION,
                        CANDIDATE_VERSION,
                        HYBRID_VERSION,
                        encoder_id,
                        IMPACT_VERSION,
                        FEATURE_VERSION,
                    )
                )
            )
        return (
            self.engine
            + ":"
            + digest(
                "|".join(
                    (
                        HYBRID_VERSION,
                        encoder_id,
                        MODEL_ID if self.engine == "cross_encoder" else "rrf",
                        QUERY_VERSION,
                        str(self.min_company_score),
                        str(self.ttl_seconds),
                        IMPACT_VERSION,
                        FEATURE_VERSION,
                    )
                )
            )
        )
