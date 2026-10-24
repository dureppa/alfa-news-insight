"""Explicit small VERIFY regression run. Never called by API or normal test collection."""

import argparse
import asyncio
import hashlib
import json
from pathlib import Path
from time import perf_counter
from typing import Literal, Protocol, cast

from dotenv import dotenv_values

from agent import prompts
from agent.contracts import AgentContext, AgentModel, AnalysisDraft, GroundingReport
from agent.execution import AnalysisPlan, ReviewResult, RevisionFeedback
from agent.gateway import LangChainGatewayModel
from agent.settings import GatewaySettings
from agent.usage import UsageRecord
from agent.verification import verify_grounding


class QualityCase(AgentModel):
    id: str
    expected_action: Literal["finalize", "revise_analysis"]
    context: AgentContext
    draft: AnalysisDraft


class QualitySuite(AgentModel):
    origin: str
    cases: tuple[QualityCase, ...]


class Verifier(Protocol):
    async def verify(
        self, context: AgentContext, draft: AnalysisDraft, grounding: GroundingReport
    ) -> ReviewResult: ...


async def evaluate(model: Verifier, suite: QualitySuite, output: Path) -> dict[str, object]:
    if not 1 <= len(suite.cases) <= 12:
        raise ValueError("Use 1..12 fixed quality cases")
    rows: list[dict[str, object]] = []
    report: dict[str, object] = {
        "origin": suite.origin,
        "prompt_version": prompts.PROMPT_VERSION,
        "cases": rows,
    }
    for case in suite.cases:
        grounding = verify_grounding(case.context, case.draft)
        if not grounding.passed:
            raise ValueError(f"Fixture {case.id} has broken references")
        started = perf_counter()
        row: dict[str, object] = {"id": case.id, "expected": case.expected_action}
        try:
            review = await model.verify(case.context, case.draft, grounding)
            row.update(
                actual=review.decision.action,
                reason=review.decision.reason,
                matched=review.decision.action == case.expected_action,
            )
        except Exception as error:
            row.update(actual=None, error=type(error).__name__, matched=False)
        row["elapsed_ms"] = round((perf_counter() - started) * 1000)
        rows.append(row)
        report.update(
            matched=sum(bool(r["matched"]) for r in rows),
            valid_responses=sum(r["actual"] is not None for r in rows),
            false_accepts=sum(
                r["expected"] != "finalize" and r["actual"] == "finalize" for r in rows
            ),
            false_rejections=sum(
                r["expected"] == "finalize" and r["actual"] not in {"finalize", None} for r in rows
            ),
        )
        output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    return report


async def main_async(args: argparse.Namespace) -> None:
    suite = QualitySuite.model_validate_json(args.cases.read_text())
    values = {k: v for k, v in dotenv_values(args.env_file).items() if v is not None}
    settings = GatewaySettings.from_env(values).model_copy(
        update={
            "usage_dir": args.output.parent / "usage",
            "debug_llm": True,
        }
    )
    async with LangChainGatewayModel(settings, bank_search_available=False) as model:
        report = await evaluate(model, suite, args.output)
        corrections = []
        if args.check_corrections:
            for case in suite.cases:
                if case.id not in {"deposit_incorrect", "attribution_incorrect"}:
                    continue
                row = next(
                    r for r in cast(list[dict[str, object]], report["cases"]) if r["id"] == case.id
                )
                if row.get("actual") != "revise_analysis":
                    continue
                review = ReviewResult.model_validate(
                    {"decision": {"action": "revise_analysis", "reason": row["reason"]}}
                )
                plan = AnalysisPlan(
                    action="analyze",
                    reason="Regression correction",
                    hypotheses=case.draft.hypotheses,
                )
                try:
                    draft = await model.analyze(
                        case.context,
                        plan,
                        previous_draft=case.draft,
                        feedback=RevisionFeedback(
                            decision=review.decision,
                            grounding=verify_grounding(case.context, case.draft),
                        ),
                    )
                    checked = await model.verify(
                        case.context, draft, verify_grounding(case.context, draft)
                    )
                    corrections.append(
                        dict(
                            id=case.id,
                            actual=checked.decision.action,
                            reason=checked.decision.reason,
                            draft=draft.model_dump(mode="json"),
                        )
                    )
                except Exception as error:
                    corrections.append(dict(id=case.id, error=type(error).__name__))
                report["corrections"] = corrections
                args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
        records = [
            UsageRecord.model_validate_json(line)
            for line in model.usage_journal.path.read_text().splitlines()
        ]
        report.update(
            model=settings.model,
            max_output_tokens=settings.max_output_tokens,
            verify_max_output_tokens=settings.verify_max_output_tokens,
            json_mode=settings.json_mode,
            timeout_seconds=settings.timeout_seconds,
            usage_file=str(model.usage_journal.path),
            debug_file=str(model.debug_journal.path) if model.debug_journal else None,
            cases_sha256=hashlib.sha256(args.cases.read_bytes()).hexdigest(),
            model_calls=len(records),
            input_tokens=sum(r.input_tokens or 0 for r in records),
            output_tokens=sum(r.output_tokens or 0 for r in records),
            total_tokens=sum(r.total_tokens or 0 for r in records),
        )
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
        print(
            json.dumps(
                {
                    k: report[k]
                    for k in [
                        "matched",
                        "valid_responses",
                        "false_accepts",
                        "false_rejections",
                        "model_calls",
                        "total_tokens",
                    ]
                }
            )
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--cases", type=Path, default=Path("agent/evaluations/quality-regressions.json")
    )
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--check-corrections", action="store_true")
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    if args.output.exists():
        raise ValueError("Use a new result path; preserve previous results")
    asyncio.run(main_async(args))


if __name__ == "__main__":
    main()
