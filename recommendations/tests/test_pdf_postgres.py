"""Read the teammate's real SQL schema; never mutate parser tables during collection."""

import asyncio
import os
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest
from psycopg.types.json import Jsonb

from recommendations.extraction import update_articles
from recommendations.pdf_news import PdfSnapshot, collect_pdf_news
from recommendations.service import RecommendationService
from recommendations.storage import PostgresRepository
from recommendations.tests.conftest import NOW, company, extracted
from recommendations.tests.test_extraction import Extractor
from recommendations.tests.test_pdf_news import snapshot


@pytest.fixture
def pdf_database() -> Iterator[tuple[str, PostgresRepository]]:
    dsn = os.environ.get("RECOMMENDATIONS_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("Set RECOMMENDATIONS_TEST_DATABASE_URL for PDF SQL integration")
    with psycopg.connect(dsn) as connection:
        row = connection.execute("SELECT current_database()").fetchone()
        if not row or not str(row[0]).endswith("_test"):
            pytest.fail("Integration database name must end in _test")
        connection.execute("DROP SCHEMA IF EXISTS recommendations CASCADE")
        connection.execute("DROP SCHEMA IF EXISTS pdf_ingestion CASCADE")
        schema = (
            Path(__file__).resolve().parents[2]
            / "pdf_ingestion/src/alfa_pdf_ingestion/sql/001_initial.sql"
        )
        connection.execute(schema.read_text())
    repository = PostgresRepository(dsn)
    repository.initialize()
    yield dsn, repository
    with psycopg.connect(dsn) as connection:
        connection.execute("DROP SCHEMA recommendations CASCADE")
        connection.execute("DROP SCHEMA pdf_ingestion CASCADE")


def save_processing(connection: psycopg.Connection, document_id: int, saved: PdfSnapshot) -> int:
    row = connection.execute(
        "INSERT INTO pdf_ingestion.processing_results "
        "(document_id, result_sha256, schema_version, processing_metadata, review_status, quality, page_count) "
        "VALUES (%s, %s, %s, '{}'::jsonb, 'unreviewed', %s, %s) RETURNING id",
        (
            document_id,
            saved.result_sha256,
            saved.schema_version,
            Jsonb(saved.quality.model_dump(mode="json")) if saved.quality else None,
            saved.page_count,
        ),
    ).fetchone()
    assert row is not None
    result_id = int(row[0])
    with connection.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO pdf_ingestion.pages (processing_result_id, page_number, raw_text) VALUES (%s, %s, %s)",
            ((result_id, page.page_number, page.raw_text) for page in saved.pages),
        )
    return result_id


def save_document(connection: psycopg.Connection, saved: PdfSnapshot) -> int:
    row = connection.execute(
        "INSERT INTO pdf_ingestion.documents (source_sha256) VALUES (%s) RETURNING id",
        (saved.document_sha256,),
    ).fetchone()
    assert row is not None
    document_id = int(row[0])
    connection.execute(
        "INSERT INTO pdf_ingestion.publications (document_id, metadata_sha256, source_metadata) "
        "VALUES (%s, %s, %s)",
        (document_id, saved.metadata_sha256, Jsonb(saved.metadata.model_dump(mode="json"))),
    )
    save_processing(connection, document_id, saved)
    return document_id


def test_latest_saved_pdf_and_web_article_share_one_ranked_feed(
    pdf_database: tuple[str, PostgresRepository],
) -> None:
    dsn, repository = pdf_database
    web, web_batch = extracted("rate")
    source, pdf_batch = extracted("strategy")
    corrected = snapshot(source.source.text).model_copy(update={"result_sha256": "c" * 64})
    with psycopg.connect(dsn) as connection:
        document_id = save_document(connection, snapshot("Старая версия OCR."))
        latest_id = save_processing(connection, document_id, corrected)
    result = collect_pdf_news(dsn, 20, NOW)
    assert result.documents == 1 and result.errors == ()
    assert len(result.articles) == 1
    pdf = result.articles[0]
    assert pdf.source.pdf is not None
    assert pdf.source.pdf.processing_result_id == latest_id
    assert pdf.source.text == source.source.text
    record = company()
    repository.save_companies(record.source.file_sha256 or "unit", (record,))
    asyncio.run(update_articles(repository, Extractor(web_batch), (web,)))
    extractor = Extractor(pdf_batch)
    asyncio.run(update_articles(repository, extractor, (pdf,)))
    repeated = asyncio.run(
        update_articles(repository, extractor, collect_pdf_news(dsn, 20, NOW).articles)
    )
    assert repeated.reused == 1 and repeated.llm_calls == 0 and extractor.calls == 1
    service = RecommendationService(repository)
    finance = service.recommend_events(record.company_id, "finance", as_of=NOW)
    management = service.recommend_events(record.company_id, "management", as_of=NOW)
    assert len(finance.events) == len(management.events) == 2
    assert finance.events[0].event_id != management.events[0].event_id
    context = service.build_agent_context(
        record.company_id, management.events[0].event_id, "management", as_of=NOW
    )
    assert context.event.facts[0].page == 1
    assert service.get_source(context.event.facts[0].source_id) == pdf.source
    with psycopg.connect(dsn) as connection:
        assert connection.execute(
            "SELECT count(*) FROM pdf_ingestion.processing_results"
        ).fetchone() == (2,)
        assert connection.execute(
            "SELECT raw_text FROM pdf_ingestion.pages ORDER BY processing_result_id"
        ).fetchall() == [("Старая версия OCR.",), (source.source.text,)]


def test_missing_schema_and_corrupt_pdf_are_reported_without_fabricated_articles(
    pdf_database: tuple[str, PostgresRepository],
) -> None:
    dsn, _repository = pdf_database
    with psycopg.connect(dsn) as connection:
        document_id = save_document(connection, snapshot("Текст страницы."))
        connection.execute(
            "UPDATE pdf_ingestion.publications SET metadata_sha256 = %s WHERE document_id = %s",
            ("f" * 64, document_id),
        )
    result = collect_pdf_news(dsn, 20, NOW)
    assert result.documents == 1 and not result.articles
    assert result.errors == ("pdf:invalid_saved_document",)
    with psycopg.connect(dsn) as connection:
        connection.execute("DROP SCHEMA pdf_ingestion CASCADE")
    missing = collect_pdf_news(dsn, 20, NOW)
    assert missing.errors == ("pdf:schema_missing",) and not missing.articles
    with psycopg.connect(dsn) as connection:
        connection.execute("CREATE SCHEMA pdf_ingestion")
