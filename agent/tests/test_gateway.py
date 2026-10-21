"""Real LangChain/SDK requests over an in-process HTTP transport; no live API."""

import asyncio
import json
from pathlib import Path

import httpx2
import pytest
from langsmith.run_helpers import get_tracing_context
from openai import APIStatusError
from pydantic import SecretStr, ValidationError

from agent.__main__ import main
from agent.contracts import AgentContext, AnalysisDraft, SourceFragment
from agent.execution import AnalysisPlan, FetchRequest, ReviewResult
from agent.gateway import CallUsage, LangChainGatewayModel
from agent.ports import ModelBudgetExceededError, ModelOutputError
from agent.runner import run_agent
from agent.settings import DEFAULT_MODEL, PRIMARY_BASE_URL, RESERVE_BASE_URL, GatewaySettings

TEST_KEY = "sk-unit-test-not-a-real-key"


def settings() -> GatewaySettings:
    return GatewaySettings(api_key=SecretStr(TEST_KEY))


def response(
    content: str, *, finish_reason: str = "stop", with_usage: bool = True
) -> httpx2.Response:
    payload: dict[str, object] = {
        "id": "unit-test-response",
        "object": "chat.completion",
        "created": 1,
        "model": DEFAULT_MODEL,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": content},
                "finish_reason": finish_reason,
            }
        ],
    }
    if with_usage:
        payload["usage"] = {"prompt_tokens": 12, "completion_tokens": 3, "total_tokens": 15}
    return httpx2.Response(200, json=payload)


