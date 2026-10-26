"""Профили, отметки и заявки. Память процесса — запасной режим без APP_DATABASE_URL."""

from collections.abc import Mapping
from datetime import datetime
from threading import RLock

import psycopg

from backend.catalog import ensure_bundled_catalog
from backend.chat_store import MemoryChatStore, chat_store
from backend.database import connect, database_url, initialize
from backend.models import (
    ActionRecord,
    FavoriteRecord,
    FeedbackRecord,
    GroupItem,
    HistoryItem,
    InsightMarks,
    InsightNote,
    NewsGroup,
    PersonalNote,
    StoredProfile,
    UsefulnessMark,
    UsefulnessRecord,
)
from recommendations.storage import PostgresRepository


def _unique_groups(groups: list[NewsGroup]) -> list[NewsGroup]:
    seen: set[str] = set()
    unique: list[NewsGroup] = []
    for group in groups:
        if group.id in seen:
            continue
        seen.add(group.id)
        unique.append(group)
    return unique


def _title_key(title: str) -> str:
    """Один и тот же заголовок — одна новость, даже если у лент разные id."""

    return " ".join(title.casefold().split())


def _collapse_items(items: tuple[GroupItem, ...] | list[GroupItem]) -> tuple[GroupItem, ...]:
    seen_ids: set[str] = set()
    seen_titles: set[str] = set()
    unique: list[GroupItem] = []
    for item in items:
        if item.insight_id in seen_ids:
            continue
        key = _title_key(item.title)
        if key and key in seen_titles:
            continue
        seen_ids.add(item.insight_id)
        if key:
            seen_titles.add(key)
        unique.append(item)
    return tuple(unique)


def _delete_repeated_items(connection: psycopg.Connection, group_id: str) -> None:
    rows = connection.execute(
        "SELECT insight_id, title FROM app.group_items "
        "WHERE group_id = %s ORDER BY position, insight_id",
        (group_id,),
    ).fetchall()
    seen_ids: set[str] = set()
    seen_titles: set[str] = set()
    for insight_id, item_title in rows:
        item_id = str(insight_id)
        key = _title_key(str(item_title))
        if item_id in seen_ids or (key and key in seen_titles):
            connection.execute(
                "DELETE FROM app.group_items WHERE group_id = %s AND insight_id = %s",
                (group_id, item_id),
            )
            continue
        seen_ids.add(item_id)
        if key:
            seen_titles.add(key)


def _editable_note(note: InsightNote) -> InsightNote:
    """Preserve legacy fragments in the editable text without an eager DB migration."""
    if not note.fragments:
        return note
    text = "\n\n".join((*note.fragments, *((note.body,) if note.body else ())))
    return note.model_copy(update={"fragments": (), "body": text})


def _append_note(note: InsightNote, fragment: str) -> InsightNote:
    current = _editable_note(note)
    body = current.body
    if fragment not in body.split("\n\n"):
        body = f"{body}\n\n{fragment}" if body else fragment
    if len(body) > 4000:
        raise ValueError("Заметка слишком длинная. Максимум — 4000 знаков.")
    return current.model_copy(update={"body": body})


