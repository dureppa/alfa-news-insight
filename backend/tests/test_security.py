from ipaddress import ip_network

from fastapi import FastAPI
from fastapi.responses import PlainTextResponse
from fastapi.testclient import TestClient

from backend.security import SecuritySettings, install_security


def security_app(settings: SecuritySettings) -> FastAPI:
    app = FastAPI()
    install_security(app, settings)

    @app.get("/ok")
    def ok() -> PlainTextResponse:
        return PlainTextResponse("ok")

    @app.post("/api/insights/rate/live")
    def live() -> PlainTextResponse:
        return PlainTextResponse("ok")

    return app


def test_security_headers_and_hsts_are_added() -> None:
    settings = SecuritySettings(hsts=True)
    response = TestClient(security_app(settings)).get("/ok")

    assert response.status_code == 200
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert "max-age=31536000" in response.headers["strict-transport-security"]


def test_request_body_and_host_are_rejected_before_handler() -> None:
    settings = SecuritySettings(max_body_bytes=10, allowed_hosts=("news.example",))
    client = TestClient(security_app(settings))

    assert client.get("/ok", headers={"host": "evil.example"}).status_code == 400
    oversized = client.post(
        "/ok", headers={"host": "news.example", "content-length": "11"}, content=b"x"
    )
    assert oversized.status_code == 413


def test_expensive_requests_are_rate_limited() -> None:
    settings = SecuritySettings(expensive_rate_limit_per_minute=1, expensive_rate_limit_burst=1)
    client = TestClient(security_app(settings))

    assert client.post("/api/insights/rate/live").status_code == 200
    limited = client.post("/api/insights/rate/live")
    assert limited.status_code == 429
    assert limited.headers["retry-after"] == "5"


def test_forwarded_ip_is_used_only_from_trusted_proxy() -> None:
    settings = SecuritySettings(
        rate_limit_per_minute=1,
        rate_limit_burst=1,
        trusted_proxy_networks=(),
    )
    client = TestClient(security_app(settings))

    headers = {"x-forwarded-for": "198.51.100.10"}
    assert client.get("/ok", headers=headers).status_code == 200
    assert client.get("/ok", headers=headers).status_code == 429


def test_trusted_proxy_uses_the_address_appended_by_proxy() -> None:
    settings = SecuritySettings(
        rate_limit_per_minute=1,
        rate_limit_burst=1,
        trusted_proxy_networks=(ip_network("127.0.0.1/32"),),
    )
    client = TestClient(security_app(settings))
    headers = {"x-forwarded-for": "198.51.100.10, 198.51.100.11"}

    assert client.get("/ok", headers=headers).status_code == 200
    assert client.get("/ok", headers=headers).status_code == 429
