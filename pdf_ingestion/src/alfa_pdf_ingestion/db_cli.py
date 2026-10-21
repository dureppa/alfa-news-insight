"""Explicit schema initialization and import of an already prepared PDF bundle."""

import argparse
import os
import sys
from pathlib import Path

import psycopg

from alfa_pdf_ingestion.batch import BatchError, import_directory, prepare_directory
from alfa_pdf_ingestion.batch_cli import print_report
from alfa_pdf_ingestion.database import database_error_message, import_manifest, initialize_database
from alfa_pdf_ingestion.manifest import ManifestError, load_manifest
from alfa_pdf_ingestion.pipeline import PreparationError


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Подготовить PDF с проверкой PostgreSQL или импортировать готовый результат."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init", help="Создать отдельную схему pdf_ingestion и начальные таблицы.")
    importer = commands.add_parser(
        "import", help="Проверить и импортировать document.json вместе с source.pdf."
    )
    importer.add_argument("manifest", type=Path)
    directory = commands.add_parser(
        "import-directory", help="Импортировать готовые JSON из batch-report.json без OCR."
    )
    directory.add_argument("root", type=Path)
    prepare = commands.add_parser(
        "prepare-directory", help="Проверить готовые результаты в БД перед кешем и OCR."
    )
    prepare.add_argument("input_dir", type=Path)
    prepare.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args(argv)

    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        print("Ошибка: задайте DATABASE_URL в окружении.", file=sys.stderr)
        return 1
    try:
        if args.command == "init":
            initialize_database(dsn)
            print("Схема pdf_ingestion подготовлена.")
        elif args.command == "prepare-directory":
            return print_report(prepare_directory(args.input_dir, args.output_dir, dsn=dsn))
        elif args.command == "import-directory":
            return print_report(import_directory(dsn, args.root))
        else:
            result = import_manifest(dsn, load_manifest(args.manifest))
            print(
                f"Документ: {result.document_id}; публикация: {result.publication_id}; "
                f"результат обработки: {result.processing_result_id}."
            )
            print(f"Страниц: {result.page_count}.")
            print(
                "Результат добавлен."
                if result.created_result
                else "Готовый результат уже есть; страницы не дублировались."
            )
            print("Текст не изменён: review_status=unreviewed.")
    except (ManifestError, BatchError, PreparationError, OSError) as exc:
        print(f"Ошибка данных: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print(
            "Операция прервана; готовые результаты сохранены, команду можно повторить.",
            file=sys.stderr,
        )
        return 130
    except psycopg.Error as exc:
        # Driver exception strings may contain credentials from a malformed DSN.
        print(database_error_message(exc), file=sys.stderr)
        return 1
    return 0
