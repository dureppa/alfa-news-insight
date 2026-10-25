import json
from typing import Any

from backend.accounts import clear_users
from backend.app import (
    action_items,
    favorite_items,
    feedback_items,
    service_milestone,
    usefulness_items,
)
from backend.models import InsightPage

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


def test_direction_query_personalizes_without_a_session(client):
    listing = client.get("/api/insights", params={"directionId": "risk"})
    detail = client.get("/api/insights/rate", params={"directionId": "management"})
    unknown = client.get("/api/insights", params={"directionId": "legal"})

    assert listing.status_code == 200
    assert "Риски" in json.dumps(listing.json(), ensure_ascii=False)
    assert detail.status_code == 200
    assert "Руководство" in _field(detail.json(), "summary")
    assert unknown.status_code == 400
    assert unknown.json() == {"error": "Выберите направление из списка."}


def test_feed_returns_cards_page_by_page(client, register):
    register(directionId="risk")

    first = client.get("/api/insights")
    assert first.status_code == 200
    page = first.json()
    assert set(page) == {"cards", "nextCursor", "notice"}
    assert page["notice"] is None
    assert len(page["cards"]) == 10
    assert page["nextCursor"] is None

    items = list(page["cards"])
    cursor = page["nextCursor"]
    while cursor:
        nxt = client.get("/api/insights", params={"cursor": cursor})
        assert nxt.status_code == 200
        body = nxt.json()
        items.extend(body["cards"])
        cursor = body["nextCursor"]

    assert [item["id"] for item in items] == [
        "rate",
        "duty",
        "esg",
        "liquidity",
        "fx",
        "tender",
        "energy",
        "payroll",
        "logistics",
        "coverage",
    ]
    assert [_field(item, "impactKind") for item in items[:3]] == ["risk", "watch", "opportunity"]
    for item in items:
        assert list(item) == ["id", "fields"]
        assert [field["id"] for field in item["fields"]] == CARD_FIELD_IDS
        assert all(field["value"] for field in item["fields"])
        packed = json.dumps(item, ensure_ascii=False)
        assert "{team}" not in packed
        assert "{direction}" not in packed
        assert "Команда" not in packed
    assert "компании" in _field(items[2], "summary")
    assert "Риски" in _field(items[0], "summary")

    missing = client.get("/api/insights", params={"cursor": "missing"})
    assert missing.status_code == 400
    assert missing.json() == {"error": "Такой страницы ленты нет."}


def test_latest_feed_lists_every_demo_card_from_the_newest_date(client, register):
    register()

    page = client.get("/api/insights", params={"feed": "latest"})
    unknown = client.get("/api/insights", params={"feed": "ranked"})

    assert page.status_code == 200
    body = page.json()
    assert body["notice"] is None
    assert [item["id"] for item in body["cards"]] == [
        "rate",
        "duty",
        "esg",
        "liquidity",
        "fx",
        "tender",
        "energy",
        "payroll",
        "logistics",
        "coverage",
    ]
    assert unknown.status_code == 400
    assert unknown.json() == {"error": "Выберите ленту из списка."}


def test_detail_returns_sections_and_followups_for_the_same_card(client, register):
    register()

    response = client.get("/api/insights/rate")

    assert response.status_code == 200
    item = response.json()
    assert response.headers["X-Analysis"] == "ready"
    assert list(item) == ["id", "fields", "sections", "followups", "similar"]
    assert item["similar"] == []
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
    assert "Компания" in _section(item, "whyCompany")["body"]
    assert "Команда" not in _section(item, "whyCompany")["body"]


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


def test_feedback_saves_a_known_card_without_an_account(client, register):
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
    closed = client.patch("/api/me", json={"directionId": "risk"})
    assert closed.status_code == 401

    register()
    before = client.get("/api/me").json()

    rejected = client.patch("/api/me", json={"directionId": "legal"})

    assert rejected.status_code == 400
    assert rejected.json() == {"error": "Выберите направление из списка."}
    assert client.get("/api/me").json() == before
    items = client.get("/api/insights").json()["cards"]
    assert "Финансы" in _field(items[0], "summary")
    assert "Риски" not in _field(items[0], "summary")
    assert "Команда" not in json.dumps(items, ensure_ascii=False)


