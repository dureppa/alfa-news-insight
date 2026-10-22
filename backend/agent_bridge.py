"""Место подключения агента к экрану уточнения.

Пока `AGENT_ENABLED` не включён, ответ остаётся честной заглушкой и модель не вызывается.
Включённый режим передаёт собранный контекст в `run_agent`. Банковский поиск ещё не подключён:
инструмент возвращает только фрагменты, которые уже лежат в контексте.
"""

import asyncio
import os

import psycopg
from pydantic import ValidationError

from agent.contracts import AgentContext, AudienceRole, SourceFragment
from agent.execution import FetchRequest, RunResult
from agent.gateway import LangChainGatewayModel
from agent.runner import run_agent
from agent.settings import GatewaySettings
from backend.database import database_url
from backend.feed import as_role
from backend.stubs import explain_fragment
from recommendations.service import AmbiguousProfileError, RecommendationService
from recommendations.storage import PostgresRepository


def agent_enabled() -> bool:
    return os.environ.get("AGENT_ENABLED", "").strip().lower() in {"1", "true", "yes"}


class CatalogBankTools:
    """Поиск по банку не подключён. Открыть можно только уже переданный фрагмент."""

    def __init__(self, context: AgentContext) -> None:
        self._fragments = {fragment.id: fragment for fragment in context.bank_materials}

    async def search_bank_materials(self, request: FetchRequest) -> tuple[SourceFragment, ...]:
        del request
        return ()

    async def get_source_fragment(self, fragment_id: str) -> SourceFragment:
        fragment = self._fragments.get(fragment_id)
        if fragment is None:
            raise KeyError(fragment_id)
        return fragment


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


def explanation_from_result(fragment: str, result: RunResult | None) -> str:
    """Текст для экрана. Позиция банка из черновика в ответ не подставляется."""

    if result is None:
        return explain_fragment(fragment)
    if result.status == "finalized" and result.draft is not None:
        texts = [claim.text for claim in result.draft.claims if claim.kind != "bank_position"]
        if texts:
            return f"{' '.join(texts)} Это не позиция банка."
    if result.status == "not_relevant":
        return f"Для фрагмента «{fragment}» агент не нашёл связи с компанией. Это не позиция банка."
    if result.status == "insufficient_data":
        return (
            "Для фрагмента "
            f"«{fragment}» агенту не хватило подтверждённых сведений. Это не позиция банка."
        )
    return explain_fragment(fragment)


async def run_prepared(context: AgentContext) -> RunResult:
    settings = GatewaySettings.from_env()
    async with LangChainGatewayModel(settings, bank_search_available=False) as model:
        return await run_agent(context, model, CatalogBankTools(context))


def explain_selection(
    fragment: str, company_id: str | None, event_id: str, direction_id: str
) -> str:
    if not agent_enabled():
        return explain_fragment(fragment)
    context = prepare_agent_context(company_id, event_id, direction_id)
    if context is None:
        return explain_fragment(fragment)
    try:
        result = asyncio.run(run_prepared(context))
    except (OSError, RuntimeError, TimeoutError, ValidationError, ValueError):
        return explain_fragment(fragment)
    return explanation_from_result(fragment, result)
