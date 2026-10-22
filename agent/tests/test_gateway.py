"""Real LangChain/SDK requests over an in-process HTTP transport; no live API."""

import asyncio
import json
from pathlib import Path

import httpx2
import pytest
from langsmith.run_helpers import get_tracing_context
from openai import APIStatusError, AuthenticationError
from pydantic import SecretStr, ValidationError

from agent.__main__ import main
from agent.contracts import AgentContext, AnalysisDraft, AudienceRole, SourceFragment
from agent.debug import DebugEvent, DebugLoggingError
from agent.execution import FetchRequest
from agent.gateway import CallUsage, LangChainGatewayModel
from agent.local_run import PreparedContextTools
from agent.ports import ModelBudgetExceededError, ModelOutputError
from agent.runner import run_agent
from agent.settings import DEFAULT_MODEL, PRIMARY_BASE_URL, RESERVE_BASE_URL, GatewaySettings
from agent.usage import UsageJournal, UsagePersistenceError, UsageRecord

TEST_KEY = "sk-unit-test-not-a-real-key"


@pytest.fixture(autouse=True)
def isolated_usage_directory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("ALFA_LLM_USAGE_DIR", raising=False)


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


@pytest.mark.parametrize("role", [None, "management", "finance", "risk"])
def test_three_adapter_phases_execute_the_actual_controller(
    context: AgentContext,
    draft: AnalysisDraft,
    role: AudienceRole | None,
    wire_outputs: tuple[str, str, str],
) -> None:
    original = context
    context = context.model_copy(update={"audience_role": role})
    outputs = wire_outputs
    requests: list[dict[str, object]] = []
    usages: list[CallUsage] = []

    def handle(request: httpx2.Request) -> httpx2.Response:
        payload = json.loads(request.content)
        requests.append(payload)
        expected_limit = (
            settings().verify_max_output_tokens
            if len(requests) == 3
            else settings().max_output_tokens
        )
        assert payload["max_tokens"] == expected_limit
        data = json.loads(payload["messages"][1]["content"])
        assert data["context"]["audience_role"] == role
        assert data["context"]["company"]["company_id"] == original.company.company_id
        assert data["context"]["company"]["facts"][0]["id"] == "C1"
        assert data["context"]["company"]["facts"][0]["text"] == original.company.facts[0].text
        assert data["context"]["event"]["facts"][0]["id"] == "E1"
        assert data["context"]["event"]["facts"][0]["text"] == original.event.facts[0].text
        assert "unit-test-profile" not in payload["messages"][1]["content"]
        assert data["context"]["bank_materials"] == []
        system = payload["messages"][0]["content"]
        assert "предпочтение аудитории, не факт компании и не право доступа" in system
        assert "не выдумывай различия ради персонализации" in system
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
        records = [
            UsageRecord.model_validate_json(line)
            for line in model.usage_journal.path.read_text().splitlines()
        ]
        assert [record.stage for record in records] == ["PLAN", "ANALYZE", "VERIFY"]
        assert sum(record.total_tokens or 0 for record in records) == 45
        assert len({record.run_id for record in records}) == 1
        assert len({record.call_id for record in records}) == 3
        assert all(record.model == DEFAULT_MODEL for record in records)
        assert result.status == "finalized"
        assert result.draft == draft and result.model_calls == 3
        assert result.context == context

    asyncio.run(scenario())

    assert len(requests) == 3
    assert [usage.stage for usage in usages] == ["PLAN", "ANALYZE", "VERIFY"]


