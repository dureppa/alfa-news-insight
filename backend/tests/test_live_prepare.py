"""Учебная компания не запускает платный подбор."""

from backend.live_prepare import prepare_company


def test_placeholder_company_skips_preparation(monkeypatch) -> None:
    def fail(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("pipeline")

    monkeypatch.setattr("backend.live_prepare.asyncio.run", fail)
    prepare_company("company-2", "finance")
    prepare_company("", "finance")
    prepare_company("U_1", "unknown")
