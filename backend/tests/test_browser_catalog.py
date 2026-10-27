"""The browser fixture is a coherent subset of existing rows, including duplicate company rows."""

import csv
from pathlib import Path

from ops.e2e import COMPANIES, OFFICES, PAYMENTS, prepare_catalog


def test_catalog_subset_preserves_original_values_and_related_records(tmp_path: Path) -> None:
    source, target = tmp_path / "source", tmp_path / "target"
    source.mkdir()
    companies = [{"SYNTHETIC_U": f"fixture-{index}", "value": str(index)} for index in range(10)]
    companies.append({"SYNTHETIC_U": "fixture-0", "value": "duplicate kept"})
    offices = [{"SYNTHETIC_U": row["SYNTHETIC_U"], "city": "fixture"} for row in companies[:10]]
    payments = [
        {"BENEFICIARY": f"fixture-{index}", "PAYER": "other-fixture", "PAY_AMT": "12.34"}
        for index in range(10)
    ]
    originals = {COMPANIES: companies, OFFICES: offices, PAYMENTS: payments}
    for name, rows in originals.items():
        with (source / name).open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]), delimiter=";")
            writer.writeheader()
            writer.writerows(rows)
    prepare_catalog(source, target)
    for name, rows in originals.items():
        with (target / name).open(newline="") as stream:
            actual = list(csv.DictReader(stream, delimiter=";"))
        key = "BENEFICIARY" if name == PAYMENTS else "SYNTHETIC_U"
        assert actual == [row for row in rows if int(row[key].split("-")[-1]) < 8]
