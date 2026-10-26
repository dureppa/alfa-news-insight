"""Prepared source articles and explicitly unverified semantic candidates."""

from typing import Annotated, Literal

from pydantic import AwareDatetime, Field, model_validator

from agent.contracts import AgentModel, AudienceRole, NonBlank
from recommendations.models import Article, SemanticEvidence


class CardPresentation(AgentModel):
    source_id: NonBlank
    content_sha256: NonBlank
    preparation_version: NonBlank
    embedding_model: NonBlank
    prepared_at: AwareDatetime
    preview: NonBlank
    excerpt_start: Annotated[int, Field(ge=0)]
    excerpt_end: Annotated[int, Field(gt=0)]


class PreparedArticle(AgentModel):
    article: Article
    card: CardPresentation

    @model_validator(mode="after")
    def validate_source(self) -> "PreparedArticle":
        if (
            self.card.source_id != self.article.source.source_id
            or self.card.content_sha256 != self.article.content_sha256
            or not 0
            <= self.card.excerpt_start
            < self.card.excerpt_end
            <= len(self.article.source.text)
        ):
            raise ValueError("Card does not describe its source article")
        return self


class ArticleQuery(AgentModel):
    text: NonBlank
    label: NonBlank
    explanation: NonBlank
    company_fact_ids: tuple[NonBlank, ...]


class RankedArticle(AgentModel):
    source_id: NonBlank
    rank: int
    status: Literal["semantic_candidate"] = "semantic_candidate"
    semantic: SemanticEvidence
    company_reason: NonBlank
    company_fact_ids: tuple[NonBlank, ...]
    role_priority: int
    role_reason: str | None = None
    connection_strength: Annotated[int, Field(ge=1, le=3)] = 1
    matched_facets: tuple[NonBlank, ...] = ()
    reranker_score: float | None = Field(default=None, allow_inf_nan=False)
    applicability_evidence: tuple[NonBlank, ...] = Field(
        default=(), exclude_if=lambda value: not value
    )


class ArticleRecommendationResult(AgentModel):
    company_id: NonBlank
    audience_role: AudienceRole | None
    as_of: AwareDatetime
    ranking_version: NonBlank
    embedding_model: NonBlank
    min_score: Annotated[float, Field(ge=-1, le=1, allow_inf_nan=False)]
    articles: tuple[RankedArticle, ...]
    next_cursor: str | None = None
