from backend.agent_insights import PublishedInsight, merge_feed
from backend.stubs import _stub
from recommendations.tests.test_article_service import article_setup


def setup_articles(monkeypatch, count=25):
    repo, encoder, service = article_setup(count)
    monkeypatch.setenv("NEWS_FEED_MODE", "articles")
    monkeypatch.setattr("backend.app.database_url", lambda: "configured")
    monkeypatch.setattr("backend.app.profile_company", lambda request: ("U_UNIT", "finance"))
    monkeypatch.setattr("backend.feed._local_service", lambda: service)
    monkeypatch.setattr("backend.agent_insights.published_insights", lambda *_args: [])

    def no_llm(*_args, **_kwargs):
        raise AssertionError("Article feed must not call an LLM")

    monkeypatch.setattr("agent.gateway.LangChainGatewayModel.__init__", no_llm)
    return repo, encoder, service


def test_prepared_articles_render_preview_and_paginate_without_events(client, monkeypatch):
    repo, _, _ = setup_articles(monkeypatch)
    cards = []
    cursor = None
    sizes = []
    while True:
        params = {"directionId": "finance"}
        if cursor:
            params["cursor"] = cursor
        response = client.get("/api/insights", params=params)
        assert response.status_code == 200
        result = response.json()
        sizes.append(len(result["cards"]))
        cards.extend(result["cards"])
        cursor = result["nextCursor"]
        if not cursor:
            break
    assert sizes == [10, 10, 5]
    assert len({card["id"] for card in cards}) == 25
    assert not repo.events
    for card in (cards[0], cards[-1]):
        fields = {f["id"]: f["value"] for f in card["fields"]}
        assert fields["summary"] != fields["title"]
        detail = client.get("/api/insights/" + card["id"], params={"directionId": "finance"})
        assert detail.status_code == 200
        section = next(s for s in detail.json()["sections"] if s["id"] == "whatHappened")
        assert section["evidence"]["url"] == "/sources/" + card["id"]
        source = client.get("/api/sources/" + card["id"])
        assert source.status_code == 200
        assert section["body"] in source.json()["excerpt"]


def test_article_cursor_scope_and_direct_source_links_are_checked(client, monkeypatch):
    setup_articles(monkeypatch)
    first = client.get("/api/insights", params={"directionId": "finance"}).json()
    bad = client.get("/api/insights", params={"directionId": "risk", "cursor": first["nextCursor"]})
    assert bad.status_code == 400
    monkeypatch.setattr("backend.app.profile_company", lambda request: ("U_OTHER", "finance"))
    assert client.get("/api/sources/" + first["cards"][0]["id"]).status_code == 404


def test_saved_event_analysis_replaces_the_same_source_article_without_duplicates() -> None:
    raw = _stub(
        "news:source",
        "watch",
        "2026-10-24",
        "Источник",
        "Превью",
        "Факт",
        "Связь",
        "Не оценено",
        None,
        "Ограничение",
    )
    ready = raw.model_copy(update={"id": "saved-run"})
    saved = PublishedInsight(
        event_id="event:old", insight=ready, sources=(), news_source_id="news:source"
    )
    assert [item.id for item in merge_feed([raw], [saved])] == ["saved-run"]
    assert [item.id for item in merge_feed([], [saved])] == ["saved-run"]


def test_article_profile_creation_never_collects_or_calls_llm(monkeypatch):
    from backend.live_prepare import prepare_company

    monkeypatch.setenv("NEWS_FEED_MODE", "articles")
    monkeypatch.setenv("ALFA_LLM_API_KEY", "unit-key-must-not-be-used")

    def fail(*_args, **_kwargs):
        raise AssertionError("Profile creation must not collect news or call LLM")

    monkeypatch.setattr("backend.live_prepare._fill_env", fail)
    prepare_company("U_264", "finance")


def test_lazy_review_receives_article_context_without_event_extraction(monkeypatch):
    from backend.live_prepare import _event_context
    from recommendations.service import RecommendationService

    repo, _, service = setup_articles(monkeypatch, 1)
    source_id = next(iter(repo.cards))
    monkeypatch.setattr("backend.live_prepare._local_service", lambda: service)
    context = _event_context(RecommendationService(repo), "U_UNIT", source_id, "finance")
    assert context.event.event_id == source_id and context.audience_role == "finance"
    assert not repo.events and context.event.facts
