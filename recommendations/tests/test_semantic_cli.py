import json
from datetime import timedelta
from pathlib import Path

import pytest
from pydantic import TypeAdapter

from recommendations import __main__ as cli
from recommendations.models import Article
from recommendations.storage import PostgresRepository
from recommendations.tests.conftest import NOW, article, company, extracted
from recommendations.tests.test_benchmark import control, profiles, save
from recommendations.tests.test_semantic import MemoryCache, TestEncoder


def test_candidate_export_filters_dates_and_can_be_read_by_update_news(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    cache = MemoryCache()
    monkeypatch.setenv("RECOMMENDATIONS_DATABASE_URL", "test-only-unused")
    monkeypatch.setattr(cli, "LocalE5Encoder", lambda directory: TestEncoder())
    monkeypatch.setattr(PostgresRepository, "get_company", lambda self, key: company(key))
    monkeypatch.setattr(
        PostgresRepository, "get_vectors", lambda self, keys: cache.get_vectors(keys)
    )
    monkeypatch.setattr(
        PostgresRepository, "save_vectors", lambda self, records: cache.save_vectors(records)
    )
    articles = (
        article("Подходящий по времени текст"),
        article("Будущее", published=NOW + timedelta(days=1)),
        article("Старое", published=NOW - timedelta(days=31)),
        article("Без даты", published=None),
    )
    path, output = tmp_path / "articles.json", tmp_path / "candidates.json"
    path.write_bytes(TypeAdapter[tuple[Article, ...]](tuple[Article, ...]).dump_json(articles))
    args = [
        "search-news",
        "--company-id",
        "U_UNIT",
        "--role",
        "finance",
        "--articles-file",
        str(path),
        "--as-of",
        NOW.isoformat(),
        "--output",
        str(output),
    ]
    assert cli.main(args) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["kind"] == "unverified_candidates" and result["audience_role"] == "finance"
    assert [hit["document_id"] for hit in result["hits"]] == [articles[0].source.source_id]
    assert TypeAdapter(tuple[Article, ...]).validate_json(output.read_text()) == (articles[0],)
    assert cli.main(args) == 2  # Existing export is never overwritten.
    capsys.readouterr()
    assert cli.main([*args[: args.index("--as-of")], "--as-of", "2026-10-22T00:00:00"]) == 2


def test_download_command_does_not_need_database_or_key(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("RECOMMENDATIONS_DATABASE_URL", raising=False)
    monkeypatch.delenv("ALFA_LLM_API_KEY", raising=False)
    monkeypatch.setattr(cli, "download_encoder", lambda directory, client: 0)
    assert cli.main(["download-encoder", "--encoder-dir", str(tmp_path)]) == 0
    assert json.loads(capsys.readouterr().out) == {"downloaded_assets": 0}


def test_existing_benchmark_cli_still_evaluates_without_local_encoder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    item, batch = extracted()
    repo = profiles()
    save(repo, item, batch)
    monkeypatch.setenv("RECOMMENDATIONS_DATABASE_URL", "test-only-unused")
    monkeypatch.setattr(cli, "PostgresRepository", lambda dsn: repo)
    benchmark, articles = tmp_path / "benchmark.json", tmp_path / "articles.json"
    benchmark.write_text(control(item).model_dump_json())
    articles.write_bytes(TypeAdapter[tuple[Article, ...]](tuple[Article, ...]).dump_json((item,)))
    assert cli.main(["evaluate-benchmark", str(benchmark), "--articles-file", str(articles)]) == 0
    assert json.loads(capsys.readouterr().out)["positive_pairs"] == 1
