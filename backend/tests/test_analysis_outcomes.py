"""Semantic abstention must end streaming and survive reopening without model calls."""

import asyncio
from datetime import UTC, datetime
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from agent.contracts import (
    AgentContext,
    CompanyProfile,
    EventContext,
    SourceFragment,
    VerifyDecision,
)
from agent.execution import RunResult
from agent.run_records import RunMetadata, RunSnapshot
from backend.live_prepare import _saved_review, review_event
from backend.live_review import iter_card_review
from backend.models import Insight, Section


@pytest.fixture
def saved_outcome() -> RunSnapshot:
    now = datetime.now(UTC)
    context = AgentContext(
        company=CompanyProfile(company_id="U_test"),
        event=EventContext(
            event_id="news:test",
            facts=(
                SourceFragment(
                    id="fact",
                    source_id="news:test",
                    kind="event_fact",
                    text="Проверенный факт новости.",
                ),
            ),
        ),
        audience_role="finance",
    )
    return RunSnapshot(
        run_id=uuid4(),
        metadata=RunMetadata(
            model="test",
            prompt_version="test",
            max_output_tokens=4096,
            started_at=now,
            completed_at=now,
        ),
        input_context=context,
        result=RunResult(
            status="insufficient_data",
            context=context,
            trace=(),
            model_calls=1,
            tool_calls=0,
            correction_used=False,
            elapsed_ms=1,
            decision=VerifyDecision(
                action="insufficient_data",
                reason="Internal diagnostic: CL_PRODUCT_LOA_MARK and profile_as_of",
            ),
        ),
    )


def test_saved_semantic_result_is_scoped_and_validated(
    saved_outcome: RunSnapshot, monkeypatch: pytest.MonkeyPatch
) -> None:
    connection = MagicMock()
    connection.__enter__.return_value = connection
    connection.execute.return_value.fetchone.return_value = (saved_outcome.model_dump_json(),)
    monkeypatch.setattr("backend.live_prepare._dsn", lambda: "dbname=offline")
    monkeypatch.setattr(
        "backend.live_prepare.psycopg.connect", lambda *_args, **_kwargs: connection
    )
    assert _saved_review("U_test", "news:test", "finance") == saved_outcome.result
    sql, params = connection.execute.call_args.args
    assert params == ("U_test", "news:test", "finance")
    assert "completed_at DESC" in sql and "insufficient_data" in sql
    # A row must pass scope checks even if a faulty data source ignores SQL filters.
    assert _saved_review("other-company", "news:test", "finance") is None
    assert _saved_review("U_test", "other-event", "finance") is None
    assert _saved_review("U_test", "news:test", "risk") is None
    connection.execute.return_value.fetchone.return_value = ('{"invalid":"archive"}',)
    assert _saved_review("U_test", "news:test", "finance") is None


