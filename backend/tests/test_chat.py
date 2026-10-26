"""Website chat: real gateway streaming over offline transport, scoped history and cancellation."""

import asyncio
import json
from datetime import UTC, datetime

import httpx2
import pytest

from agent.gateway import LangChainGatewayModel
from agent.tests.test_analysis_stream import _frames
from agent.usage import UsageRecord
from backend.chat import ChatAccess, chat_events, prepare_chat, stop_chat
from backend.chat_store import ChatConflictError, MemoryChatStore, chat_store
from backend.models import (
    ChatScope,
    ChatSendIn,
    ChatTurn,
    Evidence,
    Insight,
    Section,
    SourceDocument,
)


@pytest.fixture
def chat_setup(client, monkeypatch, tmp_path):
    monkeypatch.setenv("AGENT_ENABLED", "true")
    monkeypatch.setenv("ALFA_LLM_API_KEY", "sk-offline-only-key")
    monkeypatch.setenv("ALFA_LLM_USAGE_DIR", str(tmp_path / "usage"))
    block = "Стоимость финансирования может измениться. Условия договора неизвестны."
    source = SourceDocument(
        id="chat-source",
        title="Статья",
        excerpt=block,
        original_url="https://www.interfax.ru/business/123#details",
    )
    card = Insight(
        id="scoped",
        fields=(),
        followups=(),
        sections=(
            Section(
                id="whatHappened",
                body=block,
                evidence=Evidence(
                    label="Источник события",
                    url="/sources/chat-source",
                    original_url=source.original_url,
                    source_name="Интерфакс",
                    quote=block,
                ),
            ),
            Section(id="whyCompany", body="Проверенные сведения компании."),
        ),
    )
    monkeypatch.setattr(
        "backend.app.known_insight", lambda request, key, *args: card if key == "scoped" else None
    )
    monkeypatch.setattr("backend.app.analysis_status", lambda *args: "ready")
    monkeypatch.setattr("backend.app.get_source", lambda key: source if key == source.id else None)
    calls = []
    reply = {
        "answer": "Условия зависят от договора.\nНужны дополнительные сведения.",
        "citations": [{"source_id": "s1", "quote": "Условия договора неизвестны."}],
    }

    def handle(request):
        payload = json.loads(request.content)
        calls.append(json.loads(payload["messages"][1]["content"]))
        assert payload["stream"] is True
        assert payload["n"] == 1 and "tools" not in payload
        assert payload["stream_options"] == {"include_usage": True}
        return httpx2.Response(
            200,
            headers={"Content-Type": "text/event-stream"},
            content=_frames(json.dumps(reply, ensure_ascii=False)),
        )

    monkeypatch.setattr(
        "backend.chat.LangChainGatewayModel",
        lambda settings: LangChainGatewayModel(settings, transport=httpx2.MockTransport(handle)),
    )
    client.post("/api/profile", json={"name": "Оля", "directionId": "finance"})
    return calls, reply, card, tmp_path


def events(response):
    return [
        json.loads(frame[len("data: ") :])
        for frame in response.text.split("\n\n")
        if frame.startswith("data: ")
    ]


def send(client, key="first", message="Объясни вывод.", **extra):
    return client.post(
        "/api/insights/scoped/chat/messages",
        json={"clientMessageId": key, "message": message, **extra},
    )


def test_chat_streams_real_gateway_deltas_saves_sources_and_replays_without_new_call(
    client, chat_setup
):
    calls, reply, _, directory = chat_setup
    response = send(client)
    assert response.status_code == 200
    assert response.headers["X-Accel-Buffering"] == "no"
    frames = events(response)
    assert frames[0]["type"] == "accepted" and frames[-1]["type"] == "done"
    deltas = [frame["text"] for frame in frames if frame["type"] == "delta"]
    assert len(deltas) > 2 and "".join(deltas) == reply["answer"]
    turn = frames[-1]["turn"]
    assert turn["status"] == "completed"
    assert turn["evidence"][0]["quote"] == "Условия договора неизвестны."
    assert turn["evidence"][0]["originalUrl"] == "https://www.interfax.ru/business/123#details"
    assert client.get("/api/insights/scoped/chat").json()["turns"] == [turn]
    assert events(send(client))[-1]["turn"] == turn
    assert len(calls) == 1
    assert send(client, message="Другой вопрос.").status_code == 409
    assert len(calls) == 1
    records = [
        UsageRecord.model_validate_json(line)
        for path in (directory / "usage").glob("*.jsonl")
        for line in path.read_text().splitlines()
    ]
    assert len(records) == 1 and records[0].prompt_version == "insight-chat-2"
    assert records[0].total_tokens == 16


