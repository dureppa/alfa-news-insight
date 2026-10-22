"""JSON API демонстрационной зоны.

Клиент на React запрашивает готовые карточки. Поиск, база и агент
подключаются здесь, без изменения страниц.
"""

import secrets

from fastapi import FastAPI, Query, Request
from fastapi.responses import JSONResponse
from pydantic import Field
from starlette.middleware.sessions import SessionMiddleware

from backend.accounts import authenticate, get_user, register, update_profile
from backend.models import (
    ActionRecord,
    ApiModel,
    CompanySearchOut,
    DemoProfile,
    FavoriteRecord,
    FeedbackRecord,
    FragmentIn,
    FragmentOut,
    HistoryItem,
    Insight,
    InsightCard,
    InsightFeed,
    InsightMarks,
    OkOut,
    OptionsOut,
    SourceDocument,
    UsefulnessMark,
    UsefulnessRecord,
    User,
)
from backend.stubs import (
    DIRECTIONS,
    directions,
    explain_fragment,
    find_option,
    get_insight,
    get_source,
    insight_page,
    placeholder_company,
    search_companies,
)

app = FastAPI(title="Alfa News Insight")
app.add_middleware(SessionMiddleware, secret_key="dev-only-alfa-news-insight", same_site="lax")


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
    saved: bool


class UsefulnessIn(ApiModel):
    useful: bool


class DemoProfileIn(ApiModel):
    name: str = ""
    direction_id: str = Field("", alias="directionId")
    company_id: str | None = Field(default=None, alias="companyId")
    company_name: str | None = Field(default=None, alias="companyName")


class HistoryIn(ApiModel):
    insight_id: str = Field(alias="insightId")


class StoredProfile(ApiModel):
    name: str
    company_id: str | None = None
    company_name: str | None = None
    direction_id: str
    direction_name: str
    service_prompt_at: int = 0


class ServiceRatingIn(ApiModel):
    stars: int | None = None


_ACTION_IDS = frozenset({"contact-manager", "leave-request", "request-callback"})

_feedback: list[FeedbackRecord] = []
_actions: list[ActionRecord] = []
_favorites: list[FavoriteRecord] = []
_usefulness: list[UsefulnessRecord] = []
_profiles: dict[str, StoredProfile] = {}
_history: dict[str, list[HistoryItem]] = {}
_service_ratings: list[tuple[str, int]] = []