def test_stage_token_overrides_are_sent_independently(
    context: AgentContext, wire_outputs: tuple[str, str, str]
) -> None:
    calls = 0
    configured = GatewaySettings.from_env(
        {
            "ALFA_LLM_API_KEY": TEST_KEY,
            "ALFA_LLM_MAX_OUTPUT_TOKENS": "128",
            "ALFA_LLM_VERIFY_MAX_OUTPUT_TOKENS": "256",
        }
    )

    def handle(request: httpx2.Request) -> httpx2.Response:
        nonlocal calls
        index = calls
        calls += 1
        assert json.loads(request.content)["max_tokens"] == (128, 128, 256)[index]
        return response(wire_outputs[index])

    async def scenario() -> None:
        async with LangChainGatewayModel(
            configured, transport=httpx2.MockTransport(handle)
        ) as model:
            result = await run_agent(context, model, PreparedContextTools(context))
        assert result.status == "finalized" and result.model_calls == 3

    asyncio.run(scenario())


def test_wire_correction_round_trip_keeps_citations_and_internal_context(
    context: AgentContext, draft: AnalysisDraft, wire_outputs: tuple[str, str, str]
) -> None:
    broken = json.loads(wire_outputs[1])
    broken["claims"][1]["kind"] = "bank_position"
    outputs = [
        wire_outputs[0],
        json.dumps(broken),
        '{"action":"revise_analysis","reason":"Wrong bank attribution"}',
        wire_outputs[1],
        wire_outputs[2],
    ]
    requests: list[httpx2.Request] = []

    def handle(request: httpx2.Request) -> httpx2.Response:
        index = len(requests)
        requests.append(request)
        data = json.loads(json.loads(request.content)["messages"][1]["content"])
        if index == 2:
            assert data["grounding"]["issues"][0]["code"] == "wrong_evidence_kind"
        if index == 3:
            assert data["previous_draft"]["claims"][1]["evidence_ids"] == ["C1"]
            assert data["feedback"]["decision"]["action"] == "revise_analysis"
            assert data["plan"]["hypotheses"][0]["event_fact_ids"] == ["E1"]
        return response(outputs[index])

    async def scenario() -> None:
        async with LangChainGatewayModel(
            settings(), transport=httpx2.MockTransport(handle)
        ) as model:
            result = await run_agent(context, model, PreparedContextTools(context))
        assert result.status == "finalized" and result.correction_used
        assert result.model_calls == 5
        assert result.context == context and result.draft == draft

    asyncio.run(scenario())


def test_wire_quote_restoration_never_skips_substantive_review(
    context: AgentContext, wire_outputs: tuple[str, str, str]
) -> None:
    bad = json.loads(wire_outputs[1])
    bad["claims"][2]["text"] = "Неподтверждённое следствие."
    outputs = [
        wire_outputs[0],
        json.dumps(bad),
        '{"action":"insufficient_data","reason":"Unsupported interpretation"}',
    ]
    calls = 0

    def handle(request: httpx2.Request) -> httpx2.Response:
        nonlocal calls
        current = calls
        calls += 1
        if current == 2:
            data = json.loads(json.loads(request.content)["messages"][1]["content"])
            assert data["grounding"]["passed"] is True
            assert data["draft"]["claims"][2]["text"] == "Неподтверждённое следствие."
        return response(outputs[current])

    async def scenario() -> None:
        async with LangChainGatewayModel(
            settings(), transport=httpx2.MockTransport(handle)
        ) as model:
            result = await run_agent(context, model, PreparedContextTools(context))
        assert result.status == "insufficient_data"
        assert result.draft is None and result.model_calls == 3

    asyncio.run(scenario())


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
        {"ALFA_LLM_API_KEY": TEST_KEY, "ALFA_LLM_VERIFY_MAX_OUTPUT_TOKENS": "999999"},
        {"ALFA_LLM_API_KEY": TEST_KEY, "ALFA_LLM_VERIFY_MAX_OUTPUT_TOKENS": "0"},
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


