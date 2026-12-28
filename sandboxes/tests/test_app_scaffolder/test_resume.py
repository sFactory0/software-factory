"""`create-app --resume`: reuse a committed scaffold without regenerating or rewriting project files."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from sandbox.app_scaffolder import AppScaffoldRequest, ResumeError, resume_scaffold

pytestmark = pytest.mark.slow_sandbox

TEMPLATE = Path(__file__).resolve().parents[3] / "app-template"


def _commit(root: Path) -> str:
    subprocess.run(["git", "-C", str(root), "init", "-b", "main"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(root), "config", "user.name", "Test"], check=True)
    subprocess.run(["git", "-C", str(root), "config", "user.email", "test@example.com"], check=True)
    subprocess.run(["git", "-C", str(root), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(root), "commit", "-m", "scaffold"], check=True, capture_output=True)
    return subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()


def _project(tmp_path: Path) -> Path:
    root = tmp_path / "demo"
    (root / "apps" / "web" / "db").mkdir(parents=True)
    (root / "apps" / "web" / "scripts").mkdir(parents=True)
    (root / "apps" / "web" / "lib").mkdir(parents=True)
    (root / "apps" / "web" / "scripts" / "migrate.mjs").write_text("// migrate\n")
    (root / "apps" / "web" / "lib" / "auth.ts").write_text("// auth\n")
    (root / "apps" / "mobile").mkdir()
    (root / ".agents" / "skills").mkdir(parents=True)
    (root / "node_modules").mkdir()
    (root / "package.json").write_text('{"name": "demo"}\n', encoding="utf-8")
    return root


def test_resume_infers_options_from_the_committed_scaffold_without_rewriting(tmp_path):
    root = _project(tmp_path)
    head = _commit(root)
    before = {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in root.rglob("*") if path.is_file() and ".git" not in path.parts and "node_modules" not in path.parts
    }
    result = resume_scaffold(AppScaffoldRequest(project_name="demo", project_dir=root, template_dir=TEMPLATE))

    assert result.git_commit == head and result.git_branch == "main"
    assert result.installed_deps and result.git_committed and result.reused_existing_git
    assert result.db and result.auth and result.mobile_app and result.skills
    assert result.template_dir == TEMPLATE
    after = {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in root.rglob("*") if path.is_file() and ".git" not in path.parts and "node_modules" not in path.parts
    }
    assert after == before, "resume never regenerates or rewrites project files"


def test_resume_refuses_a_dirty_checkout(tmp_path):
    root = _project(tmp_path)
    _commit(root)
    (root / "package.json").write_text("{}\n")
    with pytest.raises(ResumeError, match="uncommitted changes"):
        resume_scaffold(AppScaffoldRequest(project_name="demo", project_dir=root, template_dir=TEMPLATE))


def test_resume_refuses_a_checkout_without_a_commit(tmp_path):
    root = _project(tmp_path)
    subprocess.run(["git", "-C", str(root), "init", "-b", "main"], check=True, capture_output=True)
    with pytest.raises(ResumeError, match="no committed scaffold"):
        resume_scaffold(AppScaffoldRequest(project_name="demo", project_dir=root, template_dir=TEMPLATE))


def test_resume_refuses_a_directory_that_is_not_a_git_checkout(tmp_path):
    root = _project(tmp_path)
    with pytest.raises(ResumeError, match="not an existing Git checkout"):
        resume_scaffold(AppScaffoldRequest(project_name="demo", project_dir=root, template_dir=TEMPLATE))


def test_create_app_git_authorship_check_reads_the_repository_config(tmp_path, monkeypatch):
    from scripts.create_app import _has_git_authorship

    root = _project(tmp_path)
    subprocess.run(["git", "-C", str(root), "init", "-b", "main"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(root), "config", "user.name", "Test"], check=True)
    subprocess.run(["git", "-C", str(root), "config", "user.email", "test@example.com"], check=True)
    monkeypatch.delenv("GIT_AUTHOR_NAME", raising=False)
    monkeypatch.delenv("GIT_AUTHOR_EMAIL", raising=False)
    assert _has_git_authorship(root) is True
