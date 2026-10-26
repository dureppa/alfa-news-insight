"""Run an explicitly prepared context locally, without pretending search is connected."""

import asyncio
import logging
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

from agent import prompts
from agent.contracts import AgentContext, AgentModel, SourceFragment
from agent.execution import FetchRequest, RunLimits, RunResult
from agent.gateway import LangChainGatewayModel
from agent.ports import AnalysisProgress, BankTools
from agent.run_records import RunMetadata, RunSnapshot
from agent.runner import run_agent
from agent.settings import GatewaySettings
from agent.storage import PostgresRunRepository, RunStorageError
from agent.usage import UsageRecord

logger = logging.getLogger(__name__)


class PreparedContextTools:
    """Only open bank fragments already supplied in the trusted context."""

    def __init__(self, context: AgentContext) -> None:
        self._fragments = {fragment.id: fragment for fragment in context.bank_materials}

    async def search_bank_materials(self, request: FetchRequest) -> tuple[SourceFragment, ...]:
        raise RuntimeError("Bank search is not connected in the prepared-context CLI")

    async def get_source_fragment(self, fragment_id: str) -> SourceFragment:
        return self._fragments[fragment_id]


class SavedRun(AgentModel):
    run_id: UUID
    usage_file: str
    debug_file: str | None = None
    result: RunResult
    metadata: RunMetadata | None = None
    input_context: AgentContext | None = None
    usage_records: tuple[UsageRecord, ...] = ()

    def as_snapshot(self) -> RunSnapshot:
        if self.metadata is None or self.input_context is None:
            raise ValueError("Legacy run lacks execution metadata; do not infer it")
        return RunSnapshot(
            run_id=self.run_id,
            metadata=self.metadata,
            input_context=self.input_context,
            result=self.result,
            usage_records=self.usage_records,
        )


async def analyze_prepared(
    settings: GatewaySettings,
    context: AgentContext,
    output_dir: Path,
    *,
    repository: PostgresRunRepository | None = None,
    bank_tools: BankTools | None = None,
    progress: AnalysisProgress | None = None,
) -> tuple[Path, SavedRun]:
    # Validate output access before spending tokens; never overwrite previous runs.
    output_dir.mkdir(parents=True, exist_ok=True)
    if repository is not None:
        await repository.check_ready()
    started_at = datetime.now(UTC)
    prompt_version = prompts.PROMPT_VERSION
    limits = RunLimits(
        # One length recovery must not consume the existing semantic correction.
        # The controller still permits only one correction and one VERIFY recovery.
        max_model_calls=RunLimits().max_model_calls + 1,
        call_timeout_seconds=settings.timeout_seconds,
        run_timeout_seconds=max(240, settings.timeout_seconds * RunLimits().max_model_calls + 30),
    )
    logger.info(
        "[RUN] max_output_tokens=%d call_timeout_seconds=%s run_timeout_seconds=%s",
        settings.max_output_tokens,
        limits.call_timeout_seconds,
        limits.run_timeout_seconds,
    )
    gateway = (
        LangChainGatewayModel(settings, bank_search_available=bank_tools is not None)
        if progress is None
        else LangChainGatewayModel(
            settings, bank_search_available=bank_tools is not None, analysis_progress=progress
        )
    )
    async with gateway as model:
        path = output_dir / f"{model.usage_journal.run_id}.json"
        with path.open("x", encoding="utf-8") as output:
            result = await run_agent(
                context, model, bank_tools or PreparedContextTools(context), limits=limits
            )
            saved = SavedRun(
                run_id=model.usage_journal.run_id,
                usage_file=str(model.usage_journal.path.resolve()),
                debug_file=str(model.debug_journal.path.resolve()) if model.debug_journal else None,
                result=result,
                input_context=context,
                metadata=RunMetadata(
                    model=settings.model,
                    prompt_version=prompt_version,
                    max_output_tokens=settings.max_output_tokens,
                    plan_max_output_tokens=settings.plan_max_output_tokens,
                    verify_max_output_tokens=settings.verify_max_output_tokens,
                    started_at=started_at,
                    completed_at=datetime.now(UTC),
                ),
                usage_records=await asyncio.to_thread(_read_usage, model.usage_journal.path),
            )
            await asyncio.to_thread(output.write, saved.model_dump_json(indent=2) + "\n")
    # Local file is closed before DB write: a storage outage never repeats the LLM.
    if repository is not None:
        try:
            await repository.save(saved.as_snapshot())
        except RunStorageError:
            raise RunStorageError(
                "Database save failed; the local run is preserved", result_file=path
            ) from None
    return path, saved


def _read_usage(path: Path) -> tuple[UsageRecord, ...]:
    return tuple(UsageRecord.model_validate_json(line) for line in path.read_text().splitlines())