def test_known_direction_changes_the_user_and_the_next_insights(client, register):
    register()

    response = client.patch("/api/me", json={"directionId": "risk"})

    assert response.status_code == 200
    user = response.json()
    assert user["directionId"] == "risk"
    assert user["directionName"] == "Риски"
    assert "teamId" not in user
    assert client.get("/api/me").json()["directionName"] == "Риски"
    items = client.get("/api/insights").json()["cards"]
    assert "Риски" in _field(items[0], "summary")
    assert "Команда" not in json.dumps(items, ensure_ascii=False)

    client.post("/api/logout")
    relogin = client.post("/api/login", json={"email": "olya@example.com", "password": "secret1"})
    assert relogin.status_code == 200
    assert relogin.json()["id"] == user["id"]
    assert relogin.json()["directionName"] == "Риски"


def test_action_saves_a_known_card_without_checking_the_screen_account(client, register):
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


def test_source_text_comes_from_the_api(client):
    found = client.get("/api/sources/money-market")
    missing = client.get("/api/sources/unknown")

    assert found.status_code == 200
    assert found.json() == {
        "id": "money-market",
        "title": "Обзор денежного рынка (демо)",
        "publishedAt": "10 октября 2026",
        "page": 4,
        "excerpt": (
            "Жёсткая денежно-кредитная политика может дольше удерживать высокие ставки "
            "для корпоративных заёмщиков."
        ),
    }
    assert missing.status_code == 404
    assert missing.json() == {"error": "Такой источник не найден."}


def test_favorite_and_usefulness_are_separate_from_the_review(client):
    missing = client.post("/api/insights/missing/favorite", json={"saved": True})
    assert missing.status_code == 404

    saved = client.post("/api/insights/rate/favorite", json={"saved": True})
    removed = client.post("/api/insights/rate/favorite", json={"saved": False})
    useful = client.post("/api/insights/rate/usefulness", json={"useful": True})
    changed = client.post("/api/insights/rate/usefulness", json={"useful": False})
    marks = client.get("/api/insights/marks")

    assert saved.status_code == 200
    assert removed.status_code == 200
    assert useful.status_code == 200
    assert changed.status_code == 200
    assert marks.status_code == 200
    assert marks.json() == {"favorites": [], "usefulness": [{"insightId": "rate", "useful": False}]}
    assert [item.model_dump(by_alias=True) for item in favorite_items()] == [
        {"insightId": "rate", "userId": "jury", "saved": True},
        {"insightId": "rate", "userId": "jury", "saved": False},
    ]
    assert [item.model_dump(by_alias=True) for item in usefulness_items()] == [
        {"insightId": "rate", "userId": "jury", "useful": True},
        {"insightId": "rate", "userId": "jury", "useful": False},
    ]
    assert feedback_items() == []


def test_demo_profile_stays_in_this_browser_session(client):
    missing = client.get("/api/profile")
    empty_name = client.post("/api/profile", json={"name": " ", "directionId": "finance"})
    unknown = client.post("/api/profile", json={"name": "Оля", "directionId": "legal"})
    unknown_company = client.post(
        "/api/profile",
        json={"name": "Оля", "directionId": "finance", "companyId": "fake"},
    )
    created = client.post("/api/profile", json={"name": " Оля ", "directionId": "risk"})
    named = client.post(
        "/api/profile",
        json={"name": "Оля", "directionId": "finance", "companyName": "Компания 2"},
    )
    unknown_name = client.post(
        "/api/profile",
        json={"name": "Оля", "directionId": "finance", "companyName": "Своя компания"},
    )
    again = client.get("/api/profile")
    client.cookies.clear()
    other_browser = client.get("/api/profile")

    assert missing.status_code == 404
    assert empty_name.status_code == 400
    assert unknown.status_code == 400
    assert unknown_company.status_code == 400
    assert unknown_company.json() == {"error": "Такой компании нет."}
    assert created.status_code == 200
    assert created.json()["name"] == "Оля"
    assert created.json()["companyId"] is None
    assert created.json()["companyName"] is None
    assert named.status_code == 200
    assert named.json()["companyId"] == "company-2"
    assert named.json()["companyName"] == "Компания 2"
    assert unknown_name.status_code == 400
    assert created.json()["directionId"] == "risk"
    assert created.json()["directionName"] == "Риски"
    assert created.json()["history"] == []
    assert again.json()["name"] == "Оля"
    assert other_browser.status_code == 404


