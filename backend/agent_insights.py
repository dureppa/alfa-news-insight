"""Карточки из сохранённых разборов агента.

Лента по-прежнему начинается с рекомендаций. Если для того же события есть
завершённый запуск этой компании и этого направления, вместо короткой карточки
отдаётся разбор из `completed_run_to_insight`. Модель отсюда не вызывается.
"""

import logging
import os
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

import psycopg
from pydantic import ValidationError

from agent.bank_rag import bank_database_url
from agent.bank_rag.models import BankDocument, SearchUnavailableError
from agent.bank_rag.storage import BankRepository
from agent.contracts import AudienceRole, CompanyProfile
from agent.run_records import RunSnapshot
from backend.agent_adapter import SourceMetadata, completed_run_to_insight
from backend.database import database_url, ensure_password
from backend.feed import (
    article_source_for,
    as_role,
    current_company_profile,
    recommendation_item,
    recommendation_items,
    recommendation_page,
)
from backend.impact import with_company_impact
from backend.models import Insight, InsightPage, SourceDocument
from backend.source_links import public_source_url
from backend.stubs import FEED_PAGE_SIZE
from recommendations.impact import ImpactCache
from recommendations.models import SourceRecord
from recommendations.pagination import (
    SNAPSHOT_TTL,
    InvalidCursorError,
    PageSnapshot,
    load_snapshot,
    save_snapshot,
    utcnow,
)
from recommendations.service import RecommendationService
from recommendations.storage import PostgresRepository

SourceReader = Callable[[str], SourceRecord | BankDocument]
logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PublishedInsight:
    event_id: str
    insight: Insight
    sources: tuple[SourceDocument, ...]
    news_source_id: str | None = None


class SavedFeedSnapshot(PageSnapshot):
    items: tuple[Insight, ...]


def agent_database_url() -> str | None:
    value = os.environ.get("ALFA_AGENT_DATABASE_URL", "").strip()
    if value:
        return value
    return database_url()


def merge_feed(recommended: list[Insight], published: list[PublishedInsight]) -> list[Insight]:
    """Рекомендация остаётся, пока для её события нет завершённого разбора."""

    by_event: dict[str, PublishedInsight] = {}
    by_source: dict[str, PublishedInsight] = {}
    for item in published:
        by_event.setdefault(item.event_id, item)
        if item.news_source_id:
            by_source.setdefault(item.news_source_id, item)
    if not recommended:
        return [item.insight for item in by_event.values()]
    merged: list[Insight] = []
    for card in recommended:
        replacement = by_event.get(card.id) or by_source.get(card.id)
        merged.append(replacement.insight if replacement is not None else card)
    return merged


def project_snapshot(
    snapshot: RunSnapshot,
    role: AudienceRole,
    read_source: SourceReader,
    profile: CompanyProfile | None = None,
    impact_cache: ImpactCache | None = None,
) -> PublishedInsight | None:
    context = snapshot.result.context
    if profile is not None and profile.company_id != context.company.company_id:
        return None
    if snapshot.input_context.audience_role != role or context.event.event_id == "":
        return None
    news_source_id = next(
        (fact.source_id for fact in context.event.facts if fact.kind == "event_fact"),
        "",
    )
    if not news_source_id:
        return None
    fragments = {
        fact.id: fact
        for fact in (*context.company.facts, *context.event.facts, *context.bank_materials)
    }
    cited: set[str] = set()
    if snapshot.result.draft is not None:
        for claim in snapshot.result.draft.claims:
            for citation in claim.citations:
                fragment = fragments.get(citation.evidence_id)
                if fragment is not None and fragment.kind != "company_fact":
                    cited.add(fragment.source_id)
    catalogue: dict[str, SourceMetadata] = {}
    try:
        for source_id in cited:
            record = read_source(source_id)
            published = (
                record.published_at.date()
                if isinstance(record.published_at, datetime)
                else record.published_at
            )
            url = public_source_url(record.url)
            catalogue[source_id] = SourceMetadata(
                source_id=record.source_id,
                title=record.title,
                kind=record.kind,
                published_at=published,
                url=url,
                is_pdf=not isinstance(record, SourceRecord) or record.pdf is not None,
            )
        bundle = completed_run_to_insight(
            snapshot,
            company_id=context.company.company_id,
            audience_role=role,
            news_source_id=news_source_id,
            sources=catalogue,
        )
    except (KeyError, ValidationError, ValueError, SearchUnavailableError) as error:
        logger.warning(
            "agent_insight_projection_failed run=%s error=%s",
            snapshot.run_id,
            type(error).__name__,
        )
        return None
    insight = bundle.insight
    try:
        article = read_source(news_source_id)
        if isinstance(article, SourceRecord):
            insight = with_company_impact(
                insight, profile or context.company, article, impact_cache
            )
            if profile is not None and {f.text for f in profile.facts} != {
                f.text for f in context.company.facts
            }:
                insight = insight.model_copy(
                    update={
                        "sections": tuple(
                            section.model_copy(
                                update={
                                    "body": (
                                        (section.body or "")
                                        + "\nТекущие сведения о компании отличаются от использованных в сохранённом разборе. Метка карточки учитывает текущие сведения; содержание разбора не пересчитано."
                                    ).strip()
                                }
                            )
                            if section.id == "limitations"
                            else section
                            for section in insight.sections
                        )
                    }
                )
    except (KeyError, ValueError, SearchUnavailableError):
        pass
    return PublishedInsight(
        event_id=context.event.event_id,
        insight=insight,
        sources=bundle.sources,
        news_source_id=news_source_id,
    )


