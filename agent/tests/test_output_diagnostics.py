import asyncio
import json
from pathlib import Path

import httpx2
import pytest
from pydantic import SecretStr

from agent.debug import DebugEvent
from agent.gateway import LangChainGatewayModel
from agent.generation import ReviewOutput
from agent.ports import ModelOutputError
from agent.settings import GatewaySettings
from agent.tests.test_gateway import response


@pytest.mark.parametrize(
    ("content", "finish", "error_type"),
    [
        ('{"action":', "stop", "json_syntax"),
        ('{"action":"finalize","reason":"ok","extra":"value"}', "stop", "schema_validation"),
        ('{"action":"finalize","reason":"ok","reason":"other"}', "stop", "json_structure"),
        ('{"action":', "length", "truncated_output"),
    ],
)
def test_output_errors_are_distinct_and_cost_is_recorded_without_retries(
    tmp_path: Path, content: str, finish: str, error_type: str
) -> None:
    requests = []

    def handle(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        assert json.loads(request.content)["response_format"] == {"type": "json_object"}
        return response(content, finish_reason=finish)

    async def run() -> None:
        settings = GatewaySettings(
            api_key=SecretStr("sk-test-output"), usage_dir=tmp_path / "usage", debug_llm=True
        )
        async with LangChainGatewayModel(settings, transport=httpx2.MockTransport(handle)) as model:
            with pytest.raises(ModelOutputError):
                await model.generate_structured(
                    "VERIFY", "Return JSON", ReviewOutput, {}, prompt_version="test"
                )
            assert len(model.usage_journal.path.read_text().splitlines()) == 1
            assert model.debug_journal is not None
            events = [
                DebugEvent.model_validate_json(s)
                for s in model.debug_journal.path.read_text().splitlines()
            ]
            assert events[-1].error_type == error_type
            if error_type == "schema_validation":
                assert events[-1].validation_issues == ("$:extra_forbidden",)
                assert "value" not in str(events[-1].validation_issues)
        assert len(requests) == 1

    asyncio.run(run())


def test_json_mode_does_not_change_ml_extraction_requests(tmp_path: Path) -> None:
    def handle(request: httpx2.Request) -> httpx2.Response:
        assert "response_format" not in json.loads(request.content)
        return response('{"action":"finalize","reason":"Test"}')

    async def run() -> None:
        settings = GatewaySettings(
            api_key=SecretStr("sk-test-output"), usage_dir=tmp_path / "usage"
        )
        async with LangChainGatewayModel(settings, transport=httpx2.MockTransport(handle)) as model:
            await model.generate_structured(
                "EXTRACT", "Return JSON", ReviewOutput, {}, prompt_version="test"
            )

    asyncio.run(run())
