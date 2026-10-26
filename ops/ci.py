"""Small CI checks shared with local development; no third-party dependencies."""

import argparse
import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]


def changed_paths(base: str, head: str) -> list[str]:
    result = subprocess.run(
        ["git", "diff", "--name-only", "-z", base, head],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    return [path for path in result.stdout.split("\0") if path]


def docs_only(paths: list[str]) -> bool:
    return bool(paths) and all(Path(path).suffix == ".md" for path in paths)


def check_links(paths: list[str]) -> list[str]:
    errors: list[str] = []
    for name in paths:
        path = ROOT / name
        if path.suffix != ".md" or not path.is_file():
            continue
        content = re.sub(r"```.*?```", "", path.read_text(), flags=re.DOTALL)
        for match in re.finditer(r"\]\(<?([^\s)>]+)>?(?:\s+\"[^\"]*\")?\)", content):
            target = unquote(match[1])
            parts = urlsplit(target)
            if parts.scheme or parts.netloc or not parts.path:
                continue
            destination = path.parent / parts.path
            if not destination.exists():
                errors.append(f"{name}: не найден локальный путь {parts.path}")
    return errors


def check_sql_reports(directory: Path) -> list[str]:
    errors: list[str] = []
    for component in ("backend", "agent", "recommendations"):
        path = directory / f"{component}.xml"
        if not path.is_file():
            errors.append(f"Нет отчёта {path.name}")
            continue
        cases = ET.parse(path).getroot().findall(".//testcase")
        if not cases:
            errors.append(f"Пустой отчёт {path.name}")
        for case in cases:
            if case.find("skipped") is not None:
                identity = f"{case.get('classname', '')}.{case.get('name', '')}"
                # A real model-weight test is intentionally outside the offline CI contract.
                if identity != (
                    "recommendations.tests.test_encoder."
                    "test_real_cpu_encoder_handles_russian_and_padding_without_network"
                ):
                    errors.append(f"Неожиданный пропуск: {identity}")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["classify", "docs", "sql-reports"])
    parser.add_argument("--base", default="HEAD^")
    parser.add_argument("--head", default="HEAD")
    args = parser.parse_args()
    if args.command == "sql-reports":
        errors = check_sql_reports(ROOT / "test-results")
    else:
        paths = changed_paths(args.base, args.head)
        if args.command == "classify":
            value = "true" if docs_only(paths) else "false"
            output = os.environ.get("GITHUB_OUTPUT")
            if output:
                with Path(output).open("a") as stream:
                    stream.write(f"docs_only={value}\n")
            print(f"docs_only={value}")
            return 0
        subprocess.run(["git", "diff", "--check", args.base, args.head], cwd=ROOT, check=True)
        errors = check_links(paths)
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1
    print("Проверки CI: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
