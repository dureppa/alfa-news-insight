"""Async PostgreSQL storage of completed immutable run snapshots."""

import hashlib
import json
from pathlib import Path
from uuid import UUID

import psycopg
from psycopg import AsyncConnection
from psycopg.types.json import Jsonb
from pydantic import SecretStr, ValidationError

from agent.run_records import RunSnapshot


class RunStorageError(RuntimeError):
    """Safe storage failure; driver errors and DSNs must never reach CLI output."""

    def __init__(self, message: str, *, result_file: Path | None = None) -> None:
        super().__init__(message)
        self.result_file = result_file


def snapshot_payload(snapshot: RunSnapshot) -> dict[str, object]:
    # Keep v1 hashes stable for runs saved before optional audience_role existed.
    if snapshot.input_context.audience_role is None:
        return snapshot.model_dump(
            mode="json",
            exclude={"input_context": {"audience_role"}, "result": {"context": {"audience_role"}}},
        )
    return snapshot.model_dump(mode="json")


def snapshot_sha256(snapshot: RunSnapshot) -> str:
    data = json.dumps(
        snapshot_payload(snapshot),
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
        allow_nan=False,
    )
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


class PostgresRunRepository:
    def __init__(self, dsn: SecretStr) -> None:
        if not dsn.get_secret_value().strip():
            raise RunStorageError("An agent database connection is required")
        self._dsn = dsn

    async def _connect(self) -> AsyncConnection[tuple[object, ...]]:
        return await AsyncConnection.connect(
            self._dsn.get_secret_value(),
            autocommit=True,
            connect_timeout=5,
            application_name="alfa-agent-runs",
            options="-c statement_timeout=10000 -c lock_timeout=5000",
        )

    async def initialize(self) -> None:
        sql = Path(__file__).with_name("sql").joinpath("001_runs.sql").read_text(encoding="utf-8")
        try:
            async with await self._connect() as connection, connection.transaction():
                await connection.execute(
                    "SELECT pg_advisory_xact_lock(hashtextextended('alfa.agent.schema', 0))"
                )
                await connection.execute(sql)
                await self._check_schema(connection)
        except psycopg.Error:
            raise RunStorageError("Cannot initialize agent PostgreSQL schema") from None

    async def _check_schema(self, connection: AsyncConnection[tuple[object, ...]]) -> None:
        cursor = await connection.execute(
            "SELECT max(version) FROM agent_analysis.schema_migrations"
        )
        row = await cursor.fetchone()
        if row is None or row[0] != 1:
            raise RunStorageError("Unsupported agent database schema version")

    async def check_ready(self) -> None:
        """Check schema/read/write permissions before any paid model request."""
        try:
            async with await self._connect() as connection:
                await self._check_schema(connection)
                cursor = await connection.execute(
                    "SELECT has_table_privilege(current_user, 'agent_analysis.runs', 'SELECT') "
                    "AND has_table_privilege(current_user, 'agent_analysis.runs', 'INSERT')"
                )
                row = await cursor.fetchone()
                if row is None or row[0] is not True:
                    raise RunStorageError(
                        "Agent run storage requires SELECT and INSERT permissions"
                    )
        except psycopg.Error:
            raise RunStorageError(
                "Agent PostgreSQL is unavailable; check connection and init-db"
            ) from None

    async def save(self, snapshot: RunSnapshot) -> bool:
        """Insert once; identical retries return False, conflicting UUIDs fail."""
        digest = snapshot_sha256(snapshot)
        result = snapshot.result
        try:
            async with await self._connect() as connection, connection.transaction():
                await self._check_schema(connection)
                cursor = await connection.execute(
                    "INSERT INTO agent_analysis.runs "
                    "(run_id, company_id, event_id, status, model, prompt_version, started_at, completed_at, payload_sha256, payload) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
                    "ON CONFLICT (run_id) DO NOTHING RETURNING run_id",
                    (
                        snapshot.run_id,
                        result.context.company.company_id,
                        result.context.event.event_id,
                        result.status,
                        snapshot.metadata.model,
                        snapshot.metadata.prompt_version,
                        snapshot.metadata.started_at,
                        snapshot.metadata.completed_at,
                        digest,
                        Jsonb(snapshot_payload(snapshot)),
                    ),
                )
                created = await cursor.fetchone() is not None
                if not created:
                    cursor = await connection.execute(
                        "SELECT payload_sha256 FROM agent_analysis.runs WHERE run_id = %s FOR SHARE",
                        (snapshot.run_id,),
                    )
                    row = await cursor.fetchone()
                    if row is None or row[0] != digest:
                        raise RunStorageError("Run UUID already exists with different content")
            return created
        except psycopg.Error:
            raise RunStorageError("Cannot save agent run in PostgreSQL") from None

    async def get(self, run_id: UUID, *, company_id: str) -> RunSnapshot | None:
        """Company scope is mandatory; application must authorize that scope first."""
        try:
            async with await self._connect() as connection:
                await self._check_schema(connection)
                cursor = await connection.execute(
                    "SELECT payload::text, payload_sha256 FROM agent_analysis.runs "
                    "WHERE run_id = %s AND company_id = %s",
                    (run_id, company_id),
                )
                row = await cursor.fetchone()
                if row is None:
                    return None
                if not isinstance(row[0], str):
                    raise RunStorageError("Invalid stored run payload")
                try:
                    snapshot = RunSnapshot.model_validate_json(row[0])
                except ValidationError:
                    raise RunStorageError("Stored run violates the execution contract") from None
                if (
                    snapshot_sha256(snapshot) != row[1]
                    or snapshot.run_id != run_id
                    or snapshot.result.context.company.company_id != company_id
                ):
                    raise RunStorageError("Stored run integrity check failed")
                return snapshot
        except psycopg.Error:
            raise RunStorageError("Cannot read agent run from PostgreSQL") from None
