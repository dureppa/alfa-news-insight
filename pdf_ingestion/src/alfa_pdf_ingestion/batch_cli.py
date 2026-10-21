"""CLI for explicit offline batch preparation."""

import argparse
import sys
from collections import Counter
from pathlib import Path

from alfa_pdf_ingestion.batch import BatchError, prepare_directory
from alfa_pdf_ingestion.pipeline import PreparationError


def print_report(report: dict) -> int:
    counts = Counter(entry["status"] for entry in report["entries"])
    print(
        "Результаты: " + ", ".join(f"{status}={count}" for status, count in sorted(counts.items()))
    )
    for entry in report["entries"]:
        if entry.get("error"):
            print(f"{entry['input_file']}: {entry['error']}", file=sys.stderr)
    return int(not report["complete"] or bool(counts["failed"] + counts["not_prepared"]))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Последовательно подготовить директорию PDF с кешем по SHA256 и профилю."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    prepare = commands.add_parser("prepare", help="Подготовить PDF без подключения к БД.")
    prepare.add_argument("input_dir", type=Path)
    prepare.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        return print_report(prepare_directory(args.input_dir, args.output_dir))
    except (BatchError, PreparationError, OSError) as exc:
        print(f"Ошибка пакетной подготовки: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print(
            "Подготовка прервана; повторный запуск переиспользует готовые артефакты.",
            file=sys.stderr,
        )
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
