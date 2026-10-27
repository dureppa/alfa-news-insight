import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def test_start_creates_private_env_and_preserves_it_on_restart(tmp_path: Path) -> None:
    project = tmp_path / "project"
    (project / "ops").mkdir(parents=True)
    shutil.copy2(ROOT / "ops/start.sh", project / "ops/start.sh")
    (project / ".env.example").write_text(
        "PDF_DB_PASSWORD=replace\nAPP_SESSION_SECRET=\nALFA_LLM_API_KEY=\nAGENT_ENABLED=false\nBANK_RAG_CORPUS=alfa-layout-prose-v2\n"
    )
    binary = tmp_path / "bin"
    binary.mkdir()
    docker = binary / "docker"
    docker.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$DOCKER_CALLS"\nexit 0\n')
    docker.chmod(0o755)
    env = {
        **os.environ,
        "PATH": str(binary) + os.pathsep + os.environ["PATH"],
        "DOCKER_CALLS": str(tmp_path / "calls"),
        "ALFA_LLM_API_KEY": "sk-test-start-only",
    }
    command = ["bash", str(project / "ops/start.sh")]
    result = subprocess.run(command, env=env, capture_output=True, text=True, check=True)
    original = (project / ".env").read_bytes()
    values = dict(line.split("=", 1) for line in original.decode().splitlines())
    assert len(values["PDF_DB_PASSWORD"]) == len(values["APP_SESSION_SECRET"]) == 64
    assert values["PDF_DB_PASSWORD"] != values["APP_SESSION_SECRET"]
    assert values["ALFA_LLM_API_KEY"] == "sk-test-start-only" and values["AGENT_ENABLED"] == "true"
    assert (project / ".env").stat().st_mode & 0o777 == 0o600
    assert "sk-test-start-only" not in result.stdout + result.stderr
    subprocess.run(command, env=env, capture_output=True, text=True, check=True)
    assert (project / ".env").read_bytes() == original
    assert "up -d --build --wait --wait-timeout 900" in (tmp_path / "calls").read_text()


def test_compose_bootstrap_dependencies_and_initializer_has_no_llm_key() -> None:
    if shutil.which("docker") is None:
        pytest.skip("Docker CLI is not installed")
    check = subprocess.run(["docker", "compose", "version"], capture_output=True)
    if check.returncode:
        pytest.skip("Docker Compose is not installed")
    import json

    result = subprocess.run(
        ["docker", "compose", "--env-file", ".env.example", "config", "--format", "json"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    services = json.loads(result.stdout)["services"]
    assert (
        services["backend"]["depends_on"]["mvp-init"]["condition"]
        == "service_completed_successfully"
    )
    assert services["backend"]["depends_on"]["news-worker"]["condition"] == "service_healthy"
    assert services["mvp-init"]["environment"]["BANK_RAG_CORPUS"] == "alfa-layout-prose-v2"
    assert "ALFA_LLM_API_KEY" not in services["mvp-init"]["environment"]
    assert set(services["mvp-init"]["depends_on"]) == {"postgres", "schema-migrate"}
    assert (
        services["mvp-init"]["depends_on"]["schema-migrate"]["condition"]
        == "service_completed_successfully"
    )
    assert services["schema-migrate"]["command"] == ["python", "-m", "backend.migrations", "apply"]
    assert "ALFA_LLM_API_KEY" not in services["schema-migrate"]["environment"]
    assert (
        services["news-worker"]["depends_on"]["mvp-init"]["condition"]
        == "service_completed_successfully"
    )
    assert services["news-worker"]["healthcheck"]["test"] == [
        "CMD",
        "python",
        "-m",
        "backend.readiness",
    ]