def service_milestone(viewed: int) -> int | None:
    reached: int | None = None
    for step in (5, 10, 20, 30):
        if viewed >= step:
            reached = step
    if viewed >= 40:
        reached = (viewed // 10) * 10
    return reached


def clear_feedback() -> None:
    _feedback.clear()


def feedback_items() -> list[FeedbackRecord]:
    return list(_feedback)


def clear_actions() -> None:
    _actions.clear()


def action_items() -> list[ActionRecord]:
    return list(_actions)


def clear_marks() -> None:
    _favorites.clear()
    _usefulness.clear()


def favorite_items() -> list[FavoriteRecord]:
    return list(_favorites)


def usefulness_items() -> list[UsefulnessRecord]:
    return list(_usefulness)


def mark_owner(request: Request) -> str:
    stored = profile_id(request)
    if stored is not None:
        return stored
    return actor_id(request)


def current_marks(owner: str | None = None) -> InsightMarks:
    saved: dict[str, bool] = {}
    for item in _favorites:
        if owner is not None and item.user_id != owner:
            continue
        saved[item.insight_id] = item.saved
    useful: dict[str, bool] = {}
    for mark in _usefulness:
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
    _profiles.clear()
    _history.clear()
    _service_ratings.clear()


def profile_items() -> list[StoredProfile]:
    return list(_profiles.values())


def insight_title(insight_id: str) -> str | None:
    item = get_insight(insight_id, "Финансы")
    if item is None:
        return None
    for field in item.fields:
        if field.id == "title":
            return field.value
    return ""


def favorite_visits(owner: str) -> tuple[HistoryItem, ...]:
    visits: list[HistoryItem] = []
    for insight_id in current_marks(owner).favorites:
        title = insight_title(insight_id)
        visits.append(HistoryItem(insight_id=insight_id, title=title or ""))
    return tuple(visits)


def profile_id(request: Request) -> str | None:
    raw_id = request.session.get("profile_id")
    if not isinstance(raw_id, str) or raw_id not in _profiles:
        return None
    return raw_id


def profile_view(stored_id: str) -> DemoProfile:
    stored = _profiles[stored_id]
    return DemoProfile(
        id=stored_id,
        name=stored.name,
        company_id=stored.company_id,
        company_name=stored.company_name,
        direction_id=stored.direction_id,
        direction_name=stored.direction_name,
        history=tuple(_history.get(stored_id, ())),
        favorites=favorite_visits(stored_id),
        service_prompt_at=stored.service_prompt_at,
    )


def as_card(item: Insight) -> InsightCard:
    return InsightCard(id=item.id, fields=item.fields)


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
    return search_companies(q.strip())


@app.get("/api/profile", response_model=DemoProfile)
def read_profile(request: Request) -> DemoProfile | JSONResponse:
    stored_id = profile_id(request)
    if stored_id is None:
        return error("Пользователь ещё не создан.", 404)
    return profile_view(stored_id)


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
        catalog = search_companies("")
        match = next((item for item in catalog.companies if item.id == company_key), None)
        if not catalog.ready or match is None:
            return error("Такой компании нет.", 400)
        company_key = match.id
        company_name = match.name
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
    _profiles[stored_id] = StoredProfile(
        name=name,
        company_id=company_key or None,
        company_name=company_name,
        direction_id=option.id,
        direction_name=option.name,
    )
    _history[stored_id] = []
    return profile_view(stored_id)


@app.post("/api/profile/history", response_model=DemoProfile)
def save_history(request: Request, body: HistoryIn) -> DemoProfile | JSONResponse:
    stored_id = profile_id(request)
    if stored_id is None:
        return error("Пользователь ещё не создан.", 404)
    title = insight_title(body.insight_id)
    if title is None:
        return error("Такой карточки нет.", 404)
    visits = [item for item in _history.get(stored_id, []) if item.insight_id != body.insight_id]
    visits.insert(0, HistoryItem(insight_id=body.insight_id, title=title))
    _history[stored_id] = visits
    return profile_view(stored_id)


@app.post("/api/profile/service-rating", response_model=DemoProfile)
def save_service_rating(request: Request, body: ServiceRatingIn) -> DemoProfile | JSONResponse:
    stored_id = profile_id(request)
    if stored_id is None:
        return error("Пользователь ещё не создан.", 404)
    if body.stars is not None and body.stars not in range(1, 6):
        return error("Оценка — от 1 до 5.", 400)
    milestone = service_milestone(len(_history.get(stored_id, ())))
    if milestone is None:
        return error("Оценку ещё рано просить.", 400)
    _profiles[stored_id] = _profiles[stored_id].model_copy(update={"service_prompt_at": milestone})
    if body.stars is not None:
        _service_ratings.append((stored_id, body.stars))
    return profile_view(stored_id)


@app.get("/api/sources/{source_id}", response_model=SourceDocument)
def source(source_id: str) -> SourceDocument | JSONResponse:
    item = get_source(source_id)
    if item is None:
        return error("Такой источник не найден.", 404)
    return item


@app.get("/api/insights", response_model=InsightFeed)
def insights(
    request: Request,
    direction_id: str = Query("", alias="directionId"),
    cursor: str = "",
) -> InsightFeed | JSONResponse:
    direction = direction_name(request, direction_id)
    if isinstance(direction, JSONResponse):
        return direction
    page = insight_page(direction, cursor.strip())
    if page is None:
        return error("Такой страницы ленты нет.", 400)
    cards, next_cursor = page
    return InsightFeed(
        cards=tuple(as_card(item) for item in cards),
        next_cursor=next_cursor,
    )


@app.post("/api/insights/{insight_id}/feedback", response_model=OkOut)
def insight_feedback(request: Request, insight_id: str, body: FeedbackIn) -> OkOut | JSONResponse:
    if get_insight(insight_id, "Финансы") is None:
        return error("Такой карточки нет.", 404)
    _feedback.append(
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
    if get_insight(insight_id, "Финансы") is None:
        return error("Такой карточки нет.", 404)
    if body.action_id not in _ACTION_IDS:
        return error("Такого действия нет.", 400)
    _actions.append(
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
    return current_marks(mark_owner(request))


@app.post("/api/insights/{insight_id}/favorite", response_model=OkOut)
def insight_favorite(request: Request, insight_id: str, body: FavoriteIn) -> OkOut | JSONResponse:
    if get_insight(insight_id, "Финансы") is None:
        return error("Такой карточки нет.", 404)
    _favorites.append(
        FavoriteRecord(insight_id=insight_id, user_id=mark_owner(request), saved=body.saved)
    )
    return OkOut()


@app.post("/api/insights/{insight_id}/usefulness", response_model=OkOut)
def insight_usefulness(
    request: Request, insight_id: str, body: UsefulnessIn
) -> OkOut | JSONResponse:
    if get_insight(insight_id, "Финансы") is None:
        return error("Такой карточки нет.", 404)
    _usefulness.append(
        UsefulnessRecord(insight_id=insight_id, user_id=mark_owner(request), useful=body.useful)
    )
    return OkOut()


@app.post("/api/insights/{insight_id}/explain", response_model=FragmentOut)
def insight_explain(insight_id: str, body: FragmentIn) -> FragmentOut | JSONResponse:
    fragment = " ".join(body.fragment.split())
    if not fragment:
        return error("Фрагмент пустой.", 400)
    if len(fragment) > 400:
        return error("Фрагмент слишком длинный.", 400)
    if get_insight(insight_id, "Финансы") is None:
        return error("Такой карточки нет.", 404)
    return FragmentOut(explanation=explain_fragment(fragment))


@app.get("/api/insights/{insight_id}", response_model=Insight)
def insight(
    request: Request,
    insight_id: str,
    direction_id: str = Query("", alias="directionId"),
) -> Insight | JSONResponse:
    direction = direction_name(request, direction_id)
    if isinstance(direction, JSONResponse):
        return direction
    item = get_insight(insight_id, direction)
    if item is None:
        return error("Такой карточки нет.", 404)
    return item
