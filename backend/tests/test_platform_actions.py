"""Regressions for repeated UI actions and concurrent writes, independent of ML quality."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from time import sleep

from backend.agent_insights import PublishedInsight
from backend.models import FavoriteRecord, HistoryItem
from backend.store import MemoryStore
from backend.stubs import get_insight


def test_repeated_favorite_requests_and_removal_never_duplicate_the_news(client):
    client.post("/api/profile", json={"name": "Оля", "directionId": "finance"})
    for _ in range(12):
        assert client.post("/api/insights/rate/favorite", json={"saved": True}).status_code == 200
    assert client.get("/api/insights/marks").json()["favorites"] == ["rate"]
    assert [item["insightId"] for item in client.get("/api/profile").json()["favorites"]] == [
        "rate"
    ]
    for _ in range(8):
        assert client.post("/api/insights/rate/favorite", json={"saved": False}).status_code == 200
    assert client.get("/api/profile").json()["favorites"] == []
    assert client.post("/api/insights/missing/favorite", json={"saved": True}).status_code == 404


def test_article_and_saved_review_share_one_favorite_and_one_vote(client, monkeypatch):
    profile = client.post("/api/profile", json={"name": "Оля", "directionId": "finance"}).json()
    demo = get_insight("rate", "Финансы")
    assert demo is not None
    published = PublishedInsight(
        event_id="event:one",
        insight=demo.model_copy(update={"id": "saved-review"}),
        sources=(),
        news_source_id="news:one",
    )
    monkeypatch.setattr("backend.app.profile_company", lambda request: ("my-company", "finance"))
    monkeypatch.setattr(
        "backend.app.published_insights",
        lambda company, role: [published] if (company, role) == ("my-company", "finance") else [],
    )
    monkeypatch.setattr(
        "backend.app.known_insight",
        lambda request, key, *args: published.insight
        if key in {"news:one", "event:one", "saved-review"}
        else None,
    )
    for key in ("news:one", "saved-review", "event:one"):
        assert client.post(f"/api/insights/{key}/favorite", json={"saved": True}).status_code == 200
    assert len(client.get("/api/profile").json()["favorites"]) == 1
    assert client.get("/api/profile").json()["favorites"][0]["insightId"] == "news:one"
    marks = client.get("/api/insights/marks").json()
    assert set(marks["favorites"]) == {"news:one", "event:one", "saved-review"}
    assert (
        client.post("/api/insights/saved-review/usefulness", json={"useful": True}).status_code
        == 200
    )
    assert {
        item["insightId"] for item in client.get("/api/insights/marks").json()["usefulness"]
    } == {"news:one", "event:one", "saved-review"}
    assert client.post("/api/insights/event:one/favorite", json={"saved": False}).status_code == 200
    assert client.get("/api/profile").json()["favorites"] == []
    # Legacy records with an alias are folded chronologically too.
    from backend.app import store

    store.add_favorite(FavoriteRecord(insight_id="saved-review", user_id=profile["id"], saved=True))
    assert len(client.get("/api/profile").json()["favorites"]) == 1
    client.post("/api/insights/news:one/favorite", json={"saved": False})
    assert client.get("/api/profile").json()["favorites"] == []


def test_concurrent_in_memory_notes_groups_and_history_do_not_lose_updates(monkeypatch):
    import backend.store as stores

    memory = MemoryStore()
    memory.create_group("owner", "g", "Новости")
    append = stores._append_note
    collapse = stores._collapse_items

    def slow_append(note, fragment):
        sleep(0.001)
        return append(note, fragment)

    def slow_collapse(items):
        sleep(0.001)
        return collapse(items)

    monkeypatch.setattr(stores, "_append_note", slow_append)
    monkeypatch.setattr(stores, "_collapse_items", slow_collapse)

    def write(index):
        memory.add_note_fragment("owner", "rate", "Ставка", f"Фрагмент {index}")
        memory.add_group_item("owner", "g", f"n{index}", f"Новость {index}")
        memory.record_history(
            "owner",
            HistoryItem(
                insight_id=f"n{index}", title=f"Новость {index}", opened_at=datetime.now(UTC)
            ),
        )

    with ThreadPoolExecutor(max_workers=10) as pool:
        list(pool.map(write, range(20)))
    assert set(memory.notes("owner")[0].body.split("\n\n")) == {
        f"Фрагмент {index}" for index in range(20)
    }
    assert len(memory.get_group("owner", "g").items) == 20
    assert len(memory.history("owner")) == 20
    for index in range(20):
        memory.record_history(
            "owner",
            HistoryItem(
                insight_id=f"n{index}", title="Обновлённый заголовок", opened_at=datetime.now(UTC)
            ),
        )
    assert len(memory.history("owner")) == 20
    assert (
        memory.notes("other") == []
        and memory.groups("other") == []
        and memory.history("other") == []
    )
