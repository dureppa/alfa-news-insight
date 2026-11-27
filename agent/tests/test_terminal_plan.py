"""Synthetic terminal PLAN regression; no live API or private model output."""

import asyncio
import json
import logging
from pathlib import Path

import httpx2
import pytest
from pydantic import SecretStr, ValidationError

from agent.contracts import AgentContext, AnalysisDraft, SourceFragment
from agent.execution import AnalysisPlan, FetchRequest
from agent.gateway import LangChainGatewayModel
from agent.generation import CompactAnalysisPlan
from agent.runner import run_agent
from agent.settings import GatewaySettings
from agent.tests.test_gateway import response

ARCHIVED_RESPONSE = Path(__file__).with_name("fixtures") / "plan-insufficient-data-fetch.json"


@pytest.mark.parametrize("action", ["insufficient_data", "not_relevant"])
@pytest.mark.parametrize("fetch", [{"query": "ставка ЦБ"}, {"fragment_ids": ["known:fragment"]}])
def test_terminal_wire_response_discards_unused_work_only(
    action: str, fetch: dict[str, object]
) -> None:
    raw = json.loads(ARCHIVED_RESPONSE.read_text()) | {"action": action, "fetch": fetch}
    original = json.dumps(raw, ensure_ascii=False)
    # The archived/execution contract remains strict; normalization belongs only
    # to new LLM outputs and cannot weaken the controller's tool invariant.
    with pytest.raises(ValidationError, match="terminal plan"):
        AnalysisPlan.model_validate(raw)
    plan = CompactAnalysisPlan.model_validate(raw)
    assert plan.action == action and plan.reason == raw["reason"]
    assert plan.hypotheses == () and not plan.fetch.has_work
    assert AnalysisPlan.model_validate(plan.model_dump()).action == action
    assert json.dumps(raw, ensure_ascii=False) == original


@pytest.mark.parametrize("action", ["insufficient_data", "not_relevant"])
def test_terminal_plan_with_hypothesis_is_still_invalid(action: str, draft: AnalysisDraft) -> None:
    with pytest.raises(ValidationError, match="terminal plan"):
        CompactAnalysisPlan.model_validate(
            {
                "action": action,
                "reason": "Test",
                "hypotheses": draft.hypotheses,
                "fetch": {"query": "test"},
            }
        )


@pytest.mark.parametrize(
    "fetch",
    [{"limit": 0}, {"query": ""}, {"extra": "forbidden"}, {"fragment_ids": ["same", "same"]}],
)
def test_terminal_normalization_does_not_hide_invalid_fetch_fields(
    fetch: dict[str, object],
) -> None:
    with pytest.raises(ValidationError):
        CompactAnalysisPlan.model_validate(
            {"action": "insufficient_data", "reason": "Test", "fetch": fetch}
        )


def test_analyze_fetch_is_preserved_and_hypothesis_is_required(draft: AnalysisDraft) -> None:
    fetch = FetchRequest(query="ставка ЦБ", fragment_ids=("known:fragment",))
    plan = CompactAnalysisPlan(
        action="analyze", reason="Test", hypotheses=draft.hypotheses, fetch=fetch
    )
    assert plan.fetch == fetch
    with pytest.raises(ValidationError, match="at least one hypothesis"):
        CompactAnalysisPlan(action="analyze", reason="Test", fetch=fetch)


def test_archived_response_finishes_controller_without_tools_or_retry(
    context: AgentContext,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    content = ARCHIVED_RESPONSE.read_text()
    raw = json.loads(content)
    calls: list[httpx2.Request] = []

    def handle(request: httpx2.Request) -> httpx2.Response:
        calls.append(request)
        assert len(calls) == 1, "A terminal result must not trigger a retry or analysis"
        return response(content)

    class UnusedTools:
        async def search_bank_materials(self, request: FetchRequest) -> tuple[SourceFragment, ...]:
            raise AssertionError("Terminal plans must not search")

        async def get_source_fragment(self, fragment_id: str) -> SourceFragment:
            raise AssertionError("Terminal plans must not open sources")

    # CLI tests configure a non-propagating console handler. Isolate capture
    # from that process-wide state without changing production logging.
    monkeypatch.setattr(logging.getLogger("agent"), "handlers", [caplog.handler])
    monkeypatch.setattr(logging.getLogger("agent"), "propagate", False)
    caplog.set_level(logging.INFO, logger="agent.generation")

    async def exercise() -> None:
        settings = GatewaySettings(
            api_key=SecretStr("sk-offline-terminal-test"),
            usage_dir=tmp_path / "usage",
            debug_llm=True,
        )
        async with LangChainGatewayModel(settings, transport=httpx2.MockTransport(handle)) as model:
            result = await run_agent(context, model, UnusedTools())
            assert result.status == "insufficient_data" and result.error is None
            assert result.draft is None and result.decision is not None
            assert result.decision.reason == raw["reason"]
            assert result.model_calls == 1 and result.tool_calls == 0
            assert not result.correction_used
            assert all(event.stage in {"PLAN", "FINALIZE"} for event in result.trace)
            assert len(model.usage_journal.path.read_text().splitlines()) == 1
            assert model.debug_journal is not None
            debug = [json.loads(line) for line in model.debug_journal.path.read_text().splitlines()]
            assert (
                next(event["response_text"] for event in debug if event["event"] == "response")
                == content
            )
            assert not any(event["event"] == "invalid_response" for event in debug)

    asyncio.run(exercise())
    assert len(calls) == 1
    assert "terminal_fetch_ignored action=insufficient_data" in caplog.text
    assert raw["fetch"]["query"] not in caplog.text
