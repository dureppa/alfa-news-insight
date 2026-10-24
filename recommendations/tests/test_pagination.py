import json
from datetime import timedelta

import pytest

from recommendations import __main__ as cli
from recommendations.pagination import InvalidCursorError, utcnow
from recommendations.semantic import SemanticSearch
from recommendations.service import RecommendationService
from recommendations.tests.conftest import NOW, MemoryRepository, company, populate_events
from recommendations.tests.test_semantic import MemoryCache, TestEncoder


def populated(count: int = 25) -> tuple[MemoryRepository, tuple[str, ...]]:
    repo = MemoryRepository()
    repo.companies["U_UNIT"] = company()
    return repo, populate_events(repo, count)


def test_pages_continue_beyond_ten_with_global_ranks_and_replay() -> None:
    repo, expected = populated(125)
    service = RecommendationService(repo)
    result = service.recommend_event_page("U_UNIT", "finance", as_of=NOW)
    assert [event.rank for event in result.events] == list(range(1, 11))
    assert result.next_cursor
    cursor = result.next_cursor
    replay = service.recommend_event_page("U_UNIT", "finance", cursor=cursor)
    assert replay == RecommendationService(repo).recommend_event_page(
        "U_UNIT", "finance", cursor=cursor
    )
    events = list(result.events)
    while result.next_cursor:
        result = service.recommend_event_page("U_UNIT", "finance", cursor=result.next_cursor)
        assert result.as_of == NOW
        assert 1 <= len(result.events) <= 10
        events.extend(result.events)
    assert tuple(event.event_id for event in events) == expected
    assert [event.rank for event in events] == list(range(1, 126))
    assert len(repo.page_snapshots) == 1


def test_continuation_does_not_rerank_or_include_new_events(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo, expected = populated()
    first = RecommendationService(repo).recommend_event_page("U_UNIT", "finance", as_of=NOW)
    assert first.next_cursor
    old = next(iter(repo.events.values()))
    added = old.model_copy(update={"event_id": "aaa-new"})
    repo.events[(added.event_id, "new-source")] = added
    refreshed = RecommendationService(repo).recommend_event_page("U_UNIT", "finance", as_of=NOW)
    assert refreshed.events[0].event_id == "aaa-new"

    def no_rerank(*_args: object) -> None:
        raise AssertionError("Continuation must read its snapshot")

    monkeypatch.setattr(repo, "list_events", no_rerank)
    second = RecommendationService(repo).recommend_event_page(
        "U_UNIT", "finance", cursor=first.next_cursor
    )
    assert tuple(event.event_id for event in second.events) == expected[10:20]


@pytest.mark.parametrize(
    "changed",
    [
        {"company_id": "U_OTHER"},
        {"role": "risk"},
        {"role": None},
        {"as_of": NOW + timedelta(seconds=1)},
        {"window_days": 60},
        {"ranking": "hybrid"},
    ],
)
def test_cursor_rejects_changed_scope_or_parameters(changed: dict[str, object]) -> None:
    repo, _ = populated()
    service = RecommendationService(repo)
    first = service.recommend_event_page("U_UNIT", "finance", as_of=NOW)
    arguments: dict[str, object] = {
        "company_id": "U_UNIT",
        "role": "finance",
        "cursor": first.next_cursor,
    }
    arguments.update(changed)
    with pytest.raises(InvalidCursorError):
        service.recommend_event_page(**arguments)  # type: ignore[arg-type]


def test_expired_unknown_and_malformed_cursors_fail(monkeypatch: pytest.MonkeyPatch) -> None:
    repo, _ = populated()
    service = RecommendationService(repo)
    first = service.recommend_event_page("U_UNIT", "finance", as_of=NOW)
    assert first.next_cursor
    for cursor in (
        "missing",
        "rec1." + "0" * 32 + ".10",
        first.next_cursor.rsplit(".", 1)[0] + ".0",
        first.next_cursor.rsplit(".", 1)[0] + ".1000",
    ):
        with pytest.raises(InvalidCursorError):
            service.recommend_event_page("U_UNIT", "finance", cursor=cursor)
    later = utcnow() + timedelta(hours=2)
    monkeypatch.setattr("recommendations.pagination.utcnow", lambda: later)
    with pytest.raises(InvalidCursorError):
        service.recommend_event_page("U_UNIT", "finance", cursor=first.next_cursor)


def test_empty_and_exact_page_have_no_cursor_and_direct_links_are_not_capped() -> None:
    repo, ids = populated(10)
    service = RecommendationService(repo)
    assert service.recommend_event_page("U_UNIT", as_of=NOW).next_cursor is None
    assert not repo.page_snapshots
    assert not service.recommend_event_page("U_UNIT", as_of=NOW - timedelta(days=2)).events
    ids = populate_events(repo, 25)
    assert ids[-1] not in {
        event.event_id for event in service.recommend_event_page("U_UNIT", as_of=NOW).events
    }
    assert service.recommend_event("U_UNIT", ids[-1], as_of=NOW) is not None
    assert service.recommend_event("U_UNIT", ids[-1], as_of=NOW + timedelta(days=31)) is None


def test_existing_bounded_read_does_not_require_snapshot_writes() -> None:
    repo, ids = populated()
    result = RecommendationService(repo).recommend_events("U_UNIT", "finance", as_of=NOW)
    assert tuple(event.event_id for event in result.events) == ids[:10]
    assert result.next_cursor is None
    assert not repo.page_snapshots


def test_hybrid_continuation_reuses_scores_without_loading_an_encoder() -> None:
    repo, _ = populated()
    encoder = TestEncoder()
    service = RecommendationService(repo, SemanticSearch(encoder, MemoryCache()))
    first = service.recommend_event_page("U_UNIT", "finance", as_of=NOW, ranking="hybrid")
    assert first.next_cursor and encoder.calls
    second = RecommendationService(repo).recommend_event_page(
        "U_UNIT", "finance", cursor=first.next_cursor, ranking="hybrid"
    )
    assert second.ranking_version == first.ranking_version
    assert second.embedding_model == first.embedding_model
    assert all(event.semantic is not None for event in second.events)


def test_cli_can_continue_a_feed_in_a_new_invocation(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo, ids = populated()
    monkeypatch.setenv("RECOMMENDATIONS_DATABASE_URL", "test-unused")
    monkeypatch.setattr(cli, "PostgresRepository", lambda _dsn: repo)
    arguments = ["recommend", "--company-id", "U_UNIT", "--role", "finance"]
    assert cli.main([*arguments, "--as-of", NOW.isoformat()]) == 0
    first = json.loads(capsys.readouterr().out)
    assert cli.main([*arguments, "--cursor", first["next_cursor"]]) == 0
    second = json.loads(capsys.readouterr().out)
    assert tuple(event["event_id"] for event in second["events"]) == ids[10:20]
    assert second["as_of"] == first["as_of"]
