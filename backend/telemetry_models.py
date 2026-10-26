"""Product measurements: server-issued scope and browser-observed exposure."""

from datetime import datetime
from typing import Literal
from uuid import UUID, uuid4

from pydantic import AwareDatetime, Field, model_validator

from backend.models import ApiModel

EventKind = Literal["impression", "open", "useful", "not_useful", "save", "unsave"]


class ExposureCard(ApiModel):
    card_id: str
    source_id: str
    position: int = Field(ge=1)


class FeedRequest(ApiModel):
    id: UUID = Field(default_factory=uuid4)
    session_id: UUID = Field(default_factory=uuid4)
    owner: str
    company_id: str | None
    role: str
    feed: str
    ranking_version: str
    created_at: AwareDatetime
    elapsed_ms: float = Field(ge=0, allow_inf_nan=False)
    status: int = 200
    first_page: bool = True
    cards: tuple[ExposureCard, ...] = ()


class ViewEventIn(ApiModel):
    event_id: UUID = Field(alias="eventId")
    request_id: UUID = Field(alias="requestId")
    card_id: str = Field(alias="cardId", min_length=1, max_length=256)
    kind: Literal["impression", "open"]
    visible_ms: int | None = Field(default=None, alias="visibleMs", ge=0, le=86400000)
    visible_fraction: float | None = Field(
        default=None, alias="visibleFraction", ge=0, le=1, allow_inf_nan=False
    )

    @model_validator(mode="after")
    def exposure_threshold(self) -> "ViewEventIn":
        if self.kind == "impression" and (
            self.visible_ms is None
            or self.visible_ms < 1000
            or self.visible_fraction is None
            or self.visible_fraction < 0.5
        ):
            raise ValueError("A visible impression requires 50% for at least one second")
        return self


class ViewBatchIn(ApiModel):
    events: tuple[ViewEventIn, ...] = Field(min_length=1, max_length=50)


class MeasuredEvent(ApiModel):
    id: UUID
    request_id: UUID
    card_id: str
    kind: EventKind
    created_at: datetime
