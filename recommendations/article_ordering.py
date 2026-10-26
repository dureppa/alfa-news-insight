"""Narrow policy-decision deduplication and soft first-page diversity."""

import re
from collections.abc import Mapping
from decimal import Decimal
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from recommendations.article_filters import normalized
from recommendations.article_models import PreparedArticle, RankedArticle


def policy_decision_key(item: PreparedArticle) -> tuple[str, str, str] | None:
    source = item.article.source
    title = normalized(source.title)
    if source.published_at is None or not re.search(r"банк\s+россии|\bцб\b", title):
        return None
    if "ключев" not in title or re.search(r"прогноз|ожида|может|аналитик", title):
        return None
    action = re.search(r"сохран(?:ил|ить)|повыс(?:ил|ить)|сниз(?:ил|ить)", title)
    value = re.search(r"ставк\w*.{0,65}?(\d{1,2}(?:[.,]\d+)?)\s*%", title)
    if action is None or value is None:
        return None
    return (
        source.published_at.astimezone(ZoneInfo("Europe/Moscow")).date().isoformat(),
        action[0][:4],
        str(Decimal(value[1].replace(",", ".")).normalize()),
    )


def order_articles(
    articles: tuple[RankedArticle, ...],
    sources: Mapping[str, PreparedArticle],
    *,
    macro_limit: int = 2,
) -> tuple[RankedArticle, ...]:
    decisions: dict[tuple[str, str, str], str] = {}
    for row in articles:
        source = sources[row.source_id].article.source
        key = policy_decision_key(sources[row.source_id])
        if key is None:
            continue
        primary = urlsplit(source.url or "").hostname in {"cbr.ru", "www.cbr.ru"}
        if key not in decisions or primary:
            decisions[key] = row.source_id
    distinct = tuple(
        row
        for row in articles
        if (key := policy_decision_key(sources[row.source_id])) is None
        or decisions[key] == row.source_id
    )
    head: list[RankedArticle] = []
    deferred: list[RankedArticle] = []
    tail: list[RankedArticle] = []
    topic_counts: dict[str, int] = {}
    for row in distinct:
        focus = normalized(
            sources[row.source_id].article.source.title + " " + sources[row.source_id].card.preview
        )
        group = (
            "rates"
            if row.connection_strength == 1
            and re.search(r"ключев\w*\s+ставк|средн\w*\s+ставк|денежно.кредитн", focus)
            else "fx"
            if "валютные условия" in row.matched_facets and row.connection_strength <= 2
            else ""
        )
        if macro_limit == 1 and group:
            group = "macro"
        if len(head) >= 5:
            tail.append(row)
        elif group and topic_counts.get(group, 0) >= macro_limit:
            deferred.append(row)
        else:
            head.append(row)
            topic_counts[group] = topic_counts.get(group, 0) + 1
    # When there are no alternatives, keep remaining macro news rather than fabricate filler.
    return tuple((*head, *deferred, *tail))
