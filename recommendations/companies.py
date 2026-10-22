"""Import the provided semicolon CSV without filling gaps or merging identities."""

import csv
import hashlib
import json
from collections import defaultdict
from pathlib import Path

from agent.contracts import CompanyProfile, SourceFragment
from recommendations.models import CompanyRecord, Sector, SourceRecord

PRODUCT_FIELDS = (
    "CL_PRODUCT_RKO_MARK",
    "CL_PRODUCT_GAR_MARK",
    "CL_PRODUCT_LOA_MARK",
    "CL_PRODUCT_LEA_MARK",
    "CL_PRODUCT_DEP_MARK",
    "CL_PRODUCT_ZPP_MARK",
    "FACTORING_MARK",
)
REQUIRED_FIELDS = {"SYNTHETIC_U", "MAINOKVED_CODE", "MAINOKVED_NAME", "FTS_FLAG", *PRODUCT_FIELDS}
SECTOR_CODES: tuple[tuple[range, Sector], ...] = (
    (range(1, 4), "agriculture"),
    (range(5, 10), "mining"),
    (range(10, 34), "manufacturing"),
    (range(35, 36), "energy"),
    (range(36, 40), "utilities"),
    (range(41, 44), "construction"),
    (range(46, 47), "wholesale"),
    (range(47, 48), "retail"),
    (range(45, 46), "retail"),
    (range(49, 54), "transport"),
    (range(55, 57), "hospitality"),
    (range(58, 64), "it"),
    (range(64, 67), "finance"),
    (range(68, 69), "real_estate"),
    (range(69, 76), "professional"),
    (range(86, 89), "healthcare"),
    (range(85, 86), "education"),
)


def normalize_country(value: str) -> str:
    value = " ".join(value.upper().replace("Ё", "Е").split())
    return {
        "КНР": "КИТАЙ",
        "CHINA": "КИТАЙ",
        "РОССИЙСКАЯ ФЕДЕРАЦИЯ": "РОССИЯ",
        "РФ": "РОССИЯ",
        "RUSSIA": "РОССИЯ",
        "TURKEY": "ТУРЦИЯ",
    }.get(value, value)


def sector_for(okved: str | None) -> Sector | None:
    if okved is None or not okved[:2].isdigit():
        return None
    code = int(okved[:2])
    return next((sector for codes, sector in SECTOR_CODES if code in codes), None)


def read_companies(path: Path) -> tuple[str, tuple[CompanyRecord, ...]]:
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    grouped: dict[str, list[tuple[int, dict[str, str]]]] = defaultdict(list)
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, delimiter=";")
        if not REQUIRED_FIELDS.issubset(reader.fieldnames or ()):
            raise ValueError("Company CSV is missing required columns")
        for line, raw in enumerate(reader, start=2):
            if None in raw or any(value is None for value in raw.values()):
                raise ValueError(f"Malformed CSV row {line}")
            if not raw["SYNTHETIC_U"].strip():
                raise ValueError(f"Missing company ID at row {line}")
            grouped[raw["SYNTHETIC_U"]].append((line, raw))
    return digest, tuple(
        normalize_company(key, rows, digest, path.name) for key, rows in grouped.items()
    )


def normalize_company(
    company_id: str, rows: list[tuple[int, dict[str, str]]], digest: str, filename: str
) -> CompanyRecord:
    raw_rows = tuple(row for _, row in rows)
    ambiguous = len({json.dumps(row, sort_keys=True) for row in raw_rows}) > 1
    row = raw_rows[0]
    source_id = f"company:{digest}:{company_id}"
    source = SourceRecord(
        source_id=source_id,
        kind="company_csv",
        title=filename,
        text=json.dumps(raw_rows, ensure_ascii=False),
        file_sha256=digest,
        row_numbers=tuple(line for line, _ in rows),
    )
    missing = {"profile_as_of", "revenue_unit", "revenue_validity"}
    warnings = ["profile_date_unknown", "revenue_not_used"]
    flags: dict[str, bool | None] = {}
    for field in (*PRODUCT_FIELDS, "FTS_FLAG"):
        flags[field] = {"1.0": True, "1": True, "0.0": False, "0": False}.get(
            row.get(field, "").strip()
        )
        if flags[field] is None:
            missing.add(field)
    countries = tuple(
        sorted(
            {
                normalize_country(country)
                for country in row.get("FTS_COUNTRY_NAME", "").split(",")
                if country.strip()
            }
        )
    )
    if countries and flags["FTS_FLAG"] is not True:
        flags["FTS_FLAG"] = None
        countries = ()
        missing.update(("FTS_FLAG", "FTS_COUNTRY_NAME"))
        warnings.append("fts_conflict")
    elif not countries:
        missing.add("FTS_COUNTRY_NAME")
    okved = row.get("MAINOKVED_CODE", "").strip() or None
    if okved is not None and not all(part.isdigit() for part in okved.split(".")):
        okved = None
        warnings.append("invalid_okved")
    facts: list[SourceFragment] = []
    if not ambiguous:
        for field in (
            "MAINOKVED_CODE",
            "MAINOKVED_NAME",
            "CITY",
            "REGION",
            *PRODUCT_FIELDS,
            "FTS_FLAG",
            "FTS_COUNTRY_NAME",
        ):
            value = row.get(field, "").strip()
            if not value or field in missing or (field == "MAINOKVED_CODE" and okved is None):
                missing.add(field)
                continue
            text = f"{field}: {value}"
            if field in PRODUCT_FIELDS:
                if flags[field] is None:
                    continue
                text += "; отметка продукта в предоставленном банковском наборе"
            if field in {"CITY", "REGION"}:
                text += "; место регистрации"
            if field == "FTS_FLAG":
                text += "; наличие информации ФТС, направление торговли неизвестно"
            facts.append(
                SourceFragment(
                    id=f"{source_id}:{field}",
                    source_id=source_id,
                    kind="company_fact",
                    company_id=company_id,
                    text=text,
                    quality_warnings=("profile_date_unknown",),
                )
            )
    else:
        warnings.append("ambiguous_profile")
    return CompanyRecord(
        company_id=company_id,
        source=source,
        raw_rows=raw_rows,
        profile=CompanyProfile(
            company_id=company_id, facts=tuple(facts), missing_fields=tuple(sorted(missing))
        ),
        flags=flags,
        okved=okved,
        sector=sector_for(okved),
        countries=countries,
        ambiguous=ambiguous,
        warnings=tuple(warnings),
    )
