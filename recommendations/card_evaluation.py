"""Small, explicit top-5 review metrics. Labels are supplied by the reviewer."""

import csv
from collections import defaultdict
from pathlib import Path
from typing import Literal

from pydantic import Field

from agent.contracts import AgentModel, AudienceRole, NonBlank


class ReviewedCard(AgentModel):
    company_id: NonBlank
    role: AudienceRole
    rank: int = Field(ge=1, le=5)
    grade: int = Field(ge=0, le=2)


class CardReviewMetrics(AgentModel):
    reviewer: Literal["author", "human"]
    reviewed_pairs: int
    company_role_groups: int
    groups_with_five: int
    strict_relevant: int
    general_context: int
    irrelevant: int
    precision_at_5_strict: float
    precision_at_5_including_context: float
    precision_over_returned_strict: float
    limitation: str = "Only reviewed top-5 candidates are labelled; recall and full-corpus ranking quality are not measured."


def evaluate_card_review(path: Path, reviewer: Literal["author", "human"]) -> CardReviewMetrics:
    groups: dict[tuple[str, AudienceRole], list[ReviewedCard]] = defaultdict(list)
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        required = {"company_id", "role", "rank", "relevance_0_1_2"}
        if not required <= set(reader.fieldnames or ()):
            raise ValueError("Missing card review columns")
        for raw in reader:
            row = ReviewedCard.model_validate(
                {
                    "company_id": raw["company_id"],
                    "role": raw["role"],
                    "rank": raw["rank"],
                    "grade": raw["relevance_0_1_2"],
                }
            )
            groups[(row.company_id, row.role)].append(row)
    if not groups:
        raise ValueError("Empty card review")
    for rows in groups.values():
        ranks = sorted(row.rank for row in rows)
        if ranks != list(range(1, len(rows) + 1)):
            raise ValueError("Review ranks must be unique and contiguous from one")
    labels = [row.grade for rows in groups.values() for row in rows]
    strict = labels.count(2)
    context = labels.count(1)
    return CardReviewMetrics(
        reviewer=reviewer,
        reviewed_pairs=len(labels),
        company_role_groups=len(groups),
        groups_with_five=sum(len(rows) == 5 for rows in groups.values()),
        strict_relevant=strict,
        general_context=context,
        irrelevant=labels.count(0),
        precision_at_5_strict=strict / (5 * len(groups)),
        precision_at_5_including_context=(strict + context) / (5 * len(groups)),
        precision_over_returned_strict=strict / len(labels),
    )