class MemoryStore:
    def __init__(self) -> None:
        self._lock = RLock()
        self._feedback: list[FeedbackRecord] = []
        self._actions: list[ActionRecord] = []
        self._favorites: list[FavoriteRecord] = []
        self._usefulness: list[UsefulnessRecord] = []
        self._profiles: dict[str, StoredProfile] = {}
        self._history: dict[str, list[HistoryItem]] = {}
        self._service_ratings: list[tuple[str, int]] = []
        self._notes: dict[str, dict[str, InsightNote]] = {}
        self._personal_notes: dict[str, dict[str, PersonalNote]] = {}
        self._groups: dict[str, list[NewsGroup]] = {}

    def clear_feedback(self) -> None:
        self._feedback.clear()

    def clear_actions(self) -> None:
        self._actions.clear()

    def clear_marks(self) -> None:
        self._favorites.clear()
        self._usefulness.clear()

    def clear_profiles(self) -> None:
        with self._lock:
            if isinstance(chat_store, MemoryChatStore):
                chat_store.clear()
            self._profiles.clear()
            self._history.clear()
            self._service_ratings.clear()
            self._notes.clear()
            self._personal_notes.clear()
            self._groups.clear()

    def feedback_items(self) -> list[FeedbackRecord]:
        return list(self._feedback)

    def action_items(self) -> list[ActionRecord]:
        return list(self._actions)

    def favorite_items(self) -> list[FavoriteRecord]:
        return list(self._favorites)

    def usefulness_items(self) -> list[UsefulnessRecord]:
        return list(self._usefulness)

    def profile_items(self) -> list[StoredProfile]:
        return list(self._profiles.values())

    def add_feedback(self, record: FeedbackRecord) -> None:
        self._feedback.append(record)

    def add_action(self, record: ActionRecord) -> None:
        self._actions.append(record)

    def add_favorite(self, record: FavoriteRecord) -> None:
        self._favorites.append(record)

    def add_usefulness(self, record: UsefulnessRecord) -> None:
        self._usefulness.append(record)

    def marks(self, owner: str | None, aliases: Mapping[str, str] | None = None) -> InsightMarks:
        saved: dict[str, bool] = {}
        for item in self._favorites:
            if owner is not None and item.user_id != owner:
                continue
            saved[aliases.get(item.insight_id, item.insight_id) if aliases else item.insight_id] = (
                item.saved
            )
        useful: dict[str, bool] = {}
        for mark in self._usefulness:
            if owner is not None and mark.user_id != owner:
                continue
            useful[
                aliases.get(mark.insight_id, mark.insight_id) if aliases else mark.insight_id
            ] = mark.useful
        return InsightMarks(
            favorites=tuple(insight_id for insight_id, on in saved.items() if on),
            usefulness=tuple(
                UsefulnessMark(insight_id=insight_id, useful=value)
                for insight_id, value in useful.items()
            ),
        )

    def get_profile(self, profile_id: str) -> StoredProfile | None:
        with self._lock:
            return self._profiles.get(profile_id)

    def save_profile(self, profile_id: str, profile: StoredProfile) -> None:
        with self._lock:
            self._profiles[profile_id] = profile
            self._history[profile_id] = []

    def history(self, profile_id: str) -> list[HistoryItem]:
        with self._lock:
            return list(self._history.get(profile_id, ()))

    def save_history(self, profile_id: str, visits: list[HistoryItem]) -> None:
        with self._lock:
            self._history[profile_id] = visits

    def record_history(self, profile_id: str, visit: HistoryItem) -> None:
        with self._lock:
            current = self._history.get(profile_id, [])
            self._history[profile_id] = [
                visit,
                *(item for item in current if item.insight_id != visit.insight_id),
            ]

    def set_service_prompt(self, profile_id: str, milestone: int) -> None:
        current = self._profiles[profile_id]
        self._profiles[profile_id] = current.model_copy(update={"service_prompt_at": milestone})

    def add_service_rating(self, profile_id: str, stars: int) -> None:
        self._service_ratings.append((profile_id, stars))

    def notes(self, profile_id: str) -> list[InsightNote | PersonalNote]:
        with self._lock:
            return [
                *reversed(tuple(self._personal_notes.get(profile_id, {}).values())),
                *(_editable_note(note) for note in self._notes.get(profile_id, {}).values()),
            ]

    def create_personal_note(
        self, profile_id: str, note_id: str, title: str, body: str
    ) -> PersonalNote:
        with self._lock:
            note = PersonalNote(id=note_id, title=title, body=body)
            self._personal_notes.setdefault(profile_id, {})[note_id] = note
            return note

    def update_personal_note(
        self, profile_id: str, note_id: str, title: str, body: str
    ) -> PersonalNote | None:
        with self._lock:
            bucket = self._personal_notes.get(profile_id, {})
            if note_id not in bucket:
                return None
            note = PersonalNote(id=note_id, title=title, body=body)
            bucket[note_id] = note
            return note

    def add_note_fragment(
        self, profile_id: str, insight_id: str, title: str, fragment: str
    ) -> InsightNote:
        with self._lock:
            bucket = self._notes.setdefault(profile_id, {})
            current = bucket.get(insight_id) or InsightNote(insight_id=insight_id, title=title)
            note = _append_note(current, fragment).model_copy(update={"title": title})
            bucket[insight_id] = note
            return note

    def save_note_body(
        self, profile_id: str, insight_id: str, title: str, body: str
    ) -> InsightNote:
        with self._lock:
            bucket = self._notes.setdefault(profile_id, {})
            current = bucket.get(insight_id) or InsightNote(insight_id=insight_id, title=title)
            if not body:
                bucket.pop(insight_id, None)
                return InsightNote(insight_id=insight_id, title=title)
            note = current.model_copy(update={"title": title, "body": body, "fragments": ()})
            bucket[insight_id] = note
            return note

    def groups(self, profile_id: str) -> list[NewsGroup]:
        with self._lock:
            return _unique_groups(
                [
                    group.model_copy(update={"items": _collapse_items(group.items)})
                    for group in self._groups.get(profile_id, ())
                ]
            )

    def get_group(self, profile_id: str, group_id: str) -> NewsGroup | None:
        with self._lock:
            for group in self.groups(profile_id):
                if group.id == group_id:
                    return group
            return None

    def create_group(
        self, profile_id: str, group_id: str, name: str, purpose: str = ""
    ) -> NewsGroup:
        with self._lock:
            group = NewsGroup(id=group_id, name=name, purpose=purpose)
            self._groups.setdefault(profile_id, []).append(group)
            return group

    def update_group(
        self, profile_id: str, group_id: str, name: str, purpose: str
    ) -> NewsGroup | None:
        with self._lock:
            groups = self._groups.get(profile_id, [])
            for index, group in enumerate(groups):
                if group.id == group_id:
                    updated = group.model_copy(update={"name": name, "purpose": purpose})
                    groups[index] = updated
                    return updated
            return None

    def add_group_item(
        self, profile_id: str, group_id: str, insight_id: str, title: str
    ) -> NewsGroup | None:
        with self._lock:
            groups = self._groups.get(profile_id)
            if groups is None:
                return None
            key = _title_key(title)
            for index, group in enumerate(groups):
                if group.id != group_id:
                    continue
                items = list(group.items)
                if any(item.insight_id == insight_id for item in items):
                    items = [
                        item.model_copy(update={"title": title})
                        if item.insight_id == insight_id
                        else item
                        for item in items
                    ]
                elif not (key and any(_title_key(item.title) == key for item in items)):
                    items.append(GroupItem(insight_id=insight_id, title=title))
                updated = group.model_copy(update={"items": _collapse_items(items)})
                groups[index] = updated
                return updated
            return None

    def remove_group_item(
        self, profile_id: str, group_id: str, insight_id: str
    ) -> NewsGroup | None:
        with self._lock:
            groups = self._groups.get(profile_id)
            if groups is None:
                return None
            for index, group in enumerate(groups):
                if group.id != group_id:
                    continue
                keys = {
                    _title_key(item.title)
                    for item in group.items
                    if item.insight_id == insight_id and _title_key(item.title)
                }
                updated = group.model_copy(
                    update={
                        "items": _collapse_items(
                            [
                                item
                                for item in group.items
                                if item.insight_id != insight_id
                                and _title_key(item.title) not in keys
                            ]
                        )
                    }
                )
                groups[index] = updated
                return updated
            return None


