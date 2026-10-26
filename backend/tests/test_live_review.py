import asyncio

import pytest

from backend.live_review import LiveBuffer, ReviewProgress


def test_cells_appear_when_their_text_closes_and_a_rewrite_clears_them() -> None:
    asyncio.run(_cells())


async def _cells() -> None:
    buffer = LiveBuffer()
    progress = ReviewProgress(buffer)
    await progress.begin_analysis()
    await progress.accept_text('{"mechanism":"Влияние на став')
    assert buffer.events == [{"type": "phase", "phase": "analyzing"}]

    await progress.accept_text('{"mechanism":"Влияние на ставку","text":"Важ')
    assert buffer.events[-1] == {"type": "section", "id": "impact", "body": "Влияние на ставку"}

    await progress.accept_text(
        '{"mechanism":"Влияние на ставку","text":"Важно компании",'
        '"conditions":[],"missing_company_fields":[],"bank_evidence_ids":[]}'
    )
    assert buffer.events[2] == {
        "type": "section",
        "id": "whyCompany",
        "body": "Важно компании",
    }

    await progress.begin_analysis()
    assert buffer.events[-2] == {
        "type": "reset",
        "ids": ["whyCompany", "impact", "bankPosition", "checkNext", "limitations"],
    }
    assert buffer.events[-1] == {"type": "phase", "phase": "analyzing"}
    await progress.begin_verification()
    assert buffer.events[-1] == {"type": "phase", "phase": "verifying"}


def test_live_route_streams_events(client, monkeypatch) -> None:
    async def fake(*_args: object, **_kwargs: object):
        yield {"type": "section", "id": "impact", "body": "Канал"}
        yield None
        yield {
            "type": "ready",
            "insight": {"id": "run-1", "fields": [], "sections": [], "followups": []},
        }

    monkeypatch.setattr("backend.app.iter_card_review", fake)

    with client.stream(
        "GET", "/api/insights/event-1/live", params={"directionId": "finance"}
    ) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        body = response.read().decode()

    assert "data: " in body
    assert '"id": "impact"' in body
    assert ": ping" in body
    assert '"type": "ready"' in body


def test_reopening_saved_card_emits_ready_without_review(monkeypatch: pytest.MonkeyPatch) -> None:
    from backend.agent_insights import PublishedInsight
    from backend.live_review import iter_card_review
    from backend.models import Insight

    saved = Insight(id="run-saved", fields=(), sections=(), followups=())
    monkeypatch.setattr("backend.live_review.get_insight", lambda *_: None)
    monkeypatch.setattr(
        "backend.live_review.published_insights",
        lambda *_: [
            PublishedInsight(event_id="event-selected", insight=saved, sources=()),
        ],
    )

    async def forbidden(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("Saved card must not call the model")

    monkeypatch.setattr("backend.live_review.review_event", forbidden)

    async def scenario() -> None:
        for _ in range(2):
            events = [
                item
                async for item in iter_card_review("U_test", "finance", "event-selected", "Финансы")
            ]
            assert len(events) == 1
            event = events[0]
            assert event is not None and event["type"] == "ready"

    asyncio.run(scenario())


def test_simultaneous_openings_share_one_active_review(monkeypatch: pytest.MonkeyPatch) -> None:
    from backend.live_review import _start_review

    async def scenario() -> None:
        gate = asyncio.Event()
        calls: list[str] = []

        async def produce(
            key: str, buffer: LiveBuffer, *_args: object, manual: bool = False
        ) -> None:
            calls.append(key)
            await gate.wait()
            await buffer.add({"type": "error", "message": "Scripted terminal state"})

        monkeypatch.setattr("backend.live_review._produce", produce)
        one, two = await asyncio.gather(
            _start_review("U_concurrency", "finance", "event-concurrency", "Fact"),
            _start_review("U_concurrency", "finance", "event-concurrency", "Fact"),
        )
        assert one is two
        gate.set()
        events = [event async for event in one.follow()]
        assert len(calls) == 1
        event = events[-1]
        assert event is not None and event["type"] == "error"
        from backend.live_review import _runs

        _runs.pop("U_concurrency:finance:event-concurrency", None)

    asyncio.run(scenario())


@pytest.mark.parametrize("outcome", ["insufficient_data", "not_relevant"])
def test_saved_semantic_outcome_is_not_reported_as_pending(client, monkeypatch, outcome):
    from backend.live_review import analysis_pending, analysis_status
    from backend.models import Insight

    card = Insight(id="news:semantic", fields=(), sections=(), followups=())
    monkeypatch.setattr("backend.live_review.get_insight", lambda *args: None)
    monkeypatch.setattr("backend.live_review.insight_for", lambda *args: card)
    monkeypatch.setattr("backend.live_review.published_insights", lambda *args: [])
    calls = []

    def saved(company_id, event_id, role_id):
        calls.append((company_id, event_id, role_id))
        return outcome

    monkeypatch.setattr("backend.live_review.saved_semantic_outcome", saved)
    monkeypatch.setattr("backend.app.known_insight", lambda *args: card)
    assert analysis_status("U_test", "finance", card.id, "Финансы") == outcome
    assert analysis_pending("U_test", "finance", card.id, "Финансы") is False
    result = client.get("/api/insights/news:semantic", params={"directionId": "finance"})
    assert result.status_code == 200 and result.headers["X-Analysis"] == outcome
    assert calls[0] == ("U_test", "news:semantic", "finance")
