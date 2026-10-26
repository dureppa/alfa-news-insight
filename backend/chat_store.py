"""Profile-scoped, idempotent chat turns in memory or PostgreSQL."""

import json
from datetime import UTC, datetime, timedelta
from threading import RLock
from typing import Literal

from psycopg.types.json import Jsonb

from backend.database import connect, database_url
from backend.models import ChatReservation, ChatScope, ChatTurn, Evidence

ChatStatus = Literal["generating", "completed", "failed", "cancelled"]
STALE_AFTER = timedelta(seconds=180)


class ChatConflictError(ValueError):
    pass


def _expired(turn: ChatTurn) -> ChatTurn:
    if turn.status == "generating" and turn.updated_at < datetime.now(UTC) - STALE_AFTER:
        return turn.model_copy(
            update={
                "status": "failed",
                "error": "Генерация была прервана. Повторите ответ.",
                "updated_at": datetime.now(UTC),
            }
        )
    return turn


def _reservation(turns: list[ChatTurn], proposed: ChatTurn, retry: bool) -> ChatReservation:
    current = next(
        (turn for turn in turns if turn.client_message_id == proposed.client_message_id), None
    )
    if current and (current.message, current.fragment, current.section_id, current.brief) != (
        proposed.message,
        proposed.fragment,
        proposed.section_id,
        proposed.brief,
    ):
        raise ChatConflictError("Этот ID уже принадлежит другому сообщению.")
    if current and current.status != "generating" and (current.status == "completed" or not retry):
        return ChatReservation(turn=current, fresh=False)
    if any(turn.status == "generating" for turn in turns):
        raise ChatConflictError("В этом чате уже генерируется ответ. Дождитесь его завершения.")
    if current:
        proposed = proposed.model_copy(update={"id": current.id, "created_at": current.created_at})
    return ChatReservation(turn=proposed, fresh=True)


def _finished(
    turn: ChatTurn,
    status: ChatStatus,
    answer: str,
    evidence: tuple[Evidence, ...],
    error: str | None,
) -> ChatTurn:
    if turn.status != "generating" and not (
        turn.status == status == "cancelled" and answer.startswith(turn.answer)
    ):
        return turn
    return turn.model_copy(
        update={
            "status": status,
            "answer": answer,
            "evidence": evidence,
            "error": error,
            "updated_at": datetime.now(UTC),
        }
    )


class MemoryChatStore:
    def __init__(self) -> None:
        self._turns: dict[ChatScope, list[ChatTurn]] = {}
        self._lock = RLock()

    def clear(self) -> None:
        with self._lock:
            self._turns.clear()

    def history(self, scope: ChatScope) -> list[ChatTurn]:
        with self._lock:
            turns = [_expired(turn) for turn in self._turns.get(scope, [])]
            self._turns[scope] = turns
            return list(turns)

    def reserve(self, scope: ChatScope, proposed: ChatTurn, retry: bool) -> ChatReservation:
        with self._lock:
            turns = self.history(scope)
            result = _reservation(turns, proposed, retry)
            if result.fresh:
                turns = [
                    turn for turn in turns if turn.client_message_id != proposed.client_message_id
                ]
                turns.append(result.turn)
                self._turns[scope] = sorted(turns, key=lambda turn: turn.created_at)
            return result

    def get(self, scope: ChatScope, client_id: str) -> ChatTurn | None:
        return next(
            (turn for turn in self.history(scope) if turn.client_message_id == client_id), None
        )

    def finish(
        self,
        scope: ChatScope,
        client_id: str,
        status: ChatStatus,
        answer: str,
        evidence: tuple[Evidence, ...] = (),
        error: str | None = None,
    ) -> ChatTurn | None:
        with self._lock:
            current = self.get(scope, client_id)
            if current is None:
                return None
            updated = _finished(current, status, answer, evidence, error)
            self._turns[scope] = [
                updated if turn.client_message_id == client_id else turn
                for turn in self._turns[scope]
            ]
            return updated


