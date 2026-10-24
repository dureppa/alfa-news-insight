"""Transactional, idempotent import; no OCR, fetching, search, or review approval."""

import re
from dataclasses import dataclass
from importlib.resources import files

import psycopg
from psycopg.types.json import Jsonb

from alfa_pdf_ingestion.manifest import (
    ManifestError,
    ValidatedManifest,
    canonical_sha256,
    manifest_processing_profile,
    validate_manifest_data,
)


@dataclass(frozen=True)
class ImportResult:
    document_id: int
    publication_id: int
    processing_result_id: int
    page_count: int
    created_result: bool


@dataclass(frozen=True)
class ProcessedResult:
    document_id: int
    processing_result_id: int
    result_sha256: str
    page_count: int


def database_error_message(exc: psycopg.Error) -> str:
    """Never include a driver message or DSN, even for malformed connection options."""
    state = exc.sqlstate
    suffix = (
        f" SQLSTATE={state}."
        if isinstance(state, str) and re.fullmatch(r"[0-9A-Z]{5}", state)
        else ""
    )
    return "Ошибка PostgreSQL: проверьте соединение, права и init." + suffix


def _connect(dsn: str):
    return psycopg.connect(
        dsn,
        autocommit=True,
        connect_timeout=10,
        application_name="alfa-pdf-importer",
        options="-c statement_timeout=60000 -c lock_timeout=10000",
    )


def initialize_database(dsn: str) -> None:
    sql = files("alfa_pdf_ingestion").joinpath("sql/001_initial.sql").read_text(encoding="utf-8")
    with _connect(dsn) as connection, connection.transaction():
        # Serialize concurrent initializations, not ordinary document imports.
        connection.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended('alfa.pdf.schema.v1', 0))"
        )
        connection.execute(sql)
        connection.execute(
            files("alfa_pdf_ingestion").joinpath("sql/002_layout.sql").read_text(encoding="utf-8")
        )


def _insert_pages(cursor, result_id: int, pages: list[dict]) -> None:
    cursor.executemany(
        "INSERT INTO pdf_ingestion.pages (processing_result_id, page_number, raw_text) VALUES (%s, %s, %s)",
        ((result_id, page["page_number"], page["text"]) for page in pages),
    )


def _publication_id(cursor, document_id: int, manifest: ValidatedManifest) -> int:
    cursor.execute(
        "INSERT INTO pdf_ingestion.publications (document_id, metadata_sha256, source_metadata) "
        "VALUES (%s, %s, %s) ON CONFLICT (document_id, metadata_sha256) DO NOTHING RETURNING id",
        (document_id, manifest.source_metadata_sha256, Jsonb(manifest.data["source"])),
    )
    row = cursor.fetchone()
    if row is None:
        cursor.execute(
            "SELECT id FROM pdf_ingestion.publications "
            "WHERE document_id = %s AND metadata_sha256 = %s",
            (document_id, manifest.source_metadata_sha256),
        )
        row = cursor.fetchone()
    return row[0]


def _lookup_processing(source: dict, profile: dict) -> dict:
    # Reuse the same field/type validation as file import, without claiming that
    # this synthetic page is a result or that source bytes have been verified here.
    if not isinstance(source, dict) or not isinstance(profile, dict):
        raise ManifestError("Нужны метаданные исходника и профиль обработки.")
    processing = {
        key: value
        for key, value in profile.items()
        if key not in {"schema_version", "ruleset_version"}
    }
    probe = {
        "schema_version": profile.get("schema_version"),
        "source": source,
        "processing": {**processing, "processed_at": "1970-01-01T00:00:00+00:00"},
        "review_status": "unreviewed",
        "pages": [{"page_number": 1, "text": ""}],
    }
    if profile.get("schema_version") == 2:
        probe["quality"] = {"ruleset_version": profile.get("ruleset_version"), "issues": []}
    validate_manifest_data(probe)
    if canonical_sha256(manifest_processing_profile(probe)) != canonical_sha256(profile):
        raise ManifestError("Неполный или неизвестный профиль обработки.")
    return processing