@pytest.mark.parametrize("manual", [False, True])
def test_reopening_reads_saved_outcome_before_key_or_model_setup(
    saved_outcome: RunSnapshot, monkeypatch: pytest.MonkeyPatch, manual: bool
) -> None:
    def forbidden(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("Cached semantic completion must not configure or call LLM")

    monkeypatch.setattr("backend.live_prepare._saved_review", lambda *_args: saved_outcome.result)
    monkeypatch.setattr("backend.live_prepare._fill_env", forbidden)
    monkeypatch.setattr("backend.live_prepare.analyze_prepared", forbidden)
    monkeypatch.delenv("ALFA_LLM_API_KEY", raising=False)
    for _ in range(2):
        assert (
            asyncio.run(review_event("U_test", "finance", "news:test", manual=manual))
            == saved_outcome.result
        )


def configure_card(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("backend.live_review.get_insight", lambda *_args: None)
    monkeypatch.setattr("backend.live_review.published_insights", lambda *_args: [])
    monkeypatch.setattr(
        "backend.live_review.recommendation_item",
        lambda *_args: Insight(
            id="news:test",
            fields=(),
            sections=(Section(id="whatHappened", body="Проверенный факт новости."),),
            followups=(),
        ),
    )


@pytest.mark.parametrize("status", ["insufficient_data", "not_relevant"])
def test_new_semantic_outcome_ends_stream_after_partial_draft(
    saved_outcome: RunSnapshot, monkeypatch: pytest.MonkeyPatch, status: str
) -> None:
    configure_card(monkeypatch)
    result = RunResult.model_validate(
        saved_outcome.result.model_dump()
        | {"status": status, "decision": {"action": status, "reason": "Internal diagnostic"}}
    )

    async def review(*_args: object, manual: bool = False) -> RunResult:
        from backend.live_review import ReviewProgress

        progress = _args[-1]
        assert isinstance(progress, ReviewProgress)
        await progress.begin_analysis()
        await progress.accept_text('{"mechanism":"Непроверенный черновик."}')
        await progress.begin_verification()
        return result

    monkeypatch.setattr("backend.live_review.review_event", review)

    async def scenario() -> None:
        events = [
            event async for event in iter_card_review("U_test", "finance", "news:test", "Финансы")
        ]
        assert events[-1] == {"type": "unavailable", "status": status}
        assert not any(event and event["type"] in {"ready", "error"} for event in events)

    asyncio.run(scenario())


def test_cached_outcome_crosses_real_sse_route_without_reason_or_model(
    saved_outcome: RunSnapshot, monkeypatch: pytest.MonkeyPatch, client: TestClient
) -> None:
    configure_card(monkeypatch)
    monkeypatch.setattr("backend.app.profile_company", lambda *_args: ("U_test", "finance"))
    monkeypatch.setattr("backend.live_prepare._saved_review", lambda *_args: saved_outcome.result)

    async def forbidden(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("Reopening must not call the model")

    monkeypatch.setattr("backend.live_prepare.analyze_prepared", forbidden)
    for _ in range(2):
        response = client.get("/api/insights/news:test/live?directionId=finance")
        assert response.status_code == 200
        assert '"type": "unavailable", "status": "insufficient_data"' in response.text
        assert "Проверенный факт новости." in response.text
        assert '"type": "error"' not in response.text
        assert "Internal diagnostic" not in response.text
        assert "CL_PRODUCT_" not in response.text


def test_new_review_returns_its_saved_semantic_result(
    saved_outcome: RunSnapshot, monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    from unittest.mock import AsyncMock

    from pydantic import SecretStr

    from agent.local_run import SavedRun
    from agent.settings import GatewaySettings

    monkeypatch.setattr("backend.live_prepare._saved_review", lambda *_args: None)
    monkeypatch.setattr("backend.live_prepare._fill_env", lambda: None)
    monkeypatch.setenv("ALFA_LLM_API_KEY", "sk-offline-test")
    monkeypatch.setattr("backend.live_prepare.database_url", lambda: "offline")
    monkeypatch.setattr("backend.live_prepare.ensure_password", lambda: None)
    monkeypatch.setattr("backend.live_prepare._dsn", lambda: "offline")
    monkeypatch.setattr("backend.live_prepare._run_dir", lambda: tmp_path)
    monkeypatch.setattr("backend.live_prepare.recommendation_service", lambda *_args: object())
    monkeypatch.setattr(
        "backend.live_prepare._event_context", lambda *_args, **_kwargs: saved_outcome.input_context
    )
    repository = MagicMock(initialize=AsyncMock())
    monkeypatch.setattr("backend.live_prepare.PostgresRunRepository", lambda *_args: repository)
    monkeypatch.setattr("backend.live_prepare.configured_bank_tools", lambda: None)
    monkeypatch.setattr(
        "backend.live_prepare.GatewaySettings.from_env",
        lambda: GatewaySettings(api_key=SecretStr("sk-offline-test")),
    )
    saved = SavedRun(run_id=saved_outcome.run_id, usage_file="offline", result=saved_outcome.result)
    analyze = AsyncMock(return_value=(tmp_path / "run.json", saved))
    monkeypatch.setattr("backend.live_prepare.analyze_prepared", analyze)
    result = asyncio.run(review_event("U_test", "finance", "news:test"))
    assert result == saved_outcome.result
    analyze.assert_awaited_once()
    assert analyze.call_args.args[1] == saved_outcome.input_context
    analyze.reset_mock()
    manual_calls = []

    def manual_context(company_id: str, source_id: str, role: str) -> AgentContext:
        manual_calls.append((company_id, source_id, role))
        return saved_outcome.input_context

    def forbidden(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("Manual selection must not initialize the recommender")

    monkeypatch.setattr("backend.live_prepare.manual_article_context", manual_context)
    monkeypatch.setattr("backend.live_prepare.recommendation_service", forbidden)
    assert asyncio.run(review_event("U_test", "finance", "news:test", manual=True)) == result
    assert manual_calls == [("U_test", "news:test", "finance")]
    analyze.assert_awaited_once()
    assert analyze.call_args.args[1] == saved_outcome.input_context