def test_followup_receives_server_history_and_selected_block(client, chat_setup):
    calls, _, card, _ = chat_setup
    send(client)
    result = send(
        client,
        key="second",
        message="Объясни мне этот фрагмент: «Условия договора неизвестны.»",
        fragment="Условия договора неизвестны.",
        sectionId="whatHappened",
    )
    assert events(result)[-1]["type"] == "done"
    assert len(calls) == 2
    assert calls[1]["fragment"] == "Условия договора неизвестны."
    assert calls[1]["selected_block"] == card.sections[0].body
    assert [item["role"] for item in calls[1]["history"]] == ["user", "assistant"]
    assert calls[1]["history"][0]["text"] == "Объясни вывод."
    assert "analysis_ready" not in calls[1]["context"]
    assert calls[1]["context"]["analysis_note"] == "Проверенный персональный разбор готов."


def test_chat_requires_owner_and_valid_question_and_selection(client, chat_setup):
    calls, _, _, _ = chat_setup
    assert send(client, message="   ").status_code == 400
    assert send(client, message="я" * 2001).status_code == 422
    assert send(client, fragment="Выдуманный фрагмент", sectionId="whatHappened").status_code == 400
    assert (
        client.post(
            "/api/insights/scoped/chat/messages",
            json={"clientMessageId": "x", "message": "Вопрос", "history": []},
        ).status_code
        == 422
    )
    assert client.get("/api/insights/missing/chat").status_code == 404
    assert calls == []
    send(client)
    owner_cookie = client.cookies.get("session")
    client.post("/api/profile", json={"name": "Катя", "directionId": "risk"})
    assert client.get("/api/insights/scoped/chat").json()["turns"] == []
    assert client.post("/api/insights/scoped/chat/messages/first/stop").status_code == 404
    client.cookies.clear()
    assert client.get("/api/insights/scoped/chat").status_code == 404
    assert send(client).status_code == 404
    client.cookies.set("session", owner_cookie)
    assert len(client.get("/api/insights/scoped/chat").json()["turns"]) == 1


def test_disabled_chat_keeps_history_and_never_calls_model(client, chat_setup, monkeypatch):
    calls, _, _, _ = chat_setup
    monkeypatch.setenv("AGENT_ENABLED", "false")
    history = client.get("/api/insights/scoped/chat")
    assert history.status_code == 200 and history.json()["enabled"] is False
    assert send(client).status_code == 503
    assert calls == []


def test_invalid_citation_is_failed_and_requires_explicit_retry(client, chat_setup, caplog):
    calls, reply, _, _ = chat_setup
    reply["citations"][0]["quote"] = "Выдуманная цитата."
    first = events(send(client))[-1]
    assert first["type"] == "error" and first["turn"]["status"] == "failed"
    assert first["turn"]["evidence"] == []
    assert "stage=citations category=ModelOutputError" in caplog.text
    assert "Выдуманная цитата" not in caplog.text
    assert events(send(client))[-1]["type"] == "error" and len(calls) == 1
    reply["citations"][0]["quote"] = "Условия договора неизвестны."
    assert events(send(client, retry=True))[-1]["type"] == "done"
    assert len(calls) == 2
    assert len(client.get("/api/insights/scoped/chat").json()["turns"]) == 1


def test_memory_reservation_serializes_conversation_and_keeps_completed_answers():
    memory = MemoryChatStore()
    scope = ChatScope(profile_id="p", direction_id="finance", insight_id="rate")
    now = datetime.now(UTC)
    turn = ChatTurn(
        id="t1",
        client_message_id="c1",
        message="Вопрос",
        created_at=now,
        updated_at=now,
        review_id="rate",
    )
    assert memory.reserve(scope, turn, False).fresh
    with pytest.raises(ChatConflictError):
        memory.reserve(
            scope, turn.model_copy(update={"id": "t2", "client_message_id": "c2"}), False
        )
    memory.finish(scope, "c1", "completed", "Ответ")
    assert memory.finish(scope, "c1", "cancelled", "").answer == "Ответ"
    assert not memory.reserve(scope, turn, True).fresh


