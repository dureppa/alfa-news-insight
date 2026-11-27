import asyncio
from datetime import UTC, datetime, timedelta

import psycopg

from backend.agent_insights import PublishedInsight, merge_feed
from backend.live_review import analysis_pending
from backend.stubs import _stub
from recommendations.pipeline import PipelineSettings, prepare_cycle
from recommendations.tests.conftest import NOW, article
from recommendations.tests.test_article_service import article_setup


def setup_articles(monkeypatch, count=25):
    class FixtureClock(datetime):
        @classmethod
        def now(cls, tz=None):
            now = NOW + timedelta(days=2)
            return now.astimezone(tz) if tz is not None else now.replace(tzinfo=None)

    monkeypatch.setattr("recommendations.article_recommendations.datetime", FixtureClock)
    monkeypatch.setattr("backend.feed.datetime", FixtureClock)
    monkeypatch.setattr("backend.live_prepare.datetime", FixtureClock)
    repo, encoder, service = article_setup(count)
    monkeypatch.setenv("NEWS_FEED_MODE", "articles")
    monkeypatch.setattr("backend.app.database_url", lambda: "configured")
    monkeypatch.setattr("backend.feed.database_url", lambda: "configured")
    monkeypatch.setattr("backend.feed.PostgresRepository", lambda *_args: repo)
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
        assert detail.headers["X-Analysis"] == "pending"
        section = next(s for s in detail.json()["sections"] if s["id"] == "whatHappened")
        assert section["evidence"]["url"] == "/sources/" + card["id"]
        assert section["evidence"]["originalUrl"] == repo.articles[card["id"]].source.url
        assert section["evidence"]["sourceName"] == "Банк России"
        source = client.get("/api/sources/" + card["id"])
        assert source.status_code == 200
        assert section["body"] in source.json()["excerpt"]
        assert source.json()["originalUrl"] == repo.articles[card["id"]].source.url


def test_personal_type_matches_latest_detail_and_all_roles_without_llm(client, monkeypatch):
    repo, _, service = setup_articles(monkeypatch, count=0)
    item = article("Банк России повысил ключевую ставку до 15%. Подробности решения.")
    item = item.model_copy(
        update={
            "source": item.source.model_copy(
                update={"title": "Банк России повысил ключевую ставку до 15%."}
            )
        }
    )
    repo.save_article(item)
    asyncio.run(prepare_cycle(repo, service.semantic, PipelineSettings()))
    for role in ("finance", "management", "risk"):
        for feed in ("relevant", "latest"):
            response = client.get("/api/insights", params={"directionId": role, "feed": feed})
            assert response.status_code == 200
            fields = {f["id"]: f["value"] for f in response.json()["cards"][0]["fields"]}
            assert (
                fields["impactKind"] == "risk"
                and "При новом заимствовании" in fields["impactReason"]
            )
        detail = client.get("/api/insights/" + item.source.source_id, params={"directionId": role})
        assert detail.status_code == 200
        assert (
            next(f["value"] for f in detail.json()["fields"] if f["id"] == "impactKind") == "risk"
        )
    assert len(repo.assessments) == 1 and len(repo.features) == 1


def test_personal_cursor_keeps_scope_and_public_source_is_readable(client, monkeypatch):
    setup_articles(monkeypatch)
    first = client.get("/api/insights", params={"directionId": "finance"}).json()
    bad = client.get("/api/insights", params={"directionId": "risk", "cursor": first["nextCursor"]})
    assert bad.status_code == 400
    monkeypatch.setattr("backend.app.profile_company", lambda request: ("U_OTHER", "finance"))
    assert client.get("/api/sources/" + first["cards"][0]["id"]).status_code == 200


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


