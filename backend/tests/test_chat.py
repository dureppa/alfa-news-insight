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
        "citation_ids": ["s1"],
    }

    def handle(request):
        payload = json.loads(request.content)
        calls.append(json.loads(payload["messages"][1]["content"]))
        calls[-1]["system_instruction"] = payload["messages"][0]["content"]
        assert payload["stream"] is True
        assert payload["n"] == 1 and "tools" not in payload
        assert payload["stream_options"] == {"include_usage": True}
        schema = json.loads(payload["messages"][0]["content"].split("JSON Schema:\n", 1)[1])
        assert schema["properties"]["citation_ids"]["items"]["type"] == "string"
        assert "citations" not in schema["properties"]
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
    assert (
        turn["evidence"][0]["quote"]
        == "Стоимость финансирования может измениться. Условия договора неизвестны."
    )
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
    assert len(records) == 1 and records[0].prompt_version == "insight-chat-6"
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


def test_unknown_citation_id_is_failed_and_requires_explicit_retry(client, chat_setup, caplog):
    calls, reply, _, _ = chat_setup
    reply["citation_ids"] = ["unknown-source"]
    first = events(send(client))[-1]
    assert first["type"] == "error" and first["turn"]["status"] == "failed"
    assert first["turn"]["evidence"] == []
    assert "stage=citations category=ModelOutputError" in caplog.text
    assert "unknown-source" not in caplog.text
    assert "проверить источники" in first["turn"]["error"]
    assert events(send(client))[-1]["type"] == "error" and len(calls) == 1
    reply["citation_ids"] = ["s1"]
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
    reply["citation_ids"] = ["g1"]
    reply["answer"] = (
        "1. Условия финансирования требуют уточнения [1].\n2. Проверьте действующий договор [1]."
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
    assert "не выдумывай общий тренд" in calls[0]["system_instruction"]
    assert "дословные основания открываются отдельно" in calls[0]["system_instruction"]
    repeated = client.post(f"/api/groups/{group_id}/chat/messages", json=payload)
    assert events(repeated)[-1]["type"] == "done" and len(calls) == 1
    assert client.get("/api/insights/scoped/chat").json()["turns"] == []
    records = [
        UsageRecord.model_validate_json(line)
        for path in (directory / "usage").glob("*.jsonl")
        for line in path.read_text().splitlines()
    ]
    assert records[0].prompt_version == "group-chat-5"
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


def test_consecutive_messages_finish_without_generated_quote_validation_failures(
    client, chat_setup
):
    calls, reply, _, _ = chat_setup
    # Wording in the answer need not copy a source sentence; the source quotation is server-owned.
    reply["answer"] = "Стоимость может меняться; сначала уточните условия договора."
    reply["citation_ids"] = ["s1", "s1"]
    for index in range(3):
        result = send(client, key=f"round-{index}", message=f"Уточнение {index}")
        frames = events(result)
        assert frames[-1]["type"] == "done"
        assert not any(frame["type"] == "error" for frame in frames)
        turn = frames[-1]["turn"]
        assert turn["status"] == "completed" and turn["error"] is None
        assert turn["answer"] == reply["answer"]
        assert len(turn["evidence"]) == 1
        assert turn["evidence"][0]["quote"] == calls[index]["context"]["sources"][0]["text"]
        assert len(calls[index]["history"]) == index * 2
    history = client.get("/api/insights/scoped/chat").json()["turns"]
    assert len(history) == 3 and all(turn["status"] == "completed" for turn in history)
    assert len(calls) == 3  # One model call per user message; no hidden repair/retry calls.


def test_long_public_sources_are_bounded_exact_passages_and_resolve_by_id():
    from backend.chat import ChatReply, citation_passages, reply_evidence

    raw = "\n\n".join(
        f"Период {year}: ставка 13,06%, объём 102 трлн руб. Условия действуют только по договору. "
        * 12
        for year in range(2020, 2026)
    )
    pieces = list(citation_passages(raw))
    assert len(pieces) > 4 and all(0 < len(piece) <= 1000 and piece in raw for piece in pieces)
    assert "".join("".join(piece.split()) for piece in pieces) == "".join(raw.split())
    card = Insight(
        id="news:long",
        fields=(),
        followups=(),
        sections=(Section(id="whatHappened", body="Ставки и объёмы кредитования."),),
    )
    access = ChatAccess(
        scope=ChatScope(profile_id="owner", direction_id="finance", insight_id=card.id),
        insight=card,
        company_id=None,
        analysis_ready=False,
    )
    doc = SourceDocument(
        id=card.id, title="Обзор", excerpt=raw, original_url="https://cbr.ru/news/test"
    )
    prepared = prepare_chat(
        access, ChatSendIn(client_message_id="long", message="Что означает объём?"), lambda _: doc
    )
    assert len(prepared.context.sources) <= 32
    source = prepared.context.sources[-1]
    result = reply_evidence(
        ChatReply(answer="Проверьте период и условия.", citation_ids=(source.id,)), prepared
    )
    assert len(result) == 1 and result[0].quote == source.text and result[0].quote in raw
    assert result[0].original_url == doc.original_url


@pytest.mark.parametrize("detailed", [False, True])
def test_concise_style_is_sent_without_truncating_a_requested_detailed_reply(
    client, chat_setup, detailed
):
    calls, reply, _, _ = chat_setup
    answer = "Уточните условия договора: по новости нельзя определить вашу ставку."
    if detailed:
        answer = "\n\n".join([answer] * 15)
    reply["answer"] = answer
    question = "Объясни подробно по шагам." if detailed else "Что это значит коротко?"
    frames = events(send(client, message=question))
    instruction = calls[0]["system_instruction"]
    assert "3–5 коротких предложений" in instruction and "400–700 знаков" in instruction
    assert "можно\nответить длиннее" in instruction
    assert "2–5 абзацев" not in instruction
    assert frames[-1]["type"] == "done"
    assert frames[-1]["turn"]["answer"] == answer
    assert len(frames[-1]["turn"]["evidence"]) == 1
    assert len(calls) == 1


@pytest.mark.parametrize(
    "status, message, expected",
    [
        (401, "OpenrouterException 401 Unauthorized", "отклонил доступ"),
        (403, "Forbidden", "отклонил доступ"),
        (402, "Insufficient credits", "Лимит расходов"),
        (429, "all_deployments_in_cooldown", "временно недоступна"),
        (429, "Budget has been exceeded", "Лимит расходов"),
        (503, "Service unavailable", "временно недоступна"),
    ],
)
def test_chat_explains_service_failure_without_leaking_provider_details(
    client, chat_setup, monkeypatch, status, message, expected
):
    requests = []

    def handle(request):
        requests.append(request)
        return httpx2.Response(status, json={"error": {"message": message + " sk-secret-body"}})

    monkeypatch.setattr(
        "backend.chat.LangChainGatewayModel",
        lambda settings: LangChainGatewayModel(settings, transport=httpx2.MockTransport(handle)),
    )
    terminal = events(send(client))[-1]
    assert terminal["type"] == "error" and terminal["turn"]["status"] == "failed"
    assert expected in terminal["turn"]["error"]
    assert "sk-secret-body" not in json.dumps(terminal)
    assert "OpenrouterException" not in json.dumps(terminal)
    assert len(requests) == 1
    assert client.get("/api/insights/scoped/chat").json()["turns"][0] == terminal["turn"]


def test_reference_markers_use_selected_evidence_order_and_unknown_markers_fail(client, chat_setup):
    calls, reply, _, _ = chat_setup
    reply["answer"] = "Проверьте условия [1]."
    first = events(send(client))[-1]
    assert first["type"] == "done"
    assert first["turn"]["answer"] == reply["answer"]
    assert len(first["turn"]["evidence"]) == 1
    reply["answer"] = "Необоснованная ссылка [2]."
    second = events(send(client, key="unknown-reference"))[-1]
    assert second["type"] == "error"
    assert "проверить источники" in second["turn"]["error"]
    assert second["turn"]["evidence"] == []
    assert len(calls) == 2
