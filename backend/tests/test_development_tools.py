"""Observable diagnostics and isolation of the developer commands."""

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("devtools", ROOT / "ops/devtools.py")
assert SPEC is not None and SPEC.loader is not None
devtools = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(devtools)


def test_missing_tool_has_actionable_diagnostic_without_application_secrets(monkeypatch):
    monkeypatch.setattr(devtools.shutil, "which", lambda name: None)
    monkeypatch.setenv("ALFA_LLM_API_KEY", "private-do-not-print")
    with pytest.raises(RuntimeError, match="Не найдена команда docker") as error:
        devtools.require_tool("docker")
    assert "private-do-not-print" not in str(error.value)


def test_each_checkout_has_an_independent_compose_project(monkeypatch, tmp_path):
    monkeypatch.setattr(devtools, "ROOT", tmp_path / "first")
    first = devtools.compose_command()
    monkeypatch.setattr(devtools, "ROOT", tmp_path / "second")
    second = devtools.compose_command()
    assert first[first.index("--project-name") + 1] != second[second.index("--project-name") + 1]
    assert first[first.index("--env-file") + 1] == "/dev/null"


def test_test_connections_are_loopback_only_and_name_test_databases():
    environment = devtools.test_database_environment("alfa-check-postgres-1", "55433")
    for key in devtools.DATABASES:
        assert "@127.0.0.1:55433/" in environment[key]
        assert environment[key].endswith("_test")
    assert "APP_DATABASE_URL" not in environment
    with pytest.raises(RuntimeError, match="Некорректный адрес"):
        devtools.test_database_environment("bad;command", "5432")


def test_unknown_command_fails_before_starting_services():
    result = subprocess.run(
        [sys.executable, str(ROOT / "ops/devtools.py"), "erase-production"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 2
    assert "invalid choice" in result.stderr
