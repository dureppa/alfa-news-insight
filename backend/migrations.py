"""Transactional version tracking for the existing five PostgreSQL schemas."""

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

import psycopg

from backend.models import ApiModel

ROOT = Path(__file__).resolve().parents[1]
CONTRACT_PATH = Path(__file__).with_name("migration_contract.json")
SCHEMAS = ("pdf_ingestion", "bank_rag", "recommendations", "agent_analysis", "app")


class Migration(ApiModel):
    component: str
    version: int
    path: Path

    def checksum(self) -> str:
        return hashlib.sha256(self.path.read_bytes()).hexdigest()


class ColumnContract(ApiModel):
    type_name: str
    not_null: bool
    identity: str
    generated: str
    default: str | None


class TableContract(ApiModel):
    columns: dict[str, ColumnContract]
    constraints: tuple[str, ...]
    indexes: tuple[str, ...]


class SchemaContract(ApiModel):
    tables: dict[str, TableContract]


class MigrationError(RuntimeError):
    pass


def migrations() -> tuple[Migration, ...]:
    directories = {
        "pdf_ingestion": ROOT / "pdf_ingestion/src/alfa_pdf_ingestion/sql",
        "bank_rag": ROOT / "agent/bank_rag/sql",
        "recommendations": ROOT / "recommendations/migrations",
        "agent_analysis": ROOT / "agent/sql",
        "app": ROOT / "backend/migration_sql",
    }
    result = []
    for component, directory in directories.items():
        for path in sorted(directory.glob("[0-9]*_*.sql")):
            version = int(path.name.split("_", 1)[0])
            result.append(Migration(component=component, version=version, path=path))
        versions = [item.version for item in result if item.component == component]
        if not versions or versions != list(range(1, len(versions) + 1)):
            raise MigrationError(f"Непоследовательные версии миграций: {component}.")
    return tuple(result)


def read_contract(connection: psycopg.Connection, schema: str) -> SchemaContract:
    # PostgreSQL omits visible schema names when rendering constraints and defaults.
    # A rolled-back savepoint restores the caller's path, including on query errors.
    with connection.transaction(force_rollback=True):
        connection.execute("SET LOCAL search_path TO pg_catalog, public")
        return _read_contract(connection, schema)


def _read_contract(connection: psycopg.Connection, schema: str) -> SchemaContract:
    rows = connection.execute(
        "SELECT c.relname, a.attname, format_type(a.atttypid,a.atttypmod), "
        "a.attnotnull, a.attidentity, a.attgenerated, pg_get_expr(d.adbin,d.adrelid) "
        "FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
        "JOIN pg_attribute a ON a.attrelid=c.oid "
        "LEFT JOIN pg_attrdef d ON d.adrelid=c.oid AND d.adnum=a.attnum "
        "WHERE n.nspname=%s AND c.relkind IN ('r','p') "
        "AND a.attnum>0 AND NOT a.attisdropped ORDER BY c.relname,a.attnum",
        (schema,),
    ).fetchall()
    tables: dict[str, TableContract] = {}
    columns: dict[str, dict[str, ColumnContract]] = {}
    for table, column, type_name, not_null, identity, generated, default in rows:
        columns.setdefault(table, {})[column] = ColumnContract(
            type_name=type_name,
            not_null=not_null,
            identity=identity,
            generated=generated,
            default=default,
        )
    for table, table_columns in columns.items():
        constraints = connection.execute(
            "SELECT pg_get_constraintdef(c.oid) FROM pg_constraint c "
            "JOIN pg_class t ON t.oid=c.conrelid JOIN pg_namespace n ON n.oid=t.relnamespace "
            "WHERE n.nspname=%s AND t.relname=%s ORDER BY 1",
            (schema, table),
        ).fetchall()
        indexes = connection.execute(
            "SELECT indexdef FROM pg_indexes WHERE schemaname=%s AND tablename=%s ORDER BY 1",
            (schema, table),
        ).fetchall()
        tables[table] = TableContract(
            columns=table_columns,
            constraints=tuple(row[0] for row in constraints),
            indexes=tuple(row[0] for row in indexes),
        )
    return SchemaContract(tables=tables)


