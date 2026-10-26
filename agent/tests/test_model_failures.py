"""Provider failures survive the controller without leaking raw responses."""

import asyncio
from pathlib import Path

import httpx2
import pytest
from pydantic import SecretStr

from agent.contracts import AgentContext
from agent.gateway import LangChainGatewayModel
from agent.runner import run_agent
from agent.settings import GatewaySettings
from agent.tests.test_runner import ScriptedTools


@pytest.mark.parametrize(
    "status, message, expected",
    [
        (401, "OpenrouterException 401 Unauthorized", "model_access"),
        (403, "Forbidden", "model_access"),
        (402, "Insufficient credits", "budget_exceeded"),
        (403, "Budget limit exceeded", "budget_exceeded"),
        (429, "Budget has been exceeded", "budget_exceeded"),
        (429, "all_deployments_in_cooldown", "model_unavailable"),
        (503, "Service unavailable", "model_unavailable"),
    ],
)
def test_controller_keeps_failure_category_without_retry(
    context: AgentContext, tmp_path: Path, status: int, message: str, expected: str
) -> None:
    calls: list[httpx2.Request] = []

    def handle(request: httpx2.Request) -> httpx2.Response:
        calls.append(request)
        return httpx2.Response(status, json={"error": {"message": message + " sk-private-body"}})

    async def scenario() -> None:
        settings = GatewaySettings(
            api_key=SecretStr("sk-offline-test"), usage_dir=tmp_path / "usage"
        )
        async with LangChainGatewayModel(settings, transport=httpx2.MockTransport(handle)) as model:
            result = await run_agent(context, model, ScriptedTools())
        assert result.status == "failed" and result.error is not None
        assert result.error.code == expected
        assert result.model_calls == 1 and len(calls) == 1
        assert "sk-private-body" not in result.model_dump_json()
        assert "OpenrouterException" not in result.model_dump_json()
        assert result.draft is None

    asyncio.run(scenario())
