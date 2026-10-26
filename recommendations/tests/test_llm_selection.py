import argparse
import asyncio
import json
import stat
from pathlib import Path

import pytest
from pydantic import ValidationError

from recommendations.llm_selection import (
    RolePriorities,
    SelectionBatch,
    SelectionCase,
    SelectionJudgment,
    SelectionResult,
    prepare_case,
    selected_articles,
)
from recommendations.llm_selection_cli import run, write_private
from recommendations.tests.conftest import NOW
from recommendations.tests.test_article_service import article_setup


def sample_case() -> SelectionCase:
    repo, _, service = article_setup(3)
    return prepare_case(repo.get_company("U_UNIT"), repo.list_cards(), service.semantic, NOW)


def judgments(case: SelectionCase) -> SelectionBatch:
    return SelectionBatch(
        judgments=tuple(
            SelectionJudgment(
                article=a.key,
                relevance=2 if i < 2 else 1,
                specificity=1,
                priorities=RolePriorities(management=3 - i, finance=i + 1, risk=1),
                company_facts=("F1",),
                passages=("P1",),
                mechanism="Условный финансовый канал по данным профиля и источника.",
                conditions=("При изменении условий финансирования",),
            )
            for i, a in enumerate(case.articles)
        )
    )


def test_payload_conceals_ranks_and_uses_short_evidence_ids() -> None:
    case = sample_case()
    payload = json.dumps(case.payload(), ensure_ascii=False)
    assert "company_reason" not in payload and "rrf_score" not in payload
    assert "semantic" not in payload and "source_id" not in payload
    assert case.company.facts[0].id not in payload
    assert "F1" in payload and "P1" in payload
    for a in case.articles:
        assert all(text in a.prepared.article.source.text for text in a.passages.values())


@pytest.mark.parametrize("broken", ["fact", "passage", "duplicate", "missing", "irrelevant"])
def test_rejects_unverifiable_or_incomplete_batches(broken: str) -> None:
    case = sample_case()
    values = list(judgments(case).judgments)
    if broken == "fact":
        values[0] = values[0].model_copy(update={"company_facts": ("F999",)})
    elif broken == "passage":
        values[0] = values[0].model_copy(update={"passages": ("P999",)})
    elif broken == "duplicate":
        values[1] = values[0]
    elif broken == "missing":
        values.pop()
    else:
        values[0] = values[0].model_copy(update={"relevance": 0})
    with pytest.raises(ValidationError):
        SelectionResult(case=case, batch=SelectionBatch(judgments=tuple(values)))


def test_general_context_cannot_fill_slots_and_role_does_not_create_relevance() -> None:
    case = sample_case()
    result = SelectionResult(case=case, batch=judgments(case))
    management = selected_articles(result, "management")
    finance = selected_articles(result, "finance")
    assert len(management) == len(finance) == 2
    assert management[0].source_id != finance[0].source_id
    assert {r.source_id for r in finance} == {r.source_id for r in management}
    assert all(r.applicability_evidence for r in finance)
    rejected = result.batch.model_copy(
        update={
            "judgments": tuple(
                j.model_copy(
                    update={
                        "relevance": 0,
                        "specificity": 0,
                        "company_facts": (),
                        "passages": (),
                        "priorities": RolePriorities(management=0, finance=0, risk=0),
                    }
                )
                for j in result.batch.judgments
            )
        }
    )
    assert not selected_articles(SelectionResult(case=case, batch=rejected), "finance")


def test_source_substrings_and_future_dates_are_checked() -> None:
    case = sample_case()
    data = case.articles[0].model_dump()
    data["passages"] = {"P1": "Invented supporting quotation"}
    with pytest.raises(ValidationError, match="exact source substrings"):
        type(case.articles[0]).model_validate(data)
    from datetime import timedelta

    with pytest.raises(ValidationError, match="Future article"):
        SelectionCase(
            company=case.company,
            as_of=NOW - timedelta(days=1),
            encoder_id=case.encoder_id,
            articles=case.articles,
        )


def test_zero_budget_never_loads_credentials_and_files_are_private(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    case = sample_case()
    input_path, output = tmp_path / "cases.json", tmp_path / "report.json"
    write_private(input_path, "[" + case.model_dump_json() + "]")

    def forbidden() -> None:
        raise AssertionError("Must not request API credentials")

    monkeypatch.setattr("recommendations.llm_selection_cli.GatewaySettings.from_env", forbidden)
    asyncio.run(run(argparse.Namespace(input=input_path, output=output, max_llm_calls=0)))
    report = json.loads(output.read_text())
    assert report["calls_attempted"] == 0
    assert report["cases"][0]["state"] == "budget_not_started"
    assert stat.S_IMODE(output.stat().st_mode) == 0o600
    with pytest.raises(FileExistsError):
        asyncio.run(run(argparse.Namespace(input=input_path, output=output, max_llm_calls=0)))
