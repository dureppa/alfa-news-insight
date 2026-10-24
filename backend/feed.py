"""Лента из рекомендаций. Заголовки берутся из исходных статей."""

import logging
from datetime import UTC, datetime
from urllib.parse import urlsplit

import psycopg

from agent.contracts import AudienceRole
from backend.database import database_url
from backend.models import Insight, InsightPage
from backend.stubs import FEED_PAGE_SIZE, _stub, slice_feed
from recommendations.models import RankedEvent, SourceRecord, StoredEvent
from recommendations.pagination import InvalidCursorError
from recommendations.service import AmbiguousProfileError, RecommendationService
from recommendations.storage import PostgresRepository

logger = logging.getLogger(__name__)

TOPIC_LABELS = {
    "interest_rate": "Ставка",
    "fx": "Валюта",
    "trade_restriction": "Торговля",
    "industry_regulation": "Отрасль",
}


def as_role(direction_id: str) -> AudienceRole | None:
    if direction_id == "finance":
        return "finance"
    if direction_id == "management":
        return "management"
    if direction_id == "risk":
        return "risk"
    return None


UNMATCHED_NOTICE = (
    "Пока нет подходящих рекомендаций для вашей компании и выбранного направления. "
    "После обновления новостей проверьте ленту ещё раз."
)


def insight_from_event(
    event: StoredEvent, ranked: RankedEvent | None = None, *, source: SourceRecord
) -> Insight:
    if source.kind != "news" or source.source_id not in {
        fact.source_id for fact in event.context.facts
    }:
        raise ValueError("Article does not belong to the recommended event")
    facts = tuple(fact.text.strip() for fact in event.context.facts if fact.text.strip())
    title = source.title
    happened = event.context.occurred_at or event.context.published_at
    source_name = publication_name(source.url, pdf=source.pdf is not None)
    why = " ".join(reason.text for reason in ranked.company_reasons).strip() if ranked else ""
    if not why:
        why = "Событие совпало с известными сведениями компании."
    limitations = "Показана рекомендация по профилю компании. Готовый проверенный разбор пока недоступен. Это не позиция банка."
    return _stub(
        event.event_id,
        TOPIC_LABELS.get(event.details.topic, "Новость"),
        happened.isoformat() if happened is not None else "Дата не указана",
        title,
        title,
        " ".join(facts) if facts else title,
        why,
        "Готовый проверенный анализ влияния пока недоступен. Это не позиция банка.",
        None,
        limitations,
        source_name,
    )


def publication_name(url: str | None, *, pdf: bool = False) -> str:
    if pdf:
        return "PDF-документ"
    host = (urlsplit(url or "").hostname or "").lower()
    if host == "cbr.ru" or host.endswith(".cbr.ru"):
        return "Банк России"
    if host == "interfax.ru" or host.endswith(".interfax.ru"):
        return "Интерфакс"
    return "ЦБ или Интерфакс"


def recommendation_items(company_id: str | None, direction_id: str) -> list[Insight]:
    url = database_url()
    role = as_role(direction_id)
    if url is None or not company_id or company_id.startswith("company-") or role is None:
        return []
    try:
        service = RecommendationService(PostgresRepository(url))
        result = service.recommend_events(company_id, role=role, limit=10)
        items: list[Insight] = []
        for ranked in result.events:
            event = service.repository.get_event(ranked.event_id, result.as_of)
            try:
                source = service.repository.get_source(event.context.facts[0].source_id)
                items.append(insight_from_event(event, ranked, source=source))
            except (KeyError, ValueError) as error:
                logger.warning(
                    "recommendation_source_unavailable event=%s error=%s",
                    event.event_id,
                    type(error).__name__,
                )
                # Missing metadata must not turn a quote/identifier into a headline.
                continue
    except (KeyError, AmbiguousProfileError, ValueError, psycopg.Error):
        return []
    return items


def recommendation_page(company_id: str | None, direction_id: str, cursor: str = "") -> InsightPage:
    url = database_url()
    role = as_role(direction_id)
    if url is None or not company_id or company_id.startswith("company-") or role is None:
        if cursor:
            raise InvalidCursorError("A company and role are required")
        return InsightPage()
    service = RecommendationService(PostgresRepository(url))
    items: list[Insight] = []
    next_cursor: str | None = cursor or None
    while True:
        try:
            result = service.recommend_event_page(
                company_id, role, limit=FEED_PAGE_SIZE - len(items), cursor=next_cursor
            )
        except (KeyError, AmbiguousProfileError):
            if cursor:
                raise InvalidCursorError("Company profile is no longer available") from None
            return InsightPage()
        for ranked in result.events:
            try:
                event = service.repository.get_event(ranked.event_id, result.as_of)
                source = service.repository.get_source(event.context.facts[0].source_id)
                items.append(insight_from_event(event, ranked, source=source))
            except (KeyError, ValueError):
                # Skip a removed event or unavailable source, then fill from the same snapshot.
                logger.warning("recommendation_source_unavailable event=%s", ranked.event_id)
        next_cursor = result.next_cursor
        if len(items) >= FEED_PAGE_SIZE or next_cursor is None:
            return InsightPage(items=tuple(items), next_cursor=next_cursor)


def recommendation_item(company_id: str | None, direction_id: str, event_id: str) -> Insight | None:
    url = database_url()
    role = as_role(direction_id)
    if url is None or not company_id or company_id.startswith("company-") or role is None:
        return None
    service = RecommendationService(PostgresRepository(url))
    try:
        now = datetime.now(UTC)
        ranked = service.recommend_event(company_id, event_id, role, as_of=now)
        if ranked is None:
            return None
        event = service.repository.get_event(event_id, now)
        source = service.repository.get_source(event.context.facts[0].source_id)
        return insight_from_event(event, ranked, source=source)
    except (KeyError, ValueError, psycopg.Error):
        return None


def recommended_page(
    company_id: str | None, direction_id: str, cursor: str
) -> tuple[list[Insight], str | None] | None:
    items = recommendation_items(company_id, direction_id)
    if not items:
        return None
    return slice_feed(items, cursor)
