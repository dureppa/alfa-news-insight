"""JSON API демонстрационной зоны.

Клиент на React запрашивает готовые карточки. Поиск, база и агент
подключаются здесь, без изменения страниц.
"""

import asyncio
import hashlib
import json
import logging
import secrets
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import UTC, datetime
from time import perf_counter
from urllib.parse import quote
from uuid import UUID

import psycopg
from fastapi import FastAPI, Query, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import Field
from starlette.responses import Response

from agent.explanation import ExplanationRequest, normalize_selection
from backend.accounts import authenticate, get_user, register, update_profile
from backend.agent_bridge import ExplanationUnavailableError, explain_selection
from backend.agent_insights import feed_page, insight_for, published_insights, source_for
from backend.catalog import catalog_ready, find_company
from backend.catalog import search_companies as search_catalog
from backend.chat import (
    ChatAccess,
    GroupChatEntry,
    chat_enabled,
    chat_events,
    prepare_chat,
    stop_chat,
)
from backend.chat_copy import public_chat_turn
from backend.chat_store import ChatConflictError, chat_store
from backend.database import database_url
from backend.feed import UNMATCHED_NOTICE, catalog_item, chronological_page
from backend.live_prepare import prepare_company, saved_semantic_outcome
from backend.live_review import analysis_status, iter_card_review
from backend.models import (
    ActionRecord,
    ApiModel,
    ChatHistory,
    ChatScope,
    ChatSendIn,
    ChatTurn,
    CompanySearchOut,
    DemoProfile,
    FavoriteRecord,
    FeedbackRecord,
    FragmentIn,
    FragmentOut,
    GroupCreateIn,
    GroupItemIn,
    GroupsOut,
    HistoryItem,
    Insight,
    InsightAlias,
    InsightCard,
    InsightFeed,
    InsightMarks,
    InsightNote,
    InsightShare,
    MeetingIn,
    MeetingOut,
    NewsGroup,
    NoteBodyIn,
    NotesOut,
    OkOut,
    OptionsOut,
    PersonalNote,
    PersonalNoteIn,
    SourceDocument,
    StoredProfile,
    UsefulnessMark,
    UsefulnessRecord,
    User,
)
from backend.security import install_security
from backend.sessions import install_sessions
from backend.store import store
from backend.stubs import (
    DIRECTIONS,
    directions,
    find_option,
    get_insight,
    get_source,
    insight_page,
    placeholder_company,
)
from backend.telemetry import attribute_action, telemetry_store
from backend.telemetry_models import ExposureCard, FeedRequest, ViewBatchIn
from recommendations.pagination import InvalidCursorError

app = FastAPI(title="Alfa News Insight")
install_sessions(app)
install_security(app)


class LoginIn(ApiModel):
    email: str = ""
    password: str = ""


class RegisterIn(ApiModel):
    name: str = ""
    email: str = ""
    password: str = ""
    direction_id: str = Field("", alias="directionId")


class FeedbackIn(ApiModel):
    useful: bool
    comment: str = ""


class ProfileIn(ApiModel):
    direction_id: str = Field(alias="directionId")


class ActionIn(ApiModel):
    action_id: str = Field(alias="actionId")
    comment: str = ""


class FavoriteIn(ApiModel):
    request_id: UUID | None = Field(default=None, alias="requestId")
    saved: bool


class UsefulnessIn(ApiModel):
    request_id: UUID | None = Field(default=None, alias="requestId")
    useful: bool


class DemoProfileIn(ApiModel):
    name: str = ""
    direction_id: str = Field("", alias="directionId")
    company_id: str | None = Field(default=None, alias="companyId")
    company_name: str | None = Field(default=None, alias="companyName")


class HistoryIn(ApiModel):
    insight_id: str = Field(alias="insightId")


class ServiceRatingIn(ApiModel):
    stars: int | None = None


_ACTION_IDS = frozenset({"contact-manager", "leave-request", "request-callback"})


def service_milestone(viewed: int) -> int | None:
    reached: int | None = None
    for step in (5, 10, 20, 30):
        if viewed >= step:
            reached = step
    if viewed >= 40:
        reached = (viewed // 10) * 10
    return reached


def clear_feedback() -> None:
    store.clear_feedback()


def feedback_items() -> list[FeedbackRecord]:
    return store.feedback_items()


def clear_actions() -> None:
    store.clear_actions()


def action_items() -> list[ActionRecord]:
    return store.action_items()


def clear_marks() -> None:
    store.clear_marks()


def favorite_items() -> list[FavoriteRecord]:
    return store.favorite_items()


def usefulness_items() -> list[UsefulnessRecord]:
    return store.usefulness_items()


MEETING_STUB = "Сводка для совещания появится здесь."


def profile_key(request: Request) -> str | JSONResponse:
    stored_id = profile_id(request)
    if stored_id is None:
        return error("Пользователь ещё не создан.", 404)
    return stored_id


def mark_owner(request: Request) -> str:
    stored = profile_id(request)
    if stored is not None:
        return stored
    return actor_id(request)


def current_marks(owner: str | None = None) -> InsightMarks:
    return store.marks(owner)


def current_user(request: Request) -> User | None:
    raw_id = request.session.get("user_id")
    if not isinstance(raw_id, str) or not raw_id:
        return None
    user = get_user(raw_id)
    if user is None:
        request.session.clear()
    return user


def error(message: str, status_code: int) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status_code)


