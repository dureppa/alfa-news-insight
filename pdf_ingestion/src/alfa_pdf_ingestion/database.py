"""Transactional, idempotent import; no OCR, fetching, search, or review approval."""

from dataclasses import dataclass
from importlib.resources import files

import psycopg
from psycopg.types.json import Jsonb

from alfa_pdf_ingestion.manifest import ValidatedManifest


@dataclass(frozen=True)
class ImportResult:
    document_id: int
    publication_id: int
    processing_result_id: int
    page_count: int
    created_result: bool


def _connect(dsn: str):
    return psycopg.connect(
        dsn, autocommit=True, connect_timeout=10,
        application_name="alfa-pdf-importer",
        options="-c statement_timeout=60000 -c lock_timeout=10000",
    )


def initialize_database(dsn: str) -> None:
    sql = files("alfa_pdf_ingestion").joinpath("sql/001_initial.sql").read_text(encoding="utf-8")
    with _connect(dsn) as connection:
        with connection.transaction():
            # Serialize concurrent initializations, not ordinary document imports.
            connection.execute("SELECT pg_advisory_xact_lock(hashtextextended('alfa.pdf.schema.v1', 0))")
            connection.execute(sql)


def _insert_pages(cursor, result_id: int, pages: list[dict]) -> None:
    cursor.executemany(
        "INSERT INTO pdf_ingestion.pages (processing_result_id, page_number, raw_text) VALUES (%s, %s, %s)",
        ((result_id, page["page_number"], page["text"]) for page in pages),
    )


def import_manifest(dsn: str, manifest: ValidatedManifest) -> ImportResult:
    """Commit a whole validated document, or leave all its writes rolled back."""
    data = manifest.data
    with _connect(dsn) as connection:
        with connection.transaction(), connection.cursor() as cursor:
            cursor.execute(
                "INSERT INTO pdf_ingestion.documents (source_sha256) VALUES (%s) "
                "ON CONFLICT (source_sha256) DO NOTHING RETURNING id",
                (data["source"]["sha256"],),
            )
            row = cursor.fetchone()
            if row is None:
                cursor.execute("SELECT id FROM pdf_ingestion.documents WHERE source_sha256 = %s",
                               (data["source"]["sha256"],))
                row = cursor.fetchone()
            document_id = row[0]

            cursor.execute(
                "INSERT INTO pdf_ingestion.publications (document_id, metadata_sha256, source_metadata) "
                "VALUES (%s, %s, %s) ON CONFLICT (document_id, metadata_sha256) DO NOTHING RETURNING id",
                (document_id, manifest.source_metadata_sha256, Jsonb(data["source"])),
            )
            row = cursor.fetchone()
            if row is None:
                cursor.execute("SELECT id FROM pdf_ingestion.publications "
                               "WHERE document_id = %s AND metadata_sha256 = %s",
                               (document_id, manifest.source_metadata_sha256))
                row = cursor.fetchone()
            publication_id = row[0]

            cursor.execute(
                "INSERT INTO pdf_ingestion.processing_results "
                "(document_id, result_sha256, schema_version, processing_metadata, review_status, quality, page_count) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s) "
                "ON CONFLICT (document_id, result_sha256) DO NOTHING RETURNING id",
                (document_id, manifest.result_sha256, data["schema_version"], Jsonb(data["processing"]),
                 data["review_status"], Jsonb(data["quality"]) if "quality" in data else None, len(data["pages"])),
            )
            row = cursor.fetchone()
            created = row is not None
            if created:
                result_id = row[0]
                _insert_pages(cursor, result_id, data["pages"])
            else:
                cursor.execute("SELECT id FROM pdf_ingestion.processing_results "
                               "WHERE document_id = %s AND result_sha256 = %s",
                               (document_id, manifest.result_sha256))
                result_id = cursor.fetchone()[0]
        # The return happens only after transaction.__exit__ commits successfully.
        return ImportResult(document_id, publication_id, result_id, len(data["pages"]), created)