@pytest.mark.parametrize("disconnect", [False, True])
def test_stop_and_disconnect_cancel_generation_and_preserve_partial_answer(monkeypatch, disconnect):
    cancelled = []

    class SlowModel:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def generate_structured(self, *args, **kwargs):
            try:
                await kwargs["on_text"]('{"answer":"Часть ответа')
                await asyncio.Event().wait()
            finally:
                cancelled.append(True)

    monkeypatch.setenv("ALFA_LLM_API_KEY", "sk-offline-only-key")
    monkeypatch.setattr("backend.chat.LangChainGatewayModel", lambda settings: SlowModel())
    scope = ChatScope(profile_id="cancel-owner", direction_id="finance", insight_id="rate")
    access = ChatAccess(
        scope=scope,
        insight=Insight(id="rate", fields=(), sections=(), followups=()),
        company_id=None,
        analysis_ready=True,
    )
    now = datetime.now(UTC)
    turn = ChatTurn(
        id="t-cancel",
        client_message_id="stop-me",
        message="Вопрос",
        created_at=now,
        updated_at=now,
        review_id="rate",
    )
    chat_store.reserve(scope, turn, False)
    prepared = prepare_chat(
        access, ChatSendIn(client_message_id="stop-me", message="Вопрос"), lambda key: None
    )

    async def scenario():
        stream = chat_events(access, turn, prepared, True)
        assert (await anext(stream)).type == "accepted"
        assert (await anext(stream)).text == "Часть ответа"
        if disconnect:
            await stream.aclose()
        else:
            await stop_chat(scope, "stop-me")
            terminal = await asyncio.wait_for(anext(stream), 2)
            assert terminal.type == "error" and terminal.turn.status == "cancelled"
            await stream.aclose()

    asyncio.run(scenario())
    assert cancelled == [True]
    stored = chat_store.get(scope, "stop-me")
    assert stored.status == "cancelled" and stored.answer == "Часть ответа"


def test_group_chat_builds_owned_context_and_streams_a_short_brief(client, chat_setup):
    calls, reply, _, directory = chat_setup
    reply["citations"][0]["source_id"] = "g1"
    reply["answer"] = (
        "1. Условия финансирования требуют уточнения.\n2. Проверьте действующий договор."
    )
    group = client.post(
        "/api/groups", json={"name": "Рабочие новости", "purpose": "Следить за изменениями"}
    ).json()
    group_id = group["id"]
    assert (
        client.post(f"/api/groups/{group_id}/items", json={"insightId": "scoped"}).status_code
        == 200
    )
    history = client.get(f"/api/groups/{group_id}/chat").json()
    assert history["enabled"] is True and history["contextId"].startswith("group:")
    payload = {
        "clientMessageId": "brief-1",
        "message": "Собери главное по этим новостям.",
        "brief": True,
    }
    result = client.post(f"/api/groups/{group_id}/chat/messages", json=payload)
    assert result.status_code == 200
    frames = events(result)
    assert frames[-1]["type"] == "done"
    assert "".join(frame["text"] for frame in frames if frame["type"] == "delta") == reply["answer"]
    assert frames[-1]["turn"]["reviewId"] == history["contextId"]
    assert frames[-1]["turn"]["brief"] is True
    assert calls[0]["context"]["title"] == "Рабочие новости"
    assert calls[0]["context"]["news"][0]["text"].startswith("Стоимость финансирования")
    assert calls[0]["context"]["covered_news"] == calls[0]["context"]["total_news"] == 1
    assert calls[0]["brief"] is True
    repeated = client.post(f"/api/groups/{group_id}/chat/messages", json=payload)
    assert events(repeated)[-1]["type"] == "done" and len(calls) == 1
    assert client.get("/api/insights/scoped/chat").json()["turns"] == []
    records = [
        UsageRecord.model_validate_json(line)
        for path in (directory / "usage").glob("*.jsonl")
        for line in path.read_text().splitlines()
    ]
    assert records[0].prompt_version == "group-chat-1"
    original_revision = history["contextId"]
    client.put(
        f"/api/groups/{group_id}", json={"name": "Рабочие новости", "purpose": "Другая задача"}
    )
    assert client.get(f"/api/groups/{group_id}/chat").json()["contextId"] != original_revision
    client.post("/api/profile", json={"name": "Другой пользователь", "directionId": "risk"})
    assert client.get(f"/api/groups/{group_id}/chat").status_code == 404
    assert client.post(f"/api/groups/{group_id}/chat/messages", json=payload).status_code == 404
    assert len(calls) == 1


