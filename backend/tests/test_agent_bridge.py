"""Explain endpoint and real gateway over an offline transport; never run the controller."""

import json

import httpx2
import pytest

from agent.explanation import ExplanationRequest
from agent.gateway import LangChainGatewayModel
from agent.usage import UsageRecord
from backend.agent_bridge import agent_enabled, explain_selection
from backend.models import Insight, Section


def test_disabled_explanation_never_constructs_gateway(monkeypatch):
    monkeypatch.delenv("AGENT_ENABLED", raising=False)

    def fail(*args, **kwargs):
        raise AssertionError("Unexpected gateway")

    monkeypatch.setattr("backend.agent_bridge.LangChainGatewayModel", fail)
    assert not agent_enabled()
    text = explain_selection(ExplanationRequest(fragment="ставку", block_text="Про ставку."))
    assert "не подключён" in text


@pytest.mark.parametrize(
    "content, finish, status",
    [
        (
            '{"explanation":"Это ориентир стоимости денег, а не ставка вашего договора."}',
            "stop",
            200,
        ),
        ('{"explanation":" "}', "stop", 503),
        ("not json", "stop", 503),
        ('{"explanation":"Обрезано"}', "length", 503),
        ("http_error", "stop", 503),
        ("timeout", "stop", 503),
    ],
)
def test_endpoint_makes_one_scoped_call_and_keeps_usage(
    client,
    monkeypatch,
    tmp_path,
    content,
    finish,
    status,
):
    monkeypatch.setenv("AGENT_ENABLED", "true")
    monkeypatch.setenv("ALFA_LLM_API_KEY", "sk-offline-only-key")
    monkeypatch.setenv("ALFA_LLM_USAGE_DIR", str(tmp_path / "usage"))
    monkeypatch.setenv("ALFA_LLM_DEBUG", "true")
    block = "Стоимость\nфинансирования может измениться. Условия договора неизвестны."
    card = Insight(
        id="scoped",
        fields=(),
        followups=(),
        sections=(
            Section(id="impact", body=block),
            Section(id="limitations", body="Другой блок не должен отправляться."),
        ),
    )
    monkeypatch.setattr("backend.app.known_insight", lambda *args: card)
    calls = []

    def handle(request):
        calls.append(request)
        payload = json.loads(request.content)
        assert payload["n"] == 1
        assert "tools" not in payload
        assert json.loads(payload["messages"][1]["content"]) == {
            "fragment": "Стоимость финансирования",
            "block_text": block,
        }
        assert "2–4" in payload["messages"][0]["content"]
        if content == "http_error":
            return httpx2.Response(429, json={"error": {"message": "private failure"}})
        if content == "timeout":
            raise httpx2.ReadTimeout("private failure", request=request)
        return httpx2.Response(
            200,
            json={
                "id": "offline",
                "object": "chat.completion",
                "created": 1,
                "model": "deepseek/deepseek-v4.1-flash",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": content},
                        "finish_reason": finish,
                    }
                ],
                "usage": {"prompt_tokens": 25, "completion_tokens": 10, "total_tokens": 35},
            },
        )

    def factory(settings):
        return LangChainGatewayModel(settings, transport=httpx2.MockTransport(handle))

    monkeypatch.setattr("backend.agent_bridge.LangChainGatewayModel", factory)
    # If either the controller or ML selection is accidentally called, fail immediately.
    monkeypatch.setattr("agent.runner.run_agent", lambda *args: pytest.fail("Full agent called"))
    monkeypatch.setattr(
        "backend.agent_bridge.prepare_agent_context", lambda *args: pytest.fail("ML called")
    )
    result = client.post(
        "/api/insights/scoped/explain", json={"fragment": "Стоимость  финансирования"}
    )
    assert result.status_code == status
    assert len(calls) == 1
    assert "private failure" not in result.text
    records = [
        UsageRecord.model_validate_json(line)
        for p in (tmp_path / "usage").glob("*.jsonl")
        for line in p.read_text().splitlines()
    ]
    if content in {"http_error", "timeout"}:
        assert records == []  # Provider did not report usage; never invent zero tokens.
    else:
        assert len(records) == 1
        assert records[0].stage == "EXPLAIN"
        assert records[0].prompt_version == "explain-1"
        assert records[0].total_tokens == 35
    if status == 200:
        assert result.json()["explanation"].endswith("Это не позиция банка.")
    events = [
        json.loads(line)
        for p in (tmp_path / "debug").glob("*.jsonl")
        for line in p.read_text().splitlines()
    ]
    assert events[0]["stage"] == "EXPLAIN"
    assert all(e["prompt_version"] == "explain-1" for e in events)


@pytest.mark.parametrize(
    "sections, fragment",
    [
        ((Section(id="impact", body="Текст блока"),), "выдуманный текст"),
        (
            (
                Section(id="impact", body="Общий текст первый"),
                Section(id="whyCompany", body="Общий текст второй"),
            ),
            "Общий текст",
        ),
        ((Section(id="impact", body="а" * 12001),), "а"),
        ((Section(id="impact", body=None),), "текст"),
    ],
)
def test_invalid_selection_does_not_reach_llm(client, monkeypatch, sections, fragment):
    card = Insight(id="scoped", fields=(), followups=(), sections=sections)
    monkeypatch.setattr("backend.app.known_insight", lambda *args: card)
    monkeypatch.setattr("backend.app.explain_selection", lambda *args: pytest.fail("LLM reached"))
    assert (
        client.post("/api/insights/scoped/explain", json={"fragment": fragment}).status_code == 400
    )
