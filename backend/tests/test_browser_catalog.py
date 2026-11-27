"""Browser tests generate coherent artificial input without private source files."""

from pathlib import Path

from ops.e2e import COMPANIES, OFFICES, PAYMENTS, prepare_catalog

from backend.catalog import read_offices, read_payments
from recommendations.companies import read_companies


def test_generated_catalog_has_coherent_companies_offices_and_payments(tmp_path: Path) -> None:
    prepare_catalog(tmp_path)
    _, companies = read_companies(tmp_path / COMPANIES)
    ids = {company.company_id for company in companies}
    assert len(ids) == 8 and all(value.startswith("TEST_COMPANY_") for value in ids)
    assert all(not company.ambiguous for company in companies)
    offices = read_offices(tmp_path / OFFICES)
    payments = read_payments(tmp_path / PAYMENTS)
    assert {row[3] for row in offices} == ids
    assert {row[0] for row in payments} == {row[1] for row in payments} == ids
    before = (tmp_path / COMPANIES).read_bytes()
    prepare_catalog(tmp_path)
    assert (tmp_path / COMPANIES).read_bytes() == before
