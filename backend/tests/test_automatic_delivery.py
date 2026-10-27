"""Automatic delivery accepts only successful owned main events and skips stale releases."""

import json
import subprocess
import sys
from copy import deepcopy
from pathlib import Path

import pytest
from ops import delivery
from ops import deploy as transfer

REPO = "dureppa/alfa-news-insight"
SHA = "a" * 40


def event(name="Repository CI", source="push"):
    return {
        "action": "completed",
        "workflow_run": {
            "id": 123,
            "name": name,
            "event": source,
            "conclusion": "success",
            "head_branch": "main",
            "head_sha": SHA,
            "head_repository": {"full_name": REPO},
        },
    }


def test_successful_current_main_push_is_published():
    assert delivery.release_commit("workflow_run", event(), REPO, SHA) == SHA


@pytest.mark.parametrize(
    "field,value",
    [
        ("conclusion", "failure"),
        ("conclusion", "cancelled"),
        ("event", "pull_request"),
        ("head_branch", "feature"),
        ("head_repository", {"full_name": "other/fork"}),
        ("name", "Different workflow"),
    ],
)
def test_failed_pr_fork_and_unrelated_runs_never_publish(field, value):
    payload = event()
    payload["workflow_run"][field] = value
    assert delivery.release_commit("workflow_run", payload, REPO, SHA) is None


def test_stale_ci_run_does_not_publish_but_manual_selection_remains_available():
    assert delivery.release_commit("workflow_run", event(), REPO, "b" * 40) is None
    assert (
        delivery.release_commit("workflow_dispatch", {"inputs": {"commit": SHA}}, REPO, "b" * 40)
        == SHA
    )


def test_automatic_deployment_requires_enablement_and_automatic_publication():
    payload = event("Publish verified images", "workflow_run")
    assert delivery.deployment("workflow_run", payload, REPO, False) is None
    assert delivery.deployment("workflow_run", payload, REPO, True) == ("123", "deploy", True)
    manual_publication = deepcopy(payload)
    manual_publication["workflow_run"]["event"] = "workflow_dispatch"
    assert delivery.deployment("workflow_run", manual_publication, REPO, True) is None


def test_manual_rollback_is_available_with_automatic_delivery_disabled():
    payload = {"inputs": {"release_run_id": "123", "mode": "rollback"}}
    assert delivery.deployment("workflow_dispatch", payload, REPO, False) == (
        "123",
        "rollback",
        False,
    )


def test_missing_or_expired_artifact_skips_delivery(monkeypatch):
    for artifacts in ([], [{"name": "release-" + SHA, "expired": True}]):
        monkeypatch.setattr(
            delivery, "api_json", lambda path, items=artifacts: {"artifacts": items}
        )
        assert not delivery.has_release_artifact("123", REPO)
    monkeypatch.setattr(
        delivery,
        "api_json",
        lambda path: {
            "artifacts": [{"name": "release-" + SHA, "expired": False}],
        },
    )
    assert delivery.has_release_artifact("123", REPO)


def test_latest_main_is_checked_before_automatic_server_execution(monkeypatch):
    monkeypatch.setattr(transfer, "api_json", lambda path: {"object": {"sha": "b" * 40}})
    assert not transfer.is_current_main(SHA, REPO)
    assert transfer.is_current_main("b" * 40, REPO)


@pytest.mark.parametrize("source", ["workflow_dispatch", "workflow_run"])
def test_completed_manual_and_automatic_publications_can_be_selected_manually(monkeypatch, source):
    monkeypatch.setattr(
        transfer,
        "api_json",
        lambda path: {
            "path": ".github/workflows/release.yml",
            "event": source,
            "conclusion": "success",
            "head_branch": "main",
        },
    )
    transfer.validate_run("123", REPO)


@pytest.mark.parametrize("freshness", [[False], [True, False]])
def test_stale_release_never_executes_server_deployment(monkeypatch, freshness, capsys):
    release = {
        "schema_version": 1,
        "commit": SHA,
        "schema_fingerprint": "c" * 64,
        "ci_run_url": f"https://github.com/{REPO}/actions/runs/1",
        "platform": "linux/amd64",
        "images": {
            name: f"ghcr.io/{REPO}/{name}@sha256:{'d' * 64}" for name in ("backend", "frontend")
        },
    }
    for name, value in {
        "DEPLOY_HOST": "example.invalid",
        "DEPLOY_USER": "ubuntu",
        "DEPLOY_PATH": "/srv/app",
        "DEPLOY_SSH_KEY": "technical-fixture",
        "DEPLOY_KNOWN_HOSTS": "technical-host-fixture",
        "GITHUB_REPOSITORY": REPO,
    }.items():
        monkeypatch.setenv(name, value)
    calls = []

    def run(arguments, **kwargs):
        calls.append(arguments)
        if arguments[0] == "gh":
            target = Path(arguments[arguments.index("--dir") + 1])
            (target / "ops").mkdir(parents=True)
            (target / "release.json").write_text(json.dumps(release))
            for name in (
                "compose.yaml",
                "ops/compose.release.yaml",
                "ops/backup-db.sh",
                "ops/restore-db.sh",
            ):
                (target / name).write_text("technical fixture\n")
        return subprocess.CompletedProcess(arguments, 0)

    checks = iter(freshness)
    monkeypatch.setattr(transfer.subprocess, "run", run)
    monkeypatch.setattr(transfer, "validate_run", lambda *args: None)
    monkeypatch.setattr(transfer, "checked_commit", lambda *args: "")
    monkeypatch.setattr(transfer, "is_current_main", lambda *args: next(checks))
    monkeypatch.setattr(sys, "argv", ["deploy", "123", "--require-current-main"])
    assert transfer.main() == 0
    assert not any("ops.deploy_remote" in argument for command in calls for argument in command)
    assert "skipped" in capsys.readouterr().out
