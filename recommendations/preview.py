"""Extractive previews with exact source offsets; no generative model."""

import re

from recommendations.models import SourceRecord

PREPARATION_VERSION = "source-preview-v1"


def preview_span(source: SourceRecord, limit: int = 360) -> tuple[str, int, int]:
    if not 80 <= limit <= 1000:
        raise ValueError("Preview limit must be 80..1000 characters")
    text = source.text
    start = 0
    # The parser preserves the heading, and some publishers repeat it in articleBody.
    for line in text.splitlines(keepends=True):
        clean = " ".join(line.split())
        if not clean or clean.casefold() == " ".join(source.title.split()).casefold():
            start += len(line)
        else:
            break
    dateline = re.match(r"[^\n]{0,160}?INTERFAX\.RU\s*[-—–]\s*", text[start:])
    if dateline:
        start += dateline.end()
    while start < len(text) and text[start].isspace():
        start += 1
    if start == len(text):
        start = len(text) - len(text.lstrip())
    if start == len(text):
        raise ValueError("Cannot prepare an empty article")
    end = min(start + limit, len(text))
    shortened = end < len(text)
    if shortened:
        # A sentence boundary is preferable; otherwise keep whole words/numbers.
        boundary = list(re.finditer(r"[.!?](?=\s|$)", text[start:end]))
        if boundary and boundary[-1].end() >= min(120, limit // 2):
            end = start + boundary[-1].end()
        else:
            word_end = re.search(r"\s+\S*$", text[start:end])
            if word_end and word_end.start() > 0:
                end = start + word_end.start()
    while end > start and text[end - 1].isspace():
        end -= 1
    excerpt = " ".join(text[start:end].split())
    suffix = "…" if shortened and not excerpt.endswith((".", "!", "?")) else ""
    return excerpt + suffix, start, end
