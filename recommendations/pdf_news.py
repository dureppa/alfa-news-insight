"""Read already parsed PDF pages into the same article/event pipeline as web news.

The PDF schema remains the source of truth. No OCR, LLM or bank-position attribution
is performed here. Long documents use bounded, overlapping processing windows.
"""

import json
from datetime import UTC, date, datetime, time
from typing import Annotated, Literal
from urllib.parse import urlsplit

import psycopg
from pydantic import Field, ValidationError, model_validator

from agent.contracts import AgentModel, NonBlank
from recommendations.models import Article, PdfPageSpan, PdfProvenance, SourceRecord
from recommendations.news import digest

PDF_ADAPTER_VERSION = "pdf-news-v1"
MAX_PART_CHARS = 12_000
OVERLAP_CHARS = 900
Sha256 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
PositiveID = Annotated[int, Field(strict=True, ge=1)]


class PdfMetadata(AgentModel):
    original_filename: NonBlank
    sha256: Sha256
    title: str | None = None
    source_url: str | None = None
    published_at: date | None = None


class PdfPage(AgentModel):
    page_number: PositiveID
    raw_text: str


class PdfIssue(AgentModel):
    rule_id: NonBlank
    category: Literal["number", "unit", "period"]
    page_number: PositiveID
    start: Annotated[int, Field(strict=True, ge=0)]
    end: Annotated[int, Field(strict=True, ge=1)]
    text: str
    message: str


class PdfQuality(AgentModel):
    ruleset_version: NonBlank
    issues: tuple[PdfIssue, ...]


class PdfSnapshot(AgentModel):
    document_id: PositiveID
    publication_id: PositiveID
    processing_result_id: PositiveID
    document_sha256: Sha256
    metadata_sha256: Sha256
    result_sha256: Sha256
    metadata: PdfMetadata
    schema_version: Literal[1, 2]
    review_status: Literal["unreviewed"]
    quality: PdfQuality | None
    page_count: PositiveID
    pages: tuple[PdfPage, ...]

    @model_validator(mode="after")
    def consistent(self) -> "PdfSnapshot":
        if self.metadata.sha256 != self.document_sha256:
            raise ValueError("PDF metadata does not match its document")
        metadata_hash = digest(
            json.dumps(
                self.metadata.model_dump(mode="json"),
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
                allow_nan=False,
            )
        )
        if metadata_hash != self.metadata_sha256:
            raise ValueError("PDF publication metadata hash does not match")
        if tuple(page.page_number for page in self.pages) != tuple(range(1, self.page_count + 1)):
            raise ValueError("PDF pages are missing or out of order")
        if (self.schema_version == 1) != (self.quality is None):
            raise ValueError("PDF quality does not match its schema")
        for issue in self.quality.issues if self.quality else ():
            if issue.page_number > self.page_count:
                raise ValueError("PDF quality refers to a missing page")
            page = self.pages[issue.page_number - 1].raw_text
            if (
                not issue.start < issue.end <= len(page)
                or page[issue.start : issue.end] != issue.text
            ):
                raise ValueError("PDF quality evidence does not match its page")
        return self


class PdfCollection(AgentModel):
    articles: tuple[Article, ...] = ()
    documents: int = 0
    undated_documents: int = 0
    errors: tuple[str, ...] = ()


