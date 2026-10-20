"""Plain data objects that will later become input to the database importer."""

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class SourceMetadata:
    original_filename: str
    sha256: str
    title: str | None
    source_url: str | None
    published_at: str | None


@dataclass(frozen=True)
class ProcessingMetadata:
    pipeline_version: str
    ocrmypdf_version: str
    tesseract_version: str
    pypdf_version: str
    languages: tuple[str, ...]
    ocr_settings: dict[str, str | int | bool]
    processed_at: str


@dataclass(frozen=True)
class PageText:
    page_number: int
    text: str


@dataclass(frozen=True)
class QualityIssue:
    rule_id: str
    category: Literal["number", "unit", "period"]
    page_number: int
    start: int
    end: int
    text: str
    message: str


@dataclass(frozen=True)
class QualityReport:
    ruleset_version: str
    issues: list[QualityIssue]


@dataclass(frozen=True)
class PreparedDocument:
    schema_version: int
    source: SourceMetadata
    processing: ProcessingMetadata
    review_status: str
    pages: list[PageText]
    quality: QualityReport
