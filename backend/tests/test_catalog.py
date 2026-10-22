import csv
from decimal import Decimal
from pathlib import Path

from backend.agent_bridge import prepare_agent_context
from backend.catalog import (
    COMPANY_FILE,
    OFFICE_FILE,
    PAYMENT_FILE,
    bundled_catalog_dir,
    company_label,
    read_offices,
    read_payments,
)
from backend.stubs import _stub, slice_feed


def test_bundled_catalog_is_stored_with_the_api():
    directory = bundled_catalog_dir()
    for name in (COMPANY_FILE, PAYMENT_FILE, OFFICE_FILE):
        path = directory / name
        assert path.is_file()
        assert path.stat().st_size > 0


def test_company_label_uses_okved_and_city_instead_of_a_legal_name():
    assert (
        company_label("U_67", "Торговля оптовая", "г. Новосибирск")
        == "U_67 · Торговля оптовая, г. Новосибирск"
    )


def test_payment_and_office_files_keep_the_source_columns(tmp_path: Path):
    payments = tmp_path / "payments.csv"
    with payments.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, delimiter=";")
        writer.writerow(["BENEFICIARY", "PAYER", "PAY_AMT", "PAY_CNT"])
        writer.writerow(["U_2", "U_1", "10.5", "2"])
    offices = tmp_path / "offices.csv"
    with offices.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, delimiter=";")
        writer.writerow(["SYNTHETIC_F", "CITY_NAME", "RC_NAME", "SYNTHETIC_U"])
        writer.writerow(["F_1", 'Мск "Юг"', "МОСКОВСКИЙ", "U_2"])

    assert read_payments(payments) == (("U_2", "U_1", Decimal("10.5"), 2),)
    assert read_offices(offices) == (("F_1", 'Мск "Юг"', "МОСКОВСКИЙ", "U_2"),)


def test_feed_slice_rejects_an_unknown_cursor():
    items = [
        _stub(
            "one",
            "Ставка",
            "2026-01-01",
            "Один",
            "Кратко",
            "Факт",
            "Почему",
            "Влияние",
            None,
            "Ограничение",
        )
    ]
    assert slice_feed(items, "missing") is None
    page, cursor = slice_feed(items, "") or ([], None)
    assert [item.id for item in page] == ["one"]
    assert cursor is None


def test_agent_context_is_not_built_without_a_database():
    assert prepare_agent_context("U_67", "event-1", "finance") is None
