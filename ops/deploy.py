"""Fetch a successful release artifact and transfer it over a verified SSH connection."""

import argparse
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path, PurePosixPath

from ops.release import ROOT, api_json, checked_commit, read_release


def configuration(environment: dict[str, str]) -> tuple[str, str, str, str, str]:
    names = ("DEPLOY_HOST", "DEPLOY_USER", "DEPLOY_PATH", "DEPLOY_SSH_KEY", "DEPLOY_KNOWN_HOSTS")
    if any(not environment.get(name, "").strip() for name in names):
        raise ValueError(
            "Configure DEPLOY_HOST, DEPLOY_USER, DEPLOY_PATH, DEPLOY_SSH_KEY, DEPLOY_KNOWN_HOSTS."
        )
    host, user, root, key, hosts = (environment[name] for name in names)
    if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]*", host) is None:
        raise ValueError("Invalid deployment host.")
    if re.fullmatch(r"[a-z_][a-z0-9_-]*", user) is None:
        raise ValueError("Invalid deployment user.")
    if (
        re.fullmatch(r"/[A-Za-z0-9_./-]+", root) is None
        or ".." in PurePosixPath(root).parts
        or str(PurePosixPath(root)) == "/"
    ):
        raise ValueError("DEPLOY_PATH must be an explicit absolute application directory.")
    return host, user, root.rstrip("/"), key, hosts


def validate_run(run_id: str, repository: str) -> None:
    if re.fullmatch(r"[0-9]+", run_id) is None:
        raise ValueError("Release run ID must be numeric.")
    run = api_json(f"repos/{repository}/actions/runs/{run_id}")
    if (
        run.get("path") != ".github/workflows/release.yml"
        or run.get("event") not in {"workflow_dispatch", "workflow_run"}
        or run.get("head_branch") != "main"
        or run.get("conclusion") != "success"
    ):
        raise ValueError("Select a successful Publish verified images workflow run.")


def is_current_main(commit: str, repository: str) -> bool:
    reference = api_json(f"repos/{repository}/git/ref/heads/main")
    target = reference.get("object")
    return isinstance(target, dict) and target.get("sha") == commit


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id")
    parser.add_argument("--rollback", action="store_true")
    parser.add_argument("--require-current-main", action="store_true")
    args = parser.parse_args()
    try:
        if args.rollback and args.require_current_main:
            raise ValueError("Automatic delivery cannot request rollback.")
        host, user, root, key, hosts = configuration(dict(os.environ))
        repository = os.environ.get("GITHUB_REPOSITORY", "dureppa/alfa-news-insight")
        validate_run(args.run_id, repository)
        with tempfile.TemporaryDirectory(prefix="alfa-deploy-") as temporary:
            directory = Path(temporary)
            key_path, hosts_path = directory / "key", directory / "known_hosts"
            key_path.write_text(key.rstrip() + "\n")
            hosts_path.write_text(hosts.rstrip() + "\n")
            key_path.chmod(0o600)
            hosts_path.chmod(0o600)
            subprocess.run(
                [
                    "gh",
                    "run",
                    "download",
                    args.run_id,
                    "--repo",
                    repository,
                    "--pattern",
                    "release-*",
                    "--dir",
                    str(directory / "artifact"),
                ],
                check=True,
            )
            manifests = list((directory / "artifact").glob("**/release.json"))
            if len(manifests) != 1:
                raise ValueError("Release run must contain exactly one release manifest.")
            bundle = manifests[0].parent
            release = read_release(manifests[0], repository)
            checked_commit(release["commit"], repository)
            if args.require_current_main and not is_current_main(release["commit"], repository):
                print("Automatic deployment skipped: a newer main commit exists.")
                return 0
            # Include only known bundle files; do not upload .env, keys, or arbitrary artifacts.
            transfer = directory / "transfer"
            transfer.mkdir()
            for name in (
                "release.json",
                "compose.yaml",
                "ops/compose.release.yaml",
                "ops/backup-db.sh",
                "ops/restore-db.sh",
            ):
                source = bundle / name
                if not source.is_file() or not source.resolve().is_relative_to(bundle.resolve()):
                    raise ValueError("Incomplete or unsafe release artifact.")
                target = transfer / name
                target.parent.mkdir(exist_ok=True)
                shutil.copy2(source, target)
            for name in ("__init__.py", "release.py", "deploy_remote.py"):
                shutil.copy2(ROOT / "ops" / name, transfer / "ops" / name)
            destination = f"{root}/.deploy/releases/{release['commit']}"
            connection = [
                "-i",
                str(key_path),
                "-o",
                "BatchMode=yes",
                "-o",
                "IdentitiesOnly=yes",
                "-o",
                "StrictHostKeyChecking=yes",
                "-o",
                f"UserKnownHostsFile={hosts_path}",
                "-o",
                "ConnectTimeout=15",
            ]
            remote = f"{user}@{host}"
            subprocess.run(
                ["ssh", *connection, remote, "mkdir -p " + shlex.quote(destination)], check=True
            )
            subprocess.run(
                ["scp", *connection, "-r", str(transfer) + "/.", f"{remote}:{destination}/"],
                check=True,
            )
            invocation = [
                "python3",
                "-m",
                "ops.deploy_remote",
                "--root",
                root,
                "--bundle",
                destination,
                "--repository",
                repository,
            ]
            if args.rollback:
                invocation.append("--rollback")
            if args.require_current_main and not is_current_main(release["commit"], repository):
                print("Automatic deployment skipped: main changed before server execution.")
                return 0
            subprocess.run(
                [
                    "ssh",
                    *connection,
                    remote,
                    "cd " + shlex.quote(destination) + " && " + shlex.join(invocation),
                ],
                check=True,
            )
        return 0
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        message = str(error) if isinstance(error, ValueError) else type(error).__name__
        print(f"Deployment stopped: {message}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
