"""Prevent reintroducing private input documents and extracted corpora."""

import pytest
from ops.publication import forbidden_path, main


@pytest.mark.parametrize(
    "path",
    [
        "incoming/Report.PDF",
        "profiles.CSV",
        "task.pptx",
        "webinar.docx",
        "agent/bank_rag/resources/extract.json",
        "recommendations/benchmarks/report.json",
        "docs/agent/examples/profile.json",
        "agent/evaluations/private-results.json",
    ],
)
def test_private_inputs_are_rejected(path: str) -> None:
    assert forbidden_path(path)


@pytest.mark.parametrize(
    "path",
    [
        "frontend/src/assets/team/olga-lukyanenko.png",
        "LICENSE",
        "backend/catalog.py",
        "agent/evaluations/quality-regressions.json",
    ],
)
def test_code_team_and_synthetic_tests_are_allowed(path: str) -> None:
    assert not forbidden_path(path)


def test_publishable_tree_contains_no_private_input_files() -> None:
    assert main() == 0
