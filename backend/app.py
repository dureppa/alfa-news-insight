"""JSON API демонстрационной зоны.

Клиент на React запрашивает готовые карточки. Поиск, база и агент
подключаются здесь, без изменения страниц.
"""

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.middleware.sessions import SessionMiddleware

from backend.accounts import authenticate, get_user, register
from backend.stubs import directions, get_insight, list_insights, teams

app = FastAPI(title="Alfa News Insight")
app.add_middleware(SessionMiddleware, secret_key="dev-only-alfa-news-insight", same_site="lax")


class LoginIn(BaseModel):
    email: str = ""
    password: str = ""


class RegisterIn(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    name: str = ""
    email: str = ""
    password: str = ""
    team_id: str = Field("", alias="teamId")
    direction_id: str = Field("", alias="directionId")


def current_user(request: Request):
    user_id = request.session.get("user_id")
    if not user_id:
        return None
    user = get_user(user_id)
    if user is None:
        request.session.clear()
    return user


def user_payload(user) -> dict:
    return {
        "id": user.id,
        "name": user.name,
        "email": user.email,
        "teamId": user.team_id,
        "teamName": user.team_name,
        "directionId": user.direction_id,
        "directionName": user.direction_name,
    }


def evidence_payload(evidence) -> dict | None:
    if evidence is None:
        return None
    return {
        "label": evidence.label,
        "publishedAt": evidence.published_at,
        "page": evidence.page,
        "url": evidence.url,
    }


def insight_payload(item, *, brief: bool) -> dict:
    payload = {
        "id": item.id,
        "fields": [{"id": field.id, "value": field.value} for field in item.fields],
    }
    if brief:
        return payload
    payload["sections"] = [
        {
            "id": section.id,
            "body": section.body,
            "evidence": evidence_payload(section.evidence),
        }
        for section in item.sections
    ]
    payload["followups"] = [
        {
            "question": followup.question,
            "answer": followup.answer,
            "evidence": evidence_payload(followup.evidence),
        }
        for followup in item.followups
    ]
    return payload


class FeedbackIn(BaseModel):
    useful: bool
    comment: str = ""


_feedback: list[dict] = []


def clear_feedback() -> None:
    _feedback.clear()


def feedback_items() -> list[dict]:
    return list(_feedback)


def error(message: str, status_code: int) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status_code)


@app.get("/api/options")
def options():
    return {
        "teams": [{"id": item.id, "name": item.name} for item in teams()],
        "directions": [{"id": item.id, "name": item.name} for item in directions()],
    }


@app.get("/api/me")
def me(request: Request):
    user = current_user(request)
    if user is None:
        return error("Нужно войти.", 401)
    return user_payload(user)


@app.post("/api/login")
def login(request: Request, body: LoginIn):
    user, message = authenticate(body.email, body.password)
    if message or user is None:
        return error(message or "Неверная почта или пароль.", 400)
    request.session["user_id"] = user.id
    return user_payload(user)


@app.post("/api/register")
def signup(request: Request, body: RegisterIn):
    user, message = register(body.name, body.email, body.password, body.team_id, body.direction_id)
    if message or user is None:
        return error(message or "Не удалось создать аккаунт.", 400)
    request.session["user_id"] = user.id
    return user_payload(user)


@app.post("/api/logout")
def logout(request: Request):
    request.session.clear()
    return {"ok": True}


@app.get("/api/insights")
def insights(request: Request):
    user = current_user(request)
    if user is None:
        return error("Нужно войти.", 401)
    items = list_insights(user.team_name, user.direction_name)
    return [insight_payload(item, brief=True) for item in items]


@app.post("/api/insights/{insight_id}/feedback")
def insight_feedback(request: Request, insight_id: str, body: FeedbackIn):
    user = current_user(request)
    if user is None:
        return error("Нужно войти.", 401)
    if get_insight(insight_id, user.team_name, user.direction_name) is None:
        return error("Такой карточки нет.", 404)
    _feedback.append(
        {
            "insightId": insight_id,
            "userId": user.id,
            "useful": body.useful,
            "comment": body.comment.strip(),
        }
    )
    return {"ok": True}


@app.get("/api/insights/{insight_id}")
def insight(request: Request, insight_id: str):
    user = current_user(request)
    if user is None:
        return error("Нужно войти.", 401)
    item = get_insight(insight_id, user.team_name, user.direction_name)
    if item is None:
        return error("Такой карточки нет.", 404)
    return insight_payload(item, brief=False)