@pytest.mark.parametrize("with_usage", [True, False])
def test_rejected_output_is_persisted_without_content_or_secrets(
    context: AgentContext, with_usage: bool
) -> None:
    async def scenario() -> None:
        async with LangChainGatewayModel(
            settings(),
            transport=httpx2.MockTransport(
                lambda request: response("PRIVATE_INVALID_OUTPUT", with_usage=with_usage)
            ),
        ) as model:
            with pytest.raises(ModelOutputError):
                await model.plan(context)
        text = model.usage_journal.path.read_text()
        record = UsageRecord.model_validate_json(text)
        assert record.total_tokens == (15 if with_usage else None)
        assert record.input_tokens == (12 if with_usage else None)
        assert record.output_tokens == (3 if with_usage else None)
        assert record.stage == "PLAN" and record.finish_reason == "stop"
        assert record.recorded_at.utcoffset() is not None
        assert "PRIVATE_INVALID_OUTPUT" not in text and TEST_KEY not in text
        assert context.company.facts[0].text not in text

    asyncio.run(scenario())


def test_journals_survive_reopening_and_concurrent_runs_do_not_overwrite(tmp_path: Path) -> None:
    first = UsageJournal(tmp_path)
    second = UsageJournal(tmp_path)
    usage = CallUsage(stage="VERIFY", model=DEFAULT_MODEL, total_tokens=5)

    async def scenario() -> None:
        await asyncio.gather(
            *(journal.append(usage, finish_reason="stop") for journal in [first, second] * 10)
        )

    asyncio.run(scenario())
    assert first.path != second.path
    for path in [first.path, second.path]:
        records = [UsageRecord.model_validate_json(line) for line in path.read_text().splitlines()]
        assert len(records) == 10 and len({record.call_id for record in records}) == 10
        assert sum(record.total_tokens or 0 for record in records) == 50


