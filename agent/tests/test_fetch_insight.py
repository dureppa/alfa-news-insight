"""Offline FETCH → assembled draft → saved run → Insight contract regression.

Synthetic fragments and scripted verdicts test data plumbing, not search or LLM quality.
No gateway, OCR or database is invoked.
"""

import asyncio
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Literal
from uuid import uuid4

import pytest

from agent.contracts import AgentContext, AnalysisDraft, GroundingReport, SourceFragment
from agent.execution import AnalysisPlan, FetchRequest, ReviewResult, RevisionFeedback
from agent.generation import InterpretationOutput, ReviewOutput, assemble_draft
from agent.local_run import SavedRun
from agent.run_records import RunMetadata
from agent.runner import run_agent
from agent.storage import snapshot_sha256
from agent.tests.test_runner import ScriptedTools
from backend.agent_adapter import InsightExport, SourceMetadata, completed_run_to_insight
from backend.models import Insight


class OfflineBankModel:
    """Use the real assembler with scripted model outputs and inspect both stages."""

    def __init__(self, context: AgentContext, plan: AnalysisPlan, fetch: FetchRequest) -> None:
        self.expected_role = context.audience_role
        self.plan_result = plan
        self.fetch = fetch
        self.analyze_contexts: list[AgentContext] = []
        self.verify_contexts: list[AgentContext] = []

    async def plan(self, context: AgentContext) -> AnalysisPlan:
        assert context.audience_role == self.expected_role
        return self.plan_result

    async def analyze(
        self,
        context: AgentContext,
        plan: AnalysisPlan,
        *,
        previous_draft: AnalysisDraft | None,
        feedback: RevisionFeedback | None,
    ) -> AnalysisDraft:
        assert context.audience_role == self.expected_role
        self.analyze_contexts.append(context)
        return assemble_draft(
            context,
            plan,
            InterpretationOutput(
                mechanism="Синтетический условный механизм для проверки передачи данных.",
                text="Синтетическая интерпретация: экономическое качество здесь не оценивается.",
                conditions=("Синтетическое условие применимости.",),
                bank_evidence_ids=tuple(f.id for f in context.bank_materials),
            ),
        )

    async def verify(
        self,
        context: AgentContext,
        draft: AnalysisDraft,
        grounding: GroundingReport,
        *,
        retry_after_truncation: bool = False,
    ) -> ReviewResult:
        assert context.audience_role == self.expected_role
        assert grounding.passed
        self.verify_contexts.append(context)
        if not context.bank_materials:
            return ReviewOutput(
                action="refine_search", reason="Scripted retrieval request", fetch=self.fetch
            ).assemble()
        return ReviewOutput(
            action="finalize", reason="Scripted approval, not semantic evaluation"
        ).assemble()


