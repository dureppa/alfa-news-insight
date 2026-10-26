"""Bounded-memory CSV import using the existing recommendation normalizer."""

import csv
import hashlib
from pathlib import Path

import psycopg
from psycopg.types.json import Json

from recommendations.companies import REQUIRED_FIELDS, normalize_company

BATCH_SIZE = 200


def import_company_rows(path: Path, connection: psycopg.Connection) -> int:
    """Keep duplicate groups and atomically switch the active snapshot after all writes."""
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    count = 0
    with connection.transaction():
        connection.execute(
            "CREATE TEMP TABLE catalog_import_rows "
            "(line_number bigint, company_id text, payload json) ON COMMIT DROP"
        )
        with path.open(encoding="utf-8-sig", newline="") as stream, connection.cursor() as writer:
            reader = csv.DictReader(stream, delimiter=";")
            if not REQUIRED_FIELDS.issubset(reader.fieldnames or ()):
                raise ValueError("Company CSV is missing required columns")
            with writer.copy("COPY catalog_import_rows FROM STDIN") as copy:
                for line, raw in enumerate(reader, start=2):
                    if None in raw or any(value is None for value in raw.values()):
                        raise ValueError(f"Malformed CSV row {line}")
                    if not raw["SYNTHETIC_U"].strip():
                        raise ValueError(f"Missing company ID at row {line}")
                    copy.write_row((line, raw["SYNTHETIC_U"], Json(raw)))
        # JSON (not JSONB) retains source key order, including the source.text serialization.
        with connection.cursor(name="catalog_groups") as groups, connection.cursor() as writer:
            groups.itersize = BATCH_SIZE
            groups.execute(
                "SELECT company_id, json_agg(json_build_array(line_number, payload) "
                "ORDER BY line_number) FROM catalog_import_rows "
                "GROUP BY company_id ORDER BY min(line_number)"
            )
            while rows := groups.fetchmany(BATCH_SIZE):
                records = [
                    normalize_company(company_id, raw_rows, digest, path.name)
                    for company_id, raw_rows in rows
                ]
                writer.executemany(
                    "INSERT INTO recommendations.companies "
                    "(snapshot, company_id, source_id, payload) VALUES (%s, %s, %s, %s::jsonb) "
                    "ON CONFLICT (snapshot, company_id) DO UPDATE SET payload = EXCLUDED.payload",
                    (
                        (
                            digest,
                            record.company_id,
                            record.source.source_id,
                            record.model_dump_json(),
                        )
                        for record in records
                    ),
                )
                count += len(records)
        connection.execute(
            "INSERT INTO recommendations.state (name, value) VALUES ('company_snapshot', %s) "
            "ON CONFLICT (name) DO UPDATE SET value = EXCLUDED.value",
            (digest,),
        )
    return count
