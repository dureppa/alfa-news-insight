import json
from typing import Any

from backend.accounts import clear_users
from backend.app import action_items, feedback_items

CARD_FIELD_IDS = ["impactKind", "happenedAt", "title", "summary", "sourceName"]
SECTION_IDS = ["whatHappened", "whyCompany", "impact", "bankPosition", "checkNext", "limitations"]


def _field(item: dict[str, Any], field_id: str) -> str:
    value = next(field["value"] for field in item["fields"] if field["id"] == field_id)
    assert isinstance(value, str)
    return value


def _section(item: dict[str, Any], section_id: str) -> dict[str, Any]:
    section = next(section for section in item["sections"] if section["id"] == section_id)
    assert isinstance(section, dict)
    return section


def test_insights_require_a_session(client):
    listing = client.get("/api/insights")
    detail = client.get("/api/insights/rate")

    assert listing.status_code == 401
    assert detail.status_code == 401


def test_feed_returns_three_cards_as_fields(client, register):
    register(teamId="team-2", directionId="risk")

    response = client.get("/api/insights")

    assert response.status_code == 200
    items = response.json()
    assert [item["id"] for item in items] == ["rate", "duty", "esg"]
    assert [_field(item, "impactKind") for item in items] == ["risk", "watch", "opportunity"]
    for item in items:
        assert list(item) == ["id", "fields"]
        assert [field["id"] for field in item["fields"]] == CARD_FIELD_IDS
        assert all(field["value"] for field in item["fields"])
        packed = json.dumps(item, ensure_ascii=False)
        assert "{team}" not in packed
        assert "{direction}" not in packed
    assert "Команда 2" in _field(items[2], "summary")
    assert "Риски" in _field(items[0], "summary")


def test_detail_returns_sections_and_followups_for_the_same_card(client, register):
    register()

    response = client.get("/api/insights/rate")

    assert response.status_code == 200
    item = response.json()
    assert list(item) == ["id", "fields", "sections", "followups"]
    assert [section["id"] for section in item["sections"]] == SECTION_IDS
    assert list(item["sections"][0]) == ["id", "body", "evidence"]
    assert list(item["followups"][0]) == ["question", "answer", "evidence"]
    bank = _section(item, "bankPosition")
    assert bank["body"]
    assert bank["evidence"] == {
        "label": "Обзор денежного рынка (демо)",
        "publishedAt": "10 октября 2026",
        "page": 4,
        "url": "/sources/money-market",
    }
    assert "Финансы" in item["followups"][0]["answer"]
    assert item["followups"][1]["evidence"]["page"] == 4


def test_missing_bank_position_stays_empty(client, register):
    register()

    item = client.get("/api/insights/duty").json()

    bank = _section(item, "bankPosition")
    assert bank["body"] is None
    assert bank["evidence"] is None
    assert "отсутствует" in _section(item, "limitations")["body"]
    assert item["followups"][0]["answer"].startswith("Поиск ещё не подключён.")
    assert "Команда 1" in _section(item, "whyCompany")["body"]


def test_empty_check_next_is_sent_so_the_page_can_hide_it(client, register):
    register()

    item = client.get("/api/insights/esg").json()

    assert _section(item, "checkNext")["body"] is None
    assert _section(item, "bankPosition")["evidence"]["page"] == 2
    assert _section(item, "bankPosition")["evidence"]["url"] == "/sources/disclosure"


def test_session_for_a_removed_user_is_closed(client, register):
    register()
    clear_users()

    me = client.get("/api/me")
    insights = client.get("/api/insights")

    assert me.status_code == 401
    assert insights.status_code == 401


def test_unknown_card_is_not_found(client, register):
    register()

    response = client.get("/api/insights/missing")

    assert response.status_code == 404
    assert response.json() == {"error": "Такой карточки нет."}


def test_feedback_requires_a_session_and_a_known_card(client, register):
    closed = client.post("/api/insights/rate/feedback", json={"useful": True, "comment": ""})
    assert closed.status_code == 401

    register()
    user_id = client.get("/api/me").json()["id"]
    missing = client.post(
        "/api/insights/missing/feedback", json={"useful": False, "comment": "Мало фактов"}
    )
    saved = client.post(
        "/api/insights/rate/feedback", json={"useful": False, "comment": "  Мало фактов  "}
    )

    assert missing.status_code == 404
    assert saved.status_code == 200
    assert saved.json() == {"ok": True}
    assert [item.model_dump(by_alias=True) for item in feedback_items()] == [
        {
            "insightId": "rate",
            "userId": user_id,
            "useful": False,
            "comment": "Мало фактов",
        }
    ]


def test_unknown_direction_is_rejected_and_the_profile_stays(client, register):
    closed = client.patch("/api/me", json={"teamId": "team-2", "directionId": "risk"})
    assert closed.status_code == 401

    register()
    before = client.get("/api/me").json()

    rejected = client.patch("/api/me", json={"teamId": "team-2", "directionId": "legal"})
    unknown_team = client.patch("/api/me", json={"teamId": "other", "directionId": "risk"})

    assert rejected.status_code == 400
    assert unknown_team.status_code == 400
    assert rejected.json() == {"error": "Выберите команду и направление из списка."}
    assert client.get("/api/me").json() == before
    items = client.get("/api/insights").json()
    assert "Финансы" in _field(items[0], "summary")
    assert "Команда 1" in _field(items[2], "summary")
    assert "Риски" not in _field(items[0], "summary")
    assert "Команда 2" not in _field(items[2], "summary")


def test_known_direction_changes_the_user_and_the_next_insights(client, register):
    register()

    response = client.patch("/api/me", json={"teamId": "team-2", "directionId": "risk"})

    assert response.status_code == 200
    user = response.json()
    assert user["directionId"] == "risk"
    assert user["directionName"] == "Риски"
    assert user["teamId"] == "team-2"
    assert user["teamName"] == "Команда 2"
    assert client.get("/api/me").json()["directionName"] == "Риски"
    items = client.get("/api/insights").json()
    assert "Риски" in _field(items[0], "summary")
    assert "Команда 2" in _field(items[2], "summary")

    client.post("/api/logout")
    relogin = client.post("/api/login", json={"email": "olya@example.com", "password": "secret1"})
    assert relogin.status_code == 200
    assert relogin.json()["id"] == user["id"]
    assert relogin.json()["directionName"] == "Риски"


def test_action_requires_a_session_known_card_and_known_action(client, register):
    closed = client.post(
        "/api/insights/rate/actions",
        json={"actionId": "contact-manager", "comment": ""},
    )
    assert closed.status_code == 401

    register()
    user_id = client.get("/api/me").json()["id"]
    missing = client.post(
        "/api/insights/missing/actions",
        json={"actionId": "leave-request", "comment": "позже"},
    )
    unknown = client.post(
        "/api/insights/rate/actions",
        json={"actionId": "call-the-office", "comment": "позже"},
    )
    saved = client.post(
        "/api/insights/rate/actions",
        json={"actionId": "request-callback", "comment": "  после обеда  "},
    )

    assert missing.status_code == 404
    assert missing.json() == {"error": "Такой карточки нет."}
    assert unknown.status_code == 400
    assert unknown.json() == {"error": "Такого действия нет."}
    assert saved.status_code == 200
    assert saved.json() == {"ok": True}
    assert [item.model_dump(by_alias=True) for item in action_items()] == [
        {
            "insightId": "rate",
            "userId": user_id,
            "actionId": "request-callback",
            "comment": "после обеда",
        }
    ]