def test_history_records_only_an_opened_insight(client):
    client.post("/api/profile", json={"name": "Оля", "directionId": "finance"})
    missing = client.post("/api/profile/history", json={"insightId": "missing"})
    opened = client.post("/api/profile/history", json={"insightId": "rate"})
    client.post("/api/insights/rate/favorite", json={"saved": True})
    saved = client.get("/api/profile")
    client.post("/api/insights/rate/favorite", json={"saved": False})
    removed = client.get("/api/profile")

    assert missing.status_code == 404
    assert opened.status_code == 200
    recorded = opened.json()["history"][0]
    assert recorded["insightId"] == "rate"
    assert recorded["title"] == "Ставка может изменить стоимость уже взятых кредитов"
    assert isinstance(recorded["openedAt"], str) and recorded["openedAt"]
    assert saved.json()["favorites"] == [
        {
            "insightId": "rate",
            "title": "Ставка может изменить стоимость уже взятых кредитов",
            "openedAt": None,
        }
    ]
    assert removed.json()["favorites"] == []
    assert removed.json()["history"][0]["insightId"] == "rate"


def test_service_rating_follows_opened_card_steps(client):
    assert service_milestone(4) is None
    assert service_milestone(5) == 5
    assert service_milestone(10) == 10
    assert service_milestone(19) == 10
    assert service_milestone(20) == 20
    assert service_milestone(30) == 30
    assert service_milestone(35) == 30
    assert service_milestone(40) == 40

    missing = client.post("/api/profile/service-rating", json={"stars": 4})
    client.post("/api/profile", json={"name": "Оля", "directionId": "finance"})
    early = client.post("/api/profile/service-rating", json={"stars": 4})
    for insight_id in ("rate", "duty", "esg", "liquidity", "fx"):
        assert (
            client.post("/api/profile/history", json={"insightId": insight_id}).status_code == 200
        )
    saved = client.post("/api/profile/service-rating", json={"stars": 4})
    bad = client.post("/api/profile/service-rating", json={"stars": 6})

    assert missing.status_code == 404
    assert early.status_code == 400
    assert saved.status_code == 200
    assert saved.json()["servicePromptAt"] == 5
    assert bad.status_code == 400
    assert client.get("/api/profile").json()["servicePromptAt"] == 5


def test_fragment_explain_is_one_answer_for_the_selected_text(client):
    missing = client.post("/api/insights/missing/explain", json={"fragment": "ставка"})
    empty = client.post("/api/insights/rate/explain", json={"fragment": "  "})
    long = client.post("/api/insights/rate/explain", json={"fragment": "а" * 401})
    explained = client.post("/api/insights/rate/explain", json={"fragment": " ключевую ставку "})

    assert missing.status_code == 404
    assert empty.status_code == 400
    assert long.status_code == 400
    assert explained.status_code == 200
    assert explained.json()["explanation"].count("ключевую ставку") == 1
    assert "не позиция банка" in explained.json()["explanation"]


def test_a_new_profile_starts_without_the_previous_marks(client):
    first = client.post("/api/profile", json={"name": "Оля", "directionId": "finance"})
    client.post("/api/insights/rate/favorite", json={"saved": True})
    client.post("/api/insights/rate/usefulness", json={"useful": False})
    client.post("/api/profile/history", json={"insightId": "rate"})
    second = client.post(
        "/api/profile",
        json={"name": "Катя", "directionId": "risk", "companyName": "Компания 2"},
    )

    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json()["id"] != second.json()["id"]
    assert second.json()["name"] == "Катя"
    assert second.json()["history"] == []
    assert second.json()["favorites"] == []
    assert client.get("/api/insights/marks").json() == {"favorites": [], "usefulness": []}
    assert client.get("/api/profile").json()["id"] == second.json()["id"]


def test_no_personal_recommendations_show_an_empty_feed(client, monkeypatch):
    monkeypatch.setattr("backend.app.database_url", lambda: "host=db")
    monkeypatch.setattr("backend.app.feed_page", lambda *_args: InsightPage())
    monkeypatch.setattr("backend.app.insight_for", lambda *_args: None)

    page = client.get("/api/insights", params={"directionId": "finance"})

    assert page.status_code == 200
    assert page.json() == {
        "cards": [],
        "nextCursor": None,
        "notice": "Пока нет подходящих рекомендаций для вашей компании и выбранного направления. "
        "После обновления новостей проверьте ленту ещё раз.",
    }
    # An old corpus-only link must not bypass the personal feed.
    detail = client.get("/api/insights/event:unmatched", params={"directionId": "finance"})
    assert detail.status_code == 404


def test_company_search_waits_for_the_list(client):
    found = client.get("/api/companies", params={"q": "север"})

    assert found.status_code == 200
    assert found.json() == {"ready": False, "companies": []}
