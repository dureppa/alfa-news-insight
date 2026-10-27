"""Migrations preserve legacy records, reject drift, and serialize competing deploys."""

import json
import os
import subprocess
import sys
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from backend.migrations import (
    Migration,
    MigrationError,
    applied_versions,
    apply_migrations,
    migrations,
)


@pytest.fixture
def migration_database() -> Iterator[tuple[str, psycopg.Connection]]:
    dsn = os.environ.get("APP_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("Set APP_TEST_DATABASE_URL to a separate *_test database")
    params = conninfo_to_dict(dsn)
    assert str(params.get("dbname", "")).endswith("_test")
    name = f"migrations_{uuid4().hex[:12]}_test"
    with psycopg.connect(dsn, autocommit=True) as owner:
        owner.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        target = make_conninfo("", **{**params, "dbname": name})
        try:
            with psycopg.connect(target, autocommit=True) as connection:
                yield target, connection
        finally:
            owner.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(name)))


def test_fresh_database_and_repeat_have_exactly_one_history_record_per_version(migration_database):
    _, connection = migration_database
    assert len(apply_migrations(connection)) == 7
    history = applied_versions(connection)
    assert len(history) == 7
    assert apply_migrations(connection) == ()
    assert applied_versions(connection) == history


@pytest.mark.parametrize(
    "search_path",
    ["public", "pdf_ingestion, public", "app, bank_rag, pdf_ingestion, public"],
)
def test_adopting_legacy_schema_preserves_profile_and_note(
    migration_database: tuple[str, psycopg.Connection], search_path: str
) -> None:
    _, connection = migration_database
    for item in migrations():
        connection.execute(item.path.read_text())
    connection.execute("ALTER TABLE app.profiles DROP COLUMN avatar_id")
    connection.execute(
        "INSERT INTO app.profiles(id,name,direction_id,direction_name) "
        "VALUES ('legacy','Migration fixture','finance','Finance')"
    )
    connection.execute(
        "INSERT INTO app.personal_notes(id,profile_id,title,body) "
        "VALUES ('legacy-note','legacy','Preserve','Original text')"
    )
    connection.execute("SELECT set_config('search_path', %s, false)", (search_path,))
    assert applied_versions(connection) == {}
    apply_migrations(connection)
    assert len(applied_versions(connection)) == 7
    assert connection.execute("SHOW search_path").fetchone() == (search_path,)
    assert connection.execute("SELECT name,avatar_id FROM app.profiles").fetchone() == (
        "Migration fixture",
        0,
    )
    assert connection.execute("SELECT body FROM app.personal_notes").fetchone() == (
        "Original text",
    )


def test_contract_rejects_foreign_key_to_same_named_table_in_another_schema(
    migration_database: tuple[str, psycopg.Connection],
) -> None:
    _, connection = migration_database
    for item in migrations():
        connection.execute(item.path.read_text())
    connection.execute("CREATE TABLE public.publications(id bigint PRIMARY KEY)")
    connection.execute("ALTER TABLE bank_rag.sources DROP CONSTRAINT sources_publication_id_fkey")
    connection.execute(
        "ALTER TABLE bank_rag.sources ADD FOREIGN KEY (publication_id) "
        "REFERENCES public.publications(id)"
    )
    connection.execute("SET search_path TO public, pdf_ingestion")
    with pytest.raises(MigrationError, match=r"Несовместимые ограничения.*bank_rag\.sources"):
        apply_migrations(connection)
    assert applied_versions(connection) == {}
    assert connection.execute("SHOW search_path").fetchone() == ("public, pdf_ingestion",)


def test_status_accepts_applied_schema_with_custom_search_path(
    migration_database: tuple[str, psycopg.Connection],
) -> None:
    dsn, connection = migration_database
    apply_migrations(connection)
    connection.execute(
        sql.SQL("ALTER DATABASE {} SET search_path TO pdf_ingestion, public").format(
            sql.Identifier(connection.info.dbname)
        )
    )
    result = subprocess.run(
        [sys.executable, "-m", "backend.migrations", "status"],
        env={**os.environ, "APP_DATABASE_URL": dsn},
        capture_output=True,
        text=True,
        check=True,
        cwd=Path(__file__).resolve().parents[2],
    )
    report = json.loads(result.stdout)
    assert len(report["migrations"]) == 7
    assert all(item["applied"] for item in report["migrations"])


def test_incompatible_legacy_column_does_not_record_a_successful_migration(migration_database):
    _, connection = migration_database
    for item in migrations():
        if item.component == "app":
            connection.execute(item.path.read_text())
    connection.execute("ALTER TABLE app.profiles ALTER COLUMN name TYPE integer USING 1")
    with pytest.raises(MigrationError, match=r"Несовместимая колонка: app\.profiles\.name"):
        apply_migrations(connection, ("app",))
    assert applied_versions(connection) == {}


def test_applied_sql_cannot_be_silently_replaced(migration_database, tmp_path: Path):
    _, connection = migration_database
    apply_migrations(connection)
    replacement = tmp_path / "001_initial.sql"
    replacement.write_text("SELECT 1;")
    catalog = tuple(
        item.model_copy(update={"path": replacement})
        if item.component == "app" and item.version == 1
        else item
        for item in migrations()
    )
    with pytest.raises(MigrationError, match="Изменена применённая"):
        apply_migrations(connection, catalog=catalog)
    assert len(applied_versions(connection)) == 7


def test_failed_new_migration_rolls_back_its_ddl_and_history(migration_database, tmp_path: Path):
    _, connection = migration_database
    apply_migrations(connection)
    path = tmp_path / "003_failure.sql"
    path.write_text("CREATE TABLE app.must_rollback(id integer); SELECT 1/0;")
    catalog = (*migrations(), Migration(component="app", version=3, path=path))
    with pytest.raises(psycopg.errors.DivisionByZero):
        apply_migrations(connection, catalog=catalog)
    assert connection.execute("SELECT to_regclass('app.must_rollback')").fetchone() == (None,)
    assert ("app", 3) not in applied_versions(connection)


def test_unknown_newer_version_is_rejected(migration_database):
    _, connection = migration_database
    apply_migrations(connection)
    connection.execute(
        "UPDATE _alfa_migrations.applied SET version=99 WHERE component='app' AND version=2"
    )
    with pytest.raises(MigrationError, match="неизвестна версия"):
        apply_migrations(connection)


def test_two_concurrent_initializations_apply_each_version_once(migration_database):
    dsn, connection = migration_database

    def apply() -> tuple[str, ...]:
        with psycopg.connect(dsn, autocommit=True) as other:
            return apply_migrations(other)

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _: apply(), range(2)))
    assert sorted(len(result) for result in results) == [0, 7]
    assert len(applied_versions(connection)) == 7


def test_status_reports_pending_versions_without_creating_a_ledger(migration_database):
    dsn, connection = migration_database
    result = subprocess.run(
        [sys.executable, "-m", "backend.migrations", "status"],
        env={**os.environ, "APP_DATABASE_URL": dsn},
        capture_output=True,
        text=True,
        check=True,
        cwd=Path(__file__).resolve().parents[2],
    )
    report = json.loads(result.stdout)
    assert len(report["migrations"]) == 7
    assert not any(item["applied"] for item in report["migrations"])
    assert "local-test-only" not in result.stdout + result.stderr
    assert connection.execute("SELECT to_regnamespace('_alfa_migrations')").fetchone() == (None,)
