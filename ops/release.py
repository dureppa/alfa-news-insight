"""Publish immutable images for a main commit with a successful Repository CI run."""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import TypedDict, cast
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
SHA_PATTERN = re.compile(r"[0-9a-f]{40}")
IMAGE_PATTERN = re.compile(r"ghcr\.io/[a-z0-9._/-]+@sha256:[0-9a-f]{64}")


class Release(TypedDict):
    schema_version: int
    commit: str
    schema_fingerprint: str
    ci_run_url: str
    platform: str
    images: dict[str, str]


def command(arguments: list[str], *, capture: bool = False) -> str:
    result = subprocess.run(arguments, cwd=ROOT, check=True, text=True, capture_output=capture)
    return result.stdout.strip() if capture else ""


def api_json(path: str) -> dict[str, object]:
    token = os.environ.get("GH_TOKEN", "")
    if not token:
        raise ValueError("Set GH_TOKEN for the GitHub API.")
    request = Request(
        "https://api.github.com/" + path,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    with urlopen(request, timeout=30) as response:
        payload: object = json.load(response)
    if not isinstance(payload, dict):
        raise ValueError("Unexpected GitHub API response.")
    return cast(dict[str, object], payload)


def checked_commit(commit: str, repository: str) -> str:
    if SHA_PATTERN.fullmatch(commit) is None:
        raise ValueError("Release requires a full 40-character commit SHA.")
    if re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository) is None:
        raise ValueError("Invalid repository name.")
    command(["git", "merge-base", "--is-ancestor", commit, "origin/main"])
    payload = api_json(
        f"repos/{repository}/actions/workflows/ci.yml/runs?head_sha={commit}"
        "&branch=main&event=push&status=success&per_page=10"
    )
    runs = payload.get("workflow_runs")
    if isinstance(runs, list):
        for run in runs:
            if (
                isinstance(run, dict)
                and run.get("head_sha") == commit
                and run.get("head_branch") == "main"
                and run.get("event") == "push"
                and run.get("conclusion") == "success"
                and isinstance(run.get("html_url"), str)
            ):
                return str(run["html_url"])
    raise ValueError("This main commit has no successful Repository CI push run.")


def schema_fingerprint(root: Path = ROOT) -> str:
    directories = (
        "backend/migration_sql",
        "recommendations/migrations",
        "agent/sql",
        "agent/bank_rag/sql",
        "pdf_ingestion/src/alfa_pdf_ingestion/sql",
    )
    files = [root / "backend/migration_contract.json"]
    for directory in directories:
        entries = sorted((root / directory).glob("[0-9]*_*.sql"))
        if not entries:
            raise ValueError("Missing migration files.")
        files.extend(entries)
    digest = hashlib.sha256()
    for path in sorted(files):
        digest.update(str(path.relative_to(root)).encode() + b"\0" + path.read_bytes() + b"\0")
    return digest.hexdigest()


def image_digest(tag: str) -> str:
    output = command(["docker", "buildx", "imagetools", "inspect", tag], capture=True)
    match = re.search(r"^Digest:\s+(sha256:[0-9a-f]{64})\s*$", output, re.MULTILINE)
    if match is None:
        raise ValueError("Registry did not return an image digest.")
    return tag.split(":sha-", 1)[0] + "@" + match[1]


def publish(commit: str, repository: str, output: Path) -> Release:
    ci_url = checked_commit(commit, repository)
    checked_out = command(["git", "rev-parse", "HEAD"], capture=True)
    if checked_out != commit:
        raise ValueError("Checkout must match the verified release commit.")
    images = {}
    for component in ("backend", "frontend"):
        tag = f"ghcr.io/{repository.lower()}/{component}:sha-{commit}"
        try:
            digest = image_digest(tag)
        except subprocess.CalledProcessError:
            context = "." if component == "backend" else "frontend"
            command(
                [
                    "docker",
                    "build",
                    "--platform",
                    "linux/amd64",
                    "--build-arg",
                    f"VCS_REF={commit}",
                    "--file",
                    f"{component}/Dockerfile",
                    "--tag",
                    tag,
                    context,
                ]
            )
            command(["docker", "push", tag])
            digest = image_digest(tag)
        # A pre-existing SHA tag is reused only if its embedded revision matches.
        command(["docker", "pull", "--platform", "linux/amd64", digest])
        revision = command(
            [
                "docker",
                "image",
                "inspect",
                "--format",
                '{{index .Config.Labels "org.opencontainers.image.revision"}}',
                digest,
            ],
            capture=True,
        )
        if revision != commit:
            raise ValueError("Published image revision does not match the verified commit.")
        images[component] = digest
    release = Release(
        schema_version=1,
        commit=commit,
        schema_fingerprint=schema_fingerprint(),
        ci_run_url=ci_url,
        platform="linux/amd64",
        images=images,
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(release, indent=2) + "\n")
    for name in (
        "compose.yaml",
        "ops/compose.release.yaml",
        "ops/backup-db.sh",
        "ops/restore-db.sh",
    ):
        target = output.parent / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / name, target)
    return release


def read_release(path: Path, repository: str) -> Release:
    payload: object = json.loads(path.read_text())
    if not isinstance(payload, dict):
        raise ValueError("Invalid release manifest.")
    raw = cast(dict[str, object], payload)
    commit, fingerprint, ci_url, images = (
        raw.get("commit"),
        raw.get("schema_fingerprint"),
        raw.get("ci_run_url"),
        raw.get("images"),
    )
    if (
        raw.get("schema_version") != 1
        or raw.get("platform") != "linux/amd64"
        or not isinstance(commit, str)
        or SHA_PATTERN.fullmatch(commit) is None
        or not isinstance(fingerprint, str)
        or re.fullmatch(r"[0-9a-f]{64}", fingerprint) is None
        or not isinstance(ci_url, str)
        or not ci_url.startswith(f"https://github.com/{repository}/actions/runs/")
        or not isinstance(images, dict)
        or set(images) != {"backend", "frontend"}
    ):
        raise ValueError("Invalid release manifest.")
    verified = {}
    for component in ("backend", "frontend"):
        image = images[component]
        prefix = f"ghcr.io/{repository.lower()}/{component}@sha256:"
        if (
            not isinstance(image, str)
            or not image.startswith(prefix)
            or IMAGE_PATTERN.fullmatch(image) is None
        ):
            raise ValueError("Release must use repository-owned image digests.")
        verified[component] = image
    return Release(
        schema_version=1,
        commit=commit,
        schema_fingerprint=fingerprint,
        ci_run_url=ci_url,
        platform="linux/amd64",
        images=verified,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("commit")
    parser.add_argument("--output", type=Path, default=ROOT / "test-results/release/release.json")
    args = parser.parse_args()
    try:
        repository = os.environ.get("GITHUB_REPOSITORY", "dureppa/alfa-news-insight")
        release = publish(args.commit, repository, args.output)
        print(json.dumps(release, indent=2))
        return 0
    except (ValueError, OSError, subprocess.CalledProcessError):
        print(
            "Release failed: check the commit, CI run, registry access, and build logs.",
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
