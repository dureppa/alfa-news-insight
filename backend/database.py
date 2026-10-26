"""Подключение API к PostgreSQL. Без APP_DATABASE_URL экраны остаются на памяти процесса."""

import os
from pathlib import Path

import psycopg


def database_url() -> str | None:
    value = os.environ.get("APP_DATABASE_URL", "").strip()
    return value or None


def ensure_password() -> None:
    if os.environ.get("PGPASSWORD", "").strip():
        return
    password = os.environ.get("PDF_DB_PASSWORD", "").strip()
    if password:
        os.environ["PGPASSWORD"] = password


def connect() -> psycopg.Connection:
    url = database_url()
    if url is None:
        raise RuntimeError("APP_DATABASE_URL is not set")
    ensure_password()
    return psycopg.connect(url)


def initialize() -> None:
    schema = Path(__file__).with_name("schema.sql").read_text()
    with connect() as connection:
        connection.execute(schema)
        connection.execute(Path(__file__).with_name("telemetry_schema.sql").read_text())
