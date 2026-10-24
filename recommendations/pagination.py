"""Persistent, scoped pagination snapshots; continuing a page never reranks."""

import re
from datetime import UTC, datetime, timedelta
from typing import Protocol
from uuid import uuid4

from pydantic import AwareDatetime, ValidationError

from agent.contracts import AgentModel, AudienceRole, NonBlank

SNAPSHOT_TTL = timedelta(hours=1)


class InvalidCursorError(ValueError):
    """Malformed, expired, or foreign cursor; start a new feed to recover."""


class SnapshotStore(Protocol):
    def save_page_snapshot(self, key: str, expires_at: datetime, payload: str) -> None: ...
    def get_page_snapshot(self, key: str, now: datetime) -> str | None: ...


class PageSnapshot(AgentModel):
    company_id: NonBlank
    audience_role: AudienceRole | None
    expires_at: AwareDatetime


def utcnow() -> datetime:
    return datetime.now(UTC)


def save_snapshot(store: SnapshotStore, snapshot: PageSnapshot, prefix: str) -> str:
    key = f"{prefix}.{uuid4().hex}"
    store.save_page_snapshot(key, snapshot.expires_at, snapshot.model_dump_json())
    return key


def load_snapshot[Snapshot: PageSnapshot](
    store: SnapshotStore,
    cursor: str,
    company_id: str,
    role: AudienceRole | None,
    model: type[Snapshot],
    prefix: str,
) -> tuple[Snapshot, int]:
    match = re.fullmatch(rf"({re.escape(prefix)}\.[0-9a-f]{{32}})\.([1-9][0-9]{{0,8}})", cursor)
    if match is None:
        raise InvalidCursorError("Invalid page cursor")
    payload = store.get_page_snapshot(match[1], utcnow())
    if payload is None:
        raise InvalidCursorError("Page cursor expired or unknown")
    try:
        snapshot = model.model_validate_json(payload)
    except ValidationError as error:
        raise InvalidCursorError("Invalid page snapshot") from error
    if (
        snapshot.company_id != company_id
        or snapshot.audience_role != role
        or snapshot.expires_at <= utcnow()
    ):
        raise InvalidCursorError("Page cursor does not belong to this audience")
    return snapshot, int(match[2])