def latest_page(client, cursor=None):
    params = {"directionId": "finance", "feed": "latest"}
    if cursor:
        params["cursor"] = cursor
    response = client.get("/api/insights", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def prepare_extra(repo, service, text, url, published=NOW):
    item = article(text, url=url, published=published)
    item = item.model_copy(update={"source": item.source.model_copy(update={"title": text})})
    repo.save_article(item)
    asyncio.run(prepare_cycle(repo, service.semantic, PipelineSettings()))
    return item.source.source_id


def test_latest_pages_use_all_prepared_articles_newest_first_without_encoder_or_llm(
    client, monkeypatch
):
    repo, encoder, _ = setup_articles(monkeypatch)
    expected = [
        item.article.source.source_id
        for item in sorted(
            repo.list_cards(), key=lambda item: item.article.source.published_at, reverse=True
        )
    ]
    calls = len(encoder.calls)

    def no_encoder(*_args, **_kwargs):
        raise AssertionError("The general feed must not load the encoder or rerank")

    monkeypatch.setattr("backend.feed._local_service", no_encoder)
    collected = []
    cursor = None
    sizes = []
    while True:
        page = latest_page(client, cursor)
        sizes.append(len(page["cards"]))
        collected.extend(card["id"] for card in page["cards"])
        cursor = page["nextCursor"]
        if not cursor:
            break
    assert sizes == [10, 10, 5]
    assert collected == expected
    assert not repo.events
    assert len(encoder.calls) == calls


def test_general_article_outside_personal_selection_opens_with_source_and_actions(
    client, monkeypatch
):
    repo, _, service = setup_articles(monkeypatch, 2)
    public_id = prepare_extra(
        repo, service, "Футбол: результаты матча.", "https://www.interfax.ru/sport/match"
    )
    relevant = client.get("/api/insights", params={"directionId": "finance"}).json()
    assert public_id not in {card["id"] for card in relevant["cards"]}
    assert public_id in {card["id"] for card in latest_page(client)["cards"]}
    detail = client.get("/api/insights/" + public_id, params={"directionId": "finance"})
    assert detail.status_code == 200
    assert detail.headers["X-Analysis"] == "preview"
    why = next(section for section in detail.json()["sections"] if section["id"] == "whyCompany")
    assert "значимость для вашей компании не подтверждена" in why["body"]
    source = client.get("/api/sources/" + public_id)
    assert source.status_code == 200
    assert source.json()["excerpt"] == repo.articles[public_id].source.text
    assert (
        client.post("/api/insights/" + public_id + "/favorite", json={"saved": True}).status_code
        == 200
    )
    profile = client.post("/api/profile", json={"name": "Оля", "directionId": "finance"})
    assert profile.status_code == 200
    group = client.post("/api/groups", json={"name": "Новости"}).json()
    added = client.post("/api/groups/" + group["id"] + "/items", json={"insightId": public_id})
    assert added.status_code == 200
    assert added.json()["items"][0]["insightId"] == public_id
    assert not analysis_pending("U_UNIT", "finance", public_id, "Финансы")


def test_latest_cursor_survives_new_articles_and_refresh_starts_with_the_newest(
    client, monkeypatch
):
    repo, _, service = setup_articles(monkeypatch)
    first = latest_page(client)
    second = latest_page(client, first["nextCursor"])
    new_id = prepare_extra(
        repo,
        service,
        "Новая публикация о рынке.",
        "https://www.interfax.ru/business/new",
        NOW + timedelta(days=1),
    )
    assert latest_page(client, first["nextCursor"]) == second
    assert latest_page(client)["cards"][0]["id"] == new_id
    personal = client.get("/api/insights", params={"directionId": "finance"}).json()
    assert (
        client.get(
            "/api/insights",
            params={"directionId": "finance", "feed": "latest", "cursor": personal["nextCursor"]},
        ).status_code
        == 400
    )
    assert (
        client.get(
            "/api/insights", params={"directionId": "finance", "cursor": first["nextCursor"]}
        ).status_code
        == 400
    )
    key = first["nextCursor"].rsplit(".", 1)[0]
    _expires, payload = repo.page_snapshots[key]
    repo.page_snapshots[key] = (datetime.now(UTC) - timedelta(hours=1), payload)
    assert (
        client.get(
            "/api/insights",
            params={"directionId": "finance", "feed": "latest", "cursor": first["nextCursor"]},
        ).status_code
        == 400
    )


def test_latest_skips_future_dates_puts_unknown_dates_last_and_deduplicates_versions(
    client, monkeypatch
):
    repo, _, service = setup_articles(monkeypatch, 0)
    old = prepare_extra(repo, service, "Первая версия статьи.", "https://www.cbr.ru/press/revised")
    new = prepare_extra(
        repo, service, "Исправленная версия статьи.", "https://www.cbr.ru/press/revised"
    )
    item = repo.articles[new]
    repo.articles[new] = item.model_copy(
        update={"source": item.source.model_copy(update={"fetched_at": NOW + timedelta(hours=1)})}
    )
    prepare_extra(
        repo, service, "Исправленная версия статьи.", "https://www.interfax.ru/business/mirror"
    )
    undated = prepare_extra(
        repo, service, "Материал без даты.", "https://www.interfax.ru/business/undated", None
    )
    future = prepare_extra(
        repo,
        service,
        "Будущая публикация.",
        "https://www.interfax.ru/business/future",
        datetime.now(UTC) + timedelta(days=1),
    )
    cards = latest_page(client)["cards"]
    ids = [card["id"] for card in cards]
    assert len(cards) == 2
    assert old not in ids and future not in ids
    assert ids[-1] == undated
    assert (
        client.get("/api/insights/" + future, params={"directionId": "finance"}).status_code == 404
    )
    assert client.get("/api/sources/" + future).status_code == 404


def test_latest_continuation_fills_the_page_after_a_deleted_article_and_reports_outage(
    client, monkeypatch
):
    repo, _, _ = setup_articles(monkeypatch)
    first = latest_page(client)
    expected = latest_page(client, first["nextCursor"])["cards"]
    missing = expected[0]["id"]
    del repo.cards[missing]
    page = latest_page(client, first["nextCursor"])
    assert len(page["cards"]) == 10
    assert missing not in {card["id"] for card in page["cards"]}

    def unavailable():
        raise psycopg.OperationalError("unavailable")

    monkeypatch.setattr(repo, "list_cards", unavailable)
    response = client.get("/api/insights", params={"directionId": "finance", "feed": "latest"})
    assert response.status_code == 503
    assert response.json()["error"] == "Лента временно недоступна. Попробуйте ещё раз."


def test_external_origin_comes_from_article_metadata_while_pdf_stays_internal(client, monkeypatch):
    repo, _, _ = setup_articles(monkeypatch, 1)
    source_id = next(iter(repo.cards))
    article = repo.articles[source_id]
    for stored_url, external_url in [
        (
            "https://www.interfax.ru/business/123#paragraph-2",
            "https://www.interfax.ru/business/123#paragraph-2",
        ),
        (None, None),
        ("javascript:alert(1)", None),
        ("https://cbr.ru/document.PDF?page=2", None),
    ]:
        repo.articles[source_id] = article.model_copy(
            update={
                "source": article.source.model_copy(update={"url": stored_url}),
            }
        )
        response = client.get("/api/insights/" + source_id, params={"directionId": "finance"})
        assert response.status_code == 200
        evidence = next(
            section["evidence"]
            for section in response.json()["sections"]
            if section["id"] == "whatHappened"
        )
        assert evidence["url"] == "/sources/" + source_id
        assert evidence.get("originalUrl") == external_url
        assert "quote" not in evidence  # An unreviewed excerpt is not a verified model citation.
