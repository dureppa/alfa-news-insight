"""Run browser scenarios against disposable nginx, API, and PostgreSQL containers."""

import hashlib
import os
import subprocess
import sys

from ops.devtools import ROOT, run


def main() -> int:
    tag = hashlib.sha256(str(ROOT).encode()).hexdigest()[:12]
    environment = {**os.environ, "E2E_IMAGE_TAG": tag}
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
        run([*command, "build", "backend", "frontend"], env=environment)
        run([*command, "up", "--detach", "--wait", "--wait-timeout", "180"], env=environment)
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