def windows(text: str) -> tuple[tuple[int, int], ...]:
    if not text.strip():
        return ()
    result: list[tuple[int, int]] = []
    start = 0
    while start < len(text):
        stop = min(start + MAX_PART_CHARS, len(text))
        if stop < len(text):
            boundary = text.rfind("\n\n", start + MAX_PART_CHARS // 2, stop)
            if boundary < 0:
                boundary = text.rfind(" ", start + MAX_PART_CHARS // 2, stop)
            if boundary > start:
                stop = boundary
        result.append((start, stop))
        if stop == len(text):
            break
        # Overlap preserves some context when a section crosses a processing boundary.
        start = max(start + 1, stop - OVERLAP_CHARS)
    return tuple(result)


def pdf_articles(snapshot: PdfSnapshot, fetched_at: datetime) -> tuple[Article, ...]:
    text = "\n\n".join(page.raw_text for page in snapshot.pages)
    parts = windows(text)
    warnings = ("Текст PDF не прошёл ручную проверку.",) + (
        ("Автоматическая проверка качества OCR для этой версии отсутствует.",)
        if snapshot.quality is None
        else ()
    )
    if snapshot.metadata.published_at is None:
        warnings += ("Дата публикации документа неизвестна.",)
    url = snapshot.metadata.source_url
    if url:
        try:
            parsed = urlsplit(url)
            safe = (
                parsed.scheme == "https"
                and parsed.hostname
                and not parsed.username
                and not parsed.password
            )
        except ValueError:
            safe = False
        if not safe:
            warnings += ("Ссылка на источник в метаданных некорректна.",)
            url = None
    spans: list[PdfPageSpan] = []
    offset = 0
    for page in snapshot.pages:
        if page.raw_text:
            spans.append(
                PdfPageSpan(
                    page_number=page.page_number,
                    start=offset,
                    end=offset + len(page.raw_text),
                    quality_warnings=tuple(
                        dict.fromkeys(
                            issue.message
                            for issue in snapshot.quality.issues
                            if issue.page_number == page.page_number
                        )
                    )
                    if snapshot.quality
                    else (),
                )
            )
        offset += len(page.raw_text) + 2
    published = snapshot.metadata.published_at
    published_at = datetime.combine(published, time.min, UTC) if published else None
    result: list[Article] = []
    for part, (start, end) in enumerate(parts, 1):
        unit = text[start:end]
        page_spans = tuple(
            span.model_copy(
                update={"start": max(span.start, start) - start, "end": min(span.end, end) - start}
            )
            for span in spans
            if span.start < end and span.end > start
        )
        if not unit.strip() or not page_spans:
            continue
        title = snapshot.metadata.title or snapshot.metadata.original_filename
        if len(parts) > 1:
            title += f" · часть {part}/{len(parts)}"
        source_id = "pdf:" + digest(
            json.dumps(
                (
                    PDF_ADAPTER_VERSION,
                    snapshot.document_sha256,
                    snapshot.metadata_sha256,
                    snapshot.result_sha256,
                    start,
                    end,
                )
            )
        )
        result.append(
            Article(
                source=SourceRecord(
                    source_id=source_id,
                    kind="news",
                    title=title,
                    text=unit,
                    url=url,
                    published_at=published_at,
                    fetched_at=fetched_at,
                    file_sha256=snapshot.document_sha256,
                    pdf=PdfProvenance(
                        document_id=snapshot.document_id,
                        publication_id=snapshot.publication_id,
                        processing_result_id=snapshot.processing_result_id,
                        document_sha256=snapshot.document_sha256,
                        result_sha256=snapshot.result_sha256,
                        original_filename=snapshot.metadata.original_filename,
                        part=part,
                        parts=len(parts),
                        pages=page_spans,
                        quality_warnings=warnings,
                    ),
                ),
                content_sha256=digest(unit),
            )
        )
    return tuple(result)


def collect_pdf_news(dsn: str, limit: int, fetched_at: datetime) -> PdfCollection:
    if type(limit) is not int or not 1 <= limit <= 500:
        raise ValueError("PDF document limit must be 1..500")
    with psycopg.connect(dsn, connect_timeout=5) as connection:
        connection.read_only = True
        exists = connection.execute("SELECT to_regclass('pdf_ingestion.pages')").fetchone()
        if not exists or exists[0] is None:
            return PdfCollection(errors=("pdf:schema_missing",))
        rows = connection.execute(
            "SELECT jsonb_build_object("
            "'document_id', d.id, 'document_sha256', d.source_sha256, "
            "'publication_id', p.id, 'metadata_sha256', p.metadata_sha256, "
            "'metadata', p.source_metadata, 'processing_result_id', r.id, "
            "'result_sha256', r.result_sha256, 'schema_version', r.schema_version, "
            "'review_status', r.review_status, 'quality', r.quality, 'page_count', r.page_count, "
            "'pages', (SELECT jsonb_agg(jsonb_build_object('page_number', pg.page_number, "
            "'raw_text', pg.raw_text) ORDER BY pg.page_number) FROM pdf_ingestion.pages pg "
            "WHERE pg.processing_result_id = r.id)) "
            "FROM pdf_ingestion.documents d "
            "JOIN pdf_ingestion.publications p ON p.document_id = d.id "
            "JOIN LATERAL (SELECT * FROM pdf_ingestion.processing_results pr "
            "WHERE pr.document_id = d.id ORDER BY pr.imported_at DESC, pr.id DESC LIMIT 1) r "
            "ON true ORDER BY p.imported_at DESC, p.id DESC LIMIT %s",
            (limit,),
        ).fetchall()
    articles: list[Article] = []
    errors: list[str] = []
    undated = 0
    for row in rows:
        try:
            snapshot = PdfSnapshot.model_validate(row[0])
            converted = pdf_articles(snapshot, fetched_at)
            articles.extend(converted)
            undated += int(snapshot.metadata.published_at is None)
            if not converted:
                errors.append(f"pdf:{snapshot.document_id}:empty_text")
        except (ValueError, ValidationError):
            errors.append("pdf:invalid_saved_document")
    return PdfCollection(
        articles=tuple(articles),
        documents=len(rows),
        undated_documents=undated,
        errors=tuple(errors),
    )


def evidence_location(source: SourceRecord, quote: str) -> tuple[int | None, tuple[str, ...]]:
    if source.pdf is None:
        return None, ()
    start = source.text.find(quote)
    if start < 0:
        raise ValueError("PDF evidence is absent from its source")
    pages = tuple(
        page for page in source.pdf.pages if page.start < start + len(quote) and page.end > start
    )
    warnings = tuple(
        dict.fromkeys(
            (
                *source.pdf.quality_warnings,
                *(warning for page in pages for warning in page.quality_warnings),
                *(
                    ("Цитата пересекает границу страниц; указана первая страница.",)
                    if len(pages) > 1
                    else ()
                ),
            )
        )
    )
    return pages[0].page_number if pages else None, warnings
