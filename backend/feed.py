"""Лента из рекомендаций. Заголовки берутся из исходных статей."""

import logging
import os
from datetime import UTC, datetime
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import psycopg

from agent.contracts import AudienceRole
from backend.database import database_url
from backend.models import Evidence, Insight, InsightPage, SourceDocument
from backend.stubs import FEED_PAGE_SIZE, _stub, slice_feed
from recommendations.article_models import PreparedArticle, RankedArticle
from recommendations.article_recommendations import (
    DEFAULT_MIN_SCORE,
    ArticleRecommendationService,
    article_service,
)
from recommendations.encoder import DEFAULT_ENCODER_DIR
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


def _local_service() -> ArticleRecommendationService:
    url = database_url()
    if url is None:
        raise psycopg.OperationalError("News database is not configured")
    try:
        return article_service(
            url, os.environ.get("RECOMMENDATIONS_ENCODER_DIR", str(DEFAULT_ENCODER_DIR))
        )
    except (OSError, ValueError) as error:
        raise psycopg.OperationalError("Local news index is not ready") from error


def _min_score() -> float:
    return float(os.environ.get("NEWS_ARTICLE_MIN_SCORE", str(DEFAULT_MIN_SCORE)))


def article_insight(item: PreparedArticle, ranked: RankedArticle) -> Insight:
    source = item.article.source
    insight = _stub(
        source.source_id,
        "watch",
        source.published_at.isoformat() if source.published_at else "Дата не указана",
        source.title,
        item.card.preview,
        source.text[item.card.excerpt_start : item.card.excerpt_end],
        ranked.company_reason,
        "Влияние на бизнес ещё не оценено. Доступен исходный материал.",
        None,
        "Смысловой кандидат: сходство с профилем не подтверждает влияние на компанию. Подробный проверенный анализ пока не подготовлен. Это не позиция банка.",
        publication_name(source.url, pdf=source.pdf is not None),
    )
    citation = Evidence(
        label=source.title,
        published_at=source.published_at.astimezone(ZoneInfo("Europe/Moscow")).date().isoformat()
        if source.published_at
        else None,
        url="/sources/" + source.source_id,
    )
    return insight.model_copy(
        update={
            "sections": tuple(
                section.model_copy(update={"evidence": citation})
                if section.id == "whatHappened"
                else section
                for section in insight.sections
            )
        }
    )


def recommendation_page(company_id: str | None, direction_id: str, cursor: str = "") -> InsightPage:
    if os.environ.get("NEWS_FEED_MODE", "articles") == "events":
        return _event_recommendation_page(company_id, direction_id, cursor)
    role = as_role(direction_id)
    if not company_id or role is None:
        if cursor:
            raise InvalidCursorError("A company and role are required")
        return InsightPage()
    service = _local_service()
    try:
        result = service.recommend_articles(
            company_id, role, limit=FEED_PAGE_SIZE, cursor=cursor, min_score=_min_score()
        )
    except (KeyError, AmbiguousProfileError):
        return InsightPage()
    cards = []
    for ranked in result.articles:
        try:
            cards.append(article_insight(service.repository.get_card(ranked.source_id), ranked))
        except KeyError:
            logger.warning("prepared_article_unavailable source=%s", ranked.source_id)
    return InsightPage(items=tuple(cards), next_cursor=result.next_cursor)


def _event_recommendation_page(
    company_id: str | None, direction_id: str, cursor: str = ""
) -> InsightPage:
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
    if os.environ.get("NEWS_FEED_MODE", "articles") != "events" and event_id.startswith(
        ("news:", "pdf:")
    ):
        role = as_role(direction_id)
        if not company_id or role is None:
            return None
        try:
            item, ranked = _local_service().get_recommended_article(
                company_id, event_id, role, min_score=_min_score()
            )
            return article_insight(item, ranked)
        except (KeyError, ValueError, psycopg.Error):
            return None
    return _event_recommendation_item(company_id, direction_id, event_id)


def article_source_for(
    company_id: str | None, direction_id: str, source_id: str
) -> SourceDocument | None:
    role = as_role(direction_id)
    if not company_id or role is None or not source_id.startswith(("news:", "pdf:")):
        return None
    try:
        item, _ = _local_service().get_recommended_article(
            company_id, source_id, role, min_score=_min_score()
        )
    except (KeyError, ValueError, psycopg.Error):
        return None
    source = item.article.source
    return SourceDocument(
        id=source_id,
        title=source.title,
        published_at=source.published_at.astimezone(ZoneInfo("Europe/Moscow")).date().isoformat()
        if source.published_at
        else None,
        excerpt=source.text,
        quality_warnings=source.pdf.quality_warnings if source.pdf else (),
    )


def _event_recommendation_item(
    company_id: str | None, direction_id: str, event_id: str
) -> Insight | None:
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
