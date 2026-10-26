"""Optional feed telemetry. Never calls retrieval, a model, or an agent."""

import logging
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from threading import Lock
from uuid import UUID, uuid4

import psycopg

from backend.database import database_url
from backend.telemetry_models import EventKind, FeedRequest, MeasuredEvent, ViewEventIn

logger = logging.getLogger(__name__)


def initialize(dsn: str) -> None:
    with psycopg.connect(dsn) as c:
        c.execute(Path(__file__).with_name("telemetry_schema.sql").read_text())


def scoped_event(
    request: FeedRequest | None, owner: str, item: ViewEventIn, now: datetime
) -> MeasuredEvent:
    if (
        request is None
        or request.owner != owner
        or request.status != 200
        or now < request.created_at
        or now - request.created_at > timedelta(hours=24)
        or not any(c.card_id == item.card_id for c in request.cards)
    ):
        raise ValueError("Unknown or expired exposure context")
    return MeasuredEvent(
        id=item.event_id,
        request_id=item.request_id,
        card_id=item.card_id,
        kind=item.kind,
        created_at=now,
    )


class MemoryTelemetry:
    def __init__(self) -> None:
        self.requests: dict[UUID, FeedRequest] = {}
        self.events: dict[UUID, MeasuredEvent] = {}
        self.lock = Lock()

    def issue(self, request: FeedRequest) -> UUID:
        with self.lock:
            self.requests = {
                k: v
                for k, v in self.requests.items()
                if request.created_at - v.created_at <= timedelta(days=30)
            }
            self.events = {k: v for k, v in self.events.items() if v.request_id in self.requests}
            previous = max(
                (r for r in self.requests.values() if r.owner == request.owner),
                key=lambda r: r.created_at,
                default=None,
            )
            if (
                previous
                and 0 <= (request.created_at - previous.created_at).total_seconds() < 1800
                and (previous.company_id, previous.role) == (request.company_id, request.role)
            ):
                request = request.model_copy(update={"session_id": previous.session_id})
            self.requests[request.id] = request
        return request.id

    def accept(self, owner: str, items: tuple[ViewEventIn, ...], now: datetime) -> int:
        with self.lock:
            events = tuple(
                scoped_event(self.requests.get(e.request_id), owner, e, now) for e in items
            )
            return sum(self._insert(e) for e in events)

    def _insert(self, event: MeasuredEvent) -> int:
        if event.id in self.events or (
            event.kind in {"impression", "open"}
            and any(
                (e.request_id, e.card_id, e.kind) == (event.request_id, event.card_id, event.kind)
                for e in self.events.values()
            )
        ):
            return 0
        self.events[event.id] = event
        return 1

    def action(
        self, owner: str, request_id: UUID, card_id: str, kind: EventKind, now: datetime
    ) -> None:
        with self.lock:
            reference = ViewEventIn(
                event_id=uuid4(), request_id=request_id, card_id=card_id, kind="open"
            )
            event = scoped_event(self.requests.get(request_id), owner, reference, now)
            self._insert(event.model_copy(update={"kind": kind}))


class PostgresTelemetry:
    def __init__(self, dsn: str) -> None:
        self.dsn = dsn

    def issue(self, request: FeedRequest) -> UUID:
        with psycopg.connect(self.dsn) as c:
            c.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,731))", (request.owner,))
            row = c.execute(
                "SELECT payload::text FROM app.feed_requests WHERE owner=%s AND created_at<=%s ORDER BY created_at DESC LIMIT 1",
                (request.owner, request.created_at),
            ).fetchone()
            if row:
                previous = FeedRequest.model_validate_json(row[0])
                if request.created_at - previous.created_at < timedelta(minutes=30) and (
                    previous.company_id,
                    previous.role,
                ) == (request.company_id, request.role):
                    request = request.model_copy(update={"session_id": previous.session_id})
            c.execute(
                "INSERT INTO app.feed_requests VALUES (%s,%s,%s,%s::jsonb)",
                (request.id, request.owner, request.created_at, request.model_dump_json()),
            )
        return request.id

    def accept(self, owner: str, items: tuple[ViewEventIn, ...], now: datetime) -> int:
        with psycopg.connect(self.dsn) as c:
            rows = c.execute(
                "SELECT payload::text FROM app.feed_requests WHERE id=ANY(%s)",
                (list({e.request_id for e in items}),),
            ).fetchall()
            requests = {r.id: r for row in rows if (r := FeedRequest.model_validate_json(row[0]))}
            events = tuple(scoped_event(requests.get(e.request_id), owner, e, now) for e in items)
            return sum(self._insert(c, e) for e in events)

    @staticmethod
    def _insert(c: psycopg.Connection, event: MeasuredEvent) -> int:
        row = c.execute(
            "INSERT INTO app.feed_events VALUES (%s,%s,%s,%s,%s,%s::jsonb) ON CONFLICT DO NOTHING RETURNING id",
            (
                event.id,
                event.request_id,
                event.card_id,
                event.kind,
                event.created_at,
                event.model_dump_json(),
            ),
        ).fetchone()
        return int(row is not None)

    def action(
        self, owner: str, request_id: UUID, card_id: str, kind: EventKind, now: datetime
    ) -> None:
        with psycopg.connect(self.dsn) as c:
            row = c.execute(
                "SELECT payload::text FROM app.feed_requests WHERE id=%s", (request_id,)
            ).fetchone()
            reference = ViewEventIn(
                event_id=uuid4(), request_id=request_id, card_id=card_id, kind="open"
            )
            event = scoped_event(
                FeedRequest.model_validate_json(row[0]) if row else None, owner, reference, now
            )
            self._insert(c, event.model_copy(update={"kind": kind}))


memory = MemoryTelemetry()


@lru_cache(maxsize=4)
def postgres_telemetry(dsn: str) -> PostgresTelemetry:
    return PostgresTelemetry(dsn)


def telemetry_store() -> MemoryTelemetry | PostgresTelemetry:
    return postgres_telemetry(dsn) if (dsn := database_url()) else memory


def attribute_action(owner: str, request_id: UUID | None, card_id: str, kind: EventKind) -> None:
    if request_id is None:
        return
    try:
        telemetry_store().action(owner, request_id, card_id, kind, datetime.now(UTC))
    except (ValueError, psycopg.Error) as failure:
        # The user's saved vote must survive unavailable/missing analytics.
        logger.warning("feed_action_unattributed error=%s", type(failure).__name__)
