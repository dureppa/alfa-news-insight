"""The same company/role feed accepts saved PDF facts and web article facts."""

import asyncio
import json
from datetime import date, timedelta
from itertools import pairwise
from pathlib import Path

import psycopg
import pytest
from pydantic import TypeAdapter, ValidationError

from backend.feed import insight_from_event
from recommendations import __main__ as cli
from recommendations.extraction import materialize, update_articles, validate_batch
from recommendations.models import Article, SourceRecord
from recommendations.news import digest
from recommendations.pdf_news import (
    MAX_PART_CHARS,
    PdfCollection,
    PdfSnapshot,
    evidence_location,
    pdf_articles,
    windows,
)
from recommendations.semantic import SemanticSearch
from recommendations.service import RecommendationService
from recommendations.tests.conftest import NOW, MemoryRepository, article, company, extracted
from recommendations.tests.test_extraction import Extractor
from recommendations.tests.test_semantic import MemoryCache, TestEncoder


def snapshot(
    *texts: str,
    published: date | None = date(2026, 10, 21),
    quality: dict[str, object] | None = None,
) -> PdfSnapshot:
    metadata = {
        "original_filename": "bank-bulletin.pdf",
        "sha256": "a" * 64,
        "title": "Банковский обзор",
        "source_url": None,
        "published_at": published.isoformat() if published else None,
    }
    metadata_hash = digest(
        json.dumps(metadata, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    )
    return PdfSnapshot.model_validate(
        {
            "document_id": 1,
            "publication_id": 2,
            "processing_result_id": 3,
            "document_sha256": "a" * 64,
            "metadata_sha256": metadata_hash,
            "result_sha256": "b" * 64,
            "metadata": metadata,
            "schema_version": 2,
            "review_status": "unreviewed",
            "quality": quality or {"ruleset_version": "test", "issues": []},
            "page_count": len(texts),
            "pages": [{"page_number": i, "raw_text": text} for i, text in enumerate(texts, 1)],
        }
    )


def test_short_pdf_is_one_article_and_quotes_keep_their_page_and_ocr_warnings() -> None:
    item, batch = extracted()
    saved = snapshot(
        "Содержание обзора.",
        item.source.text,
        quality={
            "ruleset_version": "test",
            "issues": [
                {
                    "rule_id": "unit-check",
                    "category": "unit",
                    "page_number": 2,
                    "start": 0,
                    "end": 4,
                    "text": "Банк",
                    "message": "Проверить оригинал",
                }
            ],
        },
    )
    articles = pdf_articles(saved, NOW)
    assert len(articles) == 1
    converted = articles[0]
    assert converted.source.text == "Содержание обзора.\n\n" + item.source.text
    assert converted.source.title == "Банковский обзор"
    assert converted.source.pdf is not None and converted.source.pdf.parts == 1
    events = materialize(converted, validate_batch(batch, converted))
    assert all(fact.kind == "event_fact" and fact.page == 2 for fact in events[0].context.facts)
    assert all("Проверить оригинал" in fact.quality_warnings for fact in events[0].context.facts)
    assert all(
        "Текст PDF не прошёл ручную проверку." in fact.quality_warnings
        for fact in events[0].context.facts
    )
    assert events[0].details.status == "occurred"
    assert insight_from_event(events[0], source=converted.source).fields[-1].value == "PDF-документ"


def test_long_pdf_windows_are_bounded_overlap_and_keep_every_character() -> None:
    text = ("Длинный абзац про деятельность предприятий. " * 600) + "\n\n" + "Итоги. " * 2000
    ranges = windows(text)
    assert len(ranges) > 1 and all(end - start <= MAX_PART_CHARS for start, end in ranges)
    assert ranges[0][0] == 0 and ranges[-1][1] == len(text)
    assert all(left[1] > right[0] and left[0] < right[0] for left, right in pairwise(ranges))
    articles = pdf_articles(snapshot(text), NOW)
    assert tuple(item.source.text for item in articles) == tuple(
        text[start:end] for start, end in ranges
    )
    assert all(item.source.pdf and item.source.pdf.pages[0].page_number == 1 for item in articles)
    assert len({item.source.source_id for item in articles}) == len(articles)
    repeated = pdf_articles(snapshot(text), NOW + timedelta(days=1))
    assert [a.source.source_id for a in articles] == [a.source.source_id for a in repeated]


def test_overlapping_windows_do_not_create_distinct_ids_for_identical_events() -> None:
    item, batch = extracted()
    batch = batch.model_copy(
        update={
            "events": tuple(
                event.model_copy(update={"occurred_at": None, "date_quote": None})
                for event in batch.events
            )
        }
    )
    text = "а " * (MAX_PART_CHARS // 2 - 200) + item.source.text + " Конец. " * 2000
    parts = tuple(
        part for part in pdf_articles(snapshot(text), NOW) if item.source.text in part.source.text
    )
    assert len(parts) >= 2
    events = tuple(materialize(part, validate_batch(batch, part))[0] for part in parts)
    assert len({event.event_id for event in events}) == 1


def test_unknown_and_archive_dates_are_not_replaced_by_import_time() -> None:
    item, batch = extracted()
    for published in (None, date(2021, 4, 15)):
        pdf = pdf_articles(snapshot(item.source.text, published=published), NOW)[0]
        assert (pdf.source.published_at.date() if pdf.source.published_at else None) == published
        repo = MemoryRepository()
        record = company()
        repo.companies[record.company_id] = record
        repo.publish_events(pdf, "test", materialize(pdf, batch))
        assert not RecommendationService(repo).recommend_events(record.company_id, as_of=NOW).events
    undated = pdf_articles(snapshot(item.source.text, published=None), NOW)[0].source.pdf
    assert undated is not None
    assert "Дата публикации документа неизвестна." in undated.quality_warnings


def test_mixed_web_and_pdf_events_are_ranked_for_the_same_company_and_role() -> None:
    web, web_batch = extracted("rate")
    source, pdf_batch = extracted("strategy")
    pdf = pdf_articles(snapshot(source.source.text), NOW)[0]
    repo = MemoryRepository()
    record = company()
    repo.companies[record.company_id] = record
    first = Extractor(web_batch)
    second = Extractor(pdf_batch)
    asyncio.run(update_articles(repo, first, (web,)))
    asyncio.run(update_articles(repo, second, (pdf,)))
    repeated = asyncio.run(update_articles(repo, second, (pdf,)))
    assert repeated.llm_calls == 0 and second.calls == 1
    service = RecommendationService(repo)
    finance = service.recommend_events(record.company_id, "finance", as_of=NOW)
    management = service.recommend_events(record.company_id, "management", as_of=NOW)
    assert len(finance.events) == len(management.events) == 2
    assert finance.events[0].event_id == materialize(web, web_batch)[0].event_id
    assert management.events[0].event_id == materialize(pdf, pdf_batch)[0].event_id
    context = service.build_agent_context(
        record.company_id, management.events[0].event_id, "management", as_of=NOW
    )
    assert context.event.facts[0].page == 1
    assert context.bank_materials == ()


def test_corrupt_pages_publication_metadata_and_quality_are_rejected() -> None:
    good = snapshot("Первая.", "Вторая.")
    data = good.model_dump(mode="json")
    for changes in (
        {"pages": data["pages"][:1]},
        {"metadata_sha256": "c" * 64},
        {"schema_version": 1},
    ):
        with pytest.raises(ValidationError):
            PdfSnapshot.model_validate({**data, **changes})
    pdf = pdf_articles(good, NOW)[0]
    with pytest.raises(ValueError, match="absent"):
        evidence_location(pdf.source, "Придуманная цитата")
    page, warnings = evidence_location(pdf.source, "Первая.\n\nВторая.")
    assert page == 1 and "Цитата пересекает границу страниц; указана первая страница." in warnings


def test_web_source_keeps_its_existing_serialized_contract() -> None:
    source = article("Обычная веб-публикация.").source
    payload = source.model_dump(mode="json")
    assert "pdf" not in payload
    assert SourceRecord.model_validate(payload) == source


def test_blank_pdf_does_not_become_a_fake_news_article() -> None:
    assert pdf_articles(snapshot("", "\n"), NOW) == ()


def test_pdf_only_collection_uses_saved_pages_without_fetch_or_llm(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo = MemoryRepository()
    pdf = pdf_articles(snapshot("Текст сохранённого PDF."), NOW)
    monkeypatch.setenv("RECOMMENDATIONS_DATABASE_URL", "dbname=unused_test")
    monkeypatch.setattr(cli, "PostgresRepository", lambda dsn: repo)
    monkeypatch.setattr(
        cli, "collect_pdf_news", lambda dsn, limit, now: PdfCollection(articles=pdf, documents=1)
    )

    def unexpected(*args: object, **kwargs: object) -> None:
        raise AssertionError("Collection must not invoke web fetch or LLM")

    monkeypatch.setattr(cli, "NewsCollector", unexpected)
    monkeypatch.setattr(cli, "LangChainGatewayModel", unexpected)
    path = tmp_path / "combined.json"
    assert cli.main(["collect-news", "--sources", "pdf", "--output", str(path)]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["pdf"]["units_selected"] == result["pdf"]["documents"] == 1
    assert TypeAdapter(tuple[Article, ...]).validate_json(path.read_text()) == pdf
    assert repo.articles[pdf[0].source.source_id].source.pdf is not None


def test_pdf_collection_reuses_the_existing_bank_database_configuration(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from psycopg.conninfo import conninfo_to_dict

    repo = MemoryRepository()
    pdf = pdf_articles(snapshot("Сохранённый банковский материал."), NOW)

    def collect(dsn: str, limit: int, now: object) -> PdfCollection:
        assert conninfo_to_dict(dsn)["dbname"] == "shared_bank_pdfs"
        return PdfCollection(articles=pdf, documents=1)

    monkeypatch.setenv("RECOMMENDATIONS_DATABASE_URL", "dbname=events_test")
    monkeypatch.setenv("BANK_RAG_DATABASE_URL", "dbname=shared_bank_pdfs")
    monkeypatch.setattr(cli, "PostgresRepository", lambda dsn: repo)
    monkeypatch.setattr(cli, "collect_pdf_news", collect)
    assert cli.main(["collect-news", "--sources", "pdf"]) == 0
    assert json.loads(capsys.readouterr().out)["pdf"]["documents"] == 1


def test_unavailable_pdf_source_does_not_discard_fetched_web_news(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo = MemoryRepository()
    web = article("Сохранённая веб-новость.")

    class Collector:
        def __init__(self, client: object) -> None:
            pass

        async def collect(
            self, sources: tuple[str, ...], limit: int
        ) -> tuple[tuple[Article, ...], tuple[str, ...]]:
            assert sources == ("cbr",)
            return (web,), ()

    def unavailable(dsn: str, limit: int, now: object) -> PdfCollection:
        raise psycopg.OperationalError("sensitive DSN must not be printed")

    monkeypatch.setenv("RECOMMENDATIONS_DATABASE_URL", "dbname=unused_test")
    monkeypatch.setattr(cli, "PostgresRepository", lambda dsn: repo)
    monkeypatch.setattr(cli, "NewsCollector", Collector)
    monkeypatch.setattr(cli, "collect_pdf_news", unavailable)
    assert cli.main(["collect-news", "--sources", "cbr", "pdf"]) == 1
    result = capsys.readouterr()
    assert "sensitive" not in result.out + result.err
    assert "pdf:unavailable" in result.out
    assert repo.get_source(web.source.source_id) == web.source


def test_explicit_archive_search_includes_undated_materials_but_never_future_news(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo = MemoryRepository()
    record = company()
    repo.companies[record.company_id] = record
    cache = MemoryCache()
    monkeypatch.setenv("RECOMMENDATIONS_DATABASE_URL", "dbname=unused_test")
    monkeypatch.setattr(cli, "PostgresRepository", lambda dsn: repo)
    monkeypatch.setattr(cli, "LocalE5Encoder", lambda directory: TestEncoder())
    monkeypatch.setattr(
        cli,
        "SemanticSearch",
        lambda encoder, repository: SemanticSearch(encoder, cache),
    )
    items = (
        article("Старый материал", published=NOW - timedelta(days=1000)),
        article("Без даты", published=None),
        article("Будущий материал", published=NOW + timedelta(days=1)),
    )
    path = tmp_path / "all.json"
    path.write_bytes(TypeAdapter[tuple[Article, ...]](tuple[Article, ...]).dump_json(items))
    assert (
        cli.main(
            [
                "search-news",
                "--company-id",
                record.company_id,
                "--articles-file",
                str(path),
                "--as-of",
                NOW.isoformat(),
                "--include-archive",
            ]
        )
        == 0
    )
    report = json.loads(capsys.readouterr().out)
    assert report["include_archive"] is True
    assert {hit["document_id"] for hit in report["hits"]} == {
        item.source.source_id for item in items[:2]
    }
