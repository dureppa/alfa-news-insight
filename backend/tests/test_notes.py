def test_notes_belong_to_the_profile_and_the_news(client):
    missing = client.get("/api/notes")
    assert missing.status_code == 404

    client.post("/api/profile", json={"name": "Оля", "directionId": "finance"})
    empty = client.post("/api/insights/rate/notes", json={"fragment": "  "})
    unknown = client.post("/api/insights/missing/notes", json={"fragment": "ставка"})
    saved = client.post("/api/insights/rate/notes", json={"fragment": " ключевую ставку "})
    again = client.post("/api/insights/rate/notes", json={"fragment": "ключевую ставку"})
    written = client.put("/api/insights/rate/notes", json={"body": "  Проверить договор.  "})
    listed = client.get("/api/notes")

    assert empty.status_code == 400
    assert unknown.status_code == 404
    assert saved.status_code == 200
    assert again.status_code == 200
    assert saved.json()["fragments"] == []
    assert saved.json()["body"] == "ключевую ставку"
    assert again.json()["fragments"] == []
    assert again.json()["body"] == "ключевую ставку"
    assert written.json()["body"] == "Проверить договор."
    assert listed.json()["notes"] == [
        {
            "insightId": "rate",
            "title": "Ставка может изменить стоимость уже взятых кредитов",
            "fragments": [],
            "body": "Проверить договор.",
        }
    ]

    client.post("/api/profile", json={"name": "Катя", "directionId": "risk"})
    assert client.get("/api/notes").json() == {"notes": []}


def test_groups_keep_news_and_meeting_returns_a_stub(client):
    client.post("/api/profile", json={"name": "Оля", "directionId": "finance"})
    client.post("/api/insights/rate/notes", json={"fragment": "ключевую ставку"})
    blank = client.post("/api/groups", json={"name": "  "})
    created = client.post("/api/groups", json={"name": " Совещание "})
    group_id = created.json()["id"]
    missing_news = client.post(f"/api/groups/{group_id}/items", json={"insightId": "missing"})
    added = client.post(f"/api/groups/{group_id}/items", json={"insightId": "rate"})
    repeated = client.post(f"/api/groups/{group_id}/items", json={"insightId": "rate"})
    unknown = client.post(
        "/api/groups/missing/meeting",
        json={"message": "Собрать", "news": []},
    )
    meeting = client.post(
        f"/api/groups/{group_id}/meeting",
        json={
            "message": "Собрать важное для совещания",
            "news": [
                {
                    "insightId": "rate",
                    "title": added.json()["items"][0]["title"],
                    "notes": {"fragments": ["ключевую ставку"], "body": ""},
                }
            ],
        },
    )

    assert blank.status_code == 400
    assert created.status_code == 200
    assert created.json()["name"] == "Совещание"
    assert missing_news.status_code == 404
    assert added.status_code == 200
    assert len(added.json()["items"]) == 1
    assert repeated.json()["items"] == added.json()["items"]
    assert unknown.status_code == 404
    assert meeting.status_code == 200
    assert meeting.json() == {"reply": "Сводка для совещания появится здесь."}
    assert "ключевую ставку" not in meeting.json()["reply"]
    assert client.get("/api/groups").json()["groups"][0]["items"][0]["insightId"] == "rate"
    removed = client.delete(f"/api/groups/{group_id}/items/rate")
    assert removed.status_code == 200
    assert removed.json()["items"] == []
    assert client.delete("/api/groups/missing/items/rate").status_code == 404


def test_same_group_name_stays_two_records_and_a_repeated_id_is_dropped(client):
    from backend.app import store
    from backend.store import MemoryStore

    profile = client.post("/api/profile", json={"name": "Оля", "directionId": "finance"})
    first = client.post("/api/groups", json={"name": "Группа 1"})
    second = client.post("/api/groups", json={"name": "Группа 1"})
    assert first.json()["id"] != second.json()["id"]
    if isinstance(store, MemoryStore):
        store._groups[profile.json()["id"]].append(store._groups[profile.json()["id"]][0])
    listed = client.get("/api/groups").json()["groups"]
    assert [item["name"] for item in listed] == ["Группа 1", "Группа 1"]
    assert len({item["id"] for item in listed}) == 2


