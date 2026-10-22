"""Read one ranked event through the ML service; never extract or rerank here."""

import asyncio
from collections.abc import Mapping
from datetime import UTC, datetime

from psycopg.conninfo import conninfo_to_dict, make_conninfo

from agent.contracts import AgentContext, AudienceRole
from recommendations.service import RecommendationService, check_time
from recommendations.storage import PostgresRepository


def recommendation_service(values: Mapping[str, str]) -> RecommendationService:
    dsn = values.get("RECOMMENDATIONS_DATABASE_URL", "")
    if not dsn.strip():
        raise ValueError("Set RECOMMENDATIONS_DATABASE_URL")
    # CLI reads dotenv into a mapping; libpq cannot see PGPASSWORD there by itself.
    params = conninfo_to_dict(dsn)
    if "password" not in params and values.get("PGPASSWORD"):
        params["password"] = values["PGPASSWORD"]
    params.setdefault("connect_timeout", "5")
    return RecommendationService(PostgresRepository(make_conninfo("", **params)))


async def select_recommended_context(
    service: RecommendationService,
    company_id: str,
    role: AudienceRole | None = None,
    *,
    as_of: datetime | None = None,
) -> AgentContext | None:
    """Caller authorizes the company. Sync PostgreSQL work stays off the event loop."""
    if not company_id.strip():
        raise ValueError("A company ID is required")
    now = check_time(as_of or datetime.now(UTC))
    return await asyncio.to_thread(_select, service, company_id, role, now)


def _select(
    service: RecommendationService,
    company_id: str,
    role: AudienceRole | None,
    as_of: datetime,
) -> AgentContext | None:
    ranked = service.recommend_events(company_id, role, as_of=as_of, limit=1)
    if not ranked.events:
        return None
    selected = ranked.events[0]
    context = service.build_agent_context(company_id, selected.event_id, role, as_of=as_of)
    if (
        context.company.company_id != company_id
        or context.event.event_id != selected.event_id
        or context.audience_role != role
    ):
        raise ValueError("ML context does not match the requested company, event or role")
    return context
