"""Каталог компаний, платежи и отделения. Юридических названий в CSV нет."""

import csv
from decimal import Decimal, InvalidOperation
from pathlib import Path

import psycopg

from backend.database import connect, database_url, ensure_password, initialize
from backend.models import CompanyHit, CompanySearchOut, Option
from recommendations.companies import read_companies
from recommendations.storage import PostgresRepository

COMPANY_FILE = "df_Uid_data_hack.csv"
PAYMENT_FILE = "df_Uid_payment_hack.csv"
OFFICE_FILE = "df_Fid_Uid_link_hack.csv"
SEARCH_LIMIT = 100

PRODUCT_ROLES = (
    ("CL_PRODUCT_RKO_MARK", "rko", "Расчётный счёт"),
    ("CL_PRODUCT_GAR_MARK", "guarantee", "Гарантия"),
    ("CL_PRODUCT_LOA_MARK", "loan", "Кредит"),
    ("CL_PRODUCT_LEA_MARK", "leasing", "Лизинг"),
    ("CL_PRODUCT_DEP_MARK", "deposit", "Депозит"),
    ("CL_PRODUCT_ZPP_MARK", "payroll", "Зарплатный проект"),
    ("FACTORING_MARK", "factoring", "Факторинг"),
)


def company_label(company_id: str, okved_name: str, city: str) -> str:
    place = ", ".join(part for part in (okved_name.strip(), city.strip()) if part)
    if place:
        return f"{company_id} · {place}"
    return company_id


def product_roles(flags: dict[str, object]) -> tuple[Option, ...]:
    roles: list[Option] = []
    for field, role_id, name in PRODUCT_ROLES:
        if flags.get(field) is True:
            roles.append(Option(id=role_id, name=name))
    return tuple(roles)


def read_payments(path: Path) -> tuple[tuple[str, str, Decimal, int], ...]:
    rows: list[tuple[str, str, Decimal, int]] = []
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, delimiter=";")
        if reader.fieldnames is None or not {"BENEFICIARY", "PAYER", "PAY_AMT", "PAY_CNT"}.issubset(
            reader.fieldnames
        ):
            raise ValueError("Payment CSV is missing required columns")
        for line, raw in enumerate(reader, start=2):
            beneficiary = raw["BENEFICIARY"].strip()
            payer = raw["PAYER"].strip()
            if not beneficiary or not payer:
                raise ValueError(f"Missing payment company at row {line}")
            try:
                amount = Decimal(raw["PAY_AMT"].strip())
                count = int(raw["PAY_CNT"].strip())
            except (InvalidOperation, ValueError) as error:
                raise ValueError(f"Bad payment amount at row {line}") from error
            if count < 0:
                raise ValueError(f"Bad payment count at row {line}")
            rows.append((beneficiary, payer, amount, count))
    return tuple(rows)


def read_offices(path: Path) -> tuple[tuple[str, str, str, str], ...]:
    rows: list[tuple[str, str, str, str]] = []
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, delimiter=";")
        expected = {"SYNTHETIC_F", "CITY_NAME", "RC_NAME", "SYNTHETIC_U"}
        if reader.fieldnames is None or not expected.issubset(reader.fieldnames):
            raise ValueError("Office CSV is missing required columns")
        for line, raw in enumerate(reader, start=2):
            office_id = raw["SYNTHETIC_F"].strip()
            company_id = raw["SYNTHETIC_U"].strip()
            if not office_id or not company_id:
                raise ValueError(f"Missing office link at row {line}")
            rows.append((office_id, raw["CITY_NAME"].strip(), raw["RC_NAME"].strip(), company_id))
    return tuple(rows)


