"""Select trusted workflow events for automatic delivery; preserve manual controls."""

import argparse
import json
import os
import re
import subprocess
from pathlib import Path
from typing import cast

from ops.release import api_json


def object_map(value: object) -> dict[str, object]:
    return cast(dict[str, object], value) if isinstance(value, dict) else {}


def trusted_run(
    payload: dict[str, object], repository: str, name: str, source_event: str
) -> dict[str, object] | None:
    run = object_map(payload.get("workflow_run"))
    owner = object_map(run.get("head_repository"))
    if (
        payload.get("action") != "completed"
        or run.get("name") != name
        or run.get("conclusion") != "success"
        or run.get("event") != source_event
        or run.get("head_branch") != "main"
        or owner.get("full_name") != repository
    ):
        return None
    return run


def release_commit(
    event: str, payload: dict[str, object], repository: str, current_main: str
) -> str | None:
    if event == "workflow_dispatch":
        commit = object_map(payload.get("inputs")).get("commit")
        if not isinstance(commit, str) or re.fullmatch(r"[0-9a-f]{40}", commit) is None:
            raise ValueError("Manual release needs a full commit SHA.")
        return commit
    if event != "workflow_run":
        return None
    run = trusted_run(payload, repository, "Repository CI", "push")
    if run is None:
        return None
    commit = run.get("head_sha")
    return commit if isinstance(commit, str) and commit == current_main else None


def deployment(
    event: str, payload: dict[str, object], repository: str, enabled: bool
) -> tuple[str, str, bool] | None:
    if event == "workflow_dispatch":
        inputs = object_map(payload.get("inputs"))
        run_id, mode = inputs.get("release_run_id"), inputs.get("mode", "deploy")
        if not isinstance(run_id, str) or re.fullmatch(r"[0-9]+", run_id) is None:
            raise ValueError("Manual deployment needs a numeric release run ID.")
        if mode not in {"deploy", "rollback"}:
            raise ValueError("Unknown deployment mode.")
        return run_id, str(mode), False
    if event != "workflow_run" or not enabled:
        return None
    run = trusted_run(payload, repository, "Publish verified images", "workflow_run")
    if run is None or type(run.get("id")) is not int:
        return None
    return str(run["id"]), "deploy", True


def has_release_artifact(run_id: str, repository: str) -> bool:
    payload = api_json(f"repos/{repository}/actions/runs/{run_id}/artifacts?per_page=100")
    artifacts = payload.get("artifacts")
    if not isinstance(artifacts, list):
        raise ValueError("Invalid artifact response.")
    matches = [
        item
        for item in artifacts
        if isinstance(item, dict)
        and isinstance(item.get("name"), str)
        and item["name"].startswith("release-")
        and item.get("expired") is False
    ]
    return len(matches) == 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=["release", "deploy"])
    args = parser.parse_args()
    event = os.environ["GITHUB_EVENT_NAME"]
    payload = object_map(json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text()))
    repository = os.environ["GITHUB_REPOSITORY"]
    outputs = {"enabled": "false"}
    if args.stage == "release":
        current = subprocess.check_output(["git", "rev-parse", "origin/main"], text=True).strip()
        commit = release_commit(event, payload, repository, current)
        if commit:
            outputs.update(enabled="true", commit=commit)
    else:
        selected = deployment(
            event, payload, repository, os.environ.get("AUTO_DEPLOY_ENABLED") == "true"
        )
        if selected:
            run_id, mode, automatic = selected
            if not automatic or has_release_artifact(run_id, repository):
                outputs.update(
                    enabled="true",
                    run_id=run_id,
                    mode=mode,
                    automatic="true" if automatic else "false",
                )
    with Path(os.environ["GITHUB_OUTPUT"]).open("a") as stream:
        for key, value in outputs.items():
            stream.write(f"{key}={value}\n")
    print("Delivery selected." if outputs["enabled"] == "true" else "No eligible delivery event.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
