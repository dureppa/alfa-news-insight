"""Context for a public article explicitly opened by the recipient of a link."""

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from agent.contracts import AgentContext, AudienceRole, EventContext, SourceFragment
from backend.feed import _published_article
from recommendations.article_recommendations import ArticleRepository
from recommendations.news import digest
from recommendations.pdf_news import evidence_location
from recommendations.service import AmbiguousProfileError


def shared_article_context(
    repository: ArticleRepository, company_id: str, source_id: str, role: AudienceRole
) -> AgentContext:
    item = repository.get_card(source_id)
    if not _published_article(item, datetime.now(UTC)):
        raise KeyError("Public article is unavailable")
    source = item.article.source
    company = repository.get_company(company_id)
    if company.ambiguous:
        raise AmbiguousProfileError("Ambiguous company profile")
    quote = source.text[item.card.excerpt_start : item.card.excerpt_end]
    if not quote.strip():
        raise ValueError("Public article has no excerpt")
    page, warnings = evidence_location(source, quote)
    published = (
        source.published_at.astimezone(ZoneInfo("Europe/Moscow")).date()
        if source.published_at
        else None
    )
    return AgentContext(
        company=company.profile,
        audience_role=role,
        event=EventContext(
            event_id=source_id,
            published_at=published,
            facts=(
                SourceFragment(
                    id=source_id + ":articlefact:" + digest(quote),
                    source_id=source_id,
                    kind="event_fact",
                    text=quote,
                    published_at=published,
                    page=page,
                    quality_warnings=warnings,
                ),
            ),
        ),
        relevance_reasons=(
            "Пользователь открыл общую ссылку на новость. Персональная значимость не подтверждена; проверьте её по фактам компании.",
        ),
    )
