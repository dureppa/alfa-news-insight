"""Фигуры данных API.

Классы Pydantic, не словари и не dataclass. В Python имена со змеиным
регистром, в JSON — camelCase через alias.
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ApiModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", populate_by_name=True)


class AnalysisUnavailableEvent(ApiModel):
    """Semantic completion without a publishable personal analysis."""

    type: Literal["unavailable"] = "unavailable"
    status: Literal["insufficient_data", "not_relevant"]


class Option(ApiModel):
    id: str
    name: str


class User(ApiModel):
    id: str
    name: str
    email: str
    direction_id: str = Field(alias="directionId")
    direction_name: str = Field(alias="directionName")


class Evidence(ApiModel):
    label: str
    published_at: str | None = Field(default=None, alias="publishedAt")
    page: int | None = None
    url: str | None = None
    original_url: str | None = Field(
        default=None, alias="originalUrl", exclude_if=lambda value: value is None
    )
    source_name: str | None = Field(
        default=None, alias="sourceName", exclude_if=lambda value: value is None
    )
    quote: str | None = Field(default=None, exclude_if=lambda value: value is None)


class SourceRegion(ApiModel):
    bbox: tuple[float, float, float, float]
    page_width: float = Field(alias="pageWidth")
    page_height: float = Field(alias="pageHeight")


class SourceDocument(ApiModel):
    """Фрагмент первоисточника. Текст приходит из API, не из страницы."""

    id: str
    title: str
    published_at: str | None = Field(default=None, alias="publishedAt")
    page: int | None = None
    excerpt: str | None = None
    original_url: str | None = Field(
        default=None, alias="originalUrl", exclude_if=lambda value: value is None
    )
    quality_warnings: tuple[str, ...] = Field(
        default=(), alias="qualityWarnings", exclude_if=lambda value: not value
    )
    region: SourceRegion | None = Field(default=None, exclude_if=lambda value: value is None)


class CardField(ApiModel):
    """Поле карточки. id совпадает со слотом cardSlots во frontend/src/protocol.ts."""

    id: str
    value: str
    href: str | None = Field(default=None, exclude_if=lambda value: value is None)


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
    source_id: str | None = Field(
        default=None, alias="sourceId", exclude_if=lambda value: value is None
    )
    id: str
    fields: tuple[CardField, ...]


class InsightFeed(ApiModel):
    """Порция ленты. nextCursor пустой, когда следующей порции нет."""

    cards: tuple[InsightCard, ...]
    request_id: str | None = Field(
        default=None, alias="requestId", exclude_if=lambda value: value is None
    )
    next_cursor: str | None = Field(default=None, alias="nextCursor")
    notice: str | None = None


class SimilarLink(ApiModel):
    """Кнопка на похожую новость. Какие id сюда класть, решает рекомендация."""

    insight_id: str = Field(alias="insightId")
    title: str


class Insight(InsightCard):
    sections: tuple[Section, ...]
    followups: tuple[FollowUp, ...]
    similar: tuple[SimilarLink, ...] = ()


class InsightPage(ApiModel):
    """Internal page before conversion to short cards."""

    items: tuple[Insight, ...] = ()
    next_cursor: str | None = Field(default=None, alias="nextCursor")
    ranking_version: str | None = Field(default=None, exclude=True)


class CompanyHit(ApiModel):
    id: str
    name: str
    roles: tuple[Option, ...] = ()


class CompanySearchOut(ApiModel):
    """Поиск компании. Пока список не подключён, ready остаётся false."""

    ready: bool
    companies: tuple[CompanyHit, ...] = ()


class OptionsOut(ApiModel):
    directions: tuple[Option, ...]


class OkOut(ApiModel):
    ok: bool = True


class FragmentIn(ApiModel):
    fragment: str = ""


class FragmentOut(ApiModel):
    explanation: str


class FeedbackRecord(ApiModel):
    insight_id: str = Field(alias="insightId")
    user_id: str = Field(alias="userId")
    useful: bool
    comment: str


class FavoriteRecord(ApiModel):
    insight_id: str = Field(alias="insightId")
    user_id: str = Field(alias="userId")
    saved: bool


class UsefulnessRecord(ApiModel):
    insight_id: str = Field(alias="insightId")
    user_id: str = Field(alias="userId")
    useful: bool


class UsefulnessMark(ApiModel):
    insight_id: str = Field(alias="insightId")
    useful: bool


class InsightAlias(ApiModel):
    insight_id: str = Field(alias="insightId")
    canonical_id: str = Field(alias="canonicalId")


class InsightMarks(ApiModel):
    favorites: tuple[str, ...] = ()
    usefulness: tuple[UsefulnessMark, ...] = ()
    aliases: tuple[InsightAlias, ...] = Field(default=(), exclude_if=lambda value: not value)


class InsightNote(ApiModel):
    insight_id: str = Field(alias="insightId")
    title: str
    fragments: tuple[str, ...] = ()
    body: str = ""


class PersonalNote(ApiModel):
    id: str
    insight_id: None = Field(default=None, alias="insightId")
    title: str
    fragments: tuple[str, ...] = ()
    body: str = ""


class NotesOut(ApiModel):
    notes: tuple[InsightNote | PersonalNote, ...] = ()


class NoteBodyIn(ApiModel):
    body: str = ""


class PersonalNoteIn(ApiModel):
    title: str
    body: str = ""


class ChatScope(ApiModel):
    profile_id: str
    direction_id: str
    insight_id: str


class ChatSendIn(ApiModel):
    client_message_id: str = Field(alias="clientMessageId", min_length=1, max_length=100)
    message: str = Field(min_length=1, max_length=2000)
    fragment: str | None = Field(default=None, max_length=400)
    section_id: str | None = Field(default=None, alias="sectionId", max_length=100)
    retry: bool = False
    brief: bool = False


class ChatTurn(ApiModel):
    id: str
    client_message_id: str = Field(alias="clientMessageId")
    message: str
    fragment: str | None = None
    section_id: str | None = Field(default=None, alias="sectionId")
    answer: str = ""
    status: Literal["generating", "completed", "failed", "cancelled"] = "generating"
    evidence: tuple[Evidence, ...] = ()
    error: str | None = None
    created_at: datetime = Field(alias="createdAt")
    updated_at: datetime = Field(alias="updatedAt")
    review_id: str = Field(alias="reviewId")
    brief: bool = False


class ChatHistory(ApiModel):
    turns: tuple[ChatTurn, ...] = ()
    enabled: bool
    notice: str | None = None
    context_id: str | None = Field(default=None, alias="contextId")


class ChatReservation(ApiModel):
    turn: ChatTurn
    fresh: bool


class ChatEvent(ApiModel):
    type: Literal["accepted", "delta", "done", "error"]
    turn: ChatTurn | None = None
    text: str | None = None


class GroupItem(ApiModel):
    insight_id: str = Field(alias="insightId")
    title: str


class NewsGroup(ApiModel):
    id: str
    name: str
    purpose: str = ""
    items: tuple[GroupItem, ...] = ()


class GroupsOut(ApiModel):
    groups: tuple[NewsGroup, ...] = ()


class GroupCreateIn(ApiModel):
    name: str = ""
    purpose: str = ""


class GroupItemIn(ApiModel):
    insight_id: str = Field(alias="insightId")


class MeetingNote(ApiModel):
    fragments: tuple[str, ...] = ()
    body: str = ""


class MeetingNews(ApiModel):
    insight_id: str = Field(alias="insightId")
    title: str = ""
    notes: MeetingNote = Field(default_factory=MeetingNote)


class MeetingIn(ApiModel):
    message: str = ""
    news: tuple[MeetingNews, ...] = ()


class MeetingOut(ApiModel):
    reply: str


class HistoryItem(ApiModel):
    insight_id: str = Field(alias="insightId")
    title: str
    opened_at: datetime | None = Field(default=None, alias="openedAt")


class StoredProfile(ApiModel):
    """Профиль в хранилище. Это не ответ API: история и избранное собираются отдельно."""

    name: str
    company_id: str | None = None
    company_name: str | None = None
    direction_id: str
    direction_name: str
    service_prompt_at: int = 0
    avatar_id: int = Field(default=0, ge=0, le=9)


class DemoProfile(ApiModel):
    """Демонстрационный пользователь этой вкладки. Почты и пароля нет."""

    id: str = ""
    name: str
    company_id: str | None = Field(default=None, alias="companyId")
    company_name: str | None = Field(default=None, alias="companyName")
    direction_id: str = Field(alias="directionId")
    direction_name: str = Field(alias="directionName")
    history: tuple[HistoryItem, ...] = ()
    favorites: tuple[HistoryItem, ...] = ()
    service_prompt_at: int = Field(default=0, alias="servicePromptAt")
    avatar_id: int = Field(default=0, alias="avatarId", ge=0, le=9)


class ActionRecord(ApiModel):
    insight_id: str = Field(alias="insightId")
    user_id: str = Field(alias="userId")
    action_id: str = Field(alias="actionId")
    comment: str


class InsightShare(ApiModel):
    path: str