class PostgresStore:
    def __init__(self) -> None:
        initialize()
        url = database_url()
        if url is not None:
            PostgresRepository(url).initialize()
        ensure_bundled_catalog()

    def clear_feedback(self) -> None:
        with connect() as connection:
            connection.execute("TRUNCATE app.feedback")

    def clear_actions(self) -> None:
        with connect() as connection:
            connection.execute("TRUNCATE app.actions")

    def clear_marks(self) -> None:
        with connect() as connection:
            connection.execute("TRUNCATE app.favorites, app.usefulness")

    def clear_profiles(self) -> None:
        with connect() as connection:
            connection.execute("TRUNCATE app.profiles CASCADE")
            connection.execute("TRUNCATE app.service_ratings")

    def feedback_items(self) -> list[FeedbackRecord]:
        with connect() as connection:
            rows = connection.execute(
                "SELECT insight_id, user_id, useful, comment FROM app.feedback ORDER BY id"
            ).fetchall()
        return [
            FeedbackRecord(insight_id=row[0], user_id=row[1], useful=row[2], comment=row[3])
            for row in rows
        ]

    def action_items(self) -> list[ActionRecord]:
        with connect() as connection:
            rows = connection.execute(
                "SELECT insight_id, user_id, action_id, comment FROM app.actions ORDER BY id"
            ).fetchall()
        return [
            ActionRecord(insight_id=row[0], user_id=row[1], action_id=row[2], comment=row[3])
            for row in rows
        ]

    def favorite_items(self) -> list[FavoriteRecord]:
        with connect() as connection:
            rows = connection.execute(
                "SELECT insight_id, user_id, saved FROM app.favorites ORDER BY id"
            ).fetchall()
        return [FavoriteRecord(insight_id=row[0], user_id=row[1], saved=row[2]) for row in rows]

    def usefulness_items(self) -> list[UsefulnessRecord]:
        with connect() as connection:
            rows = connection.execute(
                "SELECT insight_id, user_id, useful FROM app.usefulness ORDER BY id"
            ).fetchall()
        return [UsefulnessRecord(insight_id=row[0], user_id=row[1], useful=row[2]) for row in rows]

    def profile_items(self) -> list[StoredProfile]:
        with connect() as connection:
            rows = connection.execute(
                "SELECT name, company_id, company_name, direction_id, direction_name, "
                "service_prompt_at, avatar_id FROM app.profiles ORDER BY id"
            ).fetchall()
        return [_profile(row) for row in rows]

    def add_feedback(self, record: FeedbackRecord) -> None:
        with connect() as connection:
            connection.execute(
                "INSERT INTO app.feedback (insight_id, user_id, useful, comment) "
                "VALUES (%s, %s, %s, %s)",
                (record.insight_id, record.user_id, record.useful, record.comment),
            )

    def add_action(self, record: ActionRecord) -> None:
        with connect() as connection:
            connection.execute(
                "INSERT INTO app.actions (insight_id, user_id, action_id, comment) "
                "VALUES (%s, %s, %s, %s)",
                (record.insight_id, record.user_id, record.action_id, record.comment),
            )

    def add_favorite(self, record: FavoriteRecord) -> None:
        with connect() as connection:
            connection.execute(
                "INSERT INTO app.favorites (insight_id, user_id, saved) VALUES (%s, %s, %s)",
                (record.insight_id, record.user_id, record.saved),
            )

    def add_usefulness(self, record: UsefulnessRecord) -> None:
        with connect() as connection:
            connection.execute(
                "INSERT INTO app.usefulness (insight_id, user_id, useful) VALUES (%s, %s, %s)",
                (record.insight_id, record.user_id, record.useful),
            )

    def marks(self, owner: str | None, aliases: Mapping[str, str] | None = None) -> InsightMarks:
        saved: dict[str, bool] = {}
        useful: dict[str, bool] = {}
        for item in self.favorite_items():
            if owner is not None and item.user_id != owner:
                continue
            saved[aliases.get(item.insight_id, item.insight_id) if aliases else item.insight_id] = (
                item.saved
            )
        for mark in self.usefulness_items():
            if owner is not None and mark.user_id != owner:
                continue
            useful[
                aliases.get(mark.insight_id, mark.insight_id) if aliases else mark.insight_id
            ] = mark.useful
        return InsightMarks(
            favorites=tuple(insight_id for insight_id, on in saved.items() if on),
            usefulness=tuple(
                UsefulnessMark(insight_id=insight_id, useful=value)
                for insight_id, value in useful.items()
            ),
        )

    def get_profile(self, profile_id: str) -> StoredProfile | None:
        with connect() as connection:
            row = connection.execute(
                "SELECT name, company_id, company_name, direction_id, direction_name, "
                "service_prompt_at, avatar_id FROM app.profiles WHERE id = %s",
                (profile_id,),
            ).fetchone()
        if row is None:
            return None
        return _profile(row)

    def save_profile(self, profile_id: str, profile: StoredProfile) -> None:
        with connect() as connection:
            connection.execute(
                "INSERT INTO app.profiles ("
                "id, name, company_id, company_name, direction_id, direction_name, service_prompt_at, avatar_id"
                ") VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    profile_id,
                    profile.name,
                    profile.company_id,
                    profile.company_name,
                    profile.direction_id,
                    profile.direction_name,
                    profile.service_prompt_at,
                    profile.avatar_id,
                ),
            )

    def history(self, profile_id: str) -> list[HistoryItem]:
        with connect() as connection:
            rows = connection.execute(
                "SELECT insight_id, title, opened_at FROM app.history "
                "WHERE profile_id = %s ORDER BY position",
                (profile_id,),
            ).fetchall()
        return [
            HistoryItem(
                insight_id=row[0],
                title=row[1],
                opened_at=row[2] if isinstance(row[2], datetime) else None,
            )
            for row in rows
        ]

    def save_history(self, profile_id: str, visits: list[HistoryItem]) -> None:
        with connect() as connection:
            connection.execute("DELETE FROM app.history WHERE profile_id = %s", (profile_id,))
            with connection.cursor() as cursor:
                cursor.executemany(
                    "INSERT INTO app.history (profile_id, insight_id, title, position, opened_at) "
                    "VALUES (%s, %s, %s, %s, %s)",
                    (
                        (profile_id, item.insight_id, item.title, position, item.opened_at)
                        for position, item in enumerate(visits)
                    ),
                )

    def record_history(self, profile_id: str, visit: HistoryItem) -> None:
        with connect() as connection:
            connection.execute("SELECT id FROM app.profiles WHERE id=%s FOR UPDATE", (profile_id,))
            connection.execute(
                "DELETE FROM app.history WHERE profile_id=%s AND insight_id=%s",
                (profile_id, visit.insight_id),
            )
            connection.execute(
                "UPDATE app.history SET position=position+1 WHERE profile_id=%s", (profile_id,)
            )
            connection.execute(
                "INSERT INTO app.history (profile_id, insight_id, title, position, opened_at) VALUES (%s,%s,%s,0,%s)",
                (profile_id, visit.insight_id, visit.title, visit.opened_at),
            )

    def set_service_prompt(self, profile_id: str, milestone: int) -> None:
        with connect() as connection:
            connection.execute(
                "UPDATE app.profiles SET service_prompt_at = %s WHERE id = %s",
                (milestone, profile_id),
            )

    def add_service_rating(self, profile_id: str, stars: int) -> None:
        with connect() as connection:
            connection.execute(
                "INSERT INTO app.service_ratings (profile_id, stars) VALUES (%s, %s)",
                (profile_id, stars),
            )

    def notes(self, profile_id: str) -> list[InsightNote | PersonalNote]:
        with connect() as connection:
            rows = connection.execute(
                "SELECT insight_id, title, body FROM app.notes "
                "WHERE profile_id = %s ORDER BY insight_id",
                (profile_id,),
            ).fetchall()
            fragments = connection.execute(
                "SELECT insight_id, fragment FROM app.note_fragments "
                "WHERE profile_id = %s ORDER BY insight_id, position",
                (profile_id,),
            ).fetchall()
            personal = connection.execute(
                "SELECT id, title, body FROM app.personal_notes "
                "WHERE profile_id = %s ORDER BY created_at DESC, id",
                (profile_id,),
            ).fetchall()
        grouped: dict[str, list[str]] = {}
        for insight_id, fragment in fragments:
            grouped.setdefault(str(insight_id), []).append(str(fragment))
        return [
            *(
                PersonalNote(id=str(row[0]), title=str(row[1]), body=str(row[2]))
                for row in personal
            ),
            *(
                _editable_note(
                    InsightNote(
                        insight_id=str(row[0]),
                        title=str(row[1]),
                        body=str(row[2]),
                        fragments=tuple(grouped.get(str(row[0]), ())),
                    )
                )
                for row in rows
            ),
        ]

    def create_personal_note(
        self, profile_id: str, note_id: str, title: str, body: str
    ) -> PersonalNote:
        with connect() as connection:
            connection.execute(
                "INSERT INTO app.personal_notes (id, profile_id, title, body) VALUES (%s, %s, %s, %s)",
                (note_id, profile_id, title, body),
            )
        return PersonalNote(id=note_id, title=title, body=body)

    def update_personal_note(
        self, profile_id: str, note_id: str, title: str, body: str
    ) -> PersonalNote | None:
        with connect() as connection:
            row = connection.execute(
                "UPDATE app.personal_notes SET title = %s, body = %s "
                "WHERE profile_id = %s AND id = %s RETURNING id",
                (title, body, profile_id, note_id),
            ).fetchone()
        return PersonalNote(id=note_id, title=title, body=body) if row else None

    def add_note_fragment(
        self, profile_id: str, insight_id: str, title: str, fragment: str
    ) -> InsightNote:
        with connect() as connection:
            connection.execute(
                "INSERT INTO app.notes (profile_id, insight_id, title, body) "
                "VALUES (%s, %s, %s, '') ON CONFLICT (profile_id, insight_id) DO NOTHING",
                (profile_id, insight_id, title),
            )
            row = connection.execute(
                "SELECT body FROM app.notes WHERE profile_id = %s AND insight_id = %s FOR UPDATE",
                (profile_id, insight_id),
            ).fetchone()
            fragments = connection.execute(
                "SELECT fragment FROM app.note_fragments WHERE profile_id = %s AND insight_id = %s "
                "ORDER BY position",
                (profile_id, insight_id),
            ).fetchall()
            current = InsightNote(
                insight_id=insight_id,
                title=title,
                body=str(row[0]) if row else "",
                fragments=tuple(str(item[0]) for item in fragments),
            )
            note = _append_note(current, fragment)
            connection.execute(
                "UPDATE app.notes SET title = %s, body = %s WHERE profile_id = %s AND insight_id = %s",
                (title, note.body, profile_id, insight_id),
            )
            connection.execute(
                "DELETE FROM app.note_fragments WHERE profile_id = %s AND insight_id = %s",
                (profile_id, insight_id),
            )
        return note

    def save_note_body(
        self, profile_id: str, insight_id: str, title: str, body: str
    ) -> InsightNote:
        with connect() as connection:
            if not body:
                connection.execute(
                    "DELETE FROM app.notes WHERE profile_id = %s AND insight_id = %s",
                    (profile_id, insight_id),
                )
                return InsightNote(insight_id=insight_id, title=title)
            connection.execute(
                "INSERT INTO app.notes (profile_id, insight_id, title, body) "
                "VALUES (%s, %s, %s, %s) ON CONFLICT (profile_id, insight_id) DO UPDATE "
                "SET title = EXCLUDED.title, body = EXCLUDED.body",
                (profile_id, insight_id, title, body),
            )
            connection.execute(
                "DELETE FROM app.note_fragments WHERE profile_id = %s AND insight_id = %s",
                (profile_id, insight_id),
            )
        return InsightNote(insight_id=insight_id, title=title, body=body)

    def _note(self, profile_id: str, insight_id: str) -> InsightNote | None:
        for note in self.notes(profile_id):
            if isinstance(note, InsightNote) and note.insight_id == insight_id:
                return note
        return None

    def groups(self, profile_id: str) -> list[NewsGroup]:
        with connect() as connection:
            rows = connection.execute(
                "SELECT id, name, purpose FROM app.news_groups "
                "WHERE profile_id = %s ORDER BY name, id",
                (profile_id,),
            ).fetchall()
            items = connection.execute(
                "SELECT i.group_id, i.insight_id, i.title "
                "FROM app.group_items i "
                "JOIN app.news_groups g ON g.id = i.group_id "
                "WHERE g.profile_id = %s ORDER BY i.position, i.insight_id",
                (profile_id,),
            ).fetchall()
        grouped: dict[str, list[GroupItem]] = {}
        for group_id, insight_id, title in items:
            grouped.setdefault(str(group_id), []).append(
                GroupItem(insight_id=str(insight_id), title=str(title))
            )
        return _unique_groups(
            [
                NewsGroup(
                    id=str(row[0]),
                    name=str(row[1]),
                    purpose=str(row[2]),
                    items=_collapse_items(grouped.get(str(row[0]), ())),
                )
                for row in rows
            ]
        )

    def get_group(self, profile_id: str, group_id: str) -> NewsGroup | None:
        for group in self.groups(profile_id):
            if group.id == group_id:
                return group
        return None

    def create_group(
        self, profile_id: str, group_id: str, name: str, purpose: str = ""
    ) -> NewsGroup:
        with connect() as connection:
            connection.execute(
                "INSERT INTO app.news_groups (id, profile_id, name, purpose) "
                "VALUES (%s, %s, %s, %s)",
                (group_id, profile_id, name, purpose),
            )
        return NewsGroup(id=group_id, name=name, purpose=purpose)

    def update_group(
        self, profile_id: str, group_id: str, name: str, purpose: str
    ) -> NewsGroup | None:
        with connect() as connection:
            updated = connection.execute(
                "UPDATE app.news_groups SET name = %s, purpose = %s "
                "WHERE id = %s AND profile_id = %s RETURNING id",
                (name, purpose, group_id, profile_id),
            ).fetchone()
        return self.get_group(profile_id, group_id) if updated is not None else None

    def add_group_item(
        self, profile_id: str, group_id: str, insight_id: str, title: str
    ) -> NewsGroup | None:
        with connect() as connection:
            owner = connection.execute(
                "SELECT 1 FROM app.news_groups WHERE id = %s AND profile_id = %s FOR UPDATE",
                (group_id, profile_id),
            ).fetchone()
            if owner is None:
                return None
            rows = connection.execute(
                "SELECT insight_id, title FROM app.group_items "
                "WHERE group_id = %s ORDER BY position, insight_id",
                (group_id,),
            ).fetchall()
            key = _title_key(title)
            same_id = any(str(row[0]) == insight_id for row in rows)
            same_title = bool(key) and any(_title_key(str(row[1])) == key for row in rows)
            if same_id:
                connection.execute(
                    "UPDATE app.group_items SET title = %s WHERE group_id = %s AND insight_id = %s",
                    (title, group_id, insight_id),
                )
            elif not same_title:
                position_row = connection.execute(
                    "SELECT COALESCE(MAX(position), -1) + 1 FROM app.group_items "
                    "WHERE group_id = %s",
                    (group_id,),
                ).fetchone()
                next_position = 0 if position_row is None else int(position_row[0])
                connection.execute(
                    "INSERT INTO app.group_items (group_id, insight_id, title, position) "
                    "VALUES (%s, %s, %s, %s)",
                    (group_id, insight_id, title, next_position),
                )
            _delete_repeated_items(connection, group_id)
        return self.get_group(profile_id, group_id)

    def remove_group_item(
        self, profile_id: str, group_id: str, insight_id: str
    ) -> NewsGroup | None:
        with connect() as connection:
            owner = connection.execute(
                "SELECT 1 FROM app.news_groups WHERE id = %s AND profile_id = %s FOR UPDATE",
                (group_id, profile_id),
            ).fetchone()
            if owner is None:
                return None
            rows = connection.execute(
                "SELECT insight_id, title FROM app.group_items WHERE group_id = %s",
                (group_id,),
            ).fetchall()
            keys = {
                _title_key(str(item_title))
                for item_id, item_title in rows
                if str(item_id) == insight_id and _title_key(str(item_title))
            }
            for item_id, item_title in rows:
                item_key = _title_key(str(item_title))
                if str(item_id) == insight_id or (item_key and item_key in keys):
                    connection.execute(
                        "DELETE FROM app.group_items WHERE group_id = %s AND insight_id = %s",
                        (group_id, str(item_id)),
                    )
        return self.get_group(profile_id, group_id)


def _profile(row: tuple[object, ...]) -> StoredProfile:
    company_id = row[1] if isinstance(row[1], str) else None
    company_name = row[2] if isinstance(row[2], str) else None
    return StoredProfile(
        name=str(row[0]),
        company_id=company_id,
        company_name=company_name,
        direction_id=str(row[3]),
        direction_name=str(row[4]),
        service_prompt_at=int(str(row[5])),
        avatar_id=int(str(row[6])),
    )


def open_store() -> MemoryStore | PostgresStore:
    if database_url() is None:
        return MemoryStore()
    return PostgresStore()


store = open_store()
