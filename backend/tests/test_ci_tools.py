"""Check which changes may use the documentation exception and detect missing coverage."""

import importlib.util
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("ci_tools", ROOT / "ops/ci.py")
assert SPEC is not None and SPEC.loader is not None
ci = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ci)


def test_documentation_exception_never_applies_to_dependencies_or_workflows():
    assert ci.docs_only(["README.md", "docs/development/README.md"])
    for path in ("backend/requirements.lock", ".github/workflows/ci.yml", "justfile"):
        assert not ci.docs_only(["README.md", path])
    assert not ci.docs_only([])


def test_deleted_executable_file_still_requires_full_checks(monkeypatch, tmp_path):
    def git(*args):
        return subprocess.run(
            ["git", *args], cwd=tmp_path, capture_output=True, text=True, check=True
        )

    git("init")
    (tmp_path / "deleted.py").write_text("print('example')\n")
    git("add", ".")
    git("-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-m", "base")
    (tmp_path / "deleted.py").unlink()
    (tmp_path / "README.md").write_text("# Docs\n")
    git("add", "-A")
    monkeypatch.setattr(ci, "ROOT", tmp_path)
    paths = ci.changed_paths("HEAD", "--cached")
    assert "deleted.py" in paths
    assert not ci.docs_only(paths)


def test_missing_document_link_is_reported_but_external_links_are_not_fetched(
    monkeypatch, tmp_path
):
    monkeypatch.setattr(ci, "ROOT", tmp_path)
    (tmp_path / "exists.md").write_text("# Exists")
    (tmp_path / "README.md").write_text(
        "[ok](exists.md#anchor) [external](https://example.invalid/a) "
        "[missing](gone.md)\n```md\n[example](example-only.md)\n```"
    )
    assert ci.check_links(["README.md"]) == ["README.md: не найден локальный путь gone.md"]


def test_sql_reports_reject_missing_reports_and_unexpected_skips(tmp_path):
    assert len(ci.check_sql_reports(tmp_path)) == 3
    for component in ("backend", "agent", "recommendations"):
        (tmp_path / f"{component}.xml").write_text(
            '<testsuite><testcase classname="test_postgres" name="roundtrip">'
            '<skipped message="database missing"/></testcase></testsuite>'
        )
    errors = ci.check_sql_reports(tmp_path)
    assert len(errors) == 3 and all("Неожиданный пропуск" in error for error in errors)
