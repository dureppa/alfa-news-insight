"""Exercise HTTP, recommendation pagination, metadata and saved-run replacement together."""

from datetime import datetime

import psycopg

from backend.agent_insights import PublishedInsight
from backend.models import InsightPage
from backend.stubs import _stub
from recommendations.tests.conftest import NOW, MemoryRepository, company, populate_events


def setup_feed(monkeypatch, count=25):
    class FixtureClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW.astimezone(tz) if tz is not None else NOW.replace(tzinfo=None)

    monkeypatch.setattr("recommendations.service.datetime", FixtureClock)
    repo = MemoryRepository()
    repo.companies["U_UNIT"] = company()
    ids = populate_events(repo, count)
    monkeypatch.setattr("backend.app.database_url", lambda: "configured")
    monkeypatch.setattr("backend.feed.database_url", lambda: "configured")
    monkeypatch.setattr("backend.agent_insights.database_url", lambda: "configured")
    monkeypatch.setattr("backend.app.profile_company", lambda request: ("U_UNIT", "finance"))
    monkeypatch.setattr("backend.feed.PostgresRepository", lambda *_args: repo)
    monkeypatch.setattr("backend.agent_insights.PostgresRepository", lambda *_args: repo)
    monkeypatch.setattr("backend.agent_insights.published_insights", lambda *_args: [])

    def no_model(*_args, **_kwargs):
        raise AssertionError("Reading any feed page must not call an LLM")

    monkeypatch.setattr("agent.gateway.LangChainGatewayModel.__init__", no_model)
    return repo, ids


def get_page(client, cursor=None, role="finance"):
    params = {"directionId": role}
    if cursor:
        params["cursor"] = cursor
    response = client.get("/api/insights", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def test_http_serves_10_10_5_and_all_details_without_llm(client, monkeypatch):
    _repo, ids = setup_feed(monkeypatch)
    first = get_page(client)
    second = get_page(client, first["nextCursor"])
    third = get_page(client, second["nextCursor"])
    assert [len(page["cards"]) for page in (first, second, third)] == [10, 10, 5]
    assert third["nextCursor"] is None
    assert tuple(card["id"] for page in (first, second, third) for card in page["cards"]) == ids
    assert get_page(client, first["nextCursor"]) == second
    for event_id in ids[10:]:
        detail = client.get(f"/api/insights/{event_id}", params={"directionId": "finance"})
        assert detail.status_code == 200
        assert detail.json()["id"] == event_id


def test_cursor_is_bound_to_company_and_role(client, monkeypatch):
    setup_feed(monkeypatch)
    first = get_page(client)
    for role in ("risk", "management"):
        response = client.get(
            "/api/insights", params={"directionId": role, "cursor": first["nextCursor"]}
        )
        assert response.status_code == 400
    monkeypatch.setattr("backend.app.profile_company", lambda request: ("U_OTHER", "finance"))
    response = client.get(
        "/api/insights", params={"directionId": "finance", "cursor": first["nextCursor"]}
    )
    assert response.status_code == 400


def test_direct_link_opens_the_catalog_card_without_joining_another_company_feed(
    client, monkeypatch
):
    repo, ids = setup_feed(monkeypatch)
    repo.companies["U_OTHER"] = company("U_OTHER", CL_PRODUCT_LOA_MARK="0.0")
    monkeypatch.setattr("backend.app.profile_company", lambda request: ("U_OTHER", "finance"))
    relevant = get_page(client)
    shown = [card["id"] for card in relevant["cards"]]
    assert ids[0] not in shown
    for event_id in (ids[0], ids[-1]):
        detail = client.get(f"/api/insights/{event_id}", params={"directionId": "finance"})
        assert detail.status_code == 200
        assert detail.json()["id"] == event_id


def test_missing_source_is_skipped_and_page_is_filled_without_duplicates(client, monkeypatch):
    repo, ids = setup_feed(monkeypatch)
    del repo.articles["page-source:0"]
    result = []
    page = get_page(client)
    assert len(page["cards"]) == 10
    while True:
        result.extend(card["id"] for card in page["cards"])
        if not page["nextCursor"]:
            break
        page = get_page(client, page["nextCursor"])
    assert tuple(result) == ids[1:]


def test_ready_analysis_on_next_page_keeps_the_snapshot_order(client, monkeypatch):
    _repo, ids = setup_feed(monkeypatch)
    first = get_page(client)
    card = _stub(
        "ready-run",
        "Ставка",
        "2026-10-22",
        "Разбор",
        "Кратко",
        "Факт",
        "Почему",
        "Влияние",
        None,
        "Ограничения",
    )
    published = PublishedInsight(event_id=ids[15], insight=card, sources=())
    monkeypatch.setattr("backend.agent_insights.published_insights", lambda *_args: [published])
    second = get_page(client, first["nextCursor"])
    assert [card["id"] for card in second["cards"]] == [*ids[10:15], "ready-run", *ids[16:20]]
    assert second["nextCursor"] != "ready-run"


def test_saved_only_feed_is_paged_and_stable(client, monkeypatch):
    setup_feed(monkeypatch, count=0)
    published = [
        PublishedInsight(
            event_id=f"event-{index}",
            insight=_stub(
                f"run-{index}",
                "Ставка",
                "2026-10-22",
                "Разбор",
                "Кратко",
                "Факт",
                "Почему",
                "Влияние",
                None,
                "Ограничения",
            ),
            sources=(),
        )
        for index in range(25)
    ]
    monkeypatch.setattr("backend.agent_insights.published_insights", lambda *_args: published)
    first = get_page(client)
    assert first["nextCursor"].startswith("saved1.")
    published.reverse()
    second = get_page(client, first["nextCursor"])
    third = get_page(client, second["nextCursor"])
    assert [len(page["cards"]) for page in (first, second, third)] == [10, 10, 5]
    assert [card["id"] for page in (first, second, third) for card in page["cards"]] == [
        f"run-{index}" for index in range(25)
    ]
    assert third["nextCursor"] is None


def test_unknown_cursor_and_database_outage_are_not_silent_end_of_feed(client, monkeypatch):
    setup_feed(monkeypatch)
    bad = client.get("/api/insights", params={"directionId": "finance", "cursor": "missing"})
    assert bad.status_code == 400

    def unavailable(*_args, **_kwargs):
        raise psycopg.OperationalError("unavailable")

    monkeypatch.setattr("backend.app.feed_page", unavailable)
    failed = client.get("/api/insights", params={"directionId": "finance"})
    assert failed.status_code == 503
    assert "unavailable" not in failed.text


def test_empty_feed_keeps_existing_response_shape(client, monkeypatch):
    setup_feed(monkeypatch, count=0)
    monkeypatch.setattr("backend.app.feed_page", lambda *_args: InsightPage())
    page = get_page(client)
    assert page["cards"] == [] and page["nextCursor"] is None
    assert page["notice"]
