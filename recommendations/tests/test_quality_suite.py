import csv
from pathlib import Path

import pytest
from pydantic import ValidationError

from recommendations.quality_suite import (
    FrozenCorpus,
    QualitySuite,
    RankingSample,
    export_blind,
    score_sample,
    validate_corpus,
)
from recommendations.tests.conftest import NOW
from recommendations.tests.test_article_service import article_setup


def suite() -> QualitySuite:
    return QualitySuite.model_validate(
        {
            "version": "synthetic-unit",
            "inputs_sha256": "a" * 64,
            "as_of": NOW,
            "reviewer": "author",
            "annotation_note": "Artificial unit data, not a quality benchmark",
            "profile_versions": {"TEST_COMPANY": "test-profile"},
            "articles": [
                {
                    "source_id": f"test-{i}",
                    "content_sha256": str(i) * 64,
                    "title": f"Synthetic article {i}",
                    "url": f"https://example.invalid/{i}",
                    "event_group": f"test-event-{i}",
                    "split": "development" if i < 2 else "holdout",
                }
                for i in range(3)
            ],
            "judgments": [
                {
                    "company_id": "TEST_COMPANY",
                    "source_id": f"test-{i}",
                    "applicability": 2 if i == 0 else 0,
                    "utility": {"finance": 3 if i == 0 else 0, "management": 0, "risk": 0},
                    "impact_kind": "opportunity" if i == 0 else "watch",
                    "reason": "Synthetic test judgment",
                }
                for i in range(3)
            ],
        }
    )


def test_exhaustive_synthetic_matrix_and_event_split() -> None:
    frozen = suite()
    assert len(frozen.articles) == 3
    assert len(frozen.profile_versions) == 1
    assert len(frozen.judgments) == 3
    assert frozen.reviewer == "author"
    assert {a.split for a in frozen.articles} == {"development", "holdout"}
    missing = frozen.model_dump()
    missing["judgments"] = missing["judgments"][:-1]
    with pytest.raises(ValidationError, match="exactly one judgment"):
        QualitySuite.model_validate(missing)
    duplicate_event = frozen.model_dump()
    duplicate_event["articles"][1]["event_group"] = duplicate_event["articles"][0]["event_group"]
    duplicate_event["articles"][1]["split"] = (
        "development" if frozen.articles[0].split == "holdout" else "holdout"
    )
    with pytest.raises(ValidationError, match="same split"):
        QualitySuite.model_validate(duplicate_event)


def test_empty_and_short_feeds_do_not_get_perfect_precision() -> None:
    frozen = suite()
    empty = score_sample(
        frozen, RankingSample(company_id="TEST_COMPANY", role="finance", source_ids=())
    )
    assert empty["p1"] == empty["p5"] == empty["ndcg5"] == empty["recall"] == 0
    assert empty["missing_top5"] == 5
    best = next(
        j for j in frozen.judgments if j.company_id == "TEST_COMPANY" and j.utility.finance == 3
    )
    short = score_sample(
        frozen,
        RankingSample(company_id="TEST_COMPANY", role="finance", source_ids=(best.source_id,)),
    )
    assert short["p1"] == 1 and short["p5"] == 0.2 and short["missing_top5"] == 4


def test_unjudged_duplicates_and_wrong_split_are_errors() -> None:
    frozen = suite()
    source = next(a.source_id for a in frozen.articles if a.split == "development")
    for ids in (("unknown",), (source, source)):
        with pytest.raises(ValueError):
            score_sample(
                frozen, RankingSample(company_id="TEST_COMPANY", role="finance", source_ids=ids)
            )
    with pytest.raises(ValueError, match="outside selected split"):
        score_sample(
            frozen,
            RankingSample(company_id="TEST_COMPANY", role="finance", source_ids=(source,)),
            split="holdout",
        )


def test_order_affects_ndcg_and_directional_errors_are_separate() -> None:
    frozen = suite()
    labels = [j for j in frozen.judgments if j.company_id == "TEST_COMPANY"]
    good = next(j for j in labels if j.utility.finance == 3)
    bad = next(j for j in labels if j.utility.finance == 0)
    ordered = RankingSample(
        company_id="TEST_COMPANY",
        role="finance",
        source_ids=(good.source_id, bad.source_id),
        impact_kinds={bad.source_id: "risk"},
    )
    forward = score_sample(frozen, ordered)
    reverse = score_sample(
        frozen, ordered.model_copy(update={"source_ids": tuple(reversed(ordered.source_ids))})
    )
    assert forward["p5"] == reverse["p5"]
    assert float(forward["ndcg5"] or 0) > float(reverse["ndcg5"] or 0)
    assert forward["unsupported_direction"] == 1


def test_changed_inputs_fail_and_blind_export_contains_no_author_labels(tmp_path: Path) -> None:
    repo, _, _ = article_setup(1)
    company = repo.get_company("U_UNIT")
    card = repo.list_cards()[0]
    source = card.article.source
    original = suite()
    frozen = original.model_copy(
        update={
            "as_of": NOW,
            "profile_versions": {company.company_id: company.source.source_id},
            "articles": (
                original.articles[0].model_copy(
                    update={
                        "source_id": source.source_id,
                        "content_sha256": card.article.content_sha256,
                        "title": source.title,
                        "url": source.url,
                        "split": "holdout",
                    }
                ),
            ),
            "judgments": (
                original.judgments[0].model_copy(
                    update={"company_id": company.company_id, "source_id": source.source_id}
                ),
            ),
        }
    )
    corpus = FrozenCorpus(as_of=NOW, companies=(company,), cards=(card,))
    validate_corpus(frozen, corpus)
    changed = card.model_copy(
        update={
            "article": card.article.model_copy(
                update={"source": source.model_copy(update={"text": source.text + " Changed"})}
            )
        }
    )
    with pytest.raises(ValueError, match="missing or changed"):
        validate_corpus(frozen, corpus.model_copy(update={"cards": (changed,)}))
    with pytest.raises(ValueError, match="Company snapshot"):
        validate_corpus(
            frozen,
            corpus.model_copy(
                update={"companies": (company.model_copy(update={"ambiguous": True}),)}
            ),
        )
    output = tmp_path / "blind.csv"
    export_blind(frozen, corpus, output)
    with output.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == 1
    assert rows[0]["impact_kind"] == rows[0]["finance_0_1_2_3"] == rows[0]["reason"] == ""
    assert "method" not in rows[0] and "rank" not in rows[0]
    with pytest.raises(FileExistsError):
        export_blind(frozen, corpus, output)
