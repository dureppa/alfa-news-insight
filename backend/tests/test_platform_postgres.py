"""Optional platform storage regressions in a separate *_test database only."""

import os
import secrets
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import pytest
from psycopg.conninfo import conninfo_to_dict

from backend import database
from backend.chat_store import ChatConflictError, PostgresChatStore
from backend.models import ChatScope, ChatTurn, FavoriteRecord, HistoryItem, StoredProfile
from backend.store import PostgresStore


@pytest.fixture
def postgres_platform(
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[tuple[PostgresStore, str, str]]:
    url = os.environ.get("APP_TEST_DATABASE_URL", "").strip()
    if not url:
        pytest.skip("Set APP_TEST_DATABASE_URL to a separate *_test database")
    if not str(conninfo_to_dict(url).get("dbname", "")).endswith("_test"):
        pytest.fail("APP_TEST_DATABASE_URL must name a separate *_test database")
    monkeypatch.setattr(database, "database_url", lambda: url)
    database.initialize()
    storage = PostgresStore.__new__(PostgresStore)
    owner = "platform-" + secrets.token_hex(12)
    other = "platform-" + secrets.token_hex(12)
    for profile_id in (owner, other):
        storage.save_profile(
            profile_id,
            StoredProfile(
                name="Техническая проверка",
                direction_id="finance",
                direction_name="Финансы",
                avatar_id=7,
            ),
        )
    try:
        yield storage, owner, other
    finally:
        with database.connect() as connection:
            connection.execute(
                "DELETE FROM app.favorites WHERE user_id = ANY(%s)", ([owner, other],)
            )
            connection.execute("DELETE FROM app.profiles WHERE id = ANY(%s)", ([owner, other],))


def test_parallel_groups_notes_and_history_preserve_all_updates(
    postgres_platform: tuple[PostgresStore, str, str],
) -> None:
    storage, owner, other = postgres_platform
    group_id = secrets.token_hex(12)
    storage.create_group(owner, group_id, "Рабочая группа")

    def write(index: int) -> None:
        storage.add_group_item(owner, group_id, f"news-{index}", f"Новость {index}")
        storage.add_note_fragment(owner, "rate", "Ставка", f"Фрагмент {index}")
        storage.record_history(
            owner,
            HistoryItem(
                insight_id=f"news-{index}", title=f"Новость {index}", opened_at=datetime.now(UTC)
            ),
        )

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(write, range(16)))
    group = storage.get_group(owner, group_id)
    assert group is not None and len(group.items) == 16
    assert set(storage.notes(owner)[0].body.split("\n\n")) == {
        f"Фрагмент {index}" for index in range(16)
    }
    assert {item.insight_id for item in storage.history(owner)} == {
        f"news-{index}" for index in range(16)
    }
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(
            pool.map(
                lambda index: storage.add_group_item(
                    owner, group_id, f"alias-{index}", "Новость 0"
                ),
                range(16),
            )
        )
        list(
            pool.map(
                lambda index: storage.add_group_item(
                    owner, group_id, "same-id", "Ещё одна новость"
                ),
                range(16),
            )
        )
    group = storage.get_group(owner, group_id)
    assert group is not None
    items = group.items
    assert len(items) == 17
    assert len({item.insight_id for item in items}) == len(items)
    assert storage.get_group(other, group_id) is None
    assert storage.notes(other) == [] and storage.history(other) == []


def test_postgres_chat_reservation_persistence_retry_and_owner_isolation(
    postgres_platform: tuple[PostgresStore, str, str],
) -> None:
    _, owner, other = postgres_platform
    chats = PostgresChatStore()
    scope = ChatScope(profile_id=owner, direction_id="finance", insight_id="rate")
    other_scope = scope.model_copy(update={"profile_id": other})
    now = datetime.now(UTC)
    turn = ChatTurn(
        id="turn",
        client_message_id="question",
        message="Вопрос",
        created_at=now,
        updated_at=now,
        review_id="rate",
    )
    assert chats.reserve(scope, turn, False).fresh
    assert chats.get(other_scope, "question") is None
    assert chats.finish(other_scope, "question", "cancelled", "") is None
    with pytest.raises(ChatConflictError):
        chats.reserve(scope, turn.model_copy(update={"client_message_id": "second"}), False)
    chats.finish(scope, "question", "failed", "Частичный ответ", error="Сбой шлюза")
    assert not chats.reserve(scope, turn, False).fresh
    assert chats.reserve(scope, turn, True).fresh
    chats.finish(scope, "question", "completed", "Готовый ответ")
    restored = PostgresChatStore().history(scope)
    assert len(restored) == 1 and restored[0].answer == "Готовый ответ"
    assert not chats.reserve(scope, turn, True).fresh
    completed = chats.finish(scope, "question", "cancelled", "")
    assert completed is not None and completed.status == "completed"


def test_postgres_personal_note_survives_another_store_and_empty_body(
    postgres_platform: tuple[PostgresStore, str, str],
) -> None:
    storage, owner, other = postgres_platform
    profile = PostgresStore.__new__(PostgresStore).get_profile(owner)
    assert profile is not None and profile.avatar_id == 7
    assert profile in storage.profile_items()
    note_id = secrets.token_hex(12)
    storage.create_personal_note(owner, note_id, "Мои мысли", "")
    storage.update_personal_note(owner, note_id, "Новый заголовок", "Мой текст")
    assert PostgresStore.__new__(PostgresStore).notes(owner)[0].body == "Мой текст"
    assert storage.update_personal_note(other, note_id, "Чужая правка", "") is None
    storage.update_personal_note(owner, note_id, "Новый заголовок", "")
    assert len(storage.notes(owner)) == 1 and storage.notes(owner)[0].body == ""
    for _ in range(12):
        storage.add_favorite(FavoriteRecord(insight_id="rate", user_id=owner, saved=True))
    assert storage.marks(owner).favorites == ("rate",)
    assert storage.marks(other).favorites == ()
