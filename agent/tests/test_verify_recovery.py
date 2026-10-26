"""A confirmed provider length stop may repeat VERIFY, never the analysis pipeline."""

import asyncio
import json
from pathlib import Path

import httpx2
import pytest
from pydantic import SecretStr

from agent import prompts
from agent.contracts import AgentContext, AnalysisDraft, VerifyAction
from agent.execution import AnalysisPlan, FetchRequest, RunLimits, RunResult
from agent.gateway import LangChainGatewayModel
from agent.generation import InterpretationOutput, ReviewOutput
from agent.runner import run_agent
from agent.settings import GatewaySettings
from agent.tests.test_gateway import response
from agent.tests.test_runner import ScriptedTools
from agent.usage import UsageRecord


@pytest.mark.parametrize(
    ("finish", "content", "expected_calls", "status"),
    [
        ("length", '{"action":', 4, "finalized"),
        (
            "length",
            '{"action":"finalize","reason":"not a complete provider response"}',
            4,
            "finalized",
        ),
        ("stop", '{"action":', 3, "failed"),
        ("content_filter", "", 3, "failed"),
    ],
)
def test_retry_only_for_explicit_truncation(
    context: AgentContext,
    draft: AnalysisDraft,
    tmp_path: Path,
    finish: str,
    content: str,
    expected_calls: int,
    status: str,
) -> None:
    result, requests, usage = run_scenario(context, draft, tmp_path, finish, content)
    assert result.status == status
    assert result.model_calls == expected_calls == len(requests) == len(usage)
    assert result.tool_calls == 1
    assert [u.stage for u in usage] == ["PLAN", "ANALYZE", "VERIFY"] + (
        ["VERIFY"] if expected_calls == 4 else []
    )
    assert not result.correction_used
    if status == "finalized":
        assert usage[2].finish_reason == "length"
        assert usage[2].output_tokens == 8192
        assert any(
            t.operation == "verify_recovery" and t.status == "completed" for t in result.trace
        )
        assert any(t.issue_codes == ("truncated_output",) for t in result.trace)
        original = json.loads(requests[2].content)
        recovered = json.loads(requests[3].content)
        assert original["messages"][1] == recovered["messages"][1]
        assert len(recovered["messages"][0]["content"]) < len(original["messages"][0]["content"])
        assert prompts.VERIFY_RECOVERY in recovered["messages"][0]["content"]
        assert recovered["max_tokens"] == original["max_tokens"] == 8192
    else:
        assert result.draft is None


@pytest.mark.parametrize("limits", [RunLimits(), RunLimits(max_model_calls=3)])
def test_second_truncation_and_budget_exhaustion_stop_safely(
    context: AgentContext, draft: AnalysisDraft, tmp_path: Path, limits: RunLimits
) -> None:
    result, requests, usage = run_scenario(
        context, draft, tmp_path, "length", '{"action":', repeat_length=True, limits=limits
    )
    assert result.status == "failed"
    assert result.draft is None and result.error is not None
    assert result.error.code == "invalid_response" and result.error.stage == "VERIFY"
    assert len(requests) == len(usage) == min(limits.max_model_calls, 4)


def test_recovery_can_refuse_instead_of_publishing_a_draft(
    context: AgentContext, draft: AnalysisDraft, tmp_path: Path
) -> None:
    result, requests, _usage = run_scenario(
        context, draft, tmp_path, "length", '{"action":', recovered_action="insufficient_data"
    )
    assert result.status == "insufficient_data" and result.draft is None
    assert len(requests) == 4


def test_recovery_leaves_room_for_one_semantic_correction(
    context: AgentContext, draft: AnalysisDraft, tmp_path: Path
) -> None:
    result, requests, usage = run_scenario(
        context,
        draft,
        tmp_path,
        "length",
        '{"action":',
        recovered_action="revise_analysis",
        limits=RunLimits(max_model_calls=6),
    )
    assert result.status == "finalized" and result.correction_used
    assert len(requests) == len(usage) == result.model_calls == 6
    assert [u.stage for u in usage] == ["PLAN", "ANALYZE", "VERIFY", "VERIFY", "ANALYZE", "VERIFY"]
    assert result.tool_calls == 1