def test_same_headline_is_stored_once_and_purpose_is_kept(client):
    from backend.app import store
    from backend.models import GroupItem
    from backend.store import MemoryStore

    profile = client.post("/api/profile", json={"name": "Оля", "directionId": "finance"})
    too_long = client.post("/api/groups", json={"name": "Длинная", "purpose": "а" * 401})
    created = client.post(
        "/api/groups",
        json={"name": " Совещание ", "purpose": "  Подготовить вопросы  "},
    )
    plain = client.post("/api/groups", json={"name": "Без описания"})
    group_id = created.json()["id"]
    added = client.post(f"/api/groups/{group_id}/items", json={"insightId": "rate"})
    title = added.json()["items"][0]["title"]
    again = store.add_group_item(profile.json()["id"], group_id, "rate-copy", title)

    assert too_long.status_code == 400
    assert created.status_code == 200
    assert created.json()["purpose"] == "Подготовить вопросы"
    assert plain.json()["purpose"] == ""
    assert again is not None
    assert [item.insight_id for item in again.items] == ["rate"]
    listed = client.get("/api/groups").json()["groups"]
    saved = next(item for item in listed if item["id"] == group_id)
    assert [item["insightId"] for item in saved["items"]] == ["rate"]
    if isinstance(store, MemoryStore):
        bucket = store._groups[profile.json()["id"]]
        current = next(group for group in bucket if group.id == group_id)
        bucket[bucket.index(current)] = current.model_copy(
            update={
                "items": (*current.items, GroupItem(insight_id="rate-copy", title=title)),
            }
        )
        removed = client.delete(f"/api/groups/{group_id}/items/rate")
        assert removed.status_code == 200
        assert removed.json()["items"] == []


def test_note_text_can_replace_fragments_append_and_be_deleted(client):
    client.post("/api/profile", json={"name": "Оля", "directionId": "finance"})
    client.post("/api/insights/rate/notes", json={"fragment": "Первый фрагмент"})
    changed = client.put(
        "/api/insights/rate/notes", json={"body": "Исправленный текст.\nМоя мысль."}
    )
    assert changed.json()["fragments"] == []
    appended = client.post("/api/insights/rate/notes", json={"fragment": "Второй фрагмент"})
    assert appended.json()["body"] == "Исправленный текст.\nМоя мысль.\n\nВторой фрагмент"
    assert appended.json()["fragments"] == []
    assert client.get("/api/notes").json()["notes"] == [appended.json()]
    deleted = client.put("/api/insights/rate/notes", json={"body": "  "})
    assert deleted.status_code == 200
    assert client.get("/api/notes").json() == {"notes": []}


def test_old_note_fragments_remain_editable_and_do_not_return_after_save(client):
    from backend.app import store
    from backend.models import InsightNote
    from backend.store import MemoryStore

    profile = client.post("/api/profile", json={"name": "Оля", "directionId": "finance"})
    assert isinstance(store, MemoryStore)
    store._notes[profile.json()["id"]] = {
        "rate": InsightNote(
            insight_id="rate", title="Ставка", fragments=("Старый фрагмент",), body="Свой текст"
        )
    }
    loaded = client.get("/api/notes").json()["notes"][0]
    assert loaded["body"] == "Старый фрагмент\n\nСвой текст"
    assert loaded["fragments"] == []
    saved = client.put("/api/insights/rate/notes", json={"body": "Переписано целиком"})
    assert saved.json()["body"] == "Переписано целиком"
    assert client.get("/api/notes").json()["notes"][0]["body"] == "Переписано целиком"


def test_appending_too_long_note_does_not_overwrite_saved_text(client):
    client.post("/api/profile", json={"name": "Оля", "directionId": "finance"})
    client.put("/api/insights/rate/notes", json={"body": "а" * 3990})
    response = client.post("/api/insights/rate/notes", json={"fragment": "новый фрагмент"})
    assert response.status_code == 400
    assert response.json()["error"] == "Заметка слишком длинная. Максимум — 4000 знаков."
    assert client.get("/api/notes").json()["notes"][0]["body"] == "а" * 3990
