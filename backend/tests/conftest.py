import pytest
from fastapi.testclient import TestClient

from backend.accounts import clear_users
from backend.app import app, clear_actions, clear_feedback, clear_marks, clear_profiles


@pytest.fixture
def client(monkeypatch):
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
