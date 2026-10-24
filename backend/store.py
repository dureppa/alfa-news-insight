"""Профили, отметки и заявки. Память процесса — запасной режим без APP_DATABASE_URL."""

from backend.catalog import ensure_bundled_catalog
from backend.database import connect, database_url, initialize
from backend.models import (
    ActionRecord,
    FavoriteRecord,
    FeedbackRecord,
    HistoryItem,
    InsightMarks,
    StoredProfile,
    UsefulnessMark,
    UsefulnessRecord,
)
from recommendations.storage import PostgresRepository


class MemoryStore:
    def __init__(self) -> None:
        self._feedback: list[FeedbackRecord] = []
        self._actions: list[ActionRecord] = []
        self._favorites: list[FavoriteRecord] = []
        self._usefulness: list[UsefulnessRecord] = []
        self._profiles: dict[str, StoredProfile] = {}
        self._history: dict[str, list[HistoryItem]] = {}
        self._service_ratings: list[tuple[str, int]] = []

    def clear_feedback(self) -> None:
        self._feedback.clear()

    def clear_actions(self) -> None:
        self._actions.clear()

    def clear_marks(self) -> None:
        self._favorites.clear()
        self._usefulness.clear()

    def clear_profiles(self) -> None:
        self._profiles.clear()
        self._history.clear()
        self._service_ratings.clear()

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

    def marks(self, owner: str | None) -> InsightMarks:
        saved: dict[str, bool] = {}
        for item in self._favorites:
            if owner is not None and item.user_id != owner:
                continue
            saved[item.insight_id] = item.saved
        useful: dict[str, bool] = {}
        for mark in self._usefulness:
            if owner is not None and mark.user_id != owner:
                continue
            useful[mark.insight_id] = mark.useful
        return InsightMarks(
            favorites=tuple(insight_id for insight_id, on in saved.items() if on),
            usefulness=tuple(
                UsefulnessMark(insight_id=insight_id, useful=value)
                for insight_id, value in useful.items()
            ),
        )

    def get_profile(self, profile_id: str) -> StoredProfile | None:
        return self._profiles.get(profile_id)

    def save_profile(self, profile_id: str, profile: StoredProfile) -> None:
        self._profiles[profile_id] = profile
        self._history[profile_id] = []

    def history(self, profile_id: str) -> list[HistoryItem]:
        return list(self._history.get(profile_id, ()))

    def save_history(self, profile_id: str, visits: list[HistoryItem]) -> None:
        self._history[profile_id] = visits

    def set_service_prompt(self, profile_id: str, milestone: int) -> None:
        current = self._profiles[profile_id]
        self._profiles[profile_id] = current.model_copy(update={"service_prompt_at": milestone})

    def add_service_rating(self, profile_id: str, stars: int) -> None:
        self._service_ratings.append((profile_id, stars))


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
                "service_prompt_at FROM app.profiles ORDER BY id"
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

    def marks(self, owner: str | None) -> InsightMarks:
        saved: dict[str, bool] = {}
        useful: dict[str, bool] = {}
        for item in self.favorite_items():
            if owner is not None and item.user_id != owner:
                continue
            saved[item.insight_id] = item.saved
        for mark in self.usefulness_items():
            if owner is not None and mark.user_id != owner:
                continue
            useful[mark.insight_id] = mark.useful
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
                "service_prompt_at FROM app.profiles WHERE id = %s",
                (profile_id,),
            ).fetchone()
        if row is None:
            return None
        return _profile(row)

    def save_profile(self, profile_id: str, profile: StoredProfile) -> None:
        with connect() as connection:
            connection.execute(
                "INSERT INTO app.profiles ("
                "id, name, company_id, company_name, direction_id, direction_name, service_prompt_at"
                ") VALUES (%s, %s, %s, %s, %s, %s, %s)",
                (
                    profile_id,
                    profile.name,
                    profile.company_id,
                    profile.company_name,
                    profile.direction_id,
                    profile.direction_name,
                    profile.service_prompt_at,
                ),
            )

    def history(self, profile_id: str) -> list[HistoryItem]:
        with connect() as connection:
            rows = connection.execute(
                "SELECT insight_id, title FROM app.history WHERE profile_id = %s ORDER BY position",
                (profile_id,),
            ).fetchall()
        return [HistoryItem(insight_id=row[0], title=row[1]) for row in rows]

    def save_history(self, profile_id: str, visits: list[HistoryItem]) -> None:
        with connect() as connection:
            connection.execute("DELETE FROM app.history WHERE profile_id = %s", (profile_id,))
            with connection.cursor() as cursor:
                cursor.executemany(
                    "INSERT INTO app.history (profile_id, insight_id, title, position) "
                    "VALUES (%s, %s, %s, %s)",
                    (
                        (profile_id, item.insight_id, item.title, position)
                        for position, item in enumerate(visits)
                    ),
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
    )


def open_store() -> MemoryStore | PostgresStore:
    if database_url() is None:
        return MemoryStore()
    return PostgresStore()


store = open_store()
