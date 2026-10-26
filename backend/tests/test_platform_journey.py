"""Platform actions for every supplied demo card in each supported direction, without LLM."""

from urllib.parse import urlsplit

import pytest
from fastapi.testclient import TestClient


@pytest.mark.parametrize("direction", ("finance", "management", "risk"))
def test_every_demo_card_supports_the_platform_journey_without_duplicates(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, direction: str
) -> None:
    monkeypatch.setenv("AGENT_ENABLED", "false")
    client.post("/api/profile", json={"name": "Проверка платформы", "directionId": direction})
    listing = client.get("/api/insights", params={"directionId": direction}).json()
    ids = [item["id"] for item in listing["cards"]]
    assert ids and len(ids) == len(set(ids))
    group_id = client.post("/api/groups", json={"name": "Проверяем все карточки"}).json()["id"]
    for insight_id in ids:
        base = f"/api/insights/{insight_id}"
        detail = client.get(base, params={"directionId": direction})
        assert detail.status_code == 200
        assert detail.json()["id"] == insight_id
        for section in detail.json()["sections"]:
            proof = section.get("evidence")
            if proof and proof.get("url", "").startswith("/sources/"):
                source = client.get("/api" + urlsplit(proof["url"]).path)
                assert source.status_code == 200 and source.json()["title"]
        for _ in range(2):
            assert client.post(base + "/favorite", json={"saved": True}).status_code == 200
            assert (
                client.post("/api/profile/history", json={"insightId": insight_id}).status_code
                == 200
            )
            added = client.post(f"/api/groups/{group_id}/items", json={"insightId": insight_id})
            assert added.status_code == 200
            note = client.post(base + "/notes", json={"fragment": "Свой комментарий"})
            assert note.status_code == 200 and note.json()["body"] == "Свой комментарий"
        assert client.post(base + "/usefulness", json={"useful": True}).status_code == 200
        chat = client.get(base + "/chat")
        assert chat.status_code == 200
        assert chat.json()["turns"] == [] and chat.json()["enabled"] is False
    profile = client.get("/api/profile").json()
    assert {item["insightId"] for item in profile["history"]} == set(ids)
    assert len(profile["history"]) == len(profile["favorites"]) == len(ids)
    group = next(
        item for item in client.get("/api/groups").json()["groups"] if item["id"] == group_id
    )
    assert len(group["items"]) == len(ids)
    assert len(client.get("/api/notes").json()["notes"]) == len(ids)
    for insight_id in ids:
        for _ in range(2):
            removed = client.post(f"/api/insights/{insight_id}/favorite", json={"saved": False})
            assert removed.status_code == 200
            removed = client.delete(f"/api/groups/{group_id}/items/{insight_id}")
            assert removed.status_code == 200
    assert client.get("/api/profile").json()["favorites"] == []
    group = next(
        item for item in client.get("/api/groups").json()["groups"] if item["id"] == group_id
    )
    assert group["items"] == []
