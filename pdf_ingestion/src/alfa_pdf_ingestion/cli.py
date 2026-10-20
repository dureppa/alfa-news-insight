"""Command-line entry point for explicit preparation of one document."""

import argparse
from datetime import date
from pathlib import Path
import sys

from alfa_pdf_ingestion.pipeline import PreparationError, prepare_pdf


def _publication_date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("Нужна дата в формате YYYY-MM-DD.") from exc


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Подготовить один PDF: оригинал, поисковая копия и текст страниц."
    )
    parser.add_argument("source", type=Path, help="Путь к исходному PDF.")
    parser.add_argument(
        "--output-dir", type=Path, required=True, help="Новый каталог результата."
    )
    parser.add_argument("--title", help="Название документа; без выдуманного значения.")
    parser.add_argument("--source-url", help="Ссылка на оригинал; файл не скачивается.")
    parser.add_argument("--published-at", type=_publication_date, help="Дата YYYY-MM-DD.")
    args = parser.parse_args(argv)
    try:
        document = prepare_pdf(
            args.source,
            args.output_dir,
            title=args.title,
            source_url=args.source_url,
            published_at=args.published_at,
        )
    except PreparationError as exc:
        print(f"Ошибка: {exc}", file=sys.stderr)
        return 1
    print(f"Подготовлено страниц: {len(document.pages)}")
    print(f"Результат: {args.output_dir.absolute()}")
    print(f"Предупреждений проверки: {len(document.quality.issues)} "
          "(quality.issues в document.json).")
    print("Текст требует проверки по оригиналу: review_status=unreviewed.")
    return 0
