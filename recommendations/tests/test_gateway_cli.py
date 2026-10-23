import asyncio
import json
from pathlib import Path

import httpx2
import pytest
from pydantic import SecretStr

from agent.gateway import LangChainGatewayModel
from agent.settings import GatewaySettings
from recommendations.__main__ import main
from recommendations.extraction import PROMPT_VERSION, GatewayEventExtractor
from recommendations.tests.conftest import extracted


def test_extraction_uses_shared_gateway_and_records_its_prompt_version(tmp_path: Path) -> None:
    item, _ = extracted()
    response = {
        "events": [
            {
                "topic": "interest_rate",
                "kind": "policy_rate",
                "status": "occurred",
                "scope": "general",
                "coverage": "market",
                "subject": {"value": "Банк", "fragment": 1},
                "facts": [1],
                "status_fragment": 1,
                "coverage_fragment": 1,
                "rate_fragment": 1,
            }
        ]
    }
    requests: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        payload = json.loads(request.content)
        assert "companies" not in payload["messages"][1]["content"]
        data = json.loads(payload["messages"][1]["content"])
        assert data["fragments"][0] == {"id": 1, "text": item.source.text}
        assert "text" not in data
        assert payload["max_tokens"] == 4096
        return httpx2.Response(
            200,
            json={
                "id": "unit",
                "object": "chat.completion",
                "created": 1,
                "model": "deepseek/deepseek-v4.1-flash",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": json.dumps(response)},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 30, "completion_tokens": 20, "total_tokens": 50},
            },
        )

    async def scenario() -> None:
        settings = GatewaySettings(
            api_key=SecretStr("sk-unit-testing"), usage_dir=tmp_path / "usage", debug_llm=True
        )
        async with LangChainGatewayModel(
            settings, transport=httpx2.MockTransport(handler)
        ) as gateway:
            batch = await GatewayEventExtractor(gateway, settings.model).extract(item)
            assert batch.events[0].facts == (item.source.text,)
            assert batch.events[0].channels == ("financing", "liquidity")
            assert batch.events[0].rate_kind == "policy"
            record = json.loads(gateway.usage_journal.path.read_text())
            assert record["stage"] == "EXTRACT" and record["prompt_version"] == PROMPT_VERSION
            assert record["total_tokens"] == 50
            assert gateway.debug_journal is not None
            assert all(
                json.loads(line)["prompt_version"] == PROMPT_VERSION
                for line in gateway.debug_journal.path.read_text().splitlines()
            )

    asyncio.run(scenario())
    assert len(requests) == 1


def test_help_needs_no_database_or_key(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as error:
        main(["--help"])
    assert error.value.code == 0
    assert "export-context" in capsys.readouterr().out


def test_cli_errors_do_not_leak_dsn(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("RECOMMENDATIONS_DATABASE_URL", raising=False)
    assert main(["init-db"]) == 2
    result = capsys.readouterr()
    assert json.loads(result.err)["error"] == "operation_failed"