def direction_name(request: Request, direction_id: str) -> str | JSONResponse:
    if direction_id:
        option = find_option(DIRECTIONS, direction_id)
        if option is None:
            return error("Выберите направление из списка.", 400)
        return option.name
    user = current_user(request)
    if user is None:
        return error("Нужно войти.", 401)
    return user.direction_name


def actor_id(request: Request) -> str:
    user = current_user(request)
    return user.id if user is not None else "jury"


def clear_profiles() -> None:
    store.clear_profiles()


def profile_items() -> list[StoredProfile]:
    return store.profile_items()


def profile_company(request: Request) -> tuple[str | None, str]:
    stored_id = profile_id(request)
    if stored_id is None:
        return None, ""
    stored = store.get_profile(stored_id)
    if stored is None:
        return None, ""
    return stored.company_id, stored.direction_id


def require_profile(request: Request) -> StoredProfile | JSONResponse:
    key = profile_key(request)
    if isinstance(key, JSONResponse):
        return key
    profile = store.get_profile(key)
    return profile if profile is not None else error("Сначала создайте профиль.", 401)


def card_title(item: Insight) -> str:
    for field in item.fields:
        if field.id == "title":
            return field.value
    return ""


def known_insight(
    request: Request, insight_id: str, direction_name: str, role_id: str
) -> Insight | None:
    item = get_insight(insight_id, direction_name)
    if item is not None:
        return item
    company_id, _profile_role = profile_company(request)
    item = insight_for(company_id, role_id or _profile_role, insight_id)
    if item is not None:
        return item
    return catalog_item(insight_id, company_id)


def insight_title(request: Request, insight_id: str) -> str | None:
    _company_id, role_id = profile_company(request)
    item = known_insight(request, insight_id, "Финансы", role_id)
    if item is None:
        return None
    return card_title(item)


def mark_aliases(request: Request) -> dict[str, str]:
    company_id, role = profile_company(request)
    if not company_id:
        return {}
    aliases: dict[str, str] = {}
    for published in published_insights(company_id, role):
        canonical = published.news_source_id or published.event_id
        for key in (published.insight.id, published.event_id, published.news_source_id):
            if key:
                aliases[key] = canonical
    return aliases


def marks_for_view(request: Request) -> InsightMarks:
    aliases = mark_aliases(request)
    marks = store.marks(mark_owner(request), aliases)
    favorites = list(marks.favorites)
    useful = {mark.insight_id: mark.useful for mark in marks.usefulness}
    for alias, canonical in aliases.items():
        if canonical in favorites and alias not in favorites:
            favorites.append(alias)
        if canonical in useful:
            useful[alias] = useful[canonical]
    return InsightMarks(
        favorites=tuple(favorites),
        aliases=tuple(
            InsightAlias(insight_id=alias, canonical_id=canonical)
            for alias, canonical in aliases.items()
        ),
        usefulness=tuple(
            UsefulnessMark(insight_id=key, useful=value) for key, value in useful.items()
        ),
    )


def favorite_visits(request: Request, owner: str) -> tuple[HistoryItem, ...]:
    visits: list[HistoryItem] = []
    for insight_id in store.marks(owner, mark_aliases(request)).favorites:
        title = insight_title(request, insight_id)
        visits.append(HistoryItem(insight_id=insight_id, title=title or ""))
    return tuple(visits)


def profile_id(request: Request) -> str | None:
    raw_id = request.session.get("profile_id")
    if not isinstance(raw_id, str) or store.get_profile(raw_id) is None:
        return None
    return raw_id


def profile_view(request: Request, stored_id: str) -> DemoProfile:
    stored = store.get_profile(stored_id)
    if stored is None:
        raise KeyError(stored_id)
    return DemoProfile(
        id=stored_id,
        name=stored.name,
        company_id=stored.company_id,
        company_name=stored.company_name,
        direction_id=stored.direction_id,
        direction_name=stored.direction_name,
        history=tuple(store.history(stored_id)),
        favorites=favorite_visits(request, stored_id),
        service_prompt_at=stored.service_prompt_at,
        avatar_id=stored.avatar_id,
    )


def as_card(item: Insight) -> InsightCard:
    return InsightCard(id=item.id, fields=item.fields, source_id=item.source_id)


@app.get("/api/options")
def options() -> OptionsOut:
    return OptionsOut(directions=directions())


@app.get("/api/me", response_model=User)
def me(request: Request) -> User | JSONResponse:
    user = current_user(request)
    if user is None:
        return error("Нужно войти.", 401)
    return user


