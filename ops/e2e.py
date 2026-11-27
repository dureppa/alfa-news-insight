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


def prepare_catalog(target: Path) -> None:
    """Generate artificial browser fixtures; never read private input data."""
    from recommendations.companies import REQUIRED_FIELDS

    target.mkdir(parents=True, exist_ok=True)
    fields = sorted(REQUIRED_FIELDS | {"CITY", "REGION"})
    companies = []
    offices = []
    payments = []
    for index in range(8):
        company_id = f"TEST_COMPANY_{index}"
        company = dict.fromkeys(fields, "0")
        company.update(
            SYNTHETIC_U=company_id,
            MAINOKVED_CODE="62.01",
            MAINOKVED_NAME="Синтетическая тестовая компания",
            CITY="Тестовый город",
            REGION="Тестовый регион",
            CL_PRODUCT_RKO_MARK="1",
        )
        companies.append(company)
        offices.append(
            {
                "SYNTHETIC_F": f"TEST_OFFICE_{index}",
                "CITY_NAME": "Тестовый город",
                "RC_NAME": "Тестовый регион",
                "SYNTHETIC_U": company_id,
            }
        )
        payments.append(
            {
                "BENEFICIARY": company_id,
                "PAYER": f"TEST_COMPANY_{(index + 1) % 8}",
                "PAY_AMT": "10.00",
                "PAY_CNT": "1",
            }
        )
    for name, rows in ((COMPANIES, companies), (OFFICES, offices), (PAYMENTS, payments)):
        with (target / name).open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]), delimiter=";")
            writer.writeheader()
            writer.writerows(rows)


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
        prepare_catalog(catalog)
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