@pytest.mark.parametrize("kind", ["bank_context", "bank_position"])
@pytest.mark.parametrize("fetch_stage", ["initial", "refine"])
def test_bank_fragment_survives_fetch_save_and_insight(
    context: AgentContext,
    draft: AnalysisDraft,
    tmp_path: Path,
    kind: Literal["bank_context", "bank_position"],
    fetch_stage: str,
) -> None:
    context = context.model_copy(
        update={
            "audience_role": "finance" if fetch_stage == "initial" else "risk",
            "relevance_reasons": ("Synthetic selection reason, not company evidence",),
        }
    )
    original = context.model_dump_json()
    fragment = SourceFragment(
        id="bank:test",
        source_id="unit-bank-pdf",
        kind=kind,
        text="Синтетический фрагмент.\nЧисла требуют проверки по оригиналу.",
        page=3,
        published_at=date(2026, 10, 20),
        quality_warnings=("Синтетическое предупреждение OCR: число не проверено.",),
    )
    fetch = FetchRequest(query="Synthetic bank query", limit=1, fragment_ids=(fragment.id,))
    plan = AnalysisPlan(
        action="analyze",
        reason="Scripted plan",
        hypotheses=draft.hypotheses,
        fetch=fetch if fetch_stage == "initial" else FetchRequest(),
    )
    model = OfflineBankModel(context, plan, fetch)
    tools = ScriptedTools(results=((fragment,),), opened=(fragment,))
    started_at = datetime.now(UTC)
    result = asyncio.run(run_agent(context, model, tools))
    assert result.status == "finalized", result.error
    assert result.context.audience_role == context.audience_role
    assert result.context.company == context.company and result.context.event == context.event
    assert result.context.relevance_reasons == context.relevance_reasons
    assert result.context.bank_materials == (fragment,)
    assert context.model_dump_json() == original
    assert tools.searches == [fetch] and tools.reads == [fragment.id]
    assert result.tool_calls == 2
    assert result.model_calls == (3 if fetch_stage == "initial" else 5)
    assert result.correction_used == (fetch_stage == "refine")
    assert all(
        c.audience_role == context.audience_role
        for c in (*model.analyze_contexts, *model.verify_contexts)
    )
    assert model.analyze_contexts[-1].bank_materials == (fragment,)
    assert model.verify_contexts[-1].bank_materials == (fragment,)
    accepted = [e for e in result.trace if e.operation == "accept_fragment"]
    assert len(accepted) == 2 and all(e.evidence_ids == (fragment.id,) for e in accepted)
    assert result.grounding is not None
    assert any(fragment.quality_warnings[0] in w.message for w in result.grounding.warnings)

    # Exercise the actual SavedRun → RunSnapshot persistence boundary without a DB.
    usage_file = tmp_path / "usage.jsonl"
    usage_file.write_text("")  # No provider calls and no invented token usage.
    saved = SavedRun(
        run_id=uuid4(),
        usage_file=str(usage_file),
        result=result,
        input_context=context,
        metadata=RunMetadata(
            model="offline-scripted",
            prompt_version="test",
            max_output_tokens=4096,
            started_at=started_at,
            completed_at=datetime.now(UTC),
        ),
    )
    path = tmp_path / "run.json"
    path.write_text(saved.model_dump_json())
    loaded = SavedRun.model_validate_json(path.read_text())
    snapshot = loaded.as_snapshot()
    assert snapshot == saved.as_snapshot()
    assert snapshot_sha256(snapshot) == snapshot_sha256(saved.as_snapshot())
    assert snapshot.result.context.bank_materials == (fragment,)
    catalogue = {
        f.source_id: SourceMetadata(
            source_id=f.source_id,
            title=f.source_id,
            kind="news" if f.kind == "event_fact" else "company_csv",
        )
        for f in (*context.company.facts, *context.event.facts)
    }
    catalogue[fragment.source_id] = SourceMetadata(
        source_id=fragment.source_id,
        title="Синтетический документ для проверки ссылки",
        kind="bank_document",
        published_at=fragment.published_at,
    )
    bundle = completed_run_to_insight(
        snapshot,
        company_id=context.company.company_id,
        audience_role=context.audience_role,
        news_source_id=context.event.facts[0].source_id,
        sources=catalogue,
    )
    assert (
        Insight.model_validate_json(bundle.insight.model_dump_json(by_alias=True)) == bundle.insight
    )
    assert InsightExport.model_validate_json(bundle.model_dump_json()) == bundle
    assert bundle.audience_role == context.audience_role
    binding = next(b for b in bundle.bindings if b.evidence_id == fragment.id)
    assert binding.source_id == fragment.source_id and binding.original_url is None
    source = next(s for s in bundle.sources if s.id == binding.document_id)
    assert source.page == fragment.page and source.published_at == "2026-10-20"
    assert source.excerpt == fragment.text and source.title == catalogue[fragment.source_id].title
    sections = {s.id: s for s in bundle.insight.sections}
    assert fragment.quality_warnings[0] in (sections["limitations"].body or "")
    if kind == "bank_position":
        assert sections["bankPosition"].body == fragment.text
        evidence = sections["bankPosition"].evidence
        assert evidence is not None and evidence.url == f"/sources/{source.id}"
        assert evidence.page == source.page and evidence.published_at == source.published_at
    else:
        assert sections["bankPosition"].body is None
        assert sections["bankPosition"].evidence is None