@app.patch("/api/me", response_model=User)
def update_me(request: Request, body: ProfileIn) -> User | JSONResponse:
    user = current_user(request)
    if user is None:
        return error("Нужно войти.", 401)
    updated, message = update_profile(user.id, body.direction_id)
    if message or updated is None:
        return error(message or "Выберите направление из списка.", 400)
    return updated


@app.post("/api/login", response_model=User)
def login(request: Request, body: LoginIn) -> User | JSONResponse:
    user, message = authenticate(body.email, body.password)
    if message or user is None:
        return error(message or "Неверная почта или пароль.", 400)
    request.session["user_id"] = user.id
    return user


@app.post("/api/register", response_model=User)
def signup(request: Request, body: RegisterIn) -> User | JSONResponse:
    user, message = register(body.name, body.email, body.password, body.direction_id)
    if message or user is None:
        return error(message or "Не удалось создать аккаунт.", 400)
    request.session["user_id"] = user.id
    return user


@app.post("/api/logout")
def logout(request: Request) -> OkOut:
    request.session.clear()
    return OkOut()


@app.get("/api/companies", response_model=CompanySearchOut)
def companies(q: str = "") -> CompanySearchOut:
    if catalog_ready():
        return search_catalog(q.strip())
    return CompanySearchOut(ready=False)


@app.get("/api/profile", response_model=DemoProfile)
def read_profile(request: Request) -> DemoProfile | JSONResponse:
    stored_id = profile_id(request)
    if stored_id is None:
        return error("Пользователь ещё не создан.", 404)
    return profile_view(request, stored_id)


@app.post("/api/profile", response_model=DemoProfile)
def save_profile(request: Request, body: DemoProfileIn) -> DemoProfile | JSONResponse:
    name = body.name.strip()
    if not name:
        return error("Введите имя.", 400)
    option = find_option(DIRECTIONS, body.direction_id)
    if option is None:
        return error("Выберите направление из списка.", 400)
    company_key = (body.company_id or "").strip()
    company_name: str | None = None
    if company_key:
        match = find_company(company_key)
        if match is None:
            return error("Такой компании нет.", 400)
        company_key = match.id
        company_name = match.name
    elif catalog_ready():
        return error("Такой компании нет.", 400)
    else:
        named = placeholder_company(body.company_name or "")
        if (body.company_name or "").strip() and named is None:
            return error("Такой компании нет.", 400)
        if named is not None:
            company_key, company_name = named
        else:
            company_key = ""
    stored_id = secrets.token_hex(16)
    request.session["profile_id"] = stored_id
    store.save_profile(
        stored_id,
        StoredProfile(
            name=name,
            avatar_id=secrets.randbelow(10),
            company_id=company_key or None,
            company_name=company_name,
            direction_id=option.id,
            direction_name=option.name,
        ),
    )
    if company_key:
        prepare_company(company_key, option.id)
    return profile_view(request, stored_id)


@app.post("/api/profile/history", response_model=DemoProfile)
def save_history(request: Request, body: HistoryIn) -> DemoProfile | JSONResponse:
    stored_id = profile_id(request)
    if stored_id is None:
        return error("Пользователь ещё не создан.", 404)
    title = insight_title(request, body.insight_id)
    if title is None:
        return error("Такой карточки нет.", 404)
    store.record_history(
        stored_id, HistoryItem(insight_id=body.insight_id, title=title, opened_at=datetime.now(UTC))
    )
    return profile_view(request, stored_id)


@app.post("/api/profile/service-rating", response_model=DemoProfile)
def save_service_rating(request: Request, body: ServiceRatingIn) -> DemoProfile | JSONResponse:
    stored_id = profile_id(request)
    if stored_id is None:
        return error("Пользователь ещё не создан.", 404)
    if body.stars is not None and body.stars not in range(1, 6):
        return error("Оценка — от 1 до 5.", 400)
    milestone = service_milestone(len(store.history(stored_id)))
    if milestone is None:
        return error("Оценку ещё рано просить.", 400)
    store.set_service_prompt(stored_id, milestone)
    if body.stars is not None:
        store.add_service_rating(stored_id, body.stars)
    return profile_view(request, stored_id)


@app.get("/api/sources/{source_id}", response_model=SourceDocument)
def source(request: Request, source_id: str) -> SourceDocument | JSONResponse:
    item = get_source(source_id)
    if item is None:
        company_id, role_id = profile_company(request)
        item = source_for(company_id, role_id, source_id)
    if item is None:
        return error("Такой источник не найден.", 404)
    return item