def _snapshots(company_id: str) -> list[RunSnapshot]:
    url = agent_database_url()
    if url is None or not company_id or company_id.startswith("company-"):
        return []
    ensure_password()
    try:
        with psycopg.connect(url, connect_timeout=5) as connection:
            rows = connection.execute(
                "SELECT payload::text FROM agent_analysis.runs "
                "WHERE company_id = %s AND status = 'finalized' "
                "ORDER BY completed_at DESC LIMIT 30",
                (company_id,),
            ).fetchall()
    except psycopg.Error as error:
        logger.warning("agent_insight_storage_unavailable error=%s", type(error).__name__)
        return []
    snapshots: list[RunSnapshot] = []
    for row in rows:
        if not isinstance(row[0], str):
            continue
        try:
            snapshots.append(RunSnapshot.model_validate_json(row[0]))
        except ValidationError:
            logger.warning("agent_insight_snapshot_invalid")
            continue
    return snapshots


def _reader() -> SourceReader | None:
    url = database_url()
    if url is None:
        return None
    repository = PostgresRepository(url)
    service = RecommendationService(repository)

    def read_source(source_id: str) -> SourceRecord | BankDocument:
        if source_id.startswith("bankpdf:"):
            return BankRepository(bank_database_url(os.environ)).get_source(source_id)
        return service.get_source(source_id)

    return read_source


def published_insights(company_id: str | None, direction_id: str) -> list[PublishedInsight]:
    role = as_role(direction_id)
    reader = _reader()
    if role is None or reader is None or not company_id:
        return []
    repository = PostgresRepository(database_url() or "")
    profile = current_company_profile(repository, company_id)
    published: list[PublishedInsight] = []
    for snapshot in _snapshots(company_id):
        item = project_snapshot(snapshot, role, reader, profile, repository)
        if item is not None:
            published.append(item)
    return published


def feed_items(company_id: str | None, direction_id: str) -> list[Insight]:
    return merge_feed(
        recommendation_items(company_id, direction_id),
        published_insights(company_id, direction_id),
    )


def feed_page(company_id: str | None, direction_id: str, cursor: str = "") -> InsightPage:
    """Page the ranked corpus; saved-only feeds use the same scoped snapshot store."""
    role = as_role(direction_id)
    url = database_url()
    if cursor.startswith("saved1."):
        if not url or not company_id or role is None:
            raise InvalidCursorError("A company and role are required")
        snapshot, offset = load_snapshot(
            PostgresRepository(url), cursor, company_id, role, SavedFeedSnapshot, "saved1"
        )
        if offset >= len(snapshot.items):
            raise InvalidCursorError("Invalid saved feed offset")
        end = offset + FEED_PAGE_SIZE
        return InsightPage(
            ranking_version="saved-v1",
            items=snapshot.items[offset:end],
            next_cursor=f"{cursor.rsplit('.', 1)[0]}.{end}" if end < len(snapshot.items) else None,
        )
    page = recommendation_page(company_id, direction_id, cursor)
    published = published_insights(company_id, direction_id)
    if page.items:
        return page.model_copy(update={"items": tuple(merge_feed(list(page.items), published))})
    if cursor or not published:
        return page
    items = tuple(merge_feed([], published))
    next_cursor = None
    if len(items) > FEED_PAGE_SIZE and url and company_id and role is not None:
        key = save_snapshot(
            PostgresRepository(url),
            SavedFeedSnapshot(
                company_id=company_id,
                audience_role=role,
                expires_at=utcnow() + SNAPSHOT_TTL,
                items=items,
            ),
            "saved1",
        )
        next_cursor = f"{key}.{FEED_PAGE_SIZE}"
    return InsightPage(
        items=items[:FEED_PAGE_SIZE], next_cursor=next_cursor, ranking_version="saved-v1"
    )


def insight_for(company_id: str | None, direction_id: str, insight_id: str) -> Insight | None:
    # A recommendation's event URL can be opened before a run exists. Resolve that
    # same URL to the ready analysis once available, within the current scope.
    # Direct run links must also survive changes in the recommendation ranking.
    for published in published_insights(company_id, direction_id):
        if insight_id in (published.insight.id, published.event_id, published.news_source_id):
            return published.insight
    return recommendation_item(company_id, direction_id, insight_id)


def source_for(company_id: str | None, direction_id: str, source_id: str) -> SourceDocument | None:
    for item in published_insights(company_id, direction_id):
        for document in item.sources:
            if document.id == source_id:
                return document
    return article_source_for(company_id, direction_id, source_id)