def validate_schema(connection: psycopg.Connection, component: str) -> None:
    raw = json.loads(CONTRACT_PATH.read_text())
    expected = SchemaContract.model_validate(raw[component])
    actual = read_contract(connection, component)
    for name, table in expected.tables.items():
        found = actual.tables.get(name)
        if found is None:
            raise MigrationError(f"Несовместимая схема: отсутствует {component}.{name}.")
        for column, contract in table.columns.items():
            if found.columns.get(column) != contract:
                raise MigrationError(f"Несовместимая колонка: {component}.{name}.{column}.")
        if not set(table.constraints).issubset(found.constraints) or not set(
            table.indexes
        ).issubset(found.indexes):
            raise MigrationError(f"Несовместимые ограничения или индексы: {component}.{name}.")


def applied_versions(connection: psycopg.Connection) -> dict[tuple[str, int], str]:
    row = connection.execute("SELECT to_regclass('_alfa_migrations.applied')").fetchone()
    if row is None or row[0] is None:
        return {}
    rows = connection.execute(
        "SELECT component,version,checksum FROM _alfa_migrations.applied ORDER BY component,version"
    ).fetchall()
    return {(component, version): checksum for component, version, checksum in rows}


def verify_history(
    history: dict[tuple[str, int], str],
    selected: tuple[Migration, ...],
    components: tuple[str, ...],
) -> None:
    available = {(item.component, item.version): item.checksum() for item in selected}
    for key, checksum in history.items():
        if key[0] in components and available.get(key) != checksum:
            raise MigrationError(f"Изменена применённая или неизвестна версия: {key[0]}/{key[1]}.")
    for component in components:
        versions = sorted(version for name, version in history if name == component)
        if versions != list(range(1, len(versions) + 1)):
            raise MigrationError(f"Нарушен порядок истории миграций: {component}.")


def apply_migrations(
    connection: psycopg.Connection,
    components: tuple[str, ...] = SCHEMAS,
    *,
    catalog: tuple[Migration, ...] | None = None,
) -> tuple[str, ...]:
    if not components or any(component not in SCHEMAS for component in components):
        raise MigrationError("Неизвестный компонент миграции.")
    selected = tuple(
        item
        for item in (migrations() if catalog is None else catalog)
        if item.component in components
    )
    completed = []
    with connection.transaction():
        connection.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended('alfa.repository.migrations',0))"
        )
        connection.execute("CREATE SCHEMA IF NOT EXISTS _alfa_migrations")
        connection.execute(
            "CREATE TABLE IF NOT EXISTS _alfa_migrations.applied ("
            "component text NOT NULL, version integer NOT NULL CHECK(version>0), "
            "checksum text NOT NULL CHECK(length(checksum)=64), "
            "applied_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY(component,version))"
        )
        history = applied_versions(connection)
        verify_history(history, selected, components)
        for item in selected:
            if (item.component, item.version) in history:
                continue
            connection.execute(item.path.read_text())
            connection.execute(
                "INSERT INTO _alfa_migrations.applied(component,version,checksum) VALUES (%s,%s,%s)",
                (item.component, item.version, item.checksum()),
            )
            completed.append(f"{item.component}/{item.version}")
        for component in components:
            validate_schema(connection, component)
    return tuple(completed)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["apply", "status"])
    parser.add_argument("--component", choices=SCHEMAS, action="append")
    parser.add_argument("--database-env", default="APP_DATABASE_URL")
    args = parser.parse_args()
    dsn = os.environ.get(args.database_env, "").strip()
    if not dsn:
        print(f"Задайте {args.database_env} в окружении.", file=sys.stderr)
        return 1
    components = tuple(args.component) if args.component else SCHEMAS
    try:
        with psycopg.connect(
            dsn, connect_timeout=10, options="-c lock_timeout=30000"
        ) as connection:
            if args.command == "apply":
                completed = apply_migrations(connection, components)
                print(json.dumps({"applied": completed}, ensure_ascii=False))
            else:
                catalog = migrations()
                history = applied_versions(connection)
                verify_history(history, catalog, components)
                for component in components:
                    if any(name == component for name, _ in history):
                        validate_schema(connection, component)
                print(
                    json.dumps(
                        {
                            "migrations": [
                                {
                                    "component": item.component,
                                    "version": item.version,
                                    "applied": (item.component, item.version) in history,
                                }
                                for item in catalog
                                if item.component in components
                            ]
                        },
                        ensure_ascii=False,
                    )
                )
    except (psycopg.Error, MigrationError, OSError, ValueError):
        # Connection errors may contain passwords/hosts; report no DSN or exception text.
        print(
            "Миграции не выполнены: проверьте историю, совместимость схемы и подключение.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
