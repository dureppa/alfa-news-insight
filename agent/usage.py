"""Local per-run token journal; only provider-reported usage, no prices or content."""

import asyncio
import os
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock
from typing import Annotated, Literal
from uuid import UUID, uuid4

from pydantic import Field

from agent import prompts
from agent.contracts import AgentModel


class CallUsage(AgentModel):
    stage: Literal["PLAN", "ANALYZE", "VERIFY", "CHECK_API", "EXTRACT", "EXPLAIN"]
    model: str
    prompt_version: str = prompts.PROMPT_VERSION
    input_tokens: Annotated[int, Field(ge=0)] | None = None
    output_tokens: Annotated[int, Field(ge=0)] | None = None
    total_tokens: Annotated[int, Field(ge=0)] | None = None


class UsageRecord(CallUsage):
    schema_version: Literal[1] = 1
    run_id: UUID
    call_id: UUID
    recorded_at: datetime
    finish_reason: str | None = None


class UsagePersistenceError(RuntimeError):
    """Stop rather than silently continue with an incomplete usage journal."""


class UsageJournal:
    """One instance/file per adapter run; independent processes use distinct UUIDs."""

    def __init__(self, directory: Path) -> None:
        self.run_id = uuid4()
        self.path = directory / f"{self.run_id}.jsonl"
        self._lock = Lock()
        try:
            directory.mkdir(parents=True, exist_ok=True)
            # Check writability before any paid request; never reuse an existing file.
            with self.path.open("x", encoding="utf-8"):
                pass
        except OSError:
            raise UsagePersistenceError("Cannot create the token usage journal") from None

    async def append(
        self, usage: CallUsage, *, finish_reason: str | None, call_id: UUID | None = None
    ) -> None:
        record = UsageRecord(
            **usage.model_dump(),
            run_id=self.run_id,
            call_id=call_id if call_id is not None else uuid4(),
            recorded_at=datetime.now(UTC),
            finish_reason=finish_reason,
        )
        await asyncio.to_thread(self._write, record.model_dump_json() + "\n")

    def _write(self, line: str) -> None:
        try:
            with self._lock, self.path.open("a", encoding="utf-8") as stream:
                stream.write(line)
                stream.flush()
                os.fsync(stream.fileno())
        except OSError:
            raise UsagePersistenceError(
                "Cannot persist token usage; do not retry the LLM call"
            ) from None