@pytest.mark.parametrize("base_url", [PRIMARY_BASE_URL, RESERVE_BASE_URL])
def test_smoke_uses_only_the_selected_gateway_and_a_small_token_limit(base_url: str) -> None:
    requests: list[httpx2.Request] = []

    def handle(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        assert str(request.url) == base_url + "/chat/completions"
        assert request.headers["Authorization"] == "Bearer " + TEST_KEY
        payload = json.loads(request.content)
        assert payload["model"] == DEFAULT_MODEL
        assert payload["max_tokens"] == 64 and payload["n"] == 1
        assert payload["stream"] is False
        assert "max_completion_tokens" not in payload
        assert "tools" not in payload and "response_format" not in payload
        assert get_tracing_context()["enabled"] is False
        return response("OK")

    async def scenario() -> CallUsage:
        configured = GatewaySettings.from_env(
            {"ALFA_LLM_API_KEY": TEST_KEY, "ALFA_LLM_BASE_URL": base_url}
        )
        async with LangChainGatewayModel(
            configured, transport=httpx2.MockTransport(handle)
        ) as model:
            return await model.check_api()

    usage = asyncio.run(scenario())

    assert len(requests) == 1
    assert usage.total_tokens == 15 and usage.stage == "CHECK_API"
    assert TEST_KEY not in usage.model_dump_json()


def test_three_adapter_phases_execute_the_actual_controller(
    context: AgentContext, draft: AnalysisDraft
) -> None:
    plan = AnalysisPlan(action="analyze", reason="Synthetic plan", hypotheses=draft.hypotheses)
    review = ReviewResult.model_validate(
        {"decision": {"action": "finalize", "reason": "Synthetic review"}}
    )
    outputs = [plan.model_dump_json(), draft.model_dump_json(), review.model_dump_json()]
    requests: list[dict[str, object]] = []
    usages: list[CallUsage] = []

    def handle(request: httpx2.Request) -> httpx2.Response:
        payload = json.loads(request.content)
        requests.append(payload)
        assert payload["max_tokens"] == settings().max_output_tokens
        return response(outputs[len(requests) - 1])

    class UnusedTools:
        async def search_bank_materials(self, request: FetchRequest) -> tuple[SourceFragment, ...]:
            raise AssertionError("This synthetic plan does not request search")

        async def get_source_fragment(self, fragment_id: str) -> SourceFragment:
            raise AssertionError("This synthetic plan does not request reading")

    async def scenario() -> None:
        async with LangChainGatewayModel(
            settings(), transport=httpx2.MockTransport(handle), on_usage=usages.append
        ) as model:
            result = await run_agent(context, model, UnusedTools())
        assert result.status == "finalized"
        assert result.draft == draft and result.model_calls == 3

    asyncio.run(scenario())

    assert len(requests) == 3
    assert [usage.stage for usage in usages] == ["PLAN", "ANALYZE", "VERIFY"]


def test_document_text_is_data_and_sdk_environment_cannot_redirect_the_key(
    context: AgentContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENAI_BASE_URL", "https://unrelated.invalid/v1")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-unrelated-environment-key")
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    source_text = context.company.facts[0].text

    def handle(request: httpx2.Request) -> httpx2.Response:
        assert str(request.url).startswith(PRIMARY_BASE_URL + "/")
        assert request.headers["Authorization"] == "Bearer " + TEST_KEY
        payload = json.loads(request.content)
        messages = payload["messages"]
        assert [item["role"] for item in messages] == ["system", "user"]
        assert source_text not in messages[0]["content"]
        assert source_text in messages[1]["content"]
        assert get_tracing_context()["enabled"] is False
        return response('{"action":"not_relevant","reason":"Synthetic terminal plan"}')

    async def scenario() -> None:
        async with LangChainGatewayModel(
            settings(), transport=httpx2.MockTransport(handle)
        ) as model:
            assert (await model.plan(context)).action == "not_relevant"

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "content",
    [
        '{"action":"not_relevant","reason":"unfinished"',
        '{"action":"not_relevant","action":"analyze","reason":"duplicate"}',
        '{"action":"not_relevant","reason":NaN}',
        '{"action":"not_relevant","reason":"test","invented_field":1}',
        '{"action":"not_relevant","reason":"test"} trailing explanation',
        "[]",
    ],
)
def test_invalid_json_is_not_repaired_or_retried(context: AgentContext, content: str) -> None:
    requests: list[httpx2.Request] = []

    def handle(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        return response(content)

    async def scenario() -> None:
        async with LangChainGatewayModel(
            settings(), transport=httpx2.MockTransport(handle)
        ) as model:
            with pytest.raises(ModelOutputError):
                await model.plan(context)

    asyncio.run(scenario())
    assert len(requests) == 1


def test_a_complete_json_fence_is_only_a_format_wrapper(context: AgentContext) -> None:
    async def scenario() -> None:
        async with LangChainGatewayModel(
            settings(),
            transport=httpx2.MockTransport(
                lambda request: response('```json\n{"action":"not_relevant","reason":"test"}\n```')
            ),
        ) as model:
            assert (await model.plan(context)).action == "not_relevant"

    asyncio.run(scenario())


@pytest.mark.parametrize("finish_reason", ["length", "content_filter", "tool_calls"])
def test_incomplete_or_unexpected_completion_is_rejected(
    context: AgentContext, finish_reason: str
) -> None:
    async def scenario() -> None:
        async with LangChainGatewayModel(
            settings(),
            transport=httpx2.MockTransport(
                lambda request: response(
                    '{"action":"not_relevant","reason":"test"}', finish_reason=finish_reason
                )
            ),
        ) as model:
            with pytest.raises(ModelOutputError):
                await model.plan(context)

    asyncio.run(scenario())


def test_missing_usage_is_unknown_rather_than_zero() -> None:
    async def scenario() -> CallUsage:
        async with LangChainGatewayModel(
            settings(),
            transport=httpx2.MockTransport(lambda request: response("OK", with_usage=False)),
        ) as model:
            return await model.check_api()

    usage = asyncio.run(scenario())
    assert usage.total_tokens is None


@pytest.mark.parametrize("status", [429, 500])
def test_provider_errors_do_not_trigger_retries_or_fallback(status: int) -> None:
    requests: list[httpx2.Request] = []

    def handle(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        return httpx2.Response(status, json={"error": {"message": "Synthetic provider failure"}})

    async def scenario() -> None:
        async with LangChainGatewayModel(
            settings(), transport=httpx2.MockTransport(handle)
        ) as model:
            with pytest.raises(APIStatusError):
                await model.check_api()

    asyncio.run(scenario())
    assert len(requests) == 1
    assert str(requests[0].url).startswith(PRIMARY_BASE_URL + "/")


def test_budget_exhaustion_has_a_distinct_safe_error() -> None:
    async def scenario() -> None:
        async with LangChainGatewayModel(
            settings(),
            transport=httpx2.MockTransport(
                lambda request: httpx2.Response(
                    429,
                    json={"error": {"message": "Budget has been exceeded; " + TEST_KEY}},
                )
            ),
        ) as model:
            with pytest.raises(ModelBudgetExceededError) as caught:
                await model.check_api()
            assert TEST_KEY not in str(caught.value)

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "values",
    [
        {},
        {"OPENAI_API_KEY": TEST_KEY},
        {"ALFA_LLM_API_KEY": TEST_KEY, "ALFA_LLM_MODEL": "unapproved/model"},
        {"ALFA_LLM_API_KEY": TEST_KEY, "ALFA_LLM_BASE_URL": "https://unrelated.invalid/v1"},
        {"ALFA_LLM_API_KEY": TEST_KEY, "ALFA_LLM_MAX_OUTPUT_TOKENS": "999999"},
    ],
)
def test_invalid_settings_fail_before_network(values: dict[str, str]) -> None:
    with pytest.raises(ValidationError):
        GatewaySettings.from_env(values)


def test_key_is_not_in_settings_representations() -> None:
    configured = settings()
    assert TEST_KEY not in repr(configured)
    assert TEST_KEY not in configured.model_dump_json()


def test_cli_reads_only_the_explicit_env_file_and_environment_has_priority(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / ".env"
    path.write_text("ALFA_LLM_API_KEY=" + TEST_KEY + "\nALFA_LLM_MODEL=" + DEFAULT_MODEL + "\n")
    monkeypatch.delenv("ALFA_LLM_API_KEY", raising=False)
    monkeypatch.setenv("ALFA_LLM_MODEL", "qwen/qwen3.6-35b-a3b")
    called: list[GatewaySettings] = []

    async def check(configured: GatewaySettings) -> None:
        called.append(configured)

    monkeypatch.setattr("agent.__main__._check", check)

    assert main(["check-api", "--env-file", str(path)]) == 0
    assert called[0].model == "qwen/qwen3.6-35b-a3b"
    assert called[0].api_key.get_secret_value() == TEST_KEY
    captured = capsys.readouterr()
    assert TEST_KEY not in captured.out + captured.err


def test_cli_configuration_error_does_not_expose_key(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("ALFA_LLM_API_KEY", TEST_KEY)
    monkeypatch.setenv("ALFA_LLM_MODEL", "unapproved/model")
    assert main(["check-api"]) == 2
    captured = capsys.readouterr()
    assert "model" in captured.err
    assert TEST_KEY not in captured.out + captured.err


def test_budget_error_stops_the_controller_after_one_request(context: AgentContext) -> None:
    requests: list[httpx2.Request] = []

    def handle(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        return httpx2.Response(429, json={"error": {"message": "Budget has been exceeded"}})

    class UnusedTools:
        async def search_bank_materials(self, request: FetchRequest) -> tuple[SourceFragment, ...]:
            raise AssertionError("Budget exhaustion must stop before tools")

        async def get_source_fragment(self, fragment_id: str) -> SourceFragment:
            raise AssertionError("Budget exhaustion must stop before tools")

    async def scenario() -> None:
        async with LangChainGatewayModel(
            settings(), transport=httpx2.MockTransport(handle)
        ) as model:
            result = await run_agent(context, model, UnusedTools())
        assert result.status == "failed" and result.error is not None
        assert result.error.code == "budget_exceeded"
        assert result.model_calls == 1 and result.draft is None

    asyncio.run(scenario())
    assert len(requests) == 1


def test_gateway_redirect_does_not_forward_the_team_key() -> None:
    requests: list[httpx2.Request] = []

    def handle(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        return httpx2.Response(307, headers={"Location": "https://unrelated.invalid/completions"})

    async def scenario() -> None:
        async with LangChainGatewayModel(
            settings(), transport=httpx2.MockTransport(handle)
        ) as model:
            with pytest.raises(APIStatusError):
                await model.check_api()

    asyncio.run(scenario())
    assert len(requests) == 1
    assert str(requests[0].url).startswith(PRIMARY_BASE_URL + "/")


def test_sdk_timeout_is_exposed_as_a_controller_timeout(context: AgentContext) -> None:
    requests: list[httpx2.Request] = []

    def handle(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        raise httpx2.ReadTimeout("Synthetic gateway timeout", request=request)

    async def scenario() -> None:
        async with LangChainGatewayModel(
            settings(), transport=httpx2.MockTransport(handle)
        ) as model:
            with pytest.raises(TimeoutError):
                await model.plan(context)

    asyncio.run(scenario())
    assert len(requests) == 1
