"""Append-only layout results bound to an existing raw processing version."""

from dataclasses import dataclass

from psycopg.types.json import Jsonb

from alfa_pdf_ingestion.database import _connect
from alfa_pdf_ingestion.layout import layout_sha256, validate_layout
from alfa_pdf_ingestion.manifest import (
    ManifestError,
    ValidatedManifest,
    canonical_sha256,
    validate_manifest_data,
)


@dataclass(frozen=True)
class LayoutImportResult:
    layout_result_id: int
    processing_result_id: int
    created: bool


def import_layout(dsn: str, data: dict, parent: ValidatedManifest) -> LayoutImportResult:
    validate_layout(data, parent)
    with _connect(dsn) as connection, connection.transaction():
        row = connection.execute(
            "SELECT r.id,r.page_count,r.schema_version,r.processing_metadata,r.quality,r.review_status FROM pdf_ingestion.processing_results r "
            "JOIN pdf_ingestion.documents d ON d.id=r.document_id "
            "WHERE r.result_sha256=%s AND d.source_sha256=%s FOR SHARE OF r",
            (parent.result_sha256, data["source_sha256"]),
        ).fetchone()
        if row is None or row[1] != len(data["pages"]):
            raise ManifestError("Сначала импортируйте исходную версию document.json в PostgreSQL.")
        parent_id = row[0]
        raw = connection.execute(
            "SELECT page_number,raw_text FROM pdf_ingestion.pages WHERE processing_result_id=%s ORDER BY page_number FOR SHARE",
            (parent_id,),
        ).fetchall()
        if raw != [(p["page_number"], p["raw_text"]) for p in data["pages"]]:
            raise ManifestError("Сырые страницы PostgreSQL не соответствуют координатному слою.")
        stored_parent = {
            "schema_version": row[2],
            "source": parent.data["source"],
            "processing": row[3],
            "review_status": row[5],
            "pages": [{"page_number": number, "text": text} for number, text in raw],
        }
        if row[2] == 2:
            stored_parent["quality"] = row[4]
        if validate_manifest_data(stored_parent).result_sha256 != parent.result_sha256:
            raise ManifestError("Исходная версия PostgreSQL изменена.")
        digest = layout_sha256(data)
        inserted = connection.execute(
            "INSERT INTO pdf_ingestion.layout_results(processing_result_id,layout_sha256,profile_sha256,payload) "
            "VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING id",
            (parent_id, digest, canonical_sha256(data["profile"]), Jsonb(data)),
        ).fetchone()
        if inserted:
            return LayoutImportResult(inserted[0], parent_id, True)
        stored = connection.execute(
            "SELECT id,payload FROM pdf_ingestion.layout_results WHERE processing_result_id=%s AND layout_sha256=%s",
            (parent_id, digest),
        ).fetchone()
        if stored is None or layout_sha256(stored[1]) != digest:
            raise ManifestError("Сохранённый координатный результат изменён.")
        return LayoutImportResult(stored[0], parent_id, False)
