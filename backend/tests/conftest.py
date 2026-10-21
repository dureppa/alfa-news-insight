import pytest
from fastapi.testclient import TestClient

from backend.accounts import clear_users
from backend.app import app, clear_actions, clear_feedback


@pytest.fixture
def client():
    clear_users()
    clear_feedback()
    clear_actions()
    with TestClient(app) as test_client:
        yield test_client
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
            "teamId": "team-1",
            "directionId": "finance",
        }
        body.update(overrides)
        return client.post("/api/register", json=body)

    return _register
