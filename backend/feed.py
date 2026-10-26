"""Personal recommendations and a newest-first catalog of prepared articles."""

import logging
import os
from datetime import UTC, datetime
from typing import cast
from zoneinfo import ZoneInfo

import psycopg

from agent.contracts import AudienceRole, CompanyProfile
from backend.database import database_url
from backend.impact import with_company_impact
from backend.models import Evidence, Insight, InsightPage, SourceDocument
from backend.source_links import is_pdf_url, public_source_url, publication_name
from backend.stubs import FEED_PAGE_SIZE, _stub, slice_feed
from recommendations.article_models import PreparedArticle, RankedArticle
from recommendations.article_recommendations import (
    DEFAULT_MIN_SCORE,
    ArticleRecommendationService,
    article_service,
)
from recommendations.encoder import DEFAULT_ENCODER_DIR
from recommendations.impact import ImpactCache
from recommendations.models import RankedEvent, SourceRecord, StoredEvent
from recommendations.pagination import (
    SNAPSHOT_TTL,
    InvalidCursorError,
    PageSnapshot,
    load_snapshot,
    save_snapshot,
    utcnow,
)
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
    insight = _stub(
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
    citation = Evidence(
        label=source.title,
        published_at=source.published_at.date().isoformat() if source.published_at else None,
        original_url=public_source_url(source.url)
        if source.pdf is None and not is_pdf_url(source.url)
        else None,
        source_name=source_name,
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


def article_insight(
    item: PreparedArticle,
    ranked: RankedArticle | None = None,
    *,
    profile: CompanyProfile | None = None,
    impact_cache: ImpactCache | None = None,
) -> Insight:
    source = item.article.source
    insight = _stub(
        source.source_id,
        "watch",
        source.published_at.isoformat() if source.published_at else "Дата не указана",
        source.title,
        item.card.preview,
        source.text[item.card.excerpt_start : item.card.excerpt_end],
        ranked.company_reason
        if ranked
        else "Показан исходный материал. Его значимость для вашей компании не подтверждена.",
        "Влияние на бизнес ещё не оценено. Доступен исходный материал.",
        None,
        (
            "Смысловой кандидат: сходство с профилем не подтверждает влияние на компанию. Подробный проверенный анализ пока не подготовлен. Это не позиция банка."
            if ranked
            else "Материал из общей ленты без персонального отбора. Влияние на компанию не подтверждено. Это не позиция банка."
        ),
        publication_name(source.url, pdf=source.pdf is not None),
    )
    citation = Evidence(
        label=source.title,
        published_at=source.published_at.astimezone(ZoneInfo("Europe/Moscow")).date().isoformat()
        if source.published_at
        else None,
        url="/sources/" + source.source_id,
        original_url=public_source_url(source.url)
        if source.pdf is None and not is_pdf_url(source.url)
        else None,
        source_name=publication_name(source.url) if source.pdf is None else None,
    )
    insight = insight.model_copy(
        update={
            "sections": tuple(
                section.model_copy(update={"evidence": citation})
                if section.id == "whatHappened"
                else section
                for section in insight.sections
            )
        }
    )

    return (
        with_company_impact(insight, profile, source, impact_cache, raw_card=True)
        if profile is not None
        else insight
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
    profile = service.repository.get_company(company_id).profile
    cards = []
    for ranked in result.articles:
        try:
            cards.append(
                article_insight(
                    service.repository.get_card(ranked.source_id),
                    ranked,
                    profile=profile,
                    impact_cache=cast(ImpactCache, service.repository),
                )
            )
        except KeyError:
            logger.warning("prepared_article_unavailable source=%s", ranked.source_id)
    return InsightPage(
        items=tuple(cards), next_cursor=result.next_cursor, ranking_version=result.ranking_version
    )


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
            return InsightPage(
                items=tuple(items),
                next_cursor=next_cursor,
                ranking_version=result.ranking_version + ":" + result.rules_version,
            )


class LatestArticleSnapshot(PageSnapshot):
    source_ids: tuple[str, ...]


def _article_repository() -> PostgresRepository:
    url = database_url()
    if url is None:
        raise psycopg.OperationalError("News database is not configured")
    return PostgresRepository(url)


def current_company_profile(
    repository: PostgresRepository, company_id: str | None
) -> CompanyProfile | None:
    if not company_id:
        return None
    try:
        return repository.get_company(company_id).profile
    except (KeyError, ValueError, psycopg.Error):
        # Do not substitute old facts from a saved analysis when a current profile is missing.
        return CompanyProfile(
            company_id=company_id, facts=(), missing_fields=("profile_unavailable",)
        )


def _published_article(item: PreparedArticle, now: datetime) -> bool:
    source = item.article.source
    return source.kind == "news" and (source.published_at is None or source.published_at <= now)


def chronological_page(cursor: str, company_id: str | None = None) -> InsightPage:
    """All prepared articles, newest first, with a stable snapshot and no encoder/LLM."""
    repository = _article_repository()
    profile = current_company_profile(repository, company_id)
    now = datetime.now(UTC)
    if cursor:
        snapshot, offset = load_snapshot(
            repository, cursor, "latest", None, LatestArticleSnapshot, "latest1"
        )
        if offset >= len(snapshot.source_ids):
            raise InvalidCursorError("Invalid latest feed offset")
        source_ids = snapshot.source_ids
        key = cursor.rsplit(".", 1)[0]
    else:
        latest: dict[str, PreparedArticle] = {}
        for item in repository.list_cards():
            if not _published_article(item, now):
                continue
            source = item.article.source
            source_key = source.url or source.source_id
            previous = latest.get(source_key)
            if previous is None or (
                source.fetched_at or source.published_at or datetime.min.replace(tzinfo=UTC),
                source.source_id,
            ) > (
                previous.article.source.fetched_at
                or previous.article.source.published_at
                or datetime.min.replace(tzinfo=UTC),
                previous.article.source.source_id,
            ):
                latest[source_key] = item
        articles = sorted(
            latest.values(),
            key=lambda item: (
                item.article.source.published_at is None,
                -item.article.source.published_at.timestamp()
                if item.article.source.published_at
                else 0,
                item.article.source.source_id,
            ),
        )
        seen: set[str] = set()
        ids: list[str] = []
        for item in articles:
            source = item.article.source
            content_key = "content:" + item.article.content_sha256
            if content_key in seen:
                continue
            if not _already_shown(seen, article_insight(item), source.source_id, source.url):
                seen.add(content_key)
                ids.append(source.source_id)
        source_ids = tuple(ids)
        offset = 0
        key = ""
        if len(source_ids) > FEED_PAGE_SIZE:
            key = save_snapshot(
                repository,
                LatestArticleSnapshot(
                    company_id="latest",
                    audience_role=None,
                    expires_at=utcnow() + SNAPSHOT_TTL,
                    source_ids=source_ids,
                ),
                "latest1",
            )
    items: list[Insight] = []
    while offset < len(source_ids) and len(items) < FEED_PAGE_SIZE:
        source_id = source_ids[offset]
        offset += 1
        try:
            article = repository.get_card(source_id)
        except KeyError:
            logger.warning("chronological_source_unavailable source=%s", source_id)
            continue
        if _published_article(article, now):
            items.append(article_insight(article, profile=profile, impact_cache=repository))
    return InsightPage(
        items=tuple(items),
        next_cursor=f"{key}.{offset}" if offset < len(source_ids) else None,
        ranking_version="chronological-v1",
    )


def catalog_item(event_id: str, company_id: str | None = None) -> Insight | None:
    """Prepared public article; legacy event links remain readable."""
    url = database_url()
    if url is None or not event_id:
        return None
    repository = PostgresRepository(url)
    now = datetime.now(UTC)
    if event_id.startswith(("news:", "pdf:")):
        try:
            article = repository.get_card(event_id)
            return (
                article_insight(
                    article,
                    profile=current_company_profile(repository, company_id),
                    impact_cache=repository,
                )
                if _published_article(article, now)
                else None
            )
        except (KeyError, ValueError, psycopg.Error):
            return None
    try:
        event = repository.get_event(event_id, now)
        if not event.context.facts:
            return None
        source = repository.get_source(event.context.facts[0].source_id)
        return insight_from_event(event, source=source)
    except (IndexError, KeyError, ValueError, psycopg.Error):
        return None


def _already_shown(seen: set[str], item: Insight, source_id: str, url: str | None) -> bool:
    title = ""
    happened = ""
    for field in item.fields:
        if field.id == "title":
            title = " ".join(field.value.casefold().split())
        elif field.id == "happenedAt":
            happened = field.value.strip()
    day = happened[:10] if len(happened) >= 10 and happened[4:5] == "-" else happened
    keys = [f"id:{item.id}", f"source:{source_id}"]
    if url and url.strip():
        keys.append(f"url:{url.strip()}")
    if title:
        keys.append(f"news:{title}|{day}")
    if any(key in seen for key in keys):
        return True
    seen.update(keys)
    return False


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
            service = _local_service()
            return article_insight(
                item,
                ranked,
                profile=service.repository.get_company(company_id).profile,
                impact_cache=cast(ImpactCache, service.repository),
            )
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
        item = _article_repository().get_card(source_id)
    except (KeyError, ValueError, psycopg.Error):
        return None
    if not _published_article(item, datetime.now(UTC)):
        return None
    source = item.article.source
    return SourceDocument(
        id=source_id,
        title=source.title,
        published_at=source.published_at.astimezone(ZoneInfo("Europe/Moscow")).date().isoformat()
        if source.published_at
        else None,
        excerpt=source.text,
        original_url=public_source_url(source.url),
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
