"""Build evidence for a user-selected public article without ranking it."""

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from agent.contracts import AgentContext, AudienceRole, EventContext, SourceFragment
from backend.database import database_url
from backend.feed import _published_article
from recommendations.news import digest
from recommendations.pdf_news import evidence_location
from recommendations.storage import PostgresRepository


def manual_article_context(company_id: str, source_id: str, role: AudienceRole) -> AgentContext:
    url = database_url()
    if url is None or not source_id.startswith(("news:", "pdf:")):
        raise ValueError("Manual analysis requires a prepared public article")
    repository = PostgresRepository(url)
    company = repository.get_company(company_id)
    if company.ambiguous or company.profile.company_id != company_id:
        raise ValueError("Company profile is ambiguous or mismatched")
    item = repository.get_card(source_id)
    if item.article.source.source_id != source_id or not _published_article(
        item, datetime.now(UTC)
    ):
        raise ValueError("Article is not public")
    source = item.article.source
    quote = source.text[item.card.excerpt_start : item.card.excerpt_end]
    page, warnings = evidence_location(source, quote)
    published_at = (
        source.published_at.astimezone(ZoneInfo("Europe/Moscow")).date()
        if source.published_at
        else None
    )
    return AgentContext(
        company=company.profile,
        event=EventContext(
            event_id=source_id,
            published_at=published_at,
            facts=(
                SourceFragment(
                    id=source_id + ":articlefact:" + digest(quote),
                    source_id=source_id,
                    kind="event_fact",
                    text=quote,
                    page=page,
                    quality_warnings=warnings,
                    published_at=published_at,
                ),
            ),
        ),
        audience_role=role,
        relevance_reasons=(
            "Пользователь выбрал новость для разбора. Связь с компанией не подтверждена отбором; её необходимо проверить по фактам.",
        ),
    )
