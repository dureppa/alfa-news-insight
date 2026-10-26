import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from agent.contracts import CompanyProfile, SourceFragment
from agent.ports import ModelBudgetExceededError
from recommendations.quality_pilot import (
    Judgment,
    JudgmentBatch,
    PilotArticle,
    PilotCase,
    PilotValidationError,
    cache_key,
    evaluate,
    ranking_metrics,
    validated_order,
)


def case() -> PilotCase:
    return PilotCase(
        company=CompanyProfile(
            company_id="company",
            facts=(
                SourceFragment(
                    id="company:activity",
                    source_id="company-source",
                    kind="company_fact",
                    text="Производство лекарств",
                    company_id="company",
                ),
            ),
        ),
        role="finance",
        as_of=datetime(2026, 10, 25, tzinfo=UTC),
        articles=tuple(
            PilotArticle(
                source_id=key,
                title=key,
                text=text,
                content_sha256=key,
                published_at=datetime(2026, 10, 25, tzinfo=UTC),
            )
            for key, text in (
                ("macro", "Изменилась ключевая ставка."),
                ("sector", "Изменились правила производства лекарств."),
                ("noise", "Результат футбольного матча."),
            )
        ),
        baseline=("macro", "noise", "sector"),
        grades={"macro": 1, "sector": 2, "noise": 0},
    )


def batch() -> JudgmentBatch:
    return JudgmentBatch(
        judgments=(
            Judgment(
                source_id="macro",
                relevance=1,
                specificity=0,
                role_priority=3,
                company_fact_ids=("company:activity",),
                article_quote="Изменилась ключевая ставка.",
                reason="Общий фон",
            ),
            Judgment(
                source_id="sector",
                relevance=2,
                specificity=2,
                role_priority=1,
                company_fact_ids=("company:activity",),
                article_quote="Изменились правила производства лекарств.",
                reason="Условия отрасли",
            ),
            Judgment(
                source_id="noise", relevance=0, specificity=0, role_priority=3, reason="Нет связи"
            ),
        )
    )


class FakeJudge:
    def __init__(self, error: Exception | None = None) -> None:
        self.calls = 0
        self.error = error

    async def review(self, value: PilotCase) -> JudgmentBatch:
        self.calls += 1
        if self.error:
            raise self.error
        return batch()


def test_specific_actionable_news_precedes_macro_and_role_does_not_rescue_irrelevance() -> None:
    assert validated_order(case(), batch()) == ("sector", "macro")


@pytest.mark.parametrize(
    "field,value,code",
    [
        ("article_quote", "Несуществующая цитата", "article_quote"),
        ("company_fact_ids", ("other-company:fact",), "company_facts"),
        ("source_id", "unknown", "candidate_pool"),
    ],
)
def test_unverified_batch_is_rejected(field: str, value: object, code: str) -> None:
    original = batch()
    altered = original.model_copy(
        update={
            "judgments": (
                original.judgments[0].model_copy(update={field: value}),
                *original.judgments[1:],
            )
        }
    )
    with pytest.raises(PilotValidationError) as error:
        validated_order(case(), altered)
    assert error.value.code == code


def test_duplicate_or_missing_candidates_are_rejected() -> None:
    with pytest.raises(ValueError):
        validated_order(case(), JudgmentBatch(judgments=(batch().judgments[0],) * 3))


def test_metrics_penalize_unfilled_slots_and_do_not_reward_empty_results() -> None:
    report = ranking_metrics(("sector",), case().grades)
    assert report["p_at_k_strict"] == 0.2 and report["slot_fill_rate"] == 0.2
    assert ranking_metrics((), case().grades)["p1_strict"] == 0
    assert ranking_metrics(("noise",), {"noise": 0})["ndcg_at_k"] is None
    with pytest.raises(ValueError):
        ranking_metrics(("unjudged",), case().grades)


