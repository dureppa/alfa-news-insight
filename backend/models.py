"""Фигуры данных API.

Классы Pydantic, не словари и не dataclass. В Python имена со змеиным
регистром, в JSON — camelCase через alias.
"""

from pydantic import BaseModel, ConfigDict, Field


class ApiModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", populate_by_name=True)


class Option(ApiModel):
    id: str
    name: str


class User(ApiModel):
    id: str
    name: str
    email: str
    team_id: str = Field(alias="teamId")
    team_name: str = Field(alias="teamName")
    direction_id: str = Field(alias="directionId")
    direction_name: str = Field(alias="directionName")


class Evidence(ApiModel):
    label: str
    published_at: str | None = Field(default=None, alias="publishedAt")
    page: int | None = None
    url: str | None = None


class CardField(ApiModel):
    """Поле карточки. id совпадает со слотом cardSlots во frontend/src/protocol.ts."""

    id: str
    value: str


class Section(ApiModel):
    """Один блок разбора. id совпадает со слотом во frontend/src/protocol.ts."""

    id: str
    body: str | None
    evidence: Evidence | None = None


class FollowUp(ApiModel):
    question: str
    answer: str
    evidence: Evidence | None = None


class InsightCard(ApiModel):
    id: str
    fields: tuple[CardField, ...]


class Insight(InsightCard):
    sections: tuple[Section, ...]
    followups: tuple[FollowUp, ...]


class OptionsOut(ApiModel):
    teams: tuple[Option, ...]
    directions: tuple[Option, ...]


class OkOut(ApiModel):
    ok: bool = True


class FeedbackRecord(ApiModel):
    insight_id: str = Field(alias="insightId")
    user_id: str = Field(alias="userId")
    useful: bool
    comment: str


class ActionRecord(ApiModel):
    insight_id: str = Field(alias="insightId")
    user_id: str = Field(alias="userId")
    action_id: str = Field(alias="actionId")
    comment: str
