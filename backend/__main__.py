"""Явная загрузка каталога. Импорт не выполняется при старте API."""

import argparse
import sys
from pathlib import Path

import psycopg
from dotenv import load_dotenv

from backend.catalog import import_catalog
from backend.database import database_url, initialize


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description="Загрузка компаний, платежей и отделений")
    result.add_argument("--env-file", type=Path)
    commands = result.add_subparsers(dest="command", required=True)
    commands.add_parser("init-db")
    catalog = commands.add_parser("import-catalog")
    catalog.add_argument("directory", type=Path)
    return result


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    if args.env_file is not None:
        load_dotenv(args.env_file, override=False)
    if database_url() is None:
        print("Задайте APP_DATABASE_URL", file=sys.stderr)
        return 2
    try:
        if args.command == "init-db":
            initialize()
            print("Схема app создана")
            return 0
        companies, payments, offices = import_catalog(args.directory)
    except (FileNotFoundError, ValueError, OSError, RuntimeError, psycopg.Error) as error:
        print(str(error), file=sys.stderr)
        return 2
    print(f"Компании: {companies}. Платежи: {payments}. Отделения: {offices}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
