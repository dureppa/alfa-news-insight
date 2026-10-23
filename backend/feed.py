"""Лента из рекомендаций. Пустой подбор отдаёт все найденные события."""

from datetime import UTC, datetime

import psycopg

from agent.contracts import AudienceRole
from backend.database import database_url, ensure_password
from backend.models import Insight
from backend.stubs import _stub, slice_feed
from recommendations.models import RankedEvent, StoredEvent
from recommendations.service import AmbiguousProfileError, RecommendationService
from recommendations.storage import PostgresRepository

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
    "Для вашей компании нет новых событий из ЦБ и Интерфакса. "
    "Ниже все события, которые нашлись в этих источниках."
)


def insight_from_event(
    event: StoredEvent, ranked: RankedEvent | None = None, *, matched: bool = True
) -> Insight:
    facts = tuple(fact.text.strip() for fact in event.context.facts if fact.text.strip())
    title = facts[0] if facts else event.event_id
    if len(title) > 160:
        title = title[:157] + "…"
    happened = event.context.occurred_at or event.context.published_at
    source_name = publication_name(event.event_id)
    if matched and ranked is not None:
        why = " ".join(reason.text for reason in ranked.company_reasons).strip()
        if not why:
            why = "Событие совпало с известными сведениями компании."
        limitations = "Показана рекомендация по профилю компании. Готовый проверенный разбор пока недоступен. Это не позиция банка."
    else:
        why = "Событие найдено в ленте ЦБ или Интерфакса и не совпало с профилем компании."
        limitations = (
            "Это событие из общей ленты. К профилю компании оно не привязано. Это не позиция банка."
        )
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


def publication_name(event_id: str) -> str:
    url = database_url()
    if url is None:
        return "ЦБ или Интерфакс"
    ensure_password()
    try:
        with psycopg.connect(url) as connection:
            row = connection.execute(
                "SELECT a.payload #>> '{source,url}' FROM recommendations.events e "
                "JOIN recommendations.articles a ON a.source_id = e.source_id "
                "WHERE e.event_id = %s LIMIT 1",
                (event_id,),
            ).fetchone()
    except psycopg.Error:
        return "ЦБ или Интерфакс"
    link = row[0] if row is not None else ""
    if "cbr.ru" in link:
        return "Банк России"
    if "interfax.ru" in link:
        return "Интерфакс"
    return "ЦБ или Интерфакс"


def corpus_items() -> list[Insight]:
    url = database_url()
    if url is None:
        return []
    try:
        repository = PostgresRepository(url)
        now = datetime.now(UTC)
        events = repository.list_events(datetime(1970, 1, 1, tzinfo=UTC), now)
    except (ValueError, psycopg.Error):
        return []
    return [insight_from_event(event, matched=False) for event in events]


def corpus_insight(insight_id: str) -> Insight | None:
    for item in corpus_items():
        if item.id == insight_id:
            return item
    return None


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
            items.append(insight_from_event(event, ranked))
    except (KeyError, AmbiguousProfileError, ValueError, psycopg.Error):
        return []
    return items


def recommended_page(
    company_id: str | None, direction_id: str, cursor: str
) -> tuple[list[Insight], str | None] | None:
    items = recommendation_items(company_id, direction_id)
    if not items:
        return None
    return slice_feed(items, cursor)