@app.get("/api/insights", response_model=InsightFeed)
def insights(
    request: Request,
    direction_id: str = Query("", alias="directionId"),
    cursor: str = "",
    feed: str = "relevant",
) -> InsightFeed | JSONResponse:
    started = perf_counter()
    request.state.feed_started = started
    mode = feed.strip() or "relevant"
    if mode not in {"relevant", "latest"}:
        return error("Выберите ленту из списка.", 400)
    direction = direction_name(request, direction_id)
    if isinstance(direction, JSONResponse):
        return direction
    company_id, profile_role = profile_company(request)
    role_id = direction_id or profile_role
    notice: str | None = None
    ranking_version = "demo-v1"
    page: tuple[list[Insight], str | None] | None
    if database_url() is not None:
        try:
            personal = (
                chronological_page(cursor.strip(), company_id)
                if mode == "latest"
                else feed_page(company_id, role_id, cursor.strip())
            )
        except InvalidCursorError:
            return error("Страница ленты недоступна. Обновите ленту.", 400)
        except psycopg.Error:
            return error("Лента временно недоступна. Попробуйте ещё раз.", 503)
        ranking_version = personal.ranking_version or (
            "chronological-v1" if mode == "latest" else "unranked"
        )
        page = (list(personal.items), personal.next_cursor)
        if mode == "relevant" and not personal.items and not cursor.strip():
            notice = UNMATCHED_NOTICE
    else:
        page = insight_page(direction, cursor.strip(), newest=mode == "latest")
    if page is None:
        return error("Такой страницы ленты нет.", 400)
    cards, next_cursor = page
    request_id = measure_feed(
        request, company_id, role_id, mode, ranking_version, tuple(cards), cursor, 200, started
    )
    return InsightFeed(
        request_id=str(request_id) if request_id else None,
        cards=tuple(as_card(item) for item in cards),
        next_cursor=next_cursor,
        notice=notice,
    )


@app.post("/api/insights/{insight_id}/feedback", response_model=OkOut)
def insight_feedback(request: Request, insight_id: str, body: FeedbackIn) -> OkOut | JSONResponse:
    if insight_title(request, insight_id) is None:
        return error("Такой карточки нет.", 404)
    store.add_feedback(
        FeedbackRecord(
            insight_id=insight_id,
            user_id=actor_id(request),
            useful=body.useful,
            comment=body.comment.strip(),
        )
    )
    return OkOut()


@app.post("/api/insights/{insight_id}/actions", response_model=OkOut)
def insight_action(request: Request, insight_id: str, body: ActionIn) -> OkOut | JSONResponse:
    if insight_title(request, insight_id) is None:
        return error("Такой карточки нет.", 404)
    if body.action_id not in _ACTION_IDS:
        return error("Такого действия нет.", 400)
    store.add_action(
        ActionRecord(
            insight_id=insight_id,
            user_id=actor_id(request),
            action_id=body.action_id,
            comment=body.comment.strip(),
        )
    )
    return OkOut()


@app.get("/api/insights/marks", response_model=InsightMarks)
def insight_marks(request: Request) -> InsightMarks:
    return marks_for_view(request)


@app.post("/api/insights/{insight_id}/favorite", response_model=OkOut)
def insight_favorite(request: Request, insight_id: str, body: FavoriteIn) -> OkOut | JSONResponse:
    if insight_title(request, insight_id) is None:
        return error("Такой карточки нет.", 404)
    store.add_favorite(
        FavoriteRecord(
            insight_id=mark_aliases(request).get(insight_id, insight_id),
            user_id=mark_owner(request),
            saved=body.saved,
        )
    )
    attribute_action(
        mark_owner(request), body.request_id, insight_id, "save" if body.saved else "unsave"
    )
    return OkOut()


@app.post("/api/insights/{insight_id}/usefulness", response_model=OkOut)
def insight_usefulness(
    request: Request, insight_id: str, body: UsefulnessIn
) -> OkOut | JSONResponse:
    if insight_title(request, insight_id) is None:
        return error("Такой карточки нет.", 404)
    store.add_usefulness(
        UsefulnessRecord(
            insight_id=mark_aliases(request).get(insight_id, insight_id),
            user_id=mark_owner(request),
            useful=body.useful,
        )
    )
    attribute_action(
        mark_owner(request), body.request_id, insight_id, "useful" if body.useful else "not_useful"
    )
    return OkOut()


@app.get("/api/notes", response_model=NotesOut)
def read_notes(request: Request) -> NotesOut | JSONResponse:
    stored_id = profile_key(request)
    if isinstance(stored_id, JSONResponse):
        return stored_id
    return NotesOut(notes=tuple(store.notes(stored_id)))


def personal_note_details(body: PersonalNoteIn) -> PersonalNoteIn | JSONResponse:
    title = " ".join(body.title.split())
    text = body.body.strip()
    if not title:
        return error("Введите название заметки.", 400)
    if len(title) > 120:
        return error("Название заметки слишком длинное. Максимум — 120 знаков.", 400)
    if len(text) > 4000:
        return error("Заметка слишком длинная. Максимум — 4000 знаков.", 400)
    return PersonalNoteIn(title=title, body=text)


@app.post("/api/notes", response_model=PersonalNote)
def create_personal_note(request: Request, body: PersonalNoteIn) -> PersonalNote | JSONResponse:
    stored_id = profile_key(request)
    if isinstance(stored_id, JSONResponse):
        return stored_id
    details = personal_note_details(body)
    if isinstance(details, JSONResponse):
        return details
    return store.create_personal_note(stored_id, secrets.token_hex(16), details.title, details.body)


