"""Run browser scenarios against disposable nginx, API, and PostgreSQL containers."""

import csv
import hashlib
import os
import subprocess
import sys
from pathlib import Path

from ops.devtools import ROOT, run

COMPANIES = "df_Uid_data_hack.csv"
OFFICES = "df_Fid_Uid_link_hack.csv"
PAYMENTS = "df_Uid_payment_hack.csv"


def prepare_catalog(source: Path, target: Path) -> None:
    """Use unchanged case rows for eight existing companies, never generated business data."""
    with (source / OFFICES).open(encoding="utf-8-sig", newline="") as stream:
        office_ids = {row["SYNTHETIC_U"] for row in csv.DictReader(stream, delimiter=";")}
    selected: set[str] = set()
    with (source / COMPANIES).open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream, delimiter=";"):
            if row["SYNTHETIC_U"] in office_ids:
                selected.add(row["SYNTHETIC_U"])
            if len(selected) == 8:
                break
    if not selected:
        raise RuntimeError("No existing companies with offices in the bundled case.")
    target.mkdir(parents=True, exist_ok=True)
    for name in (COMPANIES, OFFICES, PAYMENTS):
        count = 0
        with (
            (source / name).open(encoding="utf-8-sig", newline="") as original,
            (target / name).open("w", encoding="utf-8", newline="") as output,
        ):
            reader = csv.DictReader(original, delimiter=";")
            if reader.fieldnames is None:
                raise RuntimeError("Missing case CSV header.")
            writer = csv.DictWriter(output, fieldnames=reader.fieldnames, delimiter=";")
            writer.writeheader()
            for row in reader:
                matches = (
                    row["BENEFICIARY"] in selected or row["PAYER"] in selected
                    if name == PAYMENTS
                    else row["SYNTHETIC_U"] in selected
                )
                if matches:
                    writer.writerow(row)
                    count += 1
            if not count:
                raise RuntimeError(f"No related existing rows in {name}.")


def main() -> int:
    tag = hashlib.sha256(str(ROOT).encode()).hexdigest()[:12]
    catalog = ROOT / ".test-env/e2e-catalog"
    environment = {**os.environ, "E2E_IMAGE_TAG": tag, "E2E_CATALOG_DIR": str(catalog)}
    command = [
        "docker",
        "compose",
        "--env-file",
        "/dev/null",
        "--project-name",
        f"alfa-e2e-{tag}",
        "--file",
        str(ROOT / "ops/compose.e2e.yaml"),
    ]
    reports = ROOT / "test-results"
    reports.mkdir(exist_ok=True)
    try:
        prepare_catalog(ROOT / "backend/data/catalog", catalog)
        run([*command, "build", "backend", "frontend"], env=environment)
        run([*command, "up", "--detach", "--wait", "--wait-timeout", "300"], env=environment)
        for service, variable in (
            ("frontend", "E2E_BASE_URL"),
            ("frontend-sql", "E2E_SQL_BASE_URL"),
        ):
            address = run([*command, "port", service, "80"], capture=True, env=environment)
            if not address.startswith("127.0.0.1:"):
                raise RuntimeError("E2E frontend must bind to loopback only.")
            environment[variable] = "http://" + address
        run(["npm", "--prefix", "frontend", "run", "test:e2e"], env=environment)
        return 0
    except (subprocess.CalledProcessError, RuntimeError, OSError):
        print("Браузерная проверка не прошла; см. test-results/.", file=sys.stderr)
        return 1
    finally:
        identifiers = subprocess.run(
            [*command, "ps", "--all", "--quiet"],
            env=environment,
            capture_output=True,
            text=True,
            check=False,
        ).stdout.split()
        if identifiers:
            with (reports / "browser-container-state.log").open("w") as state:
                subprocess.run(
                    ["docker", "inspect", "--format", "{{.Name}} {{json .State}}", *identifiers],
                    stdout=state,
                    stderr=subprocess.STDOUT,
                    check=False,
                )
        with (reports / "browser-containers.log").open("w") as stream:
            subprocess.run(
                [*command, "logs", "--no-color"],
                env=environment,
                cwd=ROOT,
                stdout=stream,
                stderr=subprocess.STDOUT,
                check=False,
            )
        subprocess.run(
            [*command, "down", "--volumes", "--remove-orphans"],
            env=environment,
            cwd=ROOT,
            check=False,
        )


if __name__ == "__main__":
    raise SystemExit(main())
