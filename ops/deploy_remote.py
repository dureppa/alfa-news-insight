"""Apply a verified image bundle on an existing server without replacing its .env or volumes."""

import argparse
import fcntl
import json
import os
import subprocess
import sys
import tempfile
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path

from ops.release import Release, read_release


def execute(
    arguments: Sequence[str], environment: Mapping[str, str], *, capture: bool = False
) -> str:
    result = subprocess.run(
        arguments, check=True, text=True, capture_output=capture, env=environment
    )
    return result.stdout.strip() if capture else ""


def atomic_json(path: Path, payload: Release) -> None:
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        json.dump(payload, stream, indent=2)
        stream.write("\n")
    temporary.replace(path)


def deploy(root: Path, bundle: Path, repository: str, *, rollback: bool = False) -> None:
    root, bundle = root.resolve(), bundle.resolve()
    if not (root / ".env").is_file() or not (root / "pdf_ingestion/sources").is_dir():
        raise ValueError("Server needs an existing .env and the bundled PDF sources.")
    if not bundle.is_relative_to(root / ".deploy/releases"):
        raise ValueError("Release bundle must be inside the server's .deploy/releases directory.")
    target = read_release(bundle / "release.json", repository)
    if bundle.name != target["commit"]:
        raise ValueError("Bundle directory must match its commit.")
    for name in ("compose.yaml", "ops/compose.release.yaml", "ops/backup-db.sh"):
        path = bundle / name
        if not path.is_file() or not path.resolve().is_relative_to(bundle):
            raise ValueError("Incomplete or unsafe release bundle.")
    state = root / ".deploy"
    current_path = state / "current.json"
    with (state / "deploy.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        current = read_release(current_path, repository) if current_path.exists() else None
        if rollback and (
            current is None or current["schema_fingerprint"] != target["schema_fingerprint"]
        ):
            raise ValueError(
                "Rollback requires a recorded release with the same schema fingerprint."
            )
        environment = {
            **os.environ,
            "RELEASE_BACKEND_IMAGE": target["images"]["backend"],
            "RELEASE_FRONTEND_IMAGE": target["images"]["frontend"],
        }
        command = [
            "docker",
            "compose",
            "--project-name",
            "alfa-news-insight-app",
            "--project-directory",
            str(root),
            "--env-file",
            str(root / ".env"),
            "--file",
            str(bundle / "compose.yaml"),
            "--file",
            str(bundle / "ops/compose.release.yaml"),
        ]
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
        status = "failed"
        try:
            architecture = execute(
                ["docker", "info", "--format", "{{.Architecture}}"], environment, capture=True
            )
            if architecture not in {"x86_64", "amd64"}:
                raise ValueError("This release requires a Linux amd64 Docker host.")
            execute([*command, "config", "--quiet"], environment)
            execute(
                [
                    *command,
                    "pull",
                    "backend",
                    "frontend",
                    "schema-migrate",
                    "mvp-init",
                    "news-worker",
                ],
                environment,
            )
            execute([*command, "up", "--detach", "--wait", "postgres"], environment)
            container = execute([*command, "ps", "--quiet", "postgres"], environment, capture=True)
            if not container or "\n" in container:
                raise ValueError("Cannot identify the deployment's PostgreSQL container.")
            backups = root / "backups"
            backups.mkdir(mode=0o700, exist_ok=True)
            execute(
                ["bash", str(bundle / "ops/backup-db.sh"), str(backups / f"pre-{stamp}.dump")],
                {**environment, "POSTGRES_CONTAINER": container, "ENV_FILE": str(root / ".env")},
            )
            if not rollback:
                execute([*command, "run", "--rm", "--no-deps", "schema-migrate"], environment)
            execute(
                [
                    *command,
                    "up",
                    "--detach",
                    "--no-build",
                    "--wait",
                    "--wait-timeout",
                    "900",
                    "backend",
                    "news-worker",
                    "frontend",
                ],
                environment,
            )
            execute(
                [*command, "exec", "-T", "news-worker", "python", "-m", "backend.readiness"],
                environment,
            )
            for http_path in ("/", "/api/options"):
                execute(
                    [
                        *command,
                        "exec",
                        "-T",
                        "frontend",
                        "wget",
                        "--quiet",
                        "--output-document=/dev/null",
                        "http://127.0.0.1" + http_path,
                    ],
                    environment,
                )
            if current is not None:
                atomic_json(state / "previous.json", current)
            atomic_json(current_path, target)
            status = "rolled_back" if rollback else "deployed"
        finally:
            with (state / "history.jsonl").open("a") as history:
                history.write(
                    json.dumps({"at": stamp, "commit": target["commit"], "status": status}) + "\n"
                )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--repository", default="dureppa/alfa-news-insight")
    parser.add_argument("--rollback", action="store_true")
    args = parser.parse_args()
    try:
        deploy(args.root, args.bundle, args.repository, rollback=args.rollback)
        print("Deployment completed and readiness checks passed.")
        return 0
    except (ValueError, OSError, subprocess.CalledProcessError):
        print(
            "Deployment failed; current.json was not advanced. Inspect server logs and .deploy/history.jsonl.",
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