@app.put("/api/notes/{note_id}", response_model=PersonalNote)
def update_personal_note(
    request: Request, note_id: str, body: PersonalNoteIn
) -> PersonalNote | JSONResponse:
    stored_id = profile_key(request)
    if isinstance(stored_id, JSONResponse):
        return stored_id
    details = personal_note_details(body)
    if isinstance(details, JSONResponse):
        return details
    note = store.update_personal_note(stored_id, note_id, details.title, details.body)
    return note if note is not None else error("Такой заметки нет.", 404)


@app.post("/api/insights/{insight_id}/notes", response_model=InsightNote)
def add_note_fragment(
    request: Request, insight_id: str, body: FragmentIn
) -> InsightNote | JSONResponse:
    stored_id = profile_key(request)
    if isinstance(stored_id, JSONResponse):
        return stored_id
    fragment = " ".join(body.fragment.split())
    if not fragment:
        return error("Фрагмент пустой.", 400)
    if len(fragment) > 2000:
        return error("Фрагмент слишком длинный.", 400)
    title = insight_title(request, insight_id)
    if title is None:
        return error("Такой карточки нет.", 404)
    try:
        return store.add_note_fragment(stored_id, insight_id, title, fragment)
    except ValueError as exc:
        return error(str(exc), 400)


@app.put("/api/insights/{insight_id}/notes", response_model=InsightNote)
def save_note_body(
    request: Request, insight_id: str, body: NoteBodyIn
) -> InsightNote | JSONResponse:
    stored_id = profile_key(request)
    if isinstance(stored_id, JSONResponse):
        return stored_id
    text = body.body.strip()
    if len(text) > 4000:
        return error("Заметка слишком длинная.", 400)
    title = insight_title(request, insight_id)
    if title is None:
        return error("Такой карточки нет.", 404)
    return store.save_note_body(stored_id, insight_id, title, text)


@app.get("/api/groups", response_model=GroupsOut)
def read_groups(request: Request) -> GroupsOut | JSONResponse:
    stored_id = profile_key(request)
    if isinstance(stored_id, JSONResponse):
        return stored_id
    return GroupsOut(groups=tuple(store.groups(stored_id)))


def group_details(body: GroupCreateIn) -> GroupCreateIn | JSONResponse:
    name = " ".join(body.name.split())
    purpose = " ".join(body.purpose.split())
    if not name:
        return error("Введите название группы.", 400)
    if len(name) > 80:
        return error("Название группы слишком длинное.", 400)
    if len(purpose) > 400:
        return error("Описание группы слишком длинное.", 400)
    return GroupCreateIn(name=name, purpose=purpose)


@app.post("/api/groups", response_model=NewsGroup)
def create_group(request: Request, body: GroupCreateIn) -> NewsGroup | JSONResponse:
    stored_id = profile_key(request)
    if isinstance(stored_id, JSONResponse):
        return stored_id
    details = group_details(body)
    if isinstance(details, JSONResponse):
        return details
    return store.create_group(stored_id, secrets.token_hex(8), details.name, details.purpose)


@app.put("/api/groups/{group_id}", response_model=NewsGroup)
def update_group(request: Request, group_id: str, body: GroupCreateIn) -> NewsGroup | JSONResponse:
    stored_id = profile_key(request)
    if isinstance(stored_id, JSONResponse):
        return stored_id
    details = group_details(body)
    if isinstance(details, JSONResponse):
        return details
    group = store.update_group(stored_id, group_id, details.name, details.purpose)
    if group is None:
        return error("Такой группы нет.", 404)
    return group


@app.post("/api/groups/{group_id}/items", response_model=NewsGroup)
def add_group_item(request: Request, group_id: str, body: GroupItemIn) -> NewsGroup | JSONResponse:
    stored_id = profile_key(request)
    if isinstance(stored_id, JSONResponse):
        return stored_id
    title = insight_title(request, body.insight_id)
    if title is None:
        return error("Такой карточки нет.", 404)
    group = store.add_group_item(stored_id, group_id, body.insight_id, title)
    if group is None:
        return error("Такой группы нет.", 404)
    return group


@app.delete("/api/groups/{group_id}/items/{insight_id}", response_model=NewsGroup)
def delete_group_item(request: Request, group_id: str, insight_id: str) -> NewsGroup | JSONResponse:
    stored_id = profile_key(request)
    if isinstance(stored_id, JSONResponse):
        return stored_id
    group = store.remove_group_item(stored_id, group_id, insight_id)
    if group is None:
        return error("Такой группы нет.", 404)
    return group


@app.post("/api/groups/{group_id}/meeting", response_model=MeetingOut)
def group_meeting(request: Request, group_id: str, body: MeetingIn) -> MeetingOut | JSONResponse:
    """Контракт сбора для совещания. Сводку агентом не строим: ответ — заглушка."""
    stored_id = profile_key(request)
    if isinstance(stored_id, JSONResponse):
        return stored_id
    if store.get_group(stored_id, group_id) is None:
        return error("Такой группы нет.", 404)
    _ = body.news
    return MeetingOut(reply=MEETING_STUB)


