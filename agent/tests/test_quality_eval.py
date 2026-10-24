import asyncio
from pathlib import Path

from agent.contracts import AgentContext, AnalysisDraft, GroundingReport
from agent.execution import ReviewResult
from agent.quality_eval import QualitySuite, evaluate
from agent.verification import verify_grounding


def test_quality_cases_have_grounded_references_and_score_false_accepts(tmp_path: Path) -> None:
    suite = QualitySuite.model_validate_json(
        Path("agent/evaluations/quality-regressions.json").read_text()
    )
    assert len(suite.cases) == 8
    assert sum(c.expected_action == "finalize" for c in suite.cases) == 4
    assert all(verify_grounding(c.context, c.draft).passed for c in suite.cases)

    class AlwaysAccept:
        async def verify(
            self, context: AgentContext, draft: AnalysisDraft, grounding: GroundingReport
        ) -> ReviewResult:
            return ReviewResult.model_validate(
                {"decision": {"action": "finalize", "reason": "Scripted acceptance"}}
            )

    report = asyncio.run(evaluate(AlwaysAccept(), suite, tmp_path / "result.json"))
    assert report["matched"] == 4
    assert report["false_accepts"] == 4
    assert report["valid_responses"] == 8
