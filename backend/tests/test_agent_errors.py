"""The SSE terminal error must explain service failure instead of a missing card."""

import asyncio

import pytest

from agent.contracts import AgentContext, CompanyProfile, EventContext, SourceFragment
from agent.execution import ErrorCode, RunError, RunResult
from backend.agent_errors import model_failure_message
from backend.live_review import LiveBuffer, _produce


@pytest.mark.parametrize(
    "code, expected",
    [
        ("model_access", "отклонил доступ"),
        ("model_unavailable", "временно недоступна"),
        ("budget_exceeded", "Лимит расходов"),
        ("timeout", "не ответила вовремя"),
        ("invalid_response", "не прошёл проверку"),
    ],
)
def test_failed_review_keeps_safe_reason(
    monkeypatch: pytest.MonkeyPatch, code: ErrorCode, expected: str
) -> None:
    context = AgentContext(
        company=CompanyProfile(company_id="U_test"),
        event=EventContext(
            event_id="news:test",
            facts=(
                SourceFragment(id="fact", source_id="news:test", kind="event_fact", text="Факт."),
            ),
        ),
    )
    result = RunResult(
        status="failed",
        context=context,
        trace=(),
        model_calls=1,
        tool_calls=0,
        correction_used=False,
        elapsed_ms=1,
        error=RunError(code=code, stage="PLAN", operation="plan", message="Internal failure"),
    )

    async def review(*_args: object) -> RunResult:
        return result

    def forbidden(*_args: object) -> None:
        raise AssertionError("A failed run must not attempt to load a completed card")

    monkeypatch.setattr("backend.live_review.review_event", review)
    monkeypatch.setattr("backend.live_review.insight_for", forbidden)

    async def scenario() -> None:
        buffer = LiveBuffer()
        await _produce("unit-failure", buffer, "U_test", "finance", "news:test", "Факт.")
        assert buffer.events[-1] == {"type": "error", "message": model_failure_message(code)}
        assert expected in str(buffer.events[-1]["message"])
        assert not any(event["type"] in {"ready", "unavailable"} for event in buffer.events)

    asyncio.run(scenario())
