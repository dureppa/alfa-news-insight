"""Reject private input formats and archived case outputs in the publishable tree."""

import subprocess
from pathlib import Path, PurePosixPath

FORBIDDEN_SUFFIXES = {
    ".csv",
    ".pdf",
    ".ppt",
    ".pptx",
    ".doc",
    ".docx",
    ".xls",
    ".xlsx",
    ".zip",
    ".gz",
}
FORBIDDEN_PREFIXES = (
    "backend/data/catalog/",
    "pdf_ingestion/sources/",
    "agent/bank_rag/resources/",
    "docs/agent/evaluations/",
    "docs/agent/examples/",
    "docs/pdf/evaluations/",
    "recommendations/benchmarks/",
)


def forbidden_path(path: str) -> bool:
    return (
        PurePosixPath(path).suffix.lower() in FORBIDDEN_SUFFIXES
        or path.startswith(FORBIDDEN_PREFIXES)
        or (
            path.startswith("agent/evaluations/")
            and path != "agent/evaluations/quality-regressions.json"
        )
    )


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    tracked = subprocess.check_output(["git", "ls-files", "-z"], cwd=root).decode().split("\0")
    violations = [
        path for path in tracked if path and (root / path).is_file() and forbidden_path(path)
    ]
    if violations:
        print("Private publication inputs found:\n" + "\n".join(violations))
        return 1
    print(
        "Publication file check passed (current tree only; history and GitHub require separate review)."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