def _read_processed_result(
    cursor,
    source: dict,
    profile: dict,
    processing: dict,
    *,
    processing_result_id: int | None = None,
    result_sha256: str | None = None,
):
    query = (
        "SELECT d.id, r.id, r.result_sha256, r.page_count, r.schema_version, "
        "r.processing_metadata, r.review_status, r.quality "
        "FROM pdf_ingestion.documents d JOIN pdf_ingestion.processing_results r ON r.document_id = d.id "
        "WHERE d.source_sha256 = %s AND r.schema_version = %s "
        "AND (r.processing_metadata - 'processed_at') = %s "
        "AND (r.quality ->> 'ruleset_version') IS NOT DISTINCT FROM %s "
    )
    params = [
        source["sha256"],
        profile["schema_version"],
        Jsonb(processing),
        profile["ruleset_version"],
    ]
    if processing_result_id is not None:
        query += "AND r.id = %s AND r.result_sha256 = %s "
        params.extend((processing_result_id, result_sha256))
    cursor.execute(query + "ORDER BY r.id DESC LIMIT 1 FOR SHARE OF d, r", params)
    row = cursor.fetchone()
    if row is None:
        return None
    document_id, result_id, stored_hash, page_count, schema, metadata, review, quality = row
    cursor.execute(
        "SELECT page_number, raw_text FROM pdf_ingestion.pages "
        "WHERE processing_result_id = %s ORDER BY page_number FOR SHARE",
        (result_id,),
    )
    pages = [{"page_number": number, "text": text} for number, text in cursor.fetchall()]
    if len(pages) != page_count:
        raise ManifestError("Результат PostgreSQL неполон: число страниц не совпадает.")
    data = {
        "schema_version": schema,
        "source": dict(source),
        "processing": metadata,
        "review_status": review,
        "pages": pages,
    }
    if schema == 2:
        data["quality"] = quality
    elif quality is not None:
        raise ManifestError("У результата schema_version=1 не должно быть отчёта качества.")
    manifest = validate_manifest_data(data)
    if canonical_sha256(manifest_processing_profile(data)) != canonical_sha256(profile):
        raise ManifestError("Профиль результата PostgreSQL не соответствует запросу.")
    if manifest.result_sha256 != stored_hash:
        raise ManifestError("Контрольная сумма результата PostgreSQL не совпала.")
    return ProcessedResult(document_id, result_id, stored_hash, page_count), manifest


def find_processed_result(dsn: str, source: dict, profile: dict) -> ProcessedResult | None:
    """Read and verify the latest matching DB result before deciding whether to OCR."""
    processing = _lookup_processing(source, profile)
    with _connect(dsn) as connection, connection.transaction(), connection.cursor() as cursor:
        cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        found = _read_processed_result(cursor, source, profile, processing)
        return found[0] if found is not None else None


def reuse_processed_result(
    dsn: str, source: dict, profile: dict, *, processing_result_id: int, result_sha256: str
) -> ImportResult:
    """Revalidate the exact saved reference and bind only its current publication."""
    if (
        type(processing_result_id) is not int
        or processing_result_id <= 0
        or not isinstance(result_sha256, str)
        or not re.fullmatch(r"[0-9a-f]{64}", result_sha256)
    ):
        raise ManifestError("Некорректная ссылка на результат PostgreSQL.")
    processing = _lookup_processing(source, profile)
    with _connect(dsn) as connection:
        with connection.transaction(), connection.cursor() as cursor:
            cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            found = _read_processed_result(
                cursor,
                source,
                profile,
                processing,
                processing_result_id=processing_result_id,
                result_sha256=result_sha256,
            )
            if found is None:
                raise ManifestError("Сохранённый результат PostgreSQL отсутствует или изменился.")
            result, manifest = found
            publication_id = _publication_id(cursor, result.document_id, manifest)
        return ImportResult(
            result.document_id,
            publication_id,
            result.processing_result_id,
            result.page_count,
            False,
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
                cursor.execute(
                    "SELECT id FROM pdf_ingestion.documents WHERE source_sha256 = %s",
                    (data["source"]["sha256"],),
                )
                row = cursor.fetchone()
            document_id = row[0]

            publication_id = _publication_id(cursor, document_id, manifest)

            cursor.execute(
                "INSERT INTO pdf_ingestion.processing_results "
                "(document_id, result_sha256, schema_version, processing_metadata, review_status, quality, page_count) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s) "
                "ON CONFLICT (document_id, result_sha256) DO NOTHING RETURNING id",
                (
                    document_id,
                    manifest.result_sha256,
                    data["schema_version"],
                    Jsonb(data["processing"]),
                    data["review_status"],
                    Jsonb(data["quality"]) if "quality" in data else None,
                    len(data["pages"]),
                ),
            )
            row = cursor.fetchone()
            created = row is not None
            if created:
                result_id = row[0]
                _insert_pages(cursor, result_id, data["pages"])
            else:
                cursor.execute(
                    "SELECT id FROM pdf_ingestion.processing_results "
                    "WHERE document_id = %s AND result_sha256 = %s",
                    (document_id, manifest.result_sha256),
                )
                result_id = cursor.fetchone()[0]
        # The return happens only after transaction.__exit__ commits successfully.
        return ImportResult(document_id, publication_id, result_id, len(data["pages"]), created)
