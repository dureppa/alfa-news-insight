"""Internal immutable contracts. Role preferences are never company evidence."""

from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import AwareDatetime, Field, model_validator

from agent.contracts import AgentModel, AudienceRole, CompanyProfile, EventContext, NonBlank

Topic = Literal["interest_rate", "fx", "trade_restriction", "industry_regulation"]
Channel = Literal["financing", "liquidity", "currency", "trade", "strategy", "compliance"]
Coverage = Literal["market", "sector", "named_entities", "unknown"]
RateKind = Literal["policy", "loan", "deposit"]
Sector = Literal[
    "agriculture",
    "mining",
    "manufacturing",
    "energy",
    "utilities",
    "construction",
    "wholesale",
    "retail",
    "transport",
    "hospitality",
    "it",
    "finance",
    "real_estate",
    "professional",
    "healthcare",
    "education",
]


class PdfPageSpan(AgentModel):
    page_number: Annotated[int, Field(strict=True, ge=1)]
    start: Annotated[int, Field(strict=True, ge=0)]
    end: Annotated[int, Field(strict=True, ge=0)]
    quality_warnings: tuple[NonBlank, ...] = ()


class PdfProvenance(AgentModel):
    document_id: Annotated[int, Field(strict=True, ge=1)]
    publication_id: Annotated[int, Field(strict=True, ge=1)]
    processing_result_id: Annotated[int, Field(strict=True, ge=1)]
    document_sha256: NonBlank
    result_sha256: NonBlank
    original_filename: NonBlank
    part: Annotated[int, Field(strict=True, ge=1)]
    parts: Annotated[int, Field(strict=True, ge=1)]
    pages: Annotated[tuple[PdfPageSpan, ...], Field(min_length=1)]
    quality_warnings: tuple[NonBlank, ...] = ()


class SourceRecord(AgentModel):
    source_id: NonBlank
    kind: Literal["company_csv", "news"]
    title: NonBlank
    text: str
    url: str | None = None
    published_at: AwareDatetime | None = None
    fetched_at: AwareDatetime | None = None
    file_sha256: str | None = None
    row_numbers: tuple[int, ...] = ()
    pdf: PdfProvenance | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode="after")
    def valid_pdf_spans(self) -> "SourceRecord":
        if self.pdf is not None:
            if self.kind != "news" or self.pdf.part > self.pdf.parts:
                raise ValueError("Invalid PDF news provenance")
            previous = -1
            for page in self.pdf.pages:
                if not previous <= page.start < page.end <= len(self.text):
                    raise ValueError("Invalid PDF page span")
                previous = page.end
        return self


class CompanyRecord(AgentModel):
    company_id: NonBlank
    source: SourceRecord
    raw_rows: tuple[dict[str, str], ...]
    profile: CompanyProfile
    flags: dict[str, bool | None]
    okved: str | None = None
    sector: Sector | None = None
    countries: tuple[str, ...] = ()
    ambiguous: bool = False
    warnings: tuple[str, ...] = ()


class Article(AgentModel):
    source: SourceRecord
    content_sha256: NonBlank


class GroundedTag(AgentModel):
    value: NonBlank
    quote: NonBlank


class SectorTag(AgentModel):
    value: Sector
    quote: NonBlank


class ExtractedEvent(AgentModel):
    topic: Topic
    channels: Annotated[tuple[Channel, ...], Field(min_length=1, max_length=6)]
    status: Literal["occurred", "announced", "forecast"]
    scope: Literal["business", "general", "retail"] = "general"
    scope_quote: NonBlank | None = None
    # Old extractions remain readable, but unknown coverage cannot establish relevance.
    coverage: Coverage = "unknown"
    coverage_quote: NonBlank | None = None
    rate_kind: RateKind | None = None
    rate_kind_quote: NonBlank | None = None
    subject: GroundedTag
    action: NonBlank
    status_quote: NonBlank
    occurred_at: date | None = None
    date_quote: str | None = None
    key_values: tuple[GroundedTag, ...] = ()
    sectors: tuple[SectorTag, ...] = ()
    countries: tuple[GroundedTag, ...] = ()
    facts: Annotated[tuple[NonBlank, ...], Field(min_length=1, max_length=8)]


class ExtractedBatch(AgentModel):
    events: Annotated[tuple[ExtractedEvent, ...], Field(max_length=5)] = ()


class ExtractionRecord(AgentModel):
    state: Literal["completed", "failed"]
    model: NonBlank
    prompt_version: NonBlank
    batch: ExtractedBatch | None = None
    error_type: str | None = None
    raw_batch: ExtractedBatch | None = None
    rejected_event_codes: tuple[str, ...] = ()


class StoredEvent(AgentModel):
    event_id: NonBlank
    details: ExtractedEvent
    context: EventContext
    published_at: AwareDatetime | None = None


class RelevanceReason(AgentModel):
    rule_id: NonBlank
    text: NonBlank
    company_fact_ids: tuple[NonBlank, ...]
    event_fact_ids: tuple[NonBlank, ...]


class SemanticEvidence(AgentModel):
    model_id: NonBlank
    text_version: NonBlank
    score: Annotated[float, Field(ge=-1, le=1, allow_inf_nan=False)]
    query_sha256: NonBlank
    query_text: NonBlank | None = None
    passage_sha256: NonBlank
    matched_text: NonBlank


class RankedEvent(AgentModel):
    event_id: NonBlank
    rank: int
    company_relevance: int
    role_priority: int
    company_reasons: tuple[RelevanceReason, ...]
    role_reasons: tuple[RelevanceReason, ...]
    semantic: SemanticEvidence | None = None


class RecommendationResult(AgentModel):
    company_id: NonBlank
    audience_role: AudienceRole | None
    as_of: datetime
    rules_version: NonBlank
    events: tuple[RankedEvent, ...]
    ranking_version: NonBlank = "rules-v1"
    embedding_model: str | None = None
    next_cursor: str | None = None


class UpdateReport(AgentModel):
    articles: int = 0
    extracted: int = 0
    reused: int = 0
    failed: int = 0
    budget_exceeded: bool = False
    errors: tuple[str, ...] = ()
    llm_calls: int = 0
    events_extracted: int = 0
    empty_articles: int = 0
    pending: int = 0
    partial_articles: int = 0
    rejected_events: int = 0
