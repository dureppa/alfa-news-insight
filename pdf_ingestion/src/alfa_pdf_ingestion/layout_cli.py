"""Explicit enrichment of an already prepared bundle; no OCR, network or LLM."""

import argparse
import os
import sys
from pathlib import Path

import psycopg

from alfa_pdf_ingestion.database import database_error_message
from alfa_pdf_ingestion.layout import prepare_layout, read_layout
from alfa_pdf_ingestion.layout_db import import_layout
from alfa_pdf_ingestion.manifest import ManifestError, load_manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Сохранить все слова OCR-PDF с координатами, не меняя сырой текст."
    )
    parser.add_argument("command", choices=["prepare", "import"])
    parser.add_argument(
        "bundle", type=Path, help="Существующий каталог с document.json/source.pdf/searchable.pdf"
    )
    parser.add_argument("--output-dir", type=Path, help="Новый каталог для layout.json")
    parser.add_argument("--layout-file", type=Path)
    args = parser.parse_args(argv)
    if args.command == "prepare" and (args.output_dir is None or args.layout_file is not None):
        parser.error("prepare требует --output-dir и не принимает --layout-file")
    if args.command == "import" and (args.layout_file is None or args.output_dir is not None):
        parser.error("import требует --layout-file и не принимает --output-dir")
    try:
        if args.command == "prepare":
            data = prepare_layout(args.bundle, args.output_dir)
            print(
                f"Координатный слой: {args.output_dir / 'layout.json'}; страниц: {len(data['pages'])}."
            )
        else:
            dsn = os.environ.get("DATABASE_URL", "")
            if not dsn.strip():
                raise ManifestError("Для импорта задайте DATABASE_URL; ключ LLM не нужен.")
            parent = load_manifest(args.bundle / "document.json")
            result = import_layout(
                dsn, read_layout(args.layout_file, parent, args.bundle / "searchable.pdf"), parent
            )
            print(
                f"layout_result_id={result.layout_result_id}; processing_result_id={result.processing_result_id}; created={result.created}."
            )
    except psycopg.Error as exc:
        print(database_error_message(exc), file=sys.stderr)
        return 1
    except ManifestError as exc:
        print(f"Не удалось подготовить/сохранить layout: {exc}", file=sys.stderr)
        return 1
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print(f"Не удалось подготовить/сохранить layout: {type(exc).__name__}.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
