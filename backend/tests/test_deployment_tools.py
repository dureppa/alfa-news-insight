"""Deployment failures preserve the recorded release and never restore over working data."""

import json
import subprocess

import pytest
from ops import deploy as transfer
from ops import deploy_remote as remote

REPO = "dureppa/alfa-news-insight"


def manifest(commit: str = "a" * 40, fingerprint: str = "b" * 64):
    return {
        "schema_version": 1,
        "commit": commit,
        "schema_fingerprint": fingerprint,
        "ci_run_url": f"https://github.com/{REPO}/actions/runs/1",
        "platform": "linux/amd64",
        "images": {
            name: f"ghcr.io/{REPO}/{name}@sha256:{'c' * 64}" for name in ("backend", "frontend")
        },
    }


@pytest.fixture
def server(tmp_path):
    root = tmp_path / "application"
    (root / "pdf_ingestion/sources").mkdir(parents=True)
    (root / ".env").write_text("APP_SESSION_SECRET=existing-private-configuration\n")
    bundle = root / ".deploy/releases" / ("a" * 40)
    (bundle / "ops").mkdir(parents=True)
    (bundle / "release.json").write_text(json.dumps(manifest()))
    for name in ("compose.yaml", "ops/compose.release.yaml", "ops/backup-db.sh"):
        (bundle / name).write_text("fixture\n")
    previous = manifest("d" * 40)
    (root / ".deploy/current.json").write_text(json.dumps(previous))
    return root, bundle, previous


def fake_docker(monkeypatch, *, fail_on: str = ""):
    calls = []

    def execute(arguments, environment, *, capture=False):
        calls.append(list(arguments))
        if fail_on and any(fail_on in argument for argument in arguments):
            raise subprocess.CalledProcessError(1, arguments)
        if arguments[:2] == ["docker", "info"]:
            return "x86_64"
        return "temporary-postgres" if capture else ""

    monkeypatch.setattr(remote, "execute", execute)
    return calls


def test_success_records_selected_and_previous_versions_without_rewriting_env(server, monkeypatch):
    root, bundle, previous = server
    original = (root / ".env").read_bytes()
    fake_docker(monkeypatch)
    remote.deploy(root, bundle, REPO)
    assert json.loads((root / ".deploy/current.json").read_text())["commit"] == "a" * 40
    assert json.loads((root / ".deploy/previous.json").read_text()) == previous
    assert (root / ".env").read_bytes() == original
    assert json.loads((root / ".deploy/history.jsonl").read_text())["status"] == "deployed"


def test_backup_failure_prevents_migrations_and_keeps_recorded_release(server, monkeypatch):
    root, bundle, previous = server
    calls = fake_docker(monkeypatch, fail_on="backup-db.sh")
    with pytest.raises(subprocess.CalledProcessError):
        remote.deploy(root, bundle, REPO)
    assert json.loads((root / ".deploy/current.json").read_text()) == previous
    assert not any("run" in command for command in calls)
    assert not any("restore-db.sh" in argument for command in calls for argument in command)
    assert json.loads((root / ".deploy/history.jsonl").read_text())["status"] == "failed"


def test_failed_readiness_does_not_mark_partial_update_as_success(server, monkeypatch):
    root, bundle, previous = server
    fake_docker(monkeypatch, fail_on="backend.readiness")
    with pytest.raises(subprocess.CalledProcessError):
        remote.deploy(root, bundle, REPO)
    assert json.loads((root / ".deploy/current.json").read_text()) == previous
    assert not (root / ".deploy/previous.json").exists()
    assert json.loads((root / ".deploy/history.jsonl").read_text())["status"] == "failed"


def test_rollback_of_incompatible_schema_stops_before_docker(server, monkeypatch):
    root, bundle, previous = server
    data = manifest(fingerprint="e" * 64)
    (bundle / "release.json").write_text(json.dumps(data))
    calls = fake_docker(monkeypatch)
    with pytest.raises(ValueError, match="same schema fingerprint"):
        remote.deploy(root, bundle, REPO, rollback=True)
    assert calls == []
    assert json.loads((root / ".deploy/current.json").read_text()) == previous


def test_missing_server_configuration_has_no_docker_side_effects(server, monkeypatch):
    root, bundle, _ = server
    (root / ".env").unlink()
    calls = fake_docker(monkeypatch)
    with pytest.raises(ValueError, match=r"existing \.env"):
        remote.deploy(root, bundle, REPO)
    assert calls == []


def test_missing_and_unsafe_ssh_configuration_are_rejected_without_printing_key():
    with pytest.raises(ValueError, match="Configure DEPLOY_HOST"):
        transfer.configuration({})
    values = {
        "DEPLOY_HOST": "example.invalid",
        "DEPLOY_USER": "ubuntu",
        "DEPLOY_PATH": "/opt/app",
        "DEPLOY_SSH_KEY": "private-do-not-print",
        "DEPLOY_KNOWN_HOSTS": "verified-host-key",
    }
    for field, value in (
        ("DEPLOY_HOST", "host; command"),
        ("DEPLOY_USER", "-oProxyCommand=bad"),
        ("DEPLOY_PATH", "/opt/../other"),
    ):
        with pytest.raises(ValueError) as error:
            transfer.configuration({**values, field: value})
        assert "private-do-not-print" not in str(error.value)


def test_arbitrary_or_failed_workflow_cannot_supply_deployment_artifacts(monkeypatch):
    monkeypatch.setattr(
        transfer,
        "api_json",
        lambda path: {
            "path": ".github/workflows/ci.yml",
            "event": "workflow_dispatch",
            "conclusion": "success",
        },
    )
    with pytest.raises(ValueError, match="successful Publish verified images"):
        transfer.validate_run("123", REPO)
