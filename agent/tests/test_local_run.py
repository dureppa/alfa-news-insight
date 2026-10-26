"""Prepared-context CLI exercises the real runner and adapter without paid API calls."""

import asyncio
import json
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import httpx2
import pytest
from pydantic import SecretStr

from agent.__main__ import main
from agent.contracts import AgentContext, AnalysisDraft
from agent.execution import AnalysisPlan, FetchRequest, ReviewResult, RunLimits, RunResult
from agent.gateway import LangChainGatewayModel
from agent.generation import InterpretationOutput, ReviewOutput, assemble_draft
from agent.local_run import PreparedContextTools, SavedRun, analyze_prepared
from agent.ports import AnalysisModel, BankTools
from agent.runner import run_agent
from agent.settings import DEFAULT_MODEL, GatewaySettings
from agent.storage import PostgresRunRepository, RunStorageError
from agent.usage import UsageRecord


def test_configured_gateway_timeout_reaches_the_actual_controller(
    context: AgentContext, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    configured = GatewaySettings(
        api_key=SecretStr("sk-offline-test"), usage_dir=tmp_path / "usage", timeout_seconds=75
    )
    assert (
        GatewaySettings.from_env({"ALFA_LLM_API_KEY": "sk-offline-test"}).max_output_tokens == 4096
    )
    assert GatewaySettings.from_env({"ALFA_LLM_API_KEY": "sk-offline-test"}).timeout_seconds == 90

    async def controller(
        context: AgentContext, model: AnalysisModel, tools: BankTools, *, limits: RunLimits
    ) -> RunResult:
        assert limits.call_timeout_seconds == 75 and limits.run_timeout_seconds == 405
        assert limits.max_model_calls == 6
        return await run_agent(context, model, tools, limits=limits)

    def handle(request: httpx2.Request) -> httpx2.Response:
        from agent.tests.test_gateway import response

        assert json.loads(request.content)["max_tokens"] == 8192
        return response('{"action":"not_relevant","reason":"Scripted terminal plan"}')

    def factory(settings: GatewaySettings, *, bank_search_available: bool) -> LangChainGatewayModel:
        return LangChainGatewayModel(
            settings,
            bank_search_available=bank_search_available,
            transport=httpx2.MockTransport(handle),
        )

    monkeypatch.setattr("agent.local_run.run_agent", controller)
    monkeypatch.setattr("agent.local_run.LangChainGatewayModel", factory)
    _, saved = asyncio.run(analyze_prepared(configured, context, tmp_path / "runs"))
    assert saved.result.status == "not_relevant" and saved.result.model_calls == 1
    assert saved.metadata is not None and saved.metadata.max_output_tokens == 4096
    assert saved.metadata.plan_max_output_tokens == 8192
    assert saved.metadata.verify_max_output_tokens == 8192


@pytest.mark.parametrize("store_mode", ["local", "postgres", "db_failure"])
@pytest.mark.parametrize("outcome", ["finalized", "not_relevant", "failed"])
def test_saved_analysis_uses_real_runner_and_keeps_usage_link(
    context: AgentContext,
    draft: AnalysisDraft,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    outcome: str,
    store_mode: str,
) -> None:
    configured = GatewaySettings(api_key=SecretStr("sk-offline-test"), usage_dir=tmp_path / "usage")
    plan = AnalysisPlan(action="analyze", reason="Test", hypotheses=draft.hypotheses)
    review = ReviewResult.model_validate({"decision": {"action": "finalize", "reason": "Test"}})
    wire = InterpretationOutput(
        mechanism=draft.hypotheses[0].mechanism,
        text=draft.claims[-1].text,
        conditions=draft.hypotheses[0].conditions,
        missing_company_fields=draft.hypotheses[0].missing_company_fields,
    )
    draft = assemble_draft(context, plan, wire)
    outputs = [
        plan.model_dump_json(),
        wire.model_dump_json(),
        ReviewOutput(
            action=review.decision.action, reason=review.decision.reason
        ).model_dump_json(),
    ]
    requests: list[httpx2.Request] = []

    def handle(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        assert (
            "поиск банковских материалов НЕ подключён"
            in json.loads(request.content)["messages"][0]["content"]
        )
        if outcome == "failed":
            return httpx2.Response(401, json={"error": {"message": "sk-offline-test"}})
        content = (
            outputs[len(requests) - 1]
            if outcome == "finalized"
            else '{"action":"not_relevant","reason":"Test"}'
        )
        return httpx2.Response(
            200,
            json={
                "id": "test",
                "object": "chat.completion",
                "created": 1,
                "model": DEFAULT_MODEL,
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": content},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
            },
        )

    def factory(settings: GatewaySettings, *, bank_search_available: bool) -> LangChainGatewayModel:
        assert not bank_search_available
        return LangChainGatewayModel(
            settings, bank_search_available=False, transport=httpx2.MockTransport(handle)
        )

    monkeypatch.setattr("agent.local_run.LangChainGatewayModel", factory)
    repository = Mock(spec=PostgresRunRepository)
    repository.check_ready = AsyncMock()
    repository.save = AsyncMock(return_value=True)
    if store_mode == "db_failure":
        repository.save.side_effect = RunStorageError("Synthetic database outage")
        with pytest.raises(RunStorageError) as error:
            asyncio.run(
                analyze_prepared(configured, context, tmp_path / "runs", repository=repository)
            )
        assert error.value.result_file is not None
        path = error.value.result_file
        saved = SavedRun.model_validate_json(path.read_text())
    else:
        path, saved = asyncio.run(
            analyze_prepared(
                configured,
                context,
                tmp_path / "runs",
                repository=repository if store_mode == "postgres" else None,
            )
        )
    assert saved.metadata is not None
    assert saved.input_context == context
    if store_mode != "local":
        repository.check_ready.assert_awaited_once()
        repository.save.assert_awaited_once_with(saved.as_snapshot())
    assert saved.as_snapshot().usage_records == saved.usage_records
    assert SavedRun.model_validate_json(path.read_text()) == saved
    assert saved.result.status == outcome
    assert saved.result.model_calls == (3 if outcome == "finalized" else 1)
    assert "sk-offline-test" not in path.read_text()
    assert saved.result.context == context
    records = [
        UsageRecord.model_validate_json(line)
        for line in Path(saved.usage_file).read_text().splitlines()
    ]
    assert all(record.run_id == saved.run_id for record in records)
    assert len(records) == (0 if outcome == "failed" else len(requests))
    assert (saved.result.draft is not None) == (outcome == "finalized")


def test_cli_rejects_invalid_input_before_api(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "invalid.json"
    path.write_text('{"private_bad_field":"private content"}')
    assert main(["analyze", "--context-file", str(path)]) == 2
    captured = capsys.readouterr()
    assert "AgentContext" in captured.err
    assert "private content" not in captured.err
    assert main(["analyze", "--context-file", str(tmp_path / "missing.json")]) == 2


def test_cli_requires_context() -> None:
    with pytest.raises(SystemExit) as error:
        main(["analyze"])
    assert error.value.code == 2


def test_prepared_tools_do_not_pretend_bank_search_is_connected(context: AgentContext) -> None:
    tools = PreparedContextTools(context)
    with pytest.raises(RuntimeError):
        asyncio.run(tools.search_bank_materials(FetchRequest(query="test")))
    with pytest.raises(KeyError):
        asyncio.run(tools.get_source_fragment("unknown"))


def test_db_preflight_prevents_model_calls(
    context: AgentContext, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository = Mock(spec=PostgresRunRepository)
    repository.check_ready = AsyncMock(side_effect=RunStorageError("Unavailable"))
    factory = Mock()
    monkeypatch.setattr("agent.local_run.LangChainGatewayModel", factory)
    settings = GatewaySettings(api_key=SecretStr("sk-offline-test"))
    with pytest.raises(RunStorageError):
        asyncio.run(analyze_prepared(settings, context, tmp_path, repository=repository))
    factory.assert_not_called()


def test_init_db_does_not_require_llm_key(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("ALFA_LLM_API_KEY", raising=False)
    monkeypatch.setenv("ALFA_AGENT_DATABASE_URL", "password=synthetic-secret")
    initialize = AsyncMock()
    monkeypatch.setattr(PostgresRunRepository, "initialize", initialize)
    assert main(["init-db"]) == 0
    initialize.assert_awaited_once()
    assert "LLM не вызывалась" in capsys.readouterr().out


def test_store_db_requires_dsn_before_model_calls(
    context: AgentContext,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.delenv("ALFA_AGENT_DATABASE_URL", raising=False)
    path = tmp_path / "context.json"
    path.write_text(context.model_dump_json())
    assert main(["analyze", "--context-file", str(path), "--store-db"]) == 2
    assert "ALFA_AGENT_DATABASE_URL" in capsys.readouterr().err
