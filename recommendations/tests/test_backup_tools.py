"""Restore only a tiny *_test database into a uniquely named temporary database."""

import os
import subprocess
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from recommendations.storage import PostgresRepository
from recommendations.tests.conftest import article

pytest_plugins = ["recommendations.tests.test_postgres"]


def test_backup_restore_roundtrip_refuses_overwrite_and_detects_corruption(
    postgres: PostgresRepository,
    tmp_path: Path,
) -> None:
    container = os.environ.get("BACKUP_TEST_POSTGRES_CONTAINER")
    if not container:
        pytest.skip("Set BACKUP_TEST_POSTGRES_CONTAINER for Docker backup integration")
    params = conninfo_to_dict(os.environ["RECOMMENDATIONS_TEST_DATABASE_URL"])
    database = str(params["dbname"])
    assert database.endswith("_test")
    target = "backup_restore_" + uuid4().hex[:12] + "_test"
    env = {
        **os.environ,
        "POSTGRES_CONTAINER": container,
        "DB_NAME": database,
        "DB_USER": str(params.get("user", "pdf_ingestion")),
    }
    root = Path(__file__).resolve().parents[2]
    archive = tmp_path / "copy.dump"
    original = article("Кредитные ставки. Тест восстановления кириллицы.")
    postgres.save_article(original)

    def run(script: str, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", str(root / "ops" / script), *args],
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )

    result = run("backup-db.sh", str(archive))
    assert result.returncode == 0, result.stderr
    assert archive.stat().st_mode & 0o077 == 0
    assert run("backup-db.sh", str(archive)).returncode != 0
    try:
        result = run("restore-db.sh", str(archive), target)
        assert result.returncode == 0, result.stderr
        target_dsn = make_conninfo("", **{**params, "dbname": target})
        copy = PostgresRepository(target_dsn)
        assert copy.get_source(original.source.source_id) == original.source
        again = run("restore-db.sh", str(archive), target)
        assert again.returncode != 0 and "not empty" in again.stderr
        assert copy.get_source(original.source.source_id) == original.source
        bad = tmp_path / "broken.dump"
        bad.write_bytes(archive.read_bytes() + b"changed")
        Path(str(bad) + ".sha256").write_bytes(Path(str(archive) + ".sha256").read_bytes())
        corrupt = run("restore-db.sh", str(bad), target)
        assert corrupt.returncode != 0 and "checksum" in corrupt.stderr
    finally:
        # Only the UUID-named database created by this test is removed.
        with psycopg.connect(
            make_conninfo("", **{**params, "dbname": "postgres"}), autocommit=True
        ) as c:
            c.execute(
                psycopg.sql.SQL("DROP DATABASE IF EXISTS {}").format(psycopg.sql.Identifier(target))
            )
