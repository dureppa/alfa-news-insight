"""A random avatar belongs to a profile, not a render or browser storage."""

import pytest
from fastapi.testclient import TestClient


@pytest.mark.parametrize("avatar_id", range(10))
def test_profile_selects_and_retains_each_avatar(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, avatar_id: int
) -> None:
    calls: list[int] = []

    def choose(bound: int) -> int:
        calls.append(bound)
        return avatar_id

    monkeypatch.setattr("backend.app.secrets.randbelow", choose)
    created = client.post("/api/profile", json={"name": "Оля", "directionId": "finance"})
    assert created.status_code == 200
    assert created.json()["avatarId"] == avatar_id
    assert client.get("/api/profile").json()["avatarId"] == avatar_id
    opened = client.post("/api/profile/history", json={"insightId": "rate"})
    assert opened.status_code == 200 and opened.json()["avatarId"] == avatar_id
    assert client.get("/api/profile").json()["avatarId"] == avatar_id
    assert calls == [10]


def test_profile_avatar_is_chosen_again_for_new_profile_only(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    choices = iter((3, 8))
    monkeypatch.setattr("backend.app.secrets.randbelow", lambda bound: next(choices))
    old = client.post("/api/profile", json={"name": "Оля", "directionId": "finance"}).json()
    old_session = client.cookies.get("session")
    assert old_session is not None
    new = client.post("/api/profile", json={"name": "Ира", "directionId": "risk"}).json()
    assert new["id"] != old["id"] and new["avatarId"] == 8
    assert client.get("/api/profile").json()["avatarId"] == 8
    client.cookies.clear()
    client.cookies.set("session", old_session)
    assert client.get("/api/profile").json()["avatarId"] == 3


def test_client_cannot_override_generated_avatar(client: TestClient) -> None:
    response = client.post(
        "/api/profile", json={"name": "Оля", "directionId": "finance", "avatarId": 3}
    )
    assert response.status_code == 422
