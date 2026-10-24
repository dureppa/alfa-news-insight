"""Opt-in local request/response diagnostics, never SDK headers or hidden reasoning."""

import asyncio
import logging
import os
import re
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock
from typing import Literal
from uuid import UUID

from pydantic import SecretStr

from agent import prompts
from agent.contracts import AgentModel
from agent.usage import CallUsage


class DebugEvent(AgentModel):
    run_id: UUID
    call_id: UUID
    recorded_at: datetime
    stage: Literal["PLAN", "ANALYZE", "VERIFY", "CHECK_API", "EXTRACT", "EXPLAIN"]
    event: Literal["request", "response", "error", "invalid_response"]
    model: str
    prompt_version: str = prompts.PROMPT_VERSION
    max_output_tokens: int | None = None
    system_text: str | None = None
    data_text: str | None = None
    response_text: str | None = None
    finish_reason: str | None = None
    usage: CallUsage | None = None
    elapsed_ms: int | None = None
    error_type: str | None = None
    validation_issues: tuple[str, ...] = ()


class DebugLoggingError(RuntimeError):
    """Local diagnostics could not be saved; never repeat a paid call for this."""


class DebugJournal:
    def __init__(self, directory: Path, run_id: UUID, secret: SecretStr) -> None:
        self.path = directory / f"{run_id}.jsonl"
        self._secret = secret
        self._lock = Lock()
        try:
            directory.mkdir(parents=True, exist_ok=True)
            with self.path.open("x", encoding="utf-8"):
                pass
        except OSError:
            raise DebugLoggingError("Cannot create local LLM diagnostics") from None

    async def append(self, event: DebugEvent) -> None:
        # Scrub text values before JSON escaping, including an accidentally echoed key.
        values = event.model_dump(mode="json")
        for field in ("system_text", "data_text", "response_text"):
            value = values[field]
            if isinstance(value, str):
                values[field] = re.sub(
                    r"sk-[A-Za-z0-9_-]+",
                    "[REDACTED]",
                    value.replace(self._secret.get_secret_value(), "[REDACTED]"),
                )
        safe = DebugEvent.model_validate(values)
        await asyncio.to_thread(self._write, safe.model_dump_json() + "\n")

    def _write(self, line: str) -> None:
        try:
            with self._lock, self.path.open("a", encoding="utf-8") as stream:
                stream.write(line)
                stream.flush()
                os.fsync(stream.fileno())
        except OSError:
            raise DebugLoggingError("Cannot persist local LLM diagnostics") from None


def configure_console_logging() -> None:
    """Configure only our namespace; SDK HTTP logging remains untouched."""
    logger = logging.getLogger("agent")
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(
            logging.Formatter("%(asctime)s %(name)s %(message)s", datefmt="%H:%M:%S")
        )
        logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False


def now_utc() -> datetime:
    return datetime.now(UTC)
