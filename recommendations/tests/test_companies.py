import csv
from pathlib import Path

import pytest

from recommendations.companies import normalize_company, read_companies
from recommendations.service import AmbiguousProfileError, RecommendationService
from recommendations.tests.conftest import MemoryRepository, company


def test_import_preserves_hash_rows_facts_and_unknown_revenue(tmp_path: Path) -> None:
    path = tmp_path / "companies.csv"
    original = company().raw_rows[0]
    with path.open("w", encoding="utf-8-sig", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=list(original), delimiter=";")
        writer.writeheader()
        writer.writerow(original)
    digest, records = read_companies(path)
    record = records[0]
    assert len(digest) == 64
    assert record.raw_rows == (original,)
    assert record.source.row_numbers == (2,)
    assert record.source.file_sha256 == digest
    assert "1000.0" in record.source.text
    assert all("REVENUE" not in fact.text for fact in record.profile.facts)
    assert "revenue_unit" in record.profile.missing_fields
    assert record.sector == "construction"
    assert record.flags["CL_PRODUCT_LOA_MARK"] is True


def test_conflicting_identity_is_rejected_without_choosing_first_row() -> None:
    first = company().raw_rows[0]
    second = {**first, "MAINOKVED_CODE": "62.01"}
    record = normalize_company("U_UNIT", [(2, first), (3, second)], "hash", "unit.csv")
    repo = MemoryRepository()
    repo.companies["U_UNIT"] = record
    assert record.ambiguous and not record.profile.facts
    assert len(record.raw_rows) == 2
    with pytest.raises(AmbiguousProfileError):
        RecommendationService(repo).get_company_profile("U_UNIT")


def test_exact_duplicate_rows_are_not_conflicting() -> None:
    row = company().raw_rows[0]
    record = normalize_company("U_UNIT", [(2, row), (3, row)], "hash", "unit.csv")
    assert not record.ambiguous
    assert record.source.row_numbers == (2, 3)


@pytest.mark.parametrize("flag", ["0.0", "", "wrong"])
def test_country_without_positive_fts_is_not_evidence(flag: str) -> None:
    record = company(FTS_FLAG=flag)
    assert not record.countries
    assert record.flags["FTS_FLAG"] is None
    assert "fts_conflict" in record.warnings
    assert all("FTS_COUNTRY_NAME" not in fact.id for fact in record.profile.facts)


def test_positive_fts_without_country_remains_a_known_flag() -> None:
    record = company(FTS_COUNTRY_NAME="")
    assert record.flags["FTS_FLAG"] is True
    assert not record.countries
    assert "FTS_COUNTRY_NAME" in record.profile.missing_fields


def test_zero_product_is_scoped_to_bank_and_registration_is_labelled() -> None:
    record = company(CL_PRODUCT_LOA_MARK="0.0", CL_PRODUCT_DEP_MARK="")
    fact = next(fact for fact in record.profile.facts if fact.id.endswith(":CL_PRODUCT_LOA_MARK"))
    assert "банковском наборе" in fact.text
    assert "CL_PRODUCT_DEP_MARK" in record.profile.missing_fields
    region = next(fact for fact in record.profile.facts if fact.id.endswith(":REGION"))
    assert "регистрации" in region.text


@pytest.mark.parametrize("text", ["ID;NAME\na;b\n", "SYNTHETIC_U,MAINOKVED_CODE\na,b\n"])
def test_wrong_csv_schema_is_rejected(tmp_path: Path, text: str) -> None:
    path = tmp_path / "bad.csv"
    path.write_text(text)
    with pytest.raises(ValueError, match="columns"):
        read_companies(path)
