"""Single-call explanation bridge. Company context preparation remains independent."""

import asyncio
import logging
import os

import psycopg
from openai import OpenAIError
from pydantic import ValidationError

from agent.contracts import AgentContext, AudienceRole
from agent.explanation import ExplanationRequest
from agent.failures import model_failure_code
from agent.gateway import LangChainGatewayModel
from agent.settings import GatewaySettings
from backend.agent_errors import model_failure_message
from backend.database import database_url
from backend.feed import as_role
from backend.stubs import explain_fragment
from recommendations.service import AmbiguousProfileError, RecommendationService
from recommendations.storage import PostgresRepository

logger = logging.getLogger(__name__)


def agent_enabled() -> bool:
    return os.environ.get("AGENT_ENABLED", "").strip().lower() in {"1", "true", "yes"}


def prepare_agent_context(
    company_id: str | None, event_id: str, direction_id: str
) -> AgentContext | None:
    """Компания из каталога, событие рекомендаций и роль профиля."""

    url = database_url()
    role: AudienceRole | None = as_role(direction_id)
    if url is None or not company_id or company_id.startswith("company-") or role is None:
        return None
    try:
        service = RecommendationService(PostgresRepository(url))
        return service.build_agent_context(company_id, event_id, role=role)
    except (KeyError, AmbiguousProfileError, ValueError, psycopg.Error):
        return None


class ExplanationUnavailableError(RuntimeError):
    """Safe API error, including failure to persist paid usage; no automatic retry."""


async def explain_block(request: ExplanationRequest) -> str:
    settings = GatewaySettings.from_env()
    async with asyncio.timeout(min(settings.timeout_seconds, 30)):
        async with LangChainGatewayModel(settings) as model:
            result = await model.explain(request)
    return result.explanation + " Это не позиция банка."


def explain_selection(request: ExplanationRequest) -> str:
    if not agent_enabled():
        return explain_fragment(request.fragment)
    try:
        return asyncio.run(explain_block(request))
    except (OSError, RuntimeError, TimeoutError, ValidationError, ValueError, OpenAIError) as error:
        logger.warning("[EXPLAIN] explanation unavailable; no retry")
        raise ExplanationUnavailableError(
            model_failure_message(model_failure_code(error))
            or "Не удалось получить объяснение. Попробуйте позже."
        ) from None
