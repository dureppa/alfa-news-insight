import csv
import os
from pathlib import Path

import psycopg
import pytest
from psycopg.conninfo import conninfo_to_dict

from backend.catalog_import import import_company_rows
from recommendations.companies import REQUIRED_FIELDS, read_companies
from recommendations.storage import PostgresRepository


@pytest.fixture
def catalog_dsn():
    dsn = os.environ.get("BANK_RAG_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("Set BANK_RAG_TEST_DATABASE_URL to a dedicated *_test database")
    if not str(conninfo_to_dict(dsn).get("dbname", "")).endswith("_test"):
        raise ValueError("Catalog tests require a database ending in _test")
    PostgresRepository(dsn).initialize()
    return dsn


def test_streaming_import_matches_ml_normalization_including_separated_duplicates(
    tmp_path: Path, catalog_dsn, monkeypatch
):
    monkeypatch.setattr("backend.catalog_import.BATCH_SIZE", 1)
    path = tmp_path / "companies.csv"
    fields = [*sorted(REQUIRED_FIELDS), "CITY", "FTS_COUNTRY_NAME"]
    base = dict.fromkeys(fields, "0")
    base.update(MAINOKVED_CODE="41.20", MAINOKVED_NAME="Строительство", CITY="Москва")
    rows = [
        {**base, "SYNTHETIC_U": "U_a"},
        {**base, "SYNTHETIC_U": "U_b"},
        {**base, "SYNTHETIC_U": "U_a"},
        {**base, "SYNTHETIC_U": "U_c"},
        {**base, "SYNTHETIC_U": "U_b", "CITY": "Казань"},
    ]
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, delimiter=";")
        writer.writeheader()
        writer.writerows(rows)
    digest, expected = read_companies(path)
    with psycopg.connect(catalog_dsn) as connection, connection.transaction(force_rollback=True):
        assert import_company_rows(path, connection) == 3
        actual = connection.execute(
            "SELECT payload FROM recommendations.companies WHERE snapshot = %s ORDER BY company_id",
            (digest,),
        ).fetchall()
        assert [row[0] for row in actual] == [record.model_dump(mode="json") for record in expected]
        assert connection.execute(
            "SELECT value FROM recommendations.state WHERE name = 'company_snapshot'"
        ).fetchone() == (digest,)


def test_malformed_import_keeps_active_snapshot(tmp_path: Path, catalog_dsn):
    path = tmp_path / "invalid.csv"
    fields = sorted(REQUIRED_FIELDS)
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, delimiter=";")
        writer.writerow(fields)
        writer.writerow(["U_ok" if f == "SYNTHETIC_U" else "0" for f in fields])
        writer.writerow(["missing columns"])
    with psycopg.connect(catalog_dsn) as connection, connection.transaction(force_rollback=True):
        connection.execute(
            "INSERT INTO recommendations.state(name,value) VALUES ('company_snapshot','prior') "
            "ON CONFLICT(name) DO UPDATE SET value = EXCLUDED.value"
        )
        before = connection.execute("SELECT count(*) FROM recommendations.companies").fetchone()
        with pytest.raises(ValueError, match="Malformed CSV row 3"):
            import_company_rows(path, connection)
        assert (
            connection.execute("SELECT count(*) FROM recommendations.companies").fetchone()
            == before
        )
        assert connection.execute(
            "SELECT value FROM recommendations.state WHERE name = 'company_snapshot'"
        ).fetchone() == ("prior",)