def test_empty_group_cannot_start_generation_and_long_brief_is_not_completed(client, chat_setup):
    calls, reply, _, _ = chat_setup
    group_id = client.post("/api/groups", json={"name": "Пустая"}).json()["id"]
    assert client.get(f"/api/groups/{group_id}/chat").json()["enabled"] is False
    payload = {"clientMessageId": "brief", "message": "Собери главное.", "brief": True}
    assert client.post(f"/api/groups/{group_id}/chat/messages", json=payload).status_code == 400
    assert calls == []
    client.post(f"/api/groups/{group_id}/items", json={"insightId": "scoped"})
    reply["answer"] = "я" * 900
    result = client.post(f"/api/groups/{group_id}/chat/messages", json=payload)
    assert events(result)[-1]["type"] == "error"
    assert client.get(f"/api/groups/{group_id}/chat").json()["turns"][0]["status"] == "failed"


def test_unready_chat_explains_news_without_readiness_flag_or_private_sources(
    client, chat_setup, monkeypatch
):
    calls, reply, card, _ = chat_setup
    private = "CL_PRODUCT_RKO_MARK: 1.0; закрытая строка профиля"
    old_card = card.model_copy(
        update={
            "sections": (
                *card.sections,
                Section(
                    id="impact",
                    body="Условный вывод.",
                    evidence=Evidence(
                        label="Сведения о компании", quote=private, url="/sources/private"
                    ),
                ),
            )
        }
    )
    monkeypatch.setattr("backend.app.known_insight", lambda *args: old_card)
    monkeypatch.setattr("backend.app.analysis_status", lambda *args: "preview")
    reply["answer"] = (
        "Новость описывает проект закона. Применимость к компании пока не установлена."
    )
    result = send(client)
    assert events(result)[-1]["turn"]["status"] == "completed"
    payload = calls[0]["context"]
    assert "analysis_ready" not in payload
    assert "Подтверждённого персонального вывода нет" in payload["analysis_note"]
    assert [s["id"] for s in payload["sections"]] == ["whatHappened"]
    assert private not in json.dumps(calls, ensure_ascii=False)


def test_chat_redacts_machine_fields_in_deltas_and_final_answer(client, chat_setup):
    calls, reply, _, _ = chat_setup
    reply["answer"] = (
        "analysis_ready = false. В профиле CL_PRODUCT_RKO_MARK: 1.0. "
        "Действующий договор это не подтверждает."
    )
    frames = events(send(client))
    streamed = "".join(frame["text"] for frame in frames if frame["type"] == "delta")
    answer = frames[-1]["turn"]["answer"]
    assert frames[-1]["type"] == "done" and calls
    for text in (streamed, answer):
        assert "analysis_ready" not in text and "CL_PRODUCT" not in text and "1.0" not in text
    assert "Действующий договор это не подтверждает." in answer
    assert "проверенного персонального вывода пока нет" in answer


def test_historical_chat_hides_private_evidence_without_rewriting_storage(
    client, chat_setup, monkeypatch
):
    calls, _, card, _ = chat_setup
    access = ChatAccess(
        scope=ChatScope(profile_id="legacy-owner", direction_id="finance", insight_id="scoped"),
        insight=card,
        company_id=None,
        analysis_ready=True,
    )
    monkeypatch.setattr("backend.app.chat_access", lambda *args: access)
    now = datetime.now(UTC)
    turn = ChatTurn(
        id="legacy-turn",
        client_message_id="legacy",
        message="Поясни",
        created_at=now,
        updated_at=now,
        review_id=access.review_id,
    )
    chat_store.reserve(access.scope, turn, False)
    private = Evidence(
        label="Сведения о компании", quote="CL_PRODUCT_RKO_MARK: 1.0", url="/sources/private"
    )
    public = Evidence(label="Источник события", quote="Публичная новость.")
    stored = chat_store.finish(
        access.scope, "legacy", "completed", "analysis_ready=false", (private, public)
    )
    assert stored is not None
    original = stored.model_dump_json()
    history = client.get("/api/insights/scoped/chat").json()["turns"]
    assert len(history) == 1
    assert [item["label"] for item in history[0]["evidence"]] == ["Источник события"]
    assert "analysis_ready" not in history[0]["answer"]
    assert "CL_PRODUCT" not in json.dumps(history, ensure_ascii=False)
    replay = events(send(client, key="legacy", message="Поясни"))[-1]
    assert replay["type"] == "done" and replay["turn"] == history[0]
    assert calls == []
    assert chat_store.get(access.scope, "legacy").model_dump_json() == original