def _like(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _hit(company_id: str, payload: dict[str, object]) -> CompanyHit | None:
    if payload.get("ambiguous") is True:
        return None
    raw_rows = payload.get("raw_rows")
    raw = raw_rows[0] if isinstance(raw_rows, list) and raw_rows else {}
    if not isinstance(raw, dict):
        raw = {}
    okved_name = raw.get("MAINOKVED_NAME", "")
    city = raw.get("CITY", "")
    flags = payload.get("flags")
    return CompanyHit(
        id=company_id,
        name=company_label(
            company_id,
            okved_name if isinstance(okved_name, str) else "",
            city if isinstance(city, str) else "",
        ),
        roles=product_roles(flags if isinstance(flags, dict) else {}),
    )


def catalog_ready() -> bool:
    if database_url() is None:
        return False
    try:
        with connect() as connection:
            row = connection.execute(
                "SELECT value FROM recommendations.state WHERE name = 'company_snapshot'"
            ).fetchone()
    except psycopg.Error:
        return False
    return row is not None and bool(row[0])


def search_companies(query: str) -> CompanySearchOut:
    if not catalog_ready():
        return CompanySearchOut(ready=False)
    text = query.strip()
    needle = _like(text)
    statement = """
        SELECT company_id, payload
        FROM recommendations.companies
        WHERE snapshot = (SELECT value FROM recommendations.state WHERE name = 'company_snapshot')
          AND COALESCE(payload->>'ambiguous', 'false') <> 'true'
          AND (
            %s = ''
            OR company_id ILIKE %s ESCAPE '\\'
            OR payload->'raw_rows'->0->>'MAINOKVED_NAME' ILIKE %s ESCAPE '\\'
            OR payload->'raw_rows'->0->>'CITY' ILIKE %s ESCAPE '\\'
            OR payload->'raw_rows'->0->>'REGION' ILIKE %s ESCAPE '\\'
          )
        ORDER BY company_id
        LIMIT %s
    """
    try:
        with connect() as connection:
            rows = connection.execute(
                statement, (text, needle, needle, needle, needle, SEARCH_LIMIT)
            ).fetchall()
    except psycopg.Error:
        return CompanySearchOut(ready=False)
    companies: list[CompanyHit] = []
    for company_id, payload in rows:
        if not isinstance(company_id, str) or not isinstance(payload, dict):
            continue
        hit = _hit(company_id, payload)
        if hit is not None:
            companies.append(hit)
    return CompanySearchOut(ready=True, companies=tuple(companies))


def find_company(company_id: str) -> CompanyHit | None:
    if not catalog_ready():
        return None
    try:
        with connect() as connection:
            row = connection.execute(
                "SELECT company_id, payload FROM recommendations.companies "
                "WHERE company_id = %s AND snapshot = "
                "(SELECT value FROM recommendations.state WHERE name = 'company_snapshot')",
                (company_id,),
            ).fetchone()
    except psycopg.Error:
        return None
    if row is None or not isinstance(row[0], str) or not isinstance(row[1], dict):
        return None
    return _hit(row[0], row[1])


def import_payments(path: Path) -> int:
    rows = read_payments(path)
    with connect() as connection:
        connection.execute("TRUNCATE app.payments")
        with (
            connection.cursor() as cursor,
            cursor.copy(
                "COPY app.payments (beneficiary, payer, amount, payment_count) FROM STDIN"
            ) as copy,
        ):
            for row in rows:
                copy.write_row(row)
    return len(rows)


def import_offices(path: Path) -> int:
    rows = read_offices(path)
    with connect() as connection:
        connection.execute("TRUNCATE app.offices")
        with (
            connection.cursor() as cursor,
            cursor.copy(
                "COPY app.offices (office_id, city_name, rc_name, company_id) FROM STDIN"
            ) as copy,
        ):
            for row in rows:
                copy.write_row(row)
    return len(rows)


def import_companies(path: Path) -> int:
    url = database_url()
    if url is None:
        raise RuntimeError("APP_DATABASE_URL is not set")
    ensure_password()
    repository = PostgresRepository(url)
    repository.initialize()
    digest, records = read_companies(path)
    repository.save_companies(digest, records)
    return len(records)


def bundled_catalog_dir() -> Path:
    return Path(__file__).resolve().parent / "data" / "catalog"


def catalog_is_loaded() -> bool:
    try:
        with connect() as connection:
            snapshot = connection.execute(
                "SELECT value FROM recommendations.state WHERE name = 'company_snapshot'"
            ).fetchone()
            payments = connection.execute("SELECT 1 FROM app.payments LIMIT 1").fetchone()
            offices = connection.execute("SELECT 1 FROM app.offices LIMIT 1").fetchone()
    except psycopg.Error:
        return False
    return bool(snapshot and snapshot[0] and payments and offices)


def ensure_bundled_catalog() -> None:
    if database_url() is None or catalog_is_loaded():
        return
    directory = bundled_catalog_dir()
    if not all((directory / name).is_file() for name in (COMPANY_FILE, PAYMENT_FILE, OFFICE_FILE)):
        return
    import_catalog(directory)


def import_catalog(directory: Path) -> tuple[int, int, int]:
    companies = directory / COMPANY_FILE
    payments = directory / PAYMENT_FILE
    offices = directory / OFFICE_FILE
    missing = [path.name for path in (companies, payments, offices) if not path.is_file()]
    if missing:
        raise FileNotFoundError(f"Missing CSV files: {', '.join(missing)}")
    initialize()
    return import_companies(companies), import_payments(payments), import_offices(offices)
