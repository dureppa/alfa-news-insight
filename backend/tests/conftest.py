import os

import pytest
from fastapi.testclient import TestClient


def pytest_configure() -> None:
    # The app is imported during collection; keep the shared test process
    # independent from production request-rate buckets.
    os.environ.setdefault("APP_RATE_LIMIT_ENABLED", "false")
    # These API tests clear the store; SQL integration tests use separate *_TEST_DATABASE_URL.
    if os.environ.get("APP_DATABASE_URL", "").strip():
        raise pytest.UsageError(
            "Unset APP_DATABASE_URL before backend tests: they clear the store."
        )


@pytest.fixture
def client(monkeypatch):
    from backend.accounts import clear_users
    from backend.app import app, clear_actions, clear_feedback, clear_marks, clear_profiles

    # Existing event/demo API regressions retain their original selection mode.
    # Article pipeline API tests explicitly enable the new default mode.
    monkeypatch.setenv("NEWS_FEED_MODE", "events")
    clear_users()
    clear_feedback()
    clear_actions()
    clear_marks()
    clear_profiles()
    with TestClient(app) as test_client:
        yield test_client
    clear_profiles()
    clear_marks()
    clear_actions()
    clear_feedback()
    clear_users()


@pytest.fixture
def register(client: TestClient):
    def _register(email: str = "olya@example.com", **overrides):
        body = {
            "name": "Оля",
            "email": email,
            "password": "secret1",
            "directionId": "finance",
        }
        body.update(overrides)
        return client.post("/api/register", json=body)

    return _register