class PostgresChatStore:
    def history(self, scope: ChatScope) -> list[ChatTurn]:
        with connect() as connection:
            rows = connection.execute(
                "SELECT payload FROM app.insight_chat_turns WHERE profile_id=%s AND direction_id=%s AND insight_id=%s ORDER BY position",
                (scope.profile_id, scope.direction_id, scope.insight_id),
            ).fetchall()
            turns = []
            for row in rows:
                old = ChatTurn.model_validate(row[0])
                turn = _expired(old)
                if turn != old:
                    connection.execute(
                        "UPDATE app.insight_chat_turns SET payload=%s WHERE profile_id=%s AND direction_id=%s AND insight_id=%s AND client_message_id=%s AND payload=%s",
                        (
                            Jsonb(turn.model_dump(mode="json", by_alias=True)),
                            scope.profile_id,
                            scope.direction_id,
                            scope.insight_id,
                            turn.client_message_id,
                            Jsonb(old.model_dump(mode="json", by_alias=True)),
                        ),
                    )
                turns.append(turn)
            return turns

    def reserve(self, scope: ChatScope, proposed: ChatTurn, retry: bool) -> ChatReservation:
        with connect() as connection:
            connection.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                (json.dumps(scope.model_dump(), sort_keys=True),),
            )
            rows = connection.execute(
                "SELECT payload FROM app.insight_chat_turns WHERE profile_id=%s AND direction_id=%s AND insight_id=%s ORDER BY position FOR UPDATE",
                (scope.profile_id, scope.direction_id, scope.insight_id),
            ).fetchall()
            turns = []
            for row in rows:
                turn = _expired(ChatTurn.model_validate(row[0]))
                turns.append(turn)
                connection.execute(
                    "UPDATE app.insight_chat_turns SET payload=%s WHERE profile_id=%s AND direction_id=%s AND insight_id=%s AND client_message_id=%s",
                    (
                        Jsonb(turn.model_dump(mode="json", by_alias=True)),
                        scope.profile_id,
                        scope.direction_id,
                        scope.insight_id,
                        turn.client_message_id,
                    ),
                )
            result = _reservation(turns, proposed, retry)
            if result.fresh:
                connection.execute(
                    "INSERT INTO app.insight_chat_turns (profile_id, direction_id, insight_id, client_message_id, payload) VALUES (%s,%s,%s,%s,%s) ON CONFLICT (profile_id,direction_id,insight_id,client_message_id) DO UPDATE SET payload=EXCLUDED.payload",
                    (
                        scope.profile_id,
                        scope.direction_id,
                        scope.insight_id,
                        proposed.client_message_id,
                        Jsonb(result.turn.model_dump(mode="json", by_alias=True)),
                    ),
                )
            return result

    def get(self, scope: ChatScope, client_id: str) -> ChatTurn | None:
        return next(
            (turn for turn in self.history(scope) if turn.client_message_id == client_id), None
        )

    def finish(
        self,
        scope: ChatScope,
        client_id: str,
        status: ChatStatus,
        answer: str,
        evidence: tuple[Evidence, ...] = (),
        error: str | None = None,
    ) -> ChatTurn | None:
        with connect() as connection:
            row = connection.execute(
                "SELECT payload FROM app.insight_chat_turns WHERE profile_id=%s AND direction_id=%s AND insight_id=%s AND client_message_id=%s FOR UPDATE",
                (scope.profile_id, scope.direction_id, scope.insight_id, client_id),
            ).fetchone()
            if row is None:
                return None
            updated = _finished(ChatTurn.model_validate(row[0]), status, answer, evidence, error)
            connection.execute(
                "UPDATE app.insight_chat_turns SET payload=%s WHERE profile_id=%s AND direction_id=%s AND insight_id=%s AND client_message_id=%s",
                (
                    Jsonb(updated.model_dump(mode="json", by_alias=True)),
                    scope.profile_id,
                    scope.direction_id,
                    scope.insight_id,
                    client_id,
                ),
            )
            return updated


chat_store: MemoryChatStore | PostgresChatStore = (
    PostgresChatStore() if database_url() else MemoryChatStore()
)
