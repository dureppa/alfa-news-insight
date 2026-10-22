"""Prepared-context CLI exercises the real runner and adapter without paid API calls."""

import asyncio
import json
from pathlib import Path

import httpx2
import pytest
from pydantic import SecretStr

from agent.__main__ import main
from agent.contracts import AgentContext, AnalysisDraft
from agent.execution import AnalysisPlan, FetchRequest, ReviewResult
from agent.gateway import LangChainGatewayModel
from agent.local_run import PreparedContextTools, SavedRun, analyze_prepared
from agent.settings import DEFAULT_MODEL, GatewaySettings
from agent.usage import UsageRecord


@pytest.mark.parametrize("outcome", ["finalized", "not_relevant", "failed"])
def test_saved_analysis_uses_real_runner_and_keeps_usage_link(
    context: AgentContext,
    draft: AnalysisDraft,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    outcome: str,
) -> None:
    configured = GatewaySettings(api_key=SecretStr("sk-offline-test"), usage_dir=tmp_path / "usage")
    plan = AnalysisPlan(action="analyze", reason="Test", hypotheses=draft.hypotheses)
    review = ReviewResult.model_validate({"decision": {"action": "finalize", "reason": "Test"}})
    outputs = [plan.model_dump_json(), draft.model_dump_json(), review.model_dump_json()]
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
    path, saved = asyncio.run(analyze_prepared(configured, context, tmp_path / "runs"))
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