@app.post("/api/insights/{insight_id}/explain", response_model=FragmentOut)
def insight_explain(
    request: Request, insight_id: str, body: FragmentIn
) -> FragmentOut | JSONResponse:
    fragment = " ".join(body.fragment.split())
    if not fragment:
        return error("Фрагмент пустой.", 400)
    if len(fragment) > 400:
        return error("Фрагмент слишком длинный.", 400)
    _company_id, role_id = profile_company(request)
    option = find_option(DIRECTIONS, role_id)
    direction = option.name if option else "Финансы"
    item = known_insight(request, insight_id, direction, role_id)
    if item is None:
        return error("Такой карточки нет.", 404)
    blocks = tuple(
        dict.fromkeys(
            section.body
            for section in item.sections
            if section.body and fragment in normalize_selection(section.body)
        )
    )
    if len(blocks) != 1:
        return error("Выделение должно однозначно относиться к одному блоку разбора.", 400)
    if len(blocks[0]) > 12000:
        return error("Блок слишком длинный для уточнения.", 400)
    selection = ExplanationRequest(fragment=fragment, block_text=blocks[0])
    try:
        return FragmentOut(explanation=explain_selection(selection))
    except ExplanationUnavailableError as exc:
        return error(str(exc), 503)


@app.get("/api/insights/{insight_id}/share", response_model=InsightShare)
def insight_share(request: Request, insight_id: str) -> InsightShare | JSONResponse:
    profile = require_profile(request)
    if isinstance(profile, JSONResponse):
        return profile
    if known_insight(request, insight_id, profile.direction_name, profile.direction_id) is None:
        return error("Такой карточки нет.", 404)
    source_id = insight_id
    if get_insight(insight_id, profile.direction_name) is None:
        for item in published_insights(profile.company_id, profile.direction_id):
            if insight_id in (item.insight.id, item.event_id, item.news_source_id):
                source_id = item.news_source_id or ""
                break
        if not source_id.startswith(("news:", "pdf:")) or catalog_item(source_id) is None:
            return error("Исходная новость для общей ссылки недоступна.", 409)
    return InsightShare(path=f"/insights/{quote(source_id, safe='')}?shared=1")


@app.get("/api/insights/{insight_id}", response_model=Insight)
def insight(
    request: Request,
    insight_id: str,
    direction_id: str = Query("", alias="directionId"),
    shared: bool = False,
) -> Insight | JSONResponse:
    if shared:
        profile = require_profile(request)
        if isinstance(profile, JSONResponse):
            return profile
        direction_id = profile.direction_id
    direction = direction_name(request, direction_id)
    if isinstance(direction, JSONResponse):
        return direction
    item = known_insight(request, insight_id, direction, direction_id)
    if item is None:
        return error("Такой карточки нет.", 404)
    company_id, profile_role = profile_company(request)
    role_id = direction_id or profile_role
    status = analysis_status(company_id, role_id, insight_id, direction)
    if shared and status == "preview" and insight_id.startswith(("news:", "pdf:")):
        status = saved_semantic_outcome(company_id, insight_id, role_id) or "pending"
    headers = {"X-Analysis": status}
    return JSONResponse(item.model_dump(mode="json", by_alias=True), headers=headers)


@app.get("/api/insights/{insight_id}/live", response_model=None)
async def insight_live(
    request: Request,
    insight_id: str,
    direction_id: str = Query("", alias="directionId"),
    shared: bool = False,
    manual: bool = False,
) -> StreamingResponse | JSONResponse:
    if shared:
        profile = require_profile(request)
        if isinstance(profile, JSONResponse):
            return profile
        direction_id = profile.direction_id
        if (
            not insight_id.startswith(("news:", "pdf:"))
            and get_insight(insight_id, profile.direction_name) is None
        ):
            return error("Такой карточки нет.", 404)
    direction = direction_name(request, direction_id)
    if isinstance(direction, JSONResponse):
        return direction
    company_id, profile_role = profile_company(request)
    role_id = direction_id or profile_role

    if manual:
        if not company_id or not profile_role:
            return error("Создайте профиль и выберите компанию для разбора.", 401)
        if role_id != profile_role:
            return error("Направление разбора не совпадает с профилем.", 403)
        if (
            not insight_id.startswith(("news:", "pdf:"))
            or catalog_item(insight_id, company_id) is None
        ):
            return error("Такой публичной статьи нет.", 404)

    async def events() -> AsyncIterator[bytes]:
        if manual:
            stream = iter_card_review(company_id, role_id, insight_id, direction, manual=True)
        elif shared:
            stream = iter_card_review(company_id, role_id, insight_id, direction, shared=True)
        else:
            stream = iter_card_review(company_id, role_id, insight_id, direction)
        async for payload in stream:
            if payload is None:
                yield b": ping\n\n"
            else:
                yield f"data: {json.dumps(payload, ensure_ascii=False)}\n\n".encode()

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def chat_access(request: Request, insight_id: str) -> ChatAccess | JSONResponse:
    stored_id = profile_key(request)
    if isinstance(stored_id, JSONResponse):
        return stored_id
    profile = store.get_profile(stored_id)
    if profile is None:
        return error("Пользователь ещё не создан.", 404)
    item = known_insight(request, insight_id, profile.direction_name, profile.direction_id)
    if item is None:
        return error("Такой карточки нет.", 404)
    subject = insight_id
    if profile.company_id:
        for published in published_insights(profile.company_id, profile.direction_id):
            if insight_id in (published.insight.id, published.event_id, published.news_source_id):
                subject = published.news_source_id or published.event_id
                break
    return ChatAccess(
        scope=ChatScope(
            profile_id=stored_id, direction_id=profile.direction_id, insight_id=subject
        ),
        insight=item,
        company_id=profile.company_id,
        analysis_ready=analysis_status(
            profile.company_id, profile.direction_id, insight_id, profile.direction_name
        )
        == "ready",
    )


