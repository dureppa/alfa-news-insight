"""Legacy event preparation and lazy analysis of an event or prepared article.

In article feed mode registration only saves the profile. The independent
news worker prepares previews and embeddings without LLM calls.
"""

import asyncio
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

import httpx2
import psycopg
from dotenv import dotenv_values
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from pydantic import SecretStr, ValidationError

from agent.bank_rag import configured_bank_tools
from agent.contracts import AgentContext, AudienceRole
from agent.execution import RunResult
from agent.gateway import LangChainGatewayModel
from agent.local_run import analyze_prepared
from agent.ports import AnalysisProgress, ModelBudgetExceededError
from agent.recommendations import recommendation_service
from agent.run_records import RunSnapshot
from agent.settings import GatewaySettings
from agent.storage import PostgresRunRepository
from backend.database import database_url, ensure_password
from backend.feed import _article_repository, _local_service, _min_score, as_role
from backend.manual_review import manual_article_context
from backend.shared_news import shared_article_context
from recommendations.extraction import GatewayEventExtractor, update_articles
from recommendations.news import NewsCollector
from recommendations.service import RecommendationService
from recommendations.settings import gateway_settings
from recommendations.storage import Repository

_NEWS_SOURCES = ("cbr", "interfax")
_NEWS_LIMIT = 20
_MAX_NEW_CALLS = 8


def prepare_company(company_id: str, direction_id: str) -> None:
    if os.environ.get("NEWS_FEED_MODE", "articles") == "articles":
        # The independent worker prepares the corpus; registration only saves the profile.
        return
    if not company_id or company_id.startswith("company-"):
        return
    role = as_role(direction_id)
    if role is None:
        return
    _fill_env()
    if database_url() is None or not os.environ.get("ALFA_LLM_API_KEY", "").strip():
        return
    ensure_password()
    try:
        asyncio.run(_prepare(company_id, role))
    except ModelBudgetExceededError:
        print("Общий бюджет ключа исчерпан. Подбор остановлен.", file=sys.stderr)
    except Exception as error:
        print(f"Подбор новостей не завершился: {type(error).__name__}", file=sys.stderr)


def _run_dir() -> Path:
    path = Path(os.environ.get("AGENT_RUN_DIR", "").strip() or "agent/data/runs")
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".write-probe"
        probe.write_text("", encoding="utf-8")
        probe.unlink()
    except OSError:
        path = Path("/tmp/agent-runs")
        path.mkdir(parents=True, exist_ok=True)
    return path


def _fill_env() -> None:
    for key, value in dotenv_values(".env").items():
        if value and not os.environ.get(key, "").strip():
            os.environ[key] = value


def _dsn() -> str:
    raw = os.environ.get("ALFA_AGENT_DATABASE_URL", "").strip() or (database_url() or "")
    params = conninfo_to_dict(raw)
    if "password" not in params and os.environ.get("PGPASSWORD"):
        params["password"] = os.environ["PGPASSWORD"]
    params.setdefault("connect_timeout", "5")
    return make_conninfo("", **params)


def _saved_review(company_id: str, event_id: str, role: AudienceRole) -> RunResult | None:
    """Reuse semantic outcomes in the same scope; technical failures stay retryable."""
    try:
        with psycopg.connect(_dsn()) as connection:
            row = connection.execute(
                "SELECT payload::text FROM agent_analysis.runs "
                "WHERE company_id = %s AND event_id = %s "
                "AND status IN ('finalized', 'insufficient_data', 'not_relevant') "
                "AND payload #>> '{input_context,audience_role}' = %s "
                "ORDER BY completed_at DESC LIMIT 1",
                (company_id, event_id, role),
            ).fetchone()
    except psycopg.Error:
        return None
    if row is None or not isinstance(row[0], str):
        return None
    try:
        saved = RunSnapshot.model_validate_json(row[0])
    except ValidationError:
        return None
    context = saved.input_context
    if (
        context.company.company_id != company_id
        or context.event.event_id != event_id
        or context.audience_role != role
        or saved.result.status not in {"finalized", "insufficient_data", "not_relevant"}
    ):
        return None
    return saved.result