def run_scenario(
    context: AgentContext,
    draft: AnalysisDraft,
    tmp_path: Path,
    finish: str,
    content: str,
    *,
    repeat_length: bool = False,
    limits: RunLimits | None = None,
    recovered_action: VerifyAction = "finalize",
) -> tuple[RunResult, list[httpx2.Request], list[UsageRecord]]:
    plan = AnalysisPlan(
        action="analyze",
        reason="Test plan",
        hypotheses=draft.hypotheses,
        fetch=FetchRequest(query="Synthetic bank search"),
    )
    wire = InterpretationOutput(mechanism=draft.hypotheses[0].mechanism, text=draft.claims[-1].text)
    requests: list[httpx2.Request] = []

    def handle(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        if len(requests) == 1:
            return response(plan.model_dump_json())
        if len(requests) == 2:
            return response(wire.model_dump_json())
        if recovered_action == "revise_analysis" and len(requests) == 5:
            return response(wire.model_dump_json())
        if recovered_action == "revise_analysis" and len(requests) == 6:
            return response(
                ReviewOutput(action="finalize", reason="Corrected draft checked").model_dump_json()
            )
        if len(requests) == 3 or repeat_length:
            return (
                observed_truncation(content)
                if finish == "length"
                else response(content, finish_reason=finish)
            )
        return response(
            ReviewOutput(action=recovered_action, reason="Scripted review").model_dump_json()
        )

    async def scenario() -> tuple[RunResult, list[httpx2.Request], list[UsageRecord]]:
        settings = GatewaySettings(
            api_key=SecretStr("sk-test-recovery"), usage_dir=tmp_path / "usage"
        )
        async with LangChainGatewayModel(settings, transport=httpx2.MockTransport(handle)) as model:
            result = await run_agent(context, model, ScriptedTools(results=((),)), limits=limits)
            usage = [
                UsageRecord.model_validate_json(s)
                for s in model.usage_journal.path.read_text().splitlines()
            ]
            return result, requests, usage

    return asyncio.run(scenario())


def observed_truncation(content: str) -> httpx2.Response:
    # Only technical metadata survived the production failure. The response body
    # below is synthetic; it is not represented as a copy of provider output.
    metadata = json.loads(
        Path(__file__).with_name("fixtures").joinpath("verify-length-20261025.json").read_text()
    )
    payload = response(content, finish_reason=metadata["finish_reason"]).json()
    payload["usage"] = {
        "prompt_tokens": 12,
        "completion_tokens": metadata["output_tokens"],
        "total_tokens": 12 + metadata["output_tokens"],
    }
    return httpx2.Response(200, json=payload)


def test_card_api_keeps_draft_and_finishes_after_verify_recovery(
    context: AgentContext, draft: AnalysisDraft, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from fastapi.testclient import TestClient

    from agent.ports import AnalysisProgress
    from agent.tests.test_analysis_stream import _frames
    from backend.app import app
    from backend.live_review import sections_from_draft
    from backend.models import Insight, Section

    context = context.model_copy(update={"audience_role": "finance"})
    monkeypatch.delenv("APP_DATABASE_URL", raising=False)
    monkeypatch.setattr("backend.app.profile_company", lambda _request: ("test-company", "finance"))
    monkeypatch.setattr("backend.live_review.get_insight", lambda *_args: None)
    monkeypatch.setattr("backend.live_review.published_insights", lambda *_args: [])
    monkeypatch.setattr("backend.live_review._runs", {})
    initial = Insight(
        id="test-event",
        fields=(),
        followups=(),
        sections=(Section(id="whatHappened", body=context.event.facts[0].text),),
    )
    monkeypatch.setattr("backend.live_review.recommendation_item", lambda *_args: initial)
    plan = AnalysisPlan(action="analyze", reason="Scripted plan", hypotheses=draft.hypotheses)
    wire = InterpretationOutput(mechanism=draft.hypotheses[0].mechanism, text=draft.claims[-1].text)
    requests: list[httpx2.Request] = []
    result: RunResult | None = None

    def handle(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        if len(requests) == 1:
            return response(plan.model_dump_json())
        if len(requests) == 2:
            return httpx2.Response(
                200,
                content=_frames(wire.model_dump_json()),
                headers={"content-type": "text/event-stream"},
            )
        if len(requests) == 3:
            return observed_truncation('{"action":')
        return response('{"action":"finalize","reason":"Scripted review","fetch":{}}')

    async def review(
        _company: str, _role: str, _event: str, progress: AnalysisProgress, *, manual: bool = False
    ) -> RunResult:
        nonlocal result
        assert manual is False
        settings = GatewaySettings(
            api_key=SecretStr("sk-test-api-recovery"), usage_dir=tmp_path / "usage"
        )
        async with LangChainGatewayModel(
            settings, transport=httpx2.MockTransport(handle), analysis_progress=progress
        ) as model:
            result = await run_agent(context, model, ScriptedTools())
        return result

    def final(*_args: object) -> Insight:
        assert result is not None and result.draft is not None
        return Insight(
            id="saved-run",
            fields=(),
            followups=(),
            sections=tuple(
                Section(id=key, body=body)
                for key, body in sections_from_draft(context, result.draft).items()
            ),
        )

    monkeypatch.setattr("backend.live_review.review_event", review)
    monkeypatch.setattr("backend.live_review.insight_for", final)
    with TestClient(app) as client:
        answer = client.get("/api/insights/test-event/live?directionId=finance")
    assert answer.status_code == 200
    events = [json.loads(line[5:]) for line in answer.text.splitlines() if line.startswith("data:")]
    assert [e["phase"] for e in events if e["type"] == "phase"] == [
        "preparing",
        "analyzing",
        "verifying",
        "verifying",
    ]
    assert not any(e["type"] in ("reset", "error") for e in events)
    assert any(e["type"] == "section" and e["id"] == "impact" for e in events[:-1])
    assert events[-1]["type"] == "ready" and events[-1]["insight"]["id"] == "saved-run"
    assert len(requests) == 4
