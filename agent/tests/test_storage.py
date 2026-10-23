"""Storage contract and optional real PostgreSQL tests; synthetic fixtures only."""

import asyncio
import hashlib
import json
import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import psycopg
import pytest
from pydantic import SecretStr, ValidationError

from agent.contracts import AgentContext, AnalysisDraft, VerifyDecision
from agent.execution import RunError, RunResult, TraceEvent
from agent.run_records import RunMetadata, RunSnapshot
from agent.settings import DEFAULT_MODEL
from agent.storage import PostgresRunRepository, RunStorageError, snapshot_payload, snapshot_sha256
from agent.usage import UsageRecord
from agent.verification import verify_grounding


@pytest.fixture
def snapshot(context: AgentContext, draft: AnalysisDraft) -> RunSnapshot:
    now = datetime.now(UTC)
    run_id = uuid4()
    return RunSnapshot(
        run_id=run_id,
        metadata=RunMetadata(
            model=DEFAULT_MODEL,
            prompt_version="test",
            max_output_tokens=4096,
            started_at=now,
            completed_at=now,
        ),
        input_context=context,
        result=RunResult(
            status="finalized",
            context=context,
            trace=(TraceEvent(stage="VERIFY", operation="review", status="completed"),),
            model_calls=3,
            tool_calls=0,
            correction_used=False,
            elapsed_ms=1,
            draft=draft,
            grounding=verify_grounding(context, draft),
            decision=VerifyDecision(action="finalize", reason="Synthetic fixture"),
        ),
        usage_records=(
            UsageRecord(
                run_id=run_id,
                call_id=uuid4(),
                recorded_at=now,
                model=DEFAULT_MODEL,
                prompt_version="test",
                stage="PLAN",
                input_tokens=10,
                output_tokens=5,
                total_tokens=15,
            ),
        ),
    )


@pytest.fixture
def repository() -> PostgresRunRepository:
    dsn = os.environ.get("AGENT_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("Set AGENT_TEST_DATABASE_URL to a disposable PostgreSQL database")
    return PostgresRunRepository(SecretStr(dsn))


def test_metadata_rejects_invalid_times(snapshot: RunSnapshot) -> None:
    for changes in (
        {"started_at": datetime(2026, 1, 1)},
        {"completed_at": snapshot.metadata.started_at - timedelta(seconds=1)},
    ):
        with pytest.raises(ValidationError):
            RunMetadata.model_validate(snapshot.metadata.model_dump() | changes)


def test_snapshot_rejects_foreign_or_duplicate_usage(snapshot: RunSnapshot) -> None:
    record = snapshot.usage_records[0]
    for records in (
        (record, record),
        (record.model_copy(update={"run_id": uuid4()}),),
        (record.model_copy(update={"stage": "CHECK_API"}),),
        (record.model_copy(update={"stage": "EXTRACT"}),),
    ):
        with pytest.raises(ValidationError):
            RunSnapshot.model_validate(snapshot.model_dump() | {"usage_records": records})


def test_roundtrip_idempotency_and_company_scope(
    repository: PostgresRunRepository, snapshot: RunSnapshot
) -> None:
    async def exercise() -> None:
        await repository.initialize()
        await repository.initialize()
        await repository.check_ready()
        assert await repository.save(snapshot)
        assert not await repository.save(snapshot)
        company_id = snapshot.input_context.company.company_id
        assert await repository.get(snapshot.run_id, company_id=company_id) == snapshot
        assert await repository.get(snapshot.run_id, company_id="another-company") is None
        assert await repository.get(uuid4(), company_id=company_id) is None
        changed = snapshot.model_copy(
            update={"metadata": snapshot.metadata.model_copy(update={"max_output_tokens": 2048})}
        )
        with pytest.raises(RunStorageError, match="different content"):
            await repository.save(changed)
        assert await repository.get(snapshot.run_id, company_id=company_id) == snapshot

    asyncio.run(exercise())


def test_concurrent_retries_insert_once(
    repository: PostgresRunRepository, snapshot: RunSnapshot
) -> None:
    async def exercise() -> None:
        await repository.initialize()
        assert sorted(await asyncio.gather(*(repository.save(snapshot) for _ in range(3)))) == [
            False,
            False,
            True,
        ]

    asyncio.run(exercise())


@pytest.mark.parametrize("status", ["not_relevant", "insufficient_data", "failed"])
def test_nonfinal_outcomes_are_preserved(
    repository: PostgresRunRepository, snapshot: RunSnapshot, status: str
) -> None:
    fields = snapshot.result.model_dump() | {"status": status, "draft": None, "grounding": None}
    if status == "failed":
        fields.update(
            decision=None,
            error=RunError(
                code="model_error", stage="PLAN", operation="plan", message="Safe failure"
            ),
        )
    else:
        fields.update(decision={"action": status, "reason": "Synthetic rejection"})
    value = RunSnapshot.model_validate(
        snapshot.model_dump() | {"result": RunResult.model_validate(fields)}
    )

    async def exercise() -> None:
        await repository.initialize()
        assert await repository.save(value)
        assert (
            await repository.get(value.run_id, company_id=value.input_context.company.company_id)
            == value
        )

    asyncio.run(exercise())


def test_database_errors_do_not_leak_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fail(self: PostgresRunRepository) -> psycopg.AsyncConnection[tuple[object, ...]]:
        raise psycopg.OperationalError("password=synthetic-secret")

    monkeypatch.setattr(PostgresRunRepository, "_connect", fail)
    repository = PostgresRunRepository(SecretStr("password=synthetic-secret"))
    with pytest.raises(RunStorageError) as error:
        asyncio.run(repository.check_ready())
    assert "synthetic-secret" not in str(error.value)
    assert error.value.__suppress_context__


def test_pre_role_snapshot_keeps_its_original_hash(snapshot: RunSnapshot) -> None:
    legacy = snapshot.model_dump(mode="json")
    del legacy["input_context"]["audience_role"]
    del legacy["result"]["context"]["audience_role"]
    expected = hashlib.sha256(
        json.dumps(
            legacy, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
        ).encode()
    ).hexdigest()
    assert snapshot_sha256(RunSnapshot.model_validate(legacy)) == expected


def test_snapshot_preserves_role_and_rejects_changed_role(snapshot: RunSnapshot) -> None:
    role_context = snapshot.input_context.model_copy(update={"audience_role": "finance"})
    role_snapshot = RunSnapshot.model_validate(
        snapshot.model_dump()
        | {
            "input_context": role_context,
            "result": snapshot.result.model_copy(update={"context": role_context}),
        }
    )
    assert '"audience_role": "finance"' in json.dumps(snapshot_payload(role_snapshot))
    assert snapshot_sha256(role_snapshot) != snapshot_sha256(snapshot)
    with pytest.raises(ValidationError):
        RunSnapshot.model_validate(snapshot.model_dump() | {"input_context": role_context})


def test_role_roundtrip_in_postgres(
    repository: PostgresRunRepository, snapshot: RunSnapshot
) -> None:
    context = snapshot.input_context.model_copy(update={"audience_role": "finance"})
    value = RunSnapshot.model_validate(
        snapshot.model_dump()
        | {
            "input_context": context,
            "result": snapshot.result.model_copy(update={"context": context}),
        }
    )

    async def exercise() -> None:
        await repository.initialize()
        assert await repository.save(value)
        assert await repository.get(value.run_id, company_id=context.company.company_id) == value
        assert not await repository.save(value)

    asyncio.run(exercise())
