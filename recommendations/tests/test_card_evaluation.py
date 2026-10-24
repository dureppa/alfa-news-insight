from pathlib import Path

import pytest

from recommendations.card_evaluation import evaluate_card_review


def test_short_feed_penalizes_precision_at_five_and_separates_general_context(
    tmp_path: Path,
) -> None:
    path = tmp_path / "review.csv"
    path.write_text(
        "company_id,role,rank,relevance_0_1_2\nU_1,finance,1,2\nU_1,finance,2,1\nU_1,finance,3,0\n"
    )
    result = evaluate_card_review(path, "author")
    assert result.reviewed_pairs == 3 and result.groups_with_five == 0
    assert result.precision_at_5_strict == 0.2
    assert result.precision_at_5_including_context == 0.4
    assert result.precision_over_returned_strict == 1 / 3


@pytest.mark.parametrize(
    "rows",
    [
        "",
        "U_1,finance,1,\n",
        "U_1,finance,1,3\n",
        "U_1,finance,2,2\n",
        "U_1,finance,1,2\nU_1,finance,1,2\n",
    ],
)
def test_invalid_or_incomplete_labels_are_not_silently_counted(tmp_path: Path, rows: str) -> None:
    path = tmp_path / "bad.csv"
    path.write_text("company_id,role,rank,relevance_0_1_2\n" + rows)
    with pytest.raises(ValueError):
        evaluate_card_review(path, "human")
