"""JSON API демонстрационной зоны.

Клиент на React запрашивает готовые карточки. Поиск, база и агент
подключаются здесь, без изменения страниц.
"""

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import Field
from starlette.middleware.sessions import SessionMiddleware

from backend.accounts import authenticate, get_user, register, update_profile
from backend.models import (
    ActionRecord,
    ApiModel,
    FeedbackRecord,
    Insight,
    InsightCard,
    OkOut,
    OptionsOut,
    User,
)
from backend.stubs import directions, get_insight, list_insights, teams

app = FastAPI(title="Alfa News Insight")
app.add_middleware(SessionMiddleware, secret_key="dev-only-alfa-news-insight", same_site="lax")


class LoginIn(ApiModel):
    email: str = ""
    password: str = ""


class RegisterIn(ApiModel):
    name: str = ""
    email: str = ""
    password: str = ""
    team_id: str = Field("", alias="teamId")
    direction_id: str = Field("", alias="directionId")


class FeedbackIn(ApiModel):
    useful: bool
    comment: str = ""


class ProfileIn(ApiModel):
    team_id: str = Field(alias="teamId")
    direction_id: str = Field(alias="directionId")


class ActionIn(ApiModel):
    action_id: str = Field(alias="actionId")
    comment: str = ""


_ACTION_IDS = frozenset({"contact-manager", "leave-request", "request-callback"})

_feedback: list[FeedbackRecord] = []
_actions: list[ActionRecord] = []


def clear_feedback() -> None:
    _feedback.clear()


def feedback_items() -> list[FeedbackRecord]:
    return list(_feedback)


def clear_actions() -> None:
    _actions.clear()


def action_items() -> list[ActionRecord]:
    return list(_actions)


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


def as_card(item: Insight) -> InsightCard:
    return InsightCard(id=item.id, fields=item.fields)


@app.get("/api/options")
def options() -> OptionsOut:
    return OptionsOut(teams=teams(), directions=directions())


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
    updated, message = update_profile(user.id, body.team_id, body.direction_id)
    if message or updated is None:
        return error(message or "Выберите команду и направление из списка.", 400)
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
    user, message = register(body.name, body.email, body.password, body.team_id, body.direction_id)
    if message or user is None:
        return error(message or "Не удалось создать аккаунт.", 400)
    request.session["user_id"] = user.id
    return user


@app.post("/api/logout")
def logout(request: Request) -> OkOut:
    request.session.clear()
    return OkOut()


@app.get("/api/insights", response_model=list[InsightCard])
def insights(request: Request) -> list[InsightCard] | JSONResponse:
    user = current_user(request)
    if user is None:
        return error("Нужно войти.", 401)
    items = list_insights(user.team_name, user.direction_name)
    return [as_card(item) for item in items]


@app.post("/api/insights/{insight_id}/feedback", response_model=OkOut)
def insight_feedback(request: Request, insight_id: str, body: FeedbackIn) -> OkOut | JSONResponse:
    user = current_user(request)
    if user is None:
        return error("Нужно войти.", 401)
    if get_insight(insight_id, user.team_name, user.direction_name) is None:
        return error("Такой карточки нет.", 404)
    _feedback.append(
        FeedbackRecord(
            insight_id=insight_id,
            user_id=user.id,
            useful=body.useful,
            comment=body.comment.strip(),
        )
    )
    return OkOut()


@app.post("/api/insights/{insight_id}/actions", response_model=OkOut)
def insight_action(request: Request, insight_id: str, body: ActionIn) -> OkOut | JSONResponse:
    user = current_user(request)
    if user is None:
        return error("Нужно войти.", 401)
    if get_insight(insight_id, user.team_name, user.direction_name) is None:
        return error("Такой карточки нет.", 404)
    if body.action_id not in _ACTION_IDS:
        return error("Такого действия нет.", 400)
    _actions.append(
        ActionRecord(
            insight_id=insight_id,
            user_id=user.id,
            action_id=body.action_id,
            comment=body.comment.strip(),
        )
    )
    return OkOut()


@app.get("/api/insights/{insight_id}", response_model=Insight)
def insight(request: Request, insight_id: str) -> Insight | JSONResponse:
    user = current_user(request)
    if user is None:
        return error("Нужно войти.", 401)
    item = get_insight(insight_id, user.team_name, user.direction_name)
    if item is None:
        return error("Такой карточки нет.", 404)
    return item
