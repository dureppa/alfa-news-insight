import pytest
from fastapi import FastAPI, Request
from fastapi.responses import PlainTextResponse
from fastapi.testclient import TestClient

from backend.sessions import SessionSettings, install_sessions


def session_app(secret: str = "", https_only: bool = False) -> FastAPI:
    app = FastAPI()
    settings = SessionSettings.from_env(
        {"APP_SESSION_SECRET": secret, "APP_SESSION_HTTPS_ONLY": str(https_only)}
    )
    install_sessions(app, settings)

    @app.post("/remember")
    def remember(request: Request) -> PlainTextResponse:
        request.session["name"] = "example"
        return PlainTextResponse("saved")

    @app.get("/name")
    def name(request: Request) -> PlainTextResponse:
        return PlainTextResponse(request.session.get("name", "anonymous"))

    return app


def test_development_signed_cookie_is_rejected_by_server_secret():
    with TestClient(session_app()) as development:
        development.post("/remember")
        cookie = development.cookies.get("session")
    with TestClient(session_app("server-only-random-secret-" * 2)) as server:
        server.cookies.set("session", cookie)
        assert server.get("/name").text == "anonymous"
        server.cookies.clear()
        server.post("/remember")
        assert server.get("/name").text == "example"
        saved_cookie = server.cookies.get("session")
    with TestClient(session_app("server-only-random-secret-" * 2)) as restarted:
        restarted.cookies.set("session", saved_cookie)
        assert restarted.get("/name").text == "example"


def test_https_cookie_has_secure_flag_and_retains_session_over_https():
    with TestClient(
        session_app("another-server-secret-" * 2, True), base_url="https://testserver"
    ) as client:
        response = client.post("/remember")
        assert "secure" in response.headers["set-cookie"].lower()
        assert client.get("/name").text == "example"


def test_short_explicit_session_secret_is_rejected_without_exposing_it():
    with pytest.raises(ValueError, match="at least 32") as error:
        SessionSettings.from_env({"APP_SESSION_SECRET": "short-private-value"})
    assert "short-private-value" not in str(error.value)
