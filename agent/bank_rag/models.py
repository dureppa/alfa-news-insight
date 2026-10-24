"""Frozen corpus configuration and provenance; public agent contracts stay unchanged."""

from datetime import date
from typing import Annotated, Final, Literal
from urllib.parse import urlsplit

from pydantic import Field, field_validator, model_validator

from agent.contracts import AgentModel, NonBlank, SourceFragment

SEARCH_VERSION: Final = "russian-coverage-v5-periods"


class TextRegion(AgentModel):
    page: Annotated[int, Field(strict=True, ge=1)]
    block_ids: Annotated[tuple[NonBlank, ...], Field(min_length=1)]
    start: Annotated[int, Field(strict=True, ge=0)] = 0
    end: Annotated[int, Field(strict=True, gt=0)] | None = None
    review_note: NonBlank


class Selection(AgentModel):
    processing_result_id: Annotated[int, Field(strict=True, gt=0)]
    publication_id: Annotated[int, Field(strict=True, gt=0)]
    layout_result_id: Annotated[int, Field(strict=True, gt=0)] | None = None
    text_regions: tuple[TextRegion, ...] = ()


class ChunkSettings(AgentModel):
    version: Literal["page-sentences-v1", "layout-blocks-v1"] = "page-sentences-v1"
    max_chars: Annotated[int, Field(strict=True, ge=600, le=3000)] = 1800
    min_letters: Annotated[int, Field(strict=True, ge=1)] = 100


class CorpusManifest(AgentModel):
    selections: Annotated[tuple[Selection, ...], Field(min_length=1)]
    chunking: ChunkSettings = Field(default_factory=ChunkSettings)

    @model_validator(mode="after")
    def validate_selection_modes(self) -> "CorpusManifest":
        layout_mode = self.chunking.version == "layout-blocks-v1"
        for item in self.selections:
            if layout_mode != (item.layout_result_id is not None and bool(item.text_regions)):
                raise ValueError(
                    "Layout corpora require a layout result and explicit reviewed text regions"
                )
            if not layout_mode and (item.layout_result_id is not None or item.text_regions):
                raise ValueError("Legacy corpus cannot silently consume layout data")
        return self


class BankDocument(AgentModel):
    source_id: NonBlank
    kind: Literal["bank_document"] = "bank_document"
    title: NonBlank
    published_at: date | None = None
    url: str | None = None

    @field_validator("url")
    @classmethod
    def validate_url(cls, value: str | None) -> str | None:
        if value is not None:
            parts = urlsplit(value)
            if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
                raise ValueError("Bank source URL must be HTTPS without credentials")
        return value


class IndexedFragment(AgentModel):
    fragment: SourceFragment
    start: int
    end: int
    review_status: str


class SearchUnavailableError(RuntimeError):
    """Storage/index failure, never an empty relevance result."""