def test_cache_is_scoped_to_role_facts_and_content_but_not_labels_or_input_order() -> None:
    original = case()
    assert cache_key(original) != cache_key(original.model_copy(update={"role": "risk"}))
    assert cache_key(original) != cache_key(
        original.model_copy(update={"as_of": datetime(2026, 10, 26, tzinfo=UTC)})
    )
    changed_company = original.company.model_copy(
        update={
            "facts": (original.company.facts[0].model_copy(update={"text": "Новая деятельность"}),)
        }
    )
    assert cache_key(original) != cache_key(
        original.model_copy(update={"company": changed_company})
    )
    assert cache_key(original) == cache_key(original.model_copy(update={"grades": {}}))
    assert cache_key(original) == cache_key(
        original.model_copy(update={"articles": tuple(reversed(original.articles))})
    )
    changed = original.articles[0].model_copy(update={"text": "Новая версия"})
    assert cache_key(original) != cache_key(
        original.model_copy(update={"articles": (changed, *original.articles[1:])})
    )


def test_budget_and_cache_never_repeat_a_paid_call(tmp_path: Path) -> None:
    judge = FakeJudge()
    cache = tmp_path / "cache"
    first = asyncio.run(evaluate((case(), case()), judge, tmp_path / "first.json", 1, cache))
    assert judge.calls == first["calls_attempted"] == 1
    second = asyncio.run(evaluate((case(),), judge, tmp_path / "second.json", 0, cache))
    assert judge.calls == 1 and second["calls_attempted"] == 0
    with pytest.raises(FileExistsError):
        asyncio.run(evaluate((case(),), judge, tmp_path / "second.json", 1, cache))


def test_provider_budget_exhaustion_stops_remaining_calls(tmp_path: Path) -> None:
    judge = FakeJudge(ModelBudgetExceededError("budget"))
    asyncio.run(evaluate((case(), case()), judge, tmp_path / "result.json", 2))
    assert judge.calls == 1


def test_future_articles_and_zero_budget_without_cache(tmp_path: Path) -> None:
    value = case().model_dump()
    value["as_of"] = datetime(2026, 10, 24, tzinfo=UTC)
    with pytest.raises(ValueError, match="Future articles"):
        PilotCase.model_validate(value)
    judge = FakeJudge()
    report = asyncio.run(evaluate((case(),), judge, tmp_path / "zero.json", 0))
    assert judge.calls == report["calls_attempted"] == 0


def test_failed_validation_is_not_cached_and_has_no_hidden_retry(tmp_path: Path) -> None:
    judge = FakeJudge(ValueError("invalid"))
    cache = tmp_path / "cache"
    asyncio.run(evaluate((case(),), judge, tmp_path / "result.json", 1, cache))
    assert judge.calls == 1 and not list(cache.glob("*.json"))
    assert json.loads((tmp_path / "result.json").read_text())["cases"][0]["state"] == "failed"


def test_rejected_judgments_are_preserved_with_a_diagnostic_code_without_a_retry(
    tmp_path: Path,
) -> None:
    original = batch()
    rejected = original.model_copy(
        update={
            "judgments": (
                original.judgments[0].model_copy(update={"article_quote": "invented"}),
                *original.judgments[1:],
            )
        }
    )

    class BadQuoteJudge:
        calls = 0

        async def review(self, value: PilotCase) -> JudgmentBatch:
            self.calls += 1
            return rejected

    judge = BadQuoteJudge()
    cache = tmp_path / "cache"
    asyncio.run(evaluate((case(),), judge, tmp_path / "result.json", 1, cache))
    row = json.loads((tmp_path / "result.json").read_text())["cases"][0]
    assert judge.calls == 1 and not list(cache.glob("*.json"))
    assert row["state"] == "failed" and row["error_code"] == "article_quote"
    assert row["rejected_judgments"] == rejected.model_dump(mode="json")
    assert "proposed" not in row and "proposed_metrics" not in row


def test_pilot_is_capped_at_three_calls_and_ten_articles(tmp_path: Path) -> None:
    judge = FakeJudge()
    with pytest.raises(ValueError, match=r"0\.\.3"):
        asyncio.run(evaluate((case(),), judge, tmp_path / "too-many.json", 4))
    assert judge.calls == 0 and not (tmp_path / "too-many.json").exists()
    values = case().model_dump()
    values["articles"] = [values["articles"][0]] * 11
    with pytest.raises(ValueError):
        PilotCase.model_validate(values)
