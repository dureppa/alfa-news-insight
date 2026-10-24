"""Explicitly reviewed prose selections; no automatic table cleaning or OCR repair."""

import hashlib
import json
from collections import Counter
from typing import Annotated

from pydantic import Field, JsonValue

from agent.bank_rag.chunking import fingerprint
from agent.bank_rag.models import BankDocument, ChunkSettings, IndexedFragment, TextRegion
from agent.contracts import AgentModel, LayoutOrigin, NonBlank, SourceFragment


class StoredWord(AgentModel):
    id: NonBlank
    text: NonBlank
    bbox: tuple[float, float, float, float]


class StoredBlock(AgentModel):
    id: NonBlank
    word_ids: list[NonBlank]
    text: NonBlank
    bbox: tuple[float, float, float, float]
    column: int | None
    kind: str


class StoredPage(AgentModel):
    page_number: Annotated[int, Field(strict=True, ge=1)]
    width: Annotated[float, Field(gt=0, allow_inf_nan=False)]
    height: Annotated[float, Field(gt=0, allow_inf_nan=False)]
    raw_text: str
    words: list[StoredWord]
    blocks: list[StoredBlock]
    reading_order: list[NonBlank]
    gutter: float | None
    review_flags: list[str]


class StoredLayout(AgentModel):
    schema_version: Annotated[int, Field(strict=True, ge=1, le=1)]
    source_sha256: str
    parent_result_sha256: str
    searchable_sha256: str
    profile: dict[str, JsonValue]
    created_at: str
    review_status: str
    pages: list[StoredPage]


def canonical_layout_hash(data: object) -> str:
    if not isinstance(data, dict):
        raise ValueError("Layout must be an object")
    return hashlib.sha256(
        json.dumps(
            {k: v for k, v in data.items() if k != "created_at"},
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode()
    ).hexdigest()


def validate_stored_layout(
    data: object,
    expected_hash: str,
    source_hash: str,
    parent_hash: str,
    raw_pages: list[tuple[int, str]],
) -> StoredLayout:
    if canonical_layout_hash(data) != expected_hash:
        raise ValueError("Stored layout hash does not match")
    layout = StoredLayout.model_validate(data)
    if (
        layout.source_sha256 != source_hash
        or layout.parent_result_sha256 != parent_hash
        or layout.profile.get("layout_version") != "pdf-layout-1"
        or layout.review_status != "unreviewed"
    ):
        raise ValueError("Unsupported layout provenance")
    if [(p.page_number, p.raw_text) for p in layout.pages] != raw_pages:
        raise ValueError("Layout does not match raw pages")
    for p in layout.pages:
        words = {w.id: w for w in p.words}
        blocks = {b.id: b for b in p.blocks}
        if (
            len(words) != len(p.words)
            or len(blocks) != len(p.blocks)
            or Counter(p.reading_order) != Counter(blocks.keys())
        ):
            raise ValueError("Invalid layout IDs/order")
        used = []
        for block in p.blocks:
            if not block.word_ids or any(i not in words for i in block.word_ids):
                raise ValueError("Unknown layout words")
            if block.text != " ".join(words[i].text for i in block.word_ids):
                raise ValueError("Block text was rewritten")
            used.extend(block.word_ids)
        if Counter(used) != Counter(words.keys()):
            raise ValueError("Layout lost or duplicated words")
    return layout


def select_layout_text(
    layout: StoredLayout,
    layout_hash: str,
    source: BankDocument,
    regions: tuple[TextRegion, ...],
    settings: ChunkSettings,
    warnings: tuple[str, ...],
) -> list[IndexedFragment]:
    result: list[IndexedFragment] = []
    seen: set[tuple[int, tuple[str, ...], int, int]] = set()
    forbidden = {
        "reading_order_requires_review",
        "coordinates_missing_requires_review",
        "coordinates_outside_page_requires_review",
        "numeric_characters_differ_requires_review",
    }
    for region in regions:
        page = next((p for p in layout.pages if p.page_number == region.page), None)
        if page is None or forbidden.intersection(page.review_flags):
            raise ValueError("This page requires layout repair before retrieval")
        blocks = {b.id: b for b in page.blocks}
        if any(i not in blocks for i in region.block_ids) or len(set(region.block_ids)) != len(
            region.block_ids
        ):
            raise ValueError("Unknown/duplicate selected blocks")
        indices = [page.reading_order.index(i) for i in region.block_ids]
        if indices != list(range(indices[0], indices[0] + len(indices))):
            raise ValueError("Select a contiguous span in verified reading order")
        selected = [blocks[i] for i in region.block_ids]
        if any(b.kind != "text" for b in selected):
            raise ValueError("Numeric/unknown regions are excluded from prose retrieval")
        group = " ".join(b.text for b in selected)
        end = region.end if region.end is not None else len(group)
        if (
            not 0 <= region.start < end <= len(group)
            or (region.start and not group[region.start - 1].isspace())
            or (end < len(group) and not group[end].isspace())
        ):
            raise ValueError("Selected span must preserve whole words")
        text = group[region.start : end]
        if (
            text != text.strip()
            or len(text) > settings.max_chars
            or sum(c.isalpha() for c in text) < settings.min_letters
        ):
            raise ValueError("Select a bounded, nontruncated prose region")
        identity = (region.page, region.block_ids, region.start, end)
        if identity in seen:
            raise ValueError("Repeated text selection")
        seen.add(identity)
        # Compute the actual quoted word region, including sliced first/last lines.
        words = {w.id: w for w in page.words}
        quote_words = []
        offset = 0
        for block in selected:
            for word_id in block.word_ids:
                word = words[word_id]
                if offset < end and offset + len(word.text) > region.start:
                    quote_words.append(word)
                offset += len(word.text) + 1
        origin = LayoutOrigin(
            layout_sha256=layout_hash,
            block_ids=region.block_ids,
            start=region.start,
            end=end,
            bbox=(
                min(w.bbox[0] for w in quote_words),
                min(w.bbox[1] for w in quote_words),
                max(w.bbox[2] for w in quote_words),
                max(w.bbox[3] for w in quote_words),
            ),
            page_width=page.width,
            page_height=page.height,
        )
        key = fingerprint([source.source_id, settings.model_dump(), region.model_dump(), text])
        fragment = SourceFragment(
            id="bankfrag:" + key,
            source_id=source.source_id,
            kind="bank_context",
            text=text,
            published_at=source.published_at,
            page=region.page,
            quality_warnings=tuple(
                dict.fromkeys(
                    (
                        *warnings,
                        "Фрагмент выделен из текста документа. Ошибки распознавания могут сохраняться.",
                    )
                )
            ),
            origin=origin,
        )
        result.append(
            IndexedFragment(
                fragment=fragment, start=region.start, end=end, review_status="unreviewed"
            )
        )
    return result
