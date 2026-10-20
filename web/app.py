from pathlib import Path

from fastapi import FastAPI, Form, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from web.accounts import authenticate, get_user, register
from web.stubs import IMPACT_LABELS, directions, get_insight, list_insights, teams

BASE_DIR = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
templates.env.globals["impact_labels"] = IMPACT_LABELS

app = FastAPI(title="Alfa News Insight")
app.add_middleware(SessionMiddleware, secret_key="dev-only-alfa-news-insight", same_site="lax")
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")


def current_user(request: Request):
    user_id = request.session.get("user_id")
    if not user_id:
        return None
    user = get_user(user_id)
    if user is None:
        request.session.clear()
    return user


def render(request: Request, name: str, status_code: int = 200, **context):
    context.setdefault("user", current_user(request))
    return templates.TemplateResponse(
        request=request,
        name=name,
        context=context,
        status_code=status_code,
    )


def require_user(request: Request):
    user = current_user(request)
    if user is None:
        return None
    return user


@app.get("/")
def root(request: Request):
    if current_user(request) is None:
        return RedirectResponse("/login", status_code=303)
    return RedirectResponse("/home", status_code=303)


@app.get("/login")
def login_page(request: Request):
    if current_user(request) is not None:
        return RedirectResponse("/home", status_code=303)
    return render(request, "auth.html", mode="login", error=None, form={})


@app.post("/login")
def login_submit(request: Request, email: str = Form(""), password: str = Form("")):
    user, error = authenticate(email, password)
    if error:
        return render(request, "auth.html", status_code=400, mode="login", error=error, form={"email": email})
    request.session["user_id"] = user.id
    return RedirectResponse("/home", status_code=303)


@app.get("/register")
def register_page(request: Request):
    if current_user(request) is not None:
        return RedirectResponse("/home", status_code=303)
    return render(
        request,
        "auth.html",
        mode="register",
        error=None,
        form={},
        team_options=teams(),
        direction_options=directions(),
    )


@app.post("/register")
def register_submit(
    request: Request,
    name: str = Form(""),
    email: str = Form(""),
    password: str = Form(""),
    team_id: str = Form(""),
    direction_id: str = Form(""),
):
    user, error = register(name, email, password, team_id, direction_id)
    form = {"name": name, "email": email, "team_id": team_id, "direction_id": direction_id}
    if error:
        return render(
            request,
            "auth.html",
            status_code=400,
            mode="register",
            error=error,
            form=form,
            team_options=teams(),
            direction_options=directions(),
        )
    request.session["user_id"] = user.id
    return RedirectResponse("/home", status_code=303)


@app.post("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/login", status_code=303)


@app.get("/home")
def home(request: Request):
    user = require_user(request)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    insights = list_insights(user.team_name, user.direction_name)
    return render(request, "home.html", insights=insights)


@app.get("/insights/{insight_id}")
def insight_page(request: Request, insight_id: str):
    user = require_user(request)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    insight = get_insight(insight_id, user.team_name, user.direction_name)
    if insight is None:
        return render(request, "missing.html", status_code=404)
    return render(request, "insight.html", insight=insight)