def test_unwritable_journal_fails_before_request(tmp_path: Path) -> None:
    blocked = tmp_path / "file"
    blocked.write_text("not a directory")
    configured = GatewaySettings(api_key=SecretStr(TEST_KEY), usage_dir=blocked)
    requests: list[httpx2.Request] = []

    def handle(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        return response("OK")

    with pytest.raises(UsagePersistenceError):
        LangChainGatewayModel(configured, transport=httpx2.MockTransport(handle))
    assert requests == []


def test_write_failure_does_not_repeat_paid_request() -> None:
    requests: list[httpx2.Request] = []

    def handle(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        return response("OK")

    async def scenario() -> None:
        async with LangChainGatewayModel(
            settings(), transport=httpx2.MockTransport(handle)
        ) as model:
            model.usage_journal.path.unlink()
            model.usage_journal.path.mkdir()
            with pytest.raises(UsagePersistenceError):
                await model.check_api()

    asyncio.run(scenario())
    assert len(requests) == 1


def test_cli_reports_journal_failure_without_secrets(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("ALFA_LLM_API_KEY", TEST_KEY)

    async def check(configured: GatewaySettings) -> None:
        raise UsagePersistenceError(TEST_KEY)

    monkeypatch.setattr("agent.__main__._check", check)
    assert main(["check-api"]) == 1
    captured = capsys.readouterr()
    assert "ALFA_LLM_USAGE_DIR" in captured.err and TEST_KEY not in captured.err


def test_cli_authentication_error_does_not_expose_provider_body(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("ALFA_LLM_API_KEY", TEST_KEY)

    async def check(configured: GatewaySettings) -> None:
        raise AuthenticationError(
            TEST_KEY,
            response=httpx2.Response(401, request=httpx2.Request("POST", PRIMARY_BASE_URL)),
            body={"error": {"message": TEST_KEY}},
        )

    monkeypatch.setattr("agent.__main__._check", check)
    assert main(["check-api"]) == 1
    captured = capsys.readouterr()
    assert "HTTP 401" in captured.err
    assert TEST_KEY not in captured.out + captured.err


@pytest.mark.parametrize("invalid", [False, True])
def test_debug_records_request_and_response_without_keys_headers_or_reasoning(
    context: AgentContext, invalid: bool
) -> None:
    configured = settings().model_copy(update={"debug_llm": True})
    fact = context.company.facts[0].model_copy(update={"text": "Synthetic key echo " + TEST_KEY})
    context = context.model_copy(
        update={"company": context.company.model_copy(update={"facts": (fact,)})}
    )
    content = (
        "INVALID " + TEST_KEY
        if invalid
        else json.dumps({"action": "not_relevant", "reason": "Echo " + TEST_KEY})
    )

    def handle(request: httpx2.Request) -> httpx2.Response:
        assert TEST_KEY in json.loads(request.content)["messages"][1]["content"]
        payload = response(content).json()
        payload["choices"][0]["message"]["reasoning_content"] = "HIDDEN_PRIVATE_REASONING"
        return httpx2.Response(200, json=payload)

    async def scenario() -> None:
        async with LangChainGatewayModel(
            configured, transport=httpx2.MockTransport(handle)
        ) as model:
            if invalid:
                with pytest.raises(ModelOutputError):
                    await model.plan(context)
            else:
                assert (await model.plan(context)).action == "not_relevant"
        assert model.debug_journal is not None
        text = model.debug_journal.path.read_text()
        events = [DebugEvent.model_validate_json(line) for line in text.splitlines()]
        assert [e.event for e in events] == (
            ["request", "response", "invalid_response"] if invalid else ["request", "response"]
        )
        assert events[0].system_text and events[0].data_text
        assert events[0].max_output_tokens == configured.max_output_tokens
        assert events[1].response_text == content.replace(TEST_KEY, "[REDACTED]")
        assert events[1].usage is not None and events[1].usage.total_tokens == 15
        assert events[1].finish_reason == "stop"
        assert len({e.call_id for e in events}) == 1
        token_record = UsageRecord.model_validate_json(model.usage_journal.path.read_text())
        assert token_record.call_id == events[0].call_id
        assert all(e.run_id == model.usage_journal.run_id for e in events)
        assert TEST_KEY not in text and "HIDDEN_PRIVATE_REASONING" not in text
        assert "Authorization" not in text and "Bearer" not in text

    asyncio.run(scenario())


def test_debug_is_disabled_by_default() -> None:
    async def scenario() -> None:
        async with LangChainGatewayModel(
            settings(), transport=httpx2.MockTransport(lambda r: response("OK"))
        ) as model:
            await model.check_api()
            assert model.debug_journal is None

    asyncio.run(scenario())
    assert not Path("agent/data/debug").exists()


def test_debug_error_does_not_persist_raw_provider_message() -> None:
    configured = settings().model_copy(update={"debug_llm": True})

    async def scenario() -> None:
        async with LangChainGatewayModel(
            configured,
            transport=httpx2.MockTransport(
                lambda r: httpx2.Response(
                    401, json={"error": {"message": "PRIVATE_PROVIDER_BODY " + TEST_KEY}}
                )
            ),
        ) as model:
            with pytest.raises(APIStatusError):
                await model.check_api()
        assert model.debug_journal is not None
        text = model.debug_journal.path.read_text()
        events = [DebugEvent.model_validate_json(line) for line in text.splitlines()]
        assert [e.event for e in events] == ["request", "error"]
        assert events[1].error_type == "http_401"
        assert TEST_KEY not in text and "PRIVATE_PROVIDER_BODY" not in text

    asyncio.run(scenario())


def test_debug_storage_failure_happens_before_paid_request(tmp_path: Path) -> None:
    usage_dir = tmp_path / "usage"
    (tmp_path / "debug").write_text("not a directory")
    requests: list[httpx2.Request] = []

    def handle(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        return response("OK")

    configured = settings().model_copy(update={"debug_llm": True, "usage_dir": usage_dir})
    with pytest.raises(DebugLoggingError):
        LangChainGatewayModel(configured, transport=httpx2.MockTransport(handle))
    assert requests == []


def test_cli_debug_flag_is_explicit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ALFA_LLM_API_KEY", TEST_KEY)
    monkeypatch.setenv("ALFA_LLM_DEBUG", "false")
    seen: list[bool] = []

    async def check(configured: GatewaySettings) -> None:
        seen.append(configured.debug_llm)

    monkeypatch.setattr("agent.__main__._check", check)
    assert main(["check-api", "--debug-llm"]) == 0
    assert seen == [True]