@app.get("/api/insights/{insight_id}/chat", response_model=ChatHistory)
def insight_chat(request: Request, insight_id: str) -> ChatHistory | JSONResponse:
    access = chat_access(request, insight_id)
    if isinstance(access, JSONResponse):
        return access
    enabled = chat_enabled()
    try:
        return ChatHistory(
            turns=tuple(public_chat_turn(turn) for turn in chat_store.history(access.scope)),
            enabled=enabled,
            notice=None if enabled else "Чат агента сейчас недоступен.",
            context_id=access.review_id,
        )
    except (psycopg.Error, ValueError):
        return error("История чата временно недоступна.", 503)


@app.post("/api/insights/{insight_id}/chat/messages", response_model=None)
async def insight_chat_message(
    request: Request, insight_id: str, body: ChatSendIn
) -> StreamingResponse | JSONResponse:
    access = await asyncio.to_thread(chat_access, request, insight_id)
    if isinstance(access, JSONResponse):
        return access
    return await chat_message_response(access, body)


async def chat_message_response(
    access: ChatAccess, body: ChatSendIn
) -> StreamingResponse | JSONResponse:
    if not body.message.strip() or not body.client_message_id.strip():
        return error("Введите вопрос.", 400)
    if not chat_enabled():
        return error("Чат агента сейчас недоступен.", 503)
    authorized = access

    def read_chat_source(source_id: str) -> SourceDocument | None:
        return get_source(source_id) or source_for(
            authorized.company_id, authorized.scope.direction_id, source_id
        )

    try:
        prepared = await asyncio.to_thread(prepare_chat, access, body, read_chat_source)
        now = datetime.now(UTC)
        turn = ChatTurn(
            id=secrets.token_hex(16),
            client_message_id=body.client_message_id,
            message=body.message.strip(),
            fragment=body.fragment,
            section_id=body.section_id,
            created_at=now,
            updated_at=now,
            review_id=access.review_id,
            brief=body.brief,
        )
        reservation = await asyncio.to_thread(chat_store.reserve, access.scope, turn, body.retry)
    except ChatConflictError as exc:
        return error(str(exc), 409)
    except ValueError as exc:
        return error(str(exc), 400)
    except psycopg.Error:
        return error("Не удалось сохранить вопрос. Попробуйте позже.", 503)

    async def events() -> AsyncIterator[bytes]:
        async for event in chat_events(authorized, reservation.turn, prepared, reservation.fresh):
            if event is None:
                yield b": ping\n\n"
            else:
                if event.turn is not None:
                    event = event.model_copy(update={"turn": public_chat_turn(event.turn)})
                yield f"data: {event.model_dump_json(by_alias=True)}\n\n".encode()

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.post(
    "/api/insights/{insight_id}/chat/messages/{client_message_id}/stop", response_model=ChatTurn
)
async def insight_chat_stop(
    request: Request, insight_id: str, client_message_id: str
) -> ChatTurn | JSONResponse:
    access = await asyncio.to_thread(chat_access, request, insight_id)
    if isinstance(access, JSONResponse):
        return access
    try:
        turn = await stop_chat(access.scope, client_message_id)
    except psycopg.Error:
        return error("Не удалось остановить ответ. Попробуйте ещё раз.", 503)
    return public_chat_turn(turn) if turn is not None else error("Такого сообщения нет.", 404)