def saved_semantic_outcome(
    company_id: str | None, event_id: str, role_id: str
) -> Literal["insufficient_data", "not_relevant"] | None:
    role = as_role(role_id)
    if not company_id or role is None or database_url() is None:
        return None
    ensure_password()
    saved = _saved_review(company_id, event_id, role)
    if saved is not None:
        if saved.status == "insufficient_data":
            return "insufficient_data"
        if saved.status == "not_relevant":
            return "not_relevant"
    return None


async def _prepare(company_id: str, role: AudienceRole) -> None:
    service = recommendation_service(os.environ)
    ranked = await asyncio.to_thread(service.recommend_events, company_id, role, limit=1)
    if not ranked.events:
        await _collect_and_extract(service.repository)
        ranked = await asyncio.to_thread(service.recommend_events, company_id, role, limit=1)
    if not ranked.events:
        print(
            f"Для компании {company_id} подходящих событий нет.",
            file=sys.stderr,
        )
        return
    print(
        f"Для компании {company_id} новости подобраны. Разбор откроется с карточки.",
        file=sys.stderr,
    )


def _event_context(
    service: RecommendationService,
    company_id: str,
    event_id: str,
    role: AudienceRole,
    *,
    shared: bool = False,
) -> AgentContext:
    now = datetime.now(UTC)
    if shared and event_id.startswith(("news:", "pdf:")):
        context = shared_article_context(_article_repository(), company_id, event_id, role)
    elif event_id.startswith(("news:", "pdf:")):
        context = _local_service().build_agent_context(
            company_id, event_id, role, as_of=now, min_score=_min_score()
        )
    else:
        context = service.build_agent_context(company_id, event_id, role, as_of=now)
    if (
        context.company.company_id != company_id
        or context.event.event_id != event_id
        or context.audience_role != role
    ):
        raise ValueError("ML context does not match the requested company, event or role")
    return context


async def review_event(
    company_id: str,
    role: AudienceRole,
    event_id: str,
    progress: AnalysisProgress | None = None,
    *,
    shared: bool = False,
    manual: bool = False,
) -> RunResult:
    """Return a saved or newly computed outcome, including semantic abstention."""
    saved_result = await asyncio.to_thread(_saved_review, company_id, event_id, role)
    if saved_result is not None:
        return saved_result
    _fill_env()
    if database_url() is None or not os.environ.get("ALFA_LLM_API_KEY", "").strip():
        raise RuntimeError("review_unconfigured")
    ensure_password()
    if manual:
        context = await asyncio.to_thread(manual_article_context, company_id, event_id, role)
    else:
        service = recommendation_service(os.environ)
        context = await asyncio.to_thread(
            _event_context, service, company_id, event_id, role, shared=shared
        )
    repository = PostgresRunRepository(SecretStr(_dsn()))
    await repository.initialize()
    bank_tools = configured_bank_tools()
    if bank_tools is not None:
        await bank_tools.check_ready()
    _result_path, saved = await analyze_prepared(
        GatewaySettings.from_env(),
        context,
        _run_dir(),
        repository=repository,
        bank_tools=bank_tools,
        progress=progress,
    )
    print(
        f"Разбор компании {company_id} сохранён, статус {saved.result.status}.",
        file=sys.stderr,
    )
    if saved.result.error is not None:
        print(
            f"Ошибка разбора: stage={saved.result.error.stage} "
            f"code={saved.result.error.code} run={saved.run_id}.",
            file=sys.stderr,
        )
    return saved.result


async def _collect_and_extract(repository: Repository) -> None:
    async with httpx2.AsyncClient(
        headers={"User-Agent": "AlfaNewsInsight-Hackathon/1.0"},
        trust_env=False,
    ) as client:
        articles, _errors = await NewsCollector(client).collect(_NEWS_SOURCES, _NEWS_LIMIT)
    settings = gateway_settings()
    async with LangChainGatewayModel(settings) as gateway:
        await update_articles(
            repository,
            GatewayEventExtractor(gateway, settings.model),
            articles,
            max_calls=_MAX_NEW_CALLS,
        )
