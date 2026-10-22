"""Лента из рекомендаций. Пустой корпус оставляет демонстрационные карточки."""

import psycopg

from agent.contracts import AudienceRole
from backend.database import database_url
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


def insight_from_event(event: StoredEvent, ranked: RankedEvent) -> Insight:
    facts = tuple(fact.text.strip() for fact in event.context.facts if fact.text.strip())
    title = facts[0] if facts else event.event_id
    if len(title) > 160:
        title = title[:157] + "…"
    happened = event.context.occurred_at or event.context.published_at
    why = " ".join(reason.text for reason in ranked.company_reasons).strip()
    if not why:
        why = "Событие совпало с известными сведениями компании."
    return _stub(
        event.event_id,
        TOPIC_LABELS.get(event.details.topic, "Новость"),
        happened.isoformat() if happened is not None else "Дата не указана",
        title,
        title,
        " ".join(facts) if facts else title,
        why,
        "Агент ещё не описал возможное влияние. Это не позиция банка.",
        None,
        "Событие взято из рекомендаций. Разбор агента ещё не подключён. Это не позиция банка.",
    )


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
