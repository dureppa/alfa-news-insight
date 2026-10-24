import asyncio

from backend.live_review import LiveBuffer, ReviewProgress


def test_cells_appear_when_their_text_closes_and_a_rewrite_clears_them() -> None:
    asyncio.run(_cells())


async def _cells() -> None:
    buffer = LiveBuffer()
    progress = ReviewProgress(buffer)
    await progress.begin_analysis()
    await progress.accept_text('{"mechanism":"Влияние на став')
    assert buffer.events == []

    await progress.accept_text('{"mechanism":"Влияние на ставку","text":"Важ')
    assert buffer.events == [{"type": "section", "id": "impact", "body": "Влияние на ставку"}]

    await progress.accept_text(
        '{"mechanism":"Влияние на ставку","text":"Важно компании",'
        '"conditions":[],"missing_company_fields":[],"bank_evidence_ids":[]}'
    )
    assert buffer.events[1] == {
        "type": "section",
        "id": "whyCompany",
        "body": "Важно компании",
    }

    await progress.begin_analysis()
    assert buffer.events[-1] == {
        "type": "reset",
        "ids": ["whyCompany", "impact", "bankPosition", "checkNext", "limitations"],
    }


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