def group_chat_access(request: Request, group_id: str) -> ChatAccess | JSONResponse:
    stored_id = profile_key(request)
    if isinstance(stored_id, JSONResponse):
        return stored_id
    profile = store.get_profile(stored_id)
    group = store.get_group(stored_id, group_id)
    if profile is None or group is None:
        return error("Такой группы нет.", 404)
    notes = [note for note in store.notes(stored_id) if isinstance(note, InsightNote)]
    entries = []
    for item in group.items:
        insight = known_insight(
            request, item.insight_id, profile.direction_name, profile.direction_id
        )
        note = next(
            (
                note
                for note in notes
                if note.insight_id == item.insight_id
                or " ".join(note.title.casefold().split())
                == " ".join(item.title.casefold().split())
            ),
            None,
        )
        entries.append(
            GroupChatEntry(
                insight_id=item.insight_id,
                title=item.title,
                insight=insight,
                note=note.body if note else "",
                analysis_ready=insight is not None
                and analysis_status(
                    profile.company_id,
                    profile.direction_id,
                    item.insight_id,
                    profile.direction_name,
                )
                == "ready",
            )
        )
    revision = hashlib.sha256(
        json.dumps(
            {
                "group": group.model_dump(mode="json"),
                "entries": [entry.model_dump(mode="json") for entry in entries],
            },
            sort_keys=True,
            ensure_ascii=False,
        ).encode()
    ).hexdigest()
    return ChatAccess(
        scope=ChatScope(
            profile_id=stored_id, direction_id=profile.direction_id, insight_id="group:" + group_id
        ),
        company_id=profile.company_id,
        analysis_ready=False,
        group=group,
        entries=tuple(entries),
        context_id="group:" + revision,
    )


@app.get("/api/groups/{group_id}/chat", response_model=ChatHistory)
def group_chat(request: Request, group_id: str) -> ChatHistory | JSONResponse:
    access = group_chat_access(request, group_id)
    if isinstance(access, JSONResponse):
        return access
    has_texts = any(entry.insight is not None for entry in access.entries)
    enabled = chat_enabled() and has_texts
    notice = (
        None
        if enabled
        else (
            "Чат агента сейчас недоступен."
            if has_texts
            else "Добавьте доступные новости в группу для анализа."
        )
    )
    try:
        return ChatHistory(
            turns=tuple(public_chat_turn(turn) for turn in chat_store.history(access.scope)),
            enabled=enabled,
            notice=notice,
            context_id=access.review_id,
        )
    except (psycopg.Error, ValueError):
        return error("История чата временно недоступна.", 503)


@app.post("/api/groups/{group_id}/chat/messages", response_model=None)
async def group_chat_message(
    request: Request, group_id: str, body: ChatSendIn
) -> StreamingResponse | JSONResponse:
    access = await asyncio.to_thread(group_chat_access, request, group_id)
    if isinstance(access, JSONResponse):
        return access
    return await chat_message_response(access, body)


@app.post("/api/groups/{group_id}/chat/messages/{client_message_id}/stop", response_model=ChatTurn)
async def group_chat_stop(
    request: Request, group_id: str, client_message_id: str
) -> ChatTurn | JSONResponse:
    access = await asyncio.to_thread(group_chat_access, request, group_id)
    if isinstance(access, JSONResponse):
        return access
    try:
        turn = await stop_chat(access.scope, client_message_id)
    except psycopg.Error:
        return error("Не удалось остановить ответ. Попробуйте ещё раз.", 503)
    return public_chat_turn(turn) if turn is not None else error("Такого сообщения нет.", 404)


def measure_feed(
    request: Request,
    company_id: str | None,
    role: str,
    feed: str,
    ranking_version: str,
    cards: tuple[Insight, ...],
    cursor: str,
    status: int,
    started: float,
) -> UUID | None:
    try:
        offset = int(cursor.rsplit(".", 1)[1]) if cursor else 0
    except (IndexError, ValueError):
        offset = 0
    try:
        owner = profile_id(request)
        if owner is None:
            return None
        result = telemetry_store().issue(
            FeedRequest(
                owner=owner,
                company_id=company_id,
                role=role,
                feed=feed,
                ranking_version=ranking_version,
                created_at=datetime.now(UTC),
                elapsed_ms=(perf_counter() - started) * 1000,
                status=status,
                first_page=not bool(cursor),
                cards=tuple(
                    ExposureCard(card_id=c.id, source_id=c.source_id or c.id, position=offset + i)
                    for i, c in enumerate(cards, 1)
                ),
            )
        )
        request.state.feed_measured = True
        return result
    except (psycopg.Error, ValueError) as failure:
        logging.getLogger(__name__).warning(
            "feed_measurement_unavailable error=%s", type(failure).__name__
        )
        return None


@app.middleware("http")
async def measure_failed_feed(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    response = await call_next(request)
    if request.url.path == "/api/insights" and response.status_code >= 400:
        try:
            company_id, role = profile_company(request)
            measure_feed(
                request,
                company_id,
                role,
                "invalid" if response.status_code < 500 else "unavailable",
                "unavailable",
                (),
                request.query_params.get("cursor", ""),
                response.status_code,
                getattr(request.state, "feed_started", perf_counter()),
            )
        except psycopg.Error:
            logging.getLogger(__name__).warning("failed_feed_measurement_unavailable")
    return response


@app.post("/api/insights/events", response_model=OkOut)
def feed_view_events(request: Request, body: ViewBatchIn) -> OkOut | JSONResponse:
    owner = profile_id(request)
    if owner is None:
        return error("Нужно создать профиль.", 401)
    try:
        telemetry_store().accept(owner, body.events, datetime.now(UTC))
    except ValueError:
        return error("Контекст показа недоступен.", 400)
    except psycopg.Error:
        return error("Статистика временно недоступна.", 503)
    return OkOut()
