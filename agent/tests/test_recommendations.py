"""Integration with the real ML service over synthetic repositories, no LLM cost."""

import asyncio
import json
import threading
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock

import httpx2
import pytest
from psycopg.conninfo import conninfo_to_dict

from agent.__main__ import main
from agent.contracts import AudienceRole
from agent.gateway import LangChainGatewayModel
from agent.local_run import SavedRun
from agent.recommendations import recommendation_service, select_recommended_context
from agent.settings import GatewaySettings
from recommendations.extraction import materialize
from recommendations.models import RecommendationResult
from recommendations.service import RecommendationService
from recommendations.storage import PostgresRepository
from recommendations.tests.conftest import NOW, MemoryRepository, company, extracted, stored


def service() -> RecommendationService:
    repository = MemoryRepository()
    record = company()
    repository.companies[record.company_id] = record
    for kind in ("rate", "strategy", "risk", "irrelevant"):
        article, batch = extracted(kind)
        repository.save_article(article)
        repository.publish_events(article, "unit", materialize(article, batch))
    return RecommendationService(repository)


@pytest.mark.parametrize(
    ("role", "first"), [("finance", "rate"), ("management", "strategy"), ("risk", "risk")]
)
def test_context_comes_from_ml_ranker_unchanged(role: AudienceRole, first: str) -> None:
    selected_service = service()
    context = asyncio.run(select_recommended_context(selected_service, "U_UNIT", role, as_of=NOW))
    assert context == selected_service.build_agent_context(
        "U_UNIT", stored(first).event_id, role, as_of=NOW
    )
    assert context.bank_materials == ()


def test_sync_service_runs_in_worker_thread(monkeypatch: pytest.MonkeyPatch) -> None:
    selected_service = service()
    original = selected_service.recommend_events
    thread = threading.get_ident()

    def checked(
        company_id: str,
        role: AudienceRole | None = None,
        *,
        as_of: datetime | None = None,
        limit: int = 10,
        window_days: int = 30,
    ) -> RecommendationResult:
        assert threading.get_ident() != thread
        return original(company_id, role, as_of=as_of, limit=limit, window_days=window_days)

    monkeypatch.setattr(selected_service, "recommend_events", checked)
    assert (
        asyncio.run(select_recommended_context(selected_service, "U_UNIT", as_of=NOW)) is not None
    )


def test_empty_feed_returns_none_and_naive_time_fails() -> None:
    selected_service = service()
    assert (
        asyncio.run(
            select_recommended_context(selected_service, "U_UNIT", as_of=NOW.replace(year=2025))
        )
        is None
    )
    with pytest.raises(ValueError, match="timezone"):
        asyncio.run(
            select_recommended_context(selected_service, "U_UNIT", as_of=datetime(2026, 10, 22))
        )


def test_cli_empty_feed_does_not_create_model_or_require_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("ALFA_LLM_API_KEY", raising=False)
    monkeypatch.setattr("agent.__main__.recommendation_service", lambda values: service())
    model = Mock()
    monkeypatch.setattr("agent.local_run.LangChainGatewayModel", model)
    assert (
        main(
            [
                "analyze-recommended",
                "--company-id",
                "U_UNIT",
                "--as-of",
                "2025-10-22T00:00:00+00:00",
                "--output-dir",
                str(tmp_path),
            ]
        )
        == 0
    )
    model.assert_not_called()
    assert "Подходящих событий нет" in capsys.readouterr().out
    assert not list(tmp_path.iterdir())


def test_cli_missing_ml_database_does_not_leak_secrets(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("RECOMMENDATIONS_DATABASE_URL", raising=False)
    assert main(["analyze-recommended", "--company-id", "U_UNIT"]) == 2
    assert "LLM не вызывалась" in capsys.readouterr().err
    with pytest.raises(ValueError):
        recommendation_service({})


def test_ml_context_reaches_model_and_saved_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    context = asyncio.run(select_recommended_context(service(), "U_UNIT", "risk", as_of=NOW))
    assert context is not None
    calls: list[httpx2.Request] = []

    def handle(request: httpx2.Request) -> httpx2.Response:
        calls.append(request)
        messages = json.loads(request.content)["messages"]
        data = json.loads(messages[1]["content"])
        assert data["context"]["audience_role"] == "risk"
        assert (
            "роль меняет акцент" in messages[0]["content"].lower()
            or "предпочтение аудитории" in messages[0]["content"].lower()
        )
        assert data["context"]["event"]["event_id"] == stored("risk").event_id
        assert data["context"]["bank_materials"] == []
        return httpx2.Response(
            200,
            json={
                "id": "offline",
                "object": "chat.completion",
                "created": 1,
                "model": "deepseek/deepseek-v4.1-flash",
                "choices": [
                    {
                        "index": 0,
                        "message": {
                            "role": "assistant",
                            "content": '{"action":"insufficient_data","reason":"Synthetic abstention"}',
                        },
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
            },
        )

    def factory(settings: GatewaySettings, *, bank_search_available: bool) -> LangChainGatewayModel:
        return LangChainGatewayModel(
            settings,
            bank_search_available=bank_search_available,
            transport=httpx2.MockTransport(handle),
        )

    monkeypatch.setattr("agent.local_run.LangChainGatewayModel", factory)
    monkeypatch.setattr("agent.__main__.recommendation_service", lambda values: service())
    monkeypatch.setenv("ALFA_LLM_API_KEY", "sk-offline-test")
    monkeypatch.setenv("ALFA_LLM_USAGE_DIR", str(tmp_path / "usage"))
    monkeypatch.setenv("ALFA_LLM_DEBUG", "false")
    assert (
        main(
            [
                "analyze-recommended",
                "--company-id",
                "U_UNIT",
                "--role",
                "risk",
                "--as-of",
                NOW.isoformat(),
                "--output-dir",
                str(tmp_path / "runs"),
            ]
        )
        == 0
    )
    path = next((tmp_path / "runs").glob("*.json"))
    saved = SavedRun.model_validate_json(path.read_text())
    assert len(calls) == 1
    assert saved.as_snapshot().input_context == context
    assert SavedRun.model_validate_json(path.read_text()).result.context.audience_role == "risk"


@pytest.mark.parametrize("embedded", [False, True])
def test_dotenv_password_reaches_libpq_without_global_env_mutation(
    embedded: bool,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: list[str] = []

    def factory(dsn: str) -> PostgresRepository:
        captured.append(dsn)
        return PostgresRepository(dsn)

    monkeypatch.setattr("agent.recommendations.PostgresRepository", factory)
    dsn = "host=localhost dbname=unit_test"
    if embedded:
        dsn += " password=embedded-test-password"
    recommendation_service(
        {"RECOMMENDATIONS_DATABASE_URL": dsn, "PGPASSWORD": "dotenv-test-password"}
    )
    params = conninfo_to_dict(captured[0])
    assert params["password"] == ("embedded-test-password" if embedded else "dotenv-test-password")
    assert params["connect_timeout"] == "5"


def test_mismatched_ml_role_is_rejected_before_analysis(monkeypatch: pytest.MonkeyPatch) -> None:
    selected_service = service()
    wrong_context = selected_service.build_agent_context(
        "U_UNIT", stored("rate").event_id, "risk", as_of=NOW
    )
    monkeypatch.setattr(
        selected_service, "build_agent_context", lambda *args, **kwargs: wrong_context
    )
    with pytest.raises(ValueError, match="does not match"):
        asyncio.run(select_recommended_context(selected_service, "U_UNIT", "finance", as_of=NOW))
