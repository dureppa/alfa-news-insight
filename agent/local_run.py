"""Run an explicitly prepared context locally, without pretending search is connected."""

import asyncio
from pathlib import Path
from uuid import UUID

from agent.contracts import AgentContext, AgentModel, SourceFragment
from agent.execution import FetchRequest, RunResult
from agent.gateway import LangChainGatewayModel
from agent.runner import run_agent
from agent.settings import GatewaySettings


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


async def analyze_prepared(
    settings: GatewaySettings, context: AgentContext, output_dir: Path
) -> tuple[Path, SavedRun]:
    # Validate output access before spending tokens; never overwrite previous runs.
    output_dir.mkdir(parents=True, exist_ok=True)
    async with LangChainGatewayModel(settings, bank_search_available=False) as model:
        path = output_dir / f"{model.usage_journal.run_id}.json"
        with path.open("x", encoding="utf-8") as output:
            result = await run_agent(context, model, PreparedContextTools(context))
            saved = SavedRun(
                run_id=model.usage_journal.run_id,
                usage_file=str(model.usage_journal.path.resolve()),
                debug_file=str(model.debug_journal.path.resolve()) if model.debug_journal else None,
                result=result,
            )
            await asyncio.to_thread(output.write, saved.model_dump_json(indent=2) + "\n")
    return path, saved
