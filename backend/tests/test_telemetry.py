from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from pydantic import ValidationError

from backend.telemetry import MemoryTelemetry
from backend.telemetry_models import ExposureCard, FeedRequest, ViewEventIn
from recommendations.product_metrics import product_metrics


def request(now=None, **kwargs):
    return FeedRequest(
        owner="profile-one",
        company_id="U_TEST",
        role="finance",
        feed="relevant",
        ranking_version="v3",
        created_at=now or datetime.now(UTC),
        elapsed_ms=120,
        cards=(ExposureCard(card_id="article", source_id="source", position=1),),
        **kwargs,
    )


def event(req, kind="impression", **kwargs):
    return ViewEventIn(
        eventId=uuid4(),
        requestId=req.id,
        cardId="article",
        kind=kind,
        **({"visibleMs": 1000, "visibleFraction": 0.5} if kind == "impression" else {}),
        **kwargs,
    )


def test_impressions_require_visibility_and_owned_issued_context():
    store = MemoryTelemetry()
    r = request()
    store.issue(r)
    now = r.created_at + timedelta(seconds=2)
    for duration, fraction in ((999, 0.5), (1000, 0.49)):
        with pytest.raises(ValidationError):
            ViewEventIn(
                eventId=uuid4(),
                requestId=r.id,
                cardId="article",
                kind="impression",
                visibleMs=duration,
                visibleFraction=fraction,
            )
    one = event(r)
    assert store.accept(r.owner, (one,), now) == 1
    assert store.accept(r.owner, (one, event(r)), now) == 0
    with pytest.raises(ValueError):
        store.accept("other-profile", (event(r),), now)
    with pytest.raises(ValueError):
        store.accept(r.owner, (event(r),), now + timedelta(days=2))
    assert len(store.events) == 1


def test_metrics_do_not_turn_delivery_or_fast_click_into_exposure_and_dedup_canonical_votes():
    store = MemoryTelemetry()
    r = request()
    store.issue(r)
    assert product_metrics((r,), ())["ctr"] is None
    store.accept(r.owner, (event(r, "open"),), r.created_at + timedelta(milliseconds=500))
    # A quick click before one second is recorded but not counted in visible CTR.
    store.accept(r.owner, (event(r),), r.created_at + timedelta(seconds=2))
    store.action(r.owner, r.id, "article", "useful", r.created_at + timedelta(seconds=3))
    store.action(r.owner, r.id, "article", "save", r.created_at + timedelta(seconds=4))
    store.action(r.owner, r.id, "article", "unsave", r.created_at + timedelta(seconds=5))
    metrics = product_metrics(tuple(store.requests.values()), tuple(store.events.values()))
    assert metrics["visible_impressions"] == 1 and metrics["opens_after_impression"] == 0
    assert metrics["ctr"] == 0 and metrics["ctr1"] == 0
    assert (
        metrics["useful_vote_share"]
        == metrics["vote_coverage"]
        == metrics["helpful_session_share"]
        == 1
    )
    assert metrics["saved_cards"] == 0 and metrics["unattributed_actions"] == 1
    r2 = r.model_copy(update={"id": uuid4(), "created_at": r.created_at + timedelta(minutes=1)})
    store.issue(r2)
    store.accept(r.owner, (event(r2),), r2.created_at + timedelta(seconds=2))
    store.action(r.owner, r2.id, "article", "not_useful", r2.created_at + timedelta(seconds=3))
    metrics = product_metrics(tuple(store.requests.values()), tuple(store.events.values()))
    assert metrics["votes"] == 1 and metrics["useful_votes"] == 0
    assert metrics["helpful_sessions"] == 0 and metrics["sessions_with_impressions"] == 1


def test_api_reports_actual_context_and_rejects_foreign_events(client, monkeypatch):
    from backend import telemetry

    monkeypatch.setattr(telemetry, "memory", MemoryTelemetry())
    from backend.models import CompanyHit

    monkeypatch.setattr(
        "backend.app.find_company", lambda key: CompanyHit(id="U_TEST", name="Компания теста")
    )
    profile = client.post(
        "/api/profile",
        json={
            "name": "Тест",
            "directionId": "finance",
            "companyId": "company-1",
            "companyName": "Компания 1",
        },
    )
    assert profile.status_code == 200, profile.text
    response = client.get("/api/insights", params={"directionId": "finance"})
    assert response.status_code == 200
    payload = response.json()
    req = telemetry.memory.requests[next(iter(telemetry.memory.requests))]
    assert req.role == "finance" and req.company_id == "U_TEST" and req.ranking_version == "demo-v1"
    assert str(req.id) == payload["requestId"]
    assert not telemetry.memory.events  # API delivery is not a visible impression.
    first = payload["cards"][0]["id"]
    batch = {
        "events": [
            {
                "eventId": str(uuid4()),
                "requestId": payload["requestId"],
                "cardId": first,
                "kind": "impression",
                "visibleMs": 1000,
                "visibleFraction": 0.5,
            }
        ]
    }
    assert client.post("/api/insights/events", json=batch).status_code == 200
    assert client.post("/api/insights/events", json=batch).status_code == 200
    assert len(telemetry.memory.events) == 1
    client.post(
        f"/api/insights/{first}/usefulness",
        json={"useful": True, "requestId": payload["requestId"]},
    )
    assert any(e.kind == "useful" for e in telemetry.memory.events.values())
    client.post("/api/logout")
    assert client.post("/api/insights/events", json=batch).status_code == 401


def test_failed_feed_is_not_counted_as_empty_success(client, monkeypatch):
    import psycopg

    from backend import telemetry

    monkeypatch.setattr(telemetry, "memory", MemoryTelemetry())
    assert (
        client.post("/api/profile", json={"name": "Тест", "directionId": "finance"}).status_code
        == 200
    )
    monkeypatch.setattr("backend.app.database_url", lambda: "unavailable-test")

    def unavailable(*args):
        raise psycopg.OperationalError("controlled outage")

    monkeypatch.setattr("backend.app.feed_page", unavailable)
    response = client.get("/api/insights", params={"directionId": "finance"})
    assert response.status_code == 503
    metrics = product_metrics(tuple(telemetry.memory.requests.values()), ())
    assert metrics["server_errors"] == 1 and metrics["empty_first_pages"] == 0
    assert metrics["empty_rate"] is None
