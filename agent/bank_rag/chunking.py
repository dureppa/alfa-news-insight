"""Exact page substrings; normalization belongs only to the search representation."""

import hashlib
import json
import re

from agent.bank_rag.models import BankDocument, ChunkSettings, IndexedFragment
from agent.contracts import SourceFragment


def fingerprint(value: object) -> str:
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True).encode()
    ).hexdigest()


def search_text(text: str) -> str:
    # Join a word broken across OCR lines, without changing any quoted text.
    text = re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", text)
    return " ".join(text.replace("ё", "е").replace("Ё", "Е").split())


def split_page(
    text: str,
    *,
    source: BankDocument,
    page: int,
    settings: ChunkSettings,
    review_status: str,
    warnings: tuple[str, ...],
) -> tuple[IndexedFragment, ...]:
    boundaries = [m.end() for m in re.finditer(r"[.!?]\s+|\n\s*\n", text)]
    fragments: list[IndexedFragment] = []
    start = 0
    while start < len(text):
        ceiling = min(start + settings.max_chars, len(text))
        candidates = [b for b in boundaries if start + settings.max_chars // 2 <= b <= ceiling]
        end = max(candidates) if candidates else ceiling
        if end < len(text) and not candidates:
            spaces = [m.end() + start for m in re.finditer(r"\s+", text[start:end])]
            end = max(spaces) if spaces else end
        raw = text[start:end]
        offset = len(raw) - len(raw.lstrip())
        chunk = raw.strip()
        left = start + offset
        right = left + len(chunk)
        if sum(c.isalpha() for c in chunk) >= settings.min_letters:
            quality = list(warnings)
            # Chart axes and dense numeric rows must not look like reviewed facts.
            if any(
                len(re.findall(r"(?<!\w)\d+(?:[.,]\d+)?", line)) >= 4 for line in chunk.splitlines()
            ):
                quality.append(
                    "Возможная таблица или подписи графика: числа, единицы и период требуют сверки по оригиналу."
                )
            key = fingerprint([source.source_id, page, left, right, settings.model_dump(), chunk])
            fragments.append(
                IndexedFragment(
                    fragment=SourceFragment(
                        id="bankfrag:" + key,
                        source_id=source.source_id,
                        kind="bank_context",
                        text=chunk,
                        published_at=source.published_at,
                        page=page,
                        quality_warnings=tuple(dict.fromkeys(quality)),
                    ),
                    start=left,
                    end=right,
                    review_status=review_status,
                )
            )
        start = end
    return tuple(fragments)


def product_anchor(query: str) -> str | None:
    """Preserve an explicit product topic, without inferring client attributes."""
    text = query.casefold()
    groups = []
    if re.search(r"\bлизинг\w*", text):
        groups.append("лизинг:*")
    if re.search(r"\b(?:депозит|вклад)\w*", text):
        groups.append("(депозит:* | вклад:*)")
    return " & ".join(groups) or None
