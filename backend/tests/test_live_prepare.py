"""Учебная компания не запускает платный подбор."""

import asyncio

from backend.live_prepare import _prepare, prepare_company


def test_placeholder_company_skips_preparation(monkeypatch) -> None:
    def fail(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("pipeline")

    monkeypatch.setattr("backend.live_prepare.asyncio.run", fail)
    prepare_company("company-2", "finance")
    prepare_company("", "finance")
    prepare_company("U_1", "unknown")


def test_profile_preparation_does_not_call_the_agent(monkeypatch) -> None:
    class _Event:
        event_id = "event-1"

    class _Ranked:
        def __init__(self) -> None:
            self.events = [_Event()]

    class _Service:
        repository = object()

        def recommend_events(self, *_args: object, **_kwargs: object) -> _Ranked:
            return _Ranked()

    monkeypatch.setattr("backend.live_prepare.recommendation_service", lambda _env: _Service())

    async def fail_analyze(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("agent")

    monkeypatch.setattr("backend.live_prepare.analyze_prepared", fail_analyze)
    asyncio.run(_prepare("U_1", "finance"))
