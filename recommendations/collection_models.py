"""Persistent collection metadata, without copies of article HTML."""

from datetime import datetime
from typing import Literal, Protocol

from pydantic import AwareDatetime, Field

from agent.contracts import AgentModel, NonBlank

FetchKind = Literal["feed", "listing", "article"]


class FeedEntry(AgentModel):
    url: NonBlank
    published_at: AwareDatetime | None = None


class FetchState(AgentModel):
    url: NonBlank
    kind: FetchKind
    checked_at: AwareDatetime
    next_check_at: AwareDatetime
    parser_version: str | None = None
    etag: str | None = None
    last_modified: str | None = None
    source_id: str | None = None
    published_at: AwareDatetime | None = None
    entries: tuple[FeedEntry, ...] = ()
    error_code: str | None = None
    failures: int = Field(default=0, ge=0)


class ArticleReference(AgentModel):
    source_id: NonBlank
    published_at: AwareDatetime | None
    fetched_at: AwareDatetime | None


class FetchResponse(AgentModel):
    body: bytes = b""
    not_modified: bool = False
    etag: str | None = None
    last_modified: str | None = None


class CollectionStats(AgentModel):
    http_requests: int = 0
    article_requests: int = 0
    downloaded_bytes: int = 0
    skipped_recent: int = 0
    not_modified: int = 0
    cached_discoveries: int = 0


class CollectionStore(Protocol):
    def get_fetch_state(self, url: str) -> FetchState | None: ...
    def save_fetch_state(self, state: FetchState) -> None: ...
    def latest_article_reference(self, url: str) -> ArticleReference | None: ...
    def due_article_states(self, now: datetime, limit: int) -> tuple[FetchState, ...]: ...
