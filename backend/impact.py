"""Project the canonical company/article assessment into cards; never call an agent."""

import logging

import psycopg

from agent.contracts import CompanyProfile
from backend.models import CardField, Insight
from backend.source_links import public_source_url
from recommendations.impact import ImpactCache, assess_company_article
from recommendations.models import SourceRecord

logger = logging.getLogger(__name__)


def with_company_impact(
    insight: Insight,
    profile: CompanyProfile,
    source: SourceRecord,
    cache: ImpactCache | None = None,
    *,
    raw_card: bool = False,
) -> Insight:
    try:
        assessment = assess_company_article(profile, source, cache)
    except (psycopg.Error, ValueError) as error:
        logger.warning("impact_cache_unavailable error=%s", type(error).__name__)
        assessment = assess_company_article(profile, source)
    fields = []
    for field in insight.fields:
        if field.id == "impactKind":
            fields.append(CardField(id=field.id, value=assessment.kind))
        elif field.id == "sourceName":
            fields.append(
                field.model_copy(
                    update={"href": public_source_url(source.url) if source.pdf is None else None}
                )
            )
        elif field.id != "impactReason":
            fields.append(field)
    fields.append(CardField(id="impactReason", value=assessment.reason))
    sections = insight.sections
    if raw_card:
        sections = tuple(
            section.model_copy(update={"body": assessment.reason})
            if section.id == "impact"
            else section.model_copy(
                update={
                    "body": "Предварительная оценка по известным признакам компании. "
                    + assessment.reason
                }
            )
            if section.id == "whyCompany" and assessment.effects
            else section.model_copy(
                update={
                    "body": "Показана условная оценка по известным признакам компании. Подробный разбор не подготовлен; это не позиция банка."
                }
            )
            if section.id == "limitations"
            else section
            for section in sections
        )
    return insight.model_copy(
        update={"fields": tuple(fields), "sections": sections, "source_id": source.source_id}
    )
