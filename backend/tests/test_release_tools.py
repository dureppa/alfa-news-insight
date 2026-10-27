"""A release must belong to main, have successful CI, and use pinned repository images."""

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("release_tools", ROOT / "ops/release.py")
assert SPEC is not None and SPEC.loader is not None
release_tools = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(release_tools)
SHA = "a" * 40
REPO = "dureppa/alfa-news-insight"


def manifest():
    return {
        "schema_version": 1,
        "commit": SHA,
        "schema_fingerprint": "b" * 64,
        "ci_run_url": f"https://github.com/{REPO}/actions/runs/1",
        "platform": "linux/amd64",
        "images": {
            name: f"ghcr.io/{REPO}/{name}@sha256:{'c' * 64}" for name in ("backend", "frontend")
        },
    }


def test_release_rejects_branch_names_before_git_or_api(monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("Unvalidated input must not reach Git or the API")

    monkeypatch.setattr(release_tools, "command", unexpected)
    monkeypatch.setattr(release_tools, "api_json", unexpected)
    with pytest.raises(ValueError, match="full 40-character"):
        release_tools.checked_commit("main; command", REPO)


def test_successful_pr_check_does_not_qualify_as_successful_main_push(monkeypatch):
    monkeypatch.setattr(release_tools, "command", lambda *args, **kwargs: "")
    monkeypatch.setattr(
        release_tools,
        "api_json",
        lambda path: {
            "workflow_runs": [
                {
                    "head_sha": SHA,
                    "head_branch": "main",
                    "event": "pull_request",
                    "conclusion": "success",
                    "html_url": "https://example.invalid",
                }
            ]
        },
    )
    with pytest.raises(ValueError, match="no successful"):
        release_tools.checked_commit(SHA, REPO)


def test_digest_manifest_rejects_mutable_tags_and_foreign_images(tmp_path):
    path = tmp_path / "release.json"
    data = manifest()
    path.write_text(json.dumps(data))
    assert release_tools.read_release(path, REPO)["commit"] == SHA
    for image in (
        f"ghcr.io/{REPO}/backend:latest",
        f"ghcr.io/other/repo/backend@sha256:{'c' * 64}",
    ):
        data["images"]["backend"] = image
        path.write_text(json.dumps(data))
        with pytest.raises(ValueError, match="repository-owned"):
            release_tools.read_release(path, REPO)


def test_runtime_lock_excludes_development_tools():
    lock = (ROOT / "backend/requirements-runtime.lock").read_text()
    for name in ("pytest", "ruff", "mypy", "rust-just"):
        assert f"\n{name}==" not in lock
    assert "--hash=sha256:" in lock
