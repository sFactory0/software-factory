"""`create-app --resume`: continue a committed scaffold without regenerating or rewriting project files."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from sandbox.app_scaffolder import AppScaffoldRequest, ResumeError, resume_scaffold
from sandbox.app_scaffolder._resume import adopted_features
from sandbox.app_scaffolder._verification import AppTemplateVerification
from sandbox.projects._registry import load_registry

TEMPLATE = Path(__file__).resolve().parents[3] / "app-template"
REGISTRY = load_registry(TEMPLATE)


def _install(root: Path, feature_ids: tuple[str, ...]) -> None:
    dependencies = {}
    for feature_id in feature_ids:
        feature = REGISTRY.features[feature_id]
        dependencies[feature.alias] = "https://example.invalid/package.tgz"
        package = root / "node_modules" / feature.alias
        package.mkdir(parents=True)
        (package / "package.json").write_text(
            json.dumps({"name": feature.package, "version": feature.version}), encoding="utf-8"
        )
    (root / "package.json").write_text(
        json.dumps({
            "name": "demo",
            "dependencies": dependencies,
            "scripts": {"typecheck": "tsc", "build": "next build"},
        }),
        encoding="utf-8",
    )
    (root / "pnpm-lock.yaml").write_text("lockfileVersion: '9.0'\n", encoding="utf-8")


def _commit(root: Path) -> str:
    subprocess.run(["git", "-C", str(root), "init", "-b", "main"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(root), "config", "user.name", "Test"], check=True)
    subprocess.run(["git", "-C", str(root), "config", "user.email", "test@example.com"], check=True)
    subprocess.run(["git", "-C", str(root), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(root), "commit", "-m", "scaffold"], check=True, capture_output=True)
    return subprocess.run(
        ["git", "-C", str(root), "rev-parse", "HEAD"], check=True, capture_output=True, text=True
    ).stdout.strip()


def _project(tmp_path: Path, feature_ids: tuple[str, ...] = ("web", "styling")) -> Path:
    root = tmp_path / "demo"
    root.mkdir()
    _install(root, feature_ids)
    return root


@pytest.fixture
def release(monkeypatch):
    from sandbox.app_scaffolder._release import TemplateRelease

    monkeypatch.setattr(
        "sandbox.app_scaffolder._resume.resolve_app_template_dir", lambda _template: TEMPLATE
    )
    monkeypatch.setattr("sandbox.app_scaffolder._resume.load_registry", lambda _template: REGISTRY)
    monkeypatch.setattr(
        "sandbox.app_scaffolder._resume.inspect_template_release",
        lambda *args, **kwargs: (TemplateRelease("2.0.0", "app-template/v2.0.0", "c" * 40, "d" * 64), None),
    )
    return monkeypatch


def test_resume_derives_features_from_installed_packages_and_presence_markers(tmp_path, release):
    root = _project(tmp_path, ("web", "styling", "database"))
    (root / "apps/mobile").mkdir(parents=True)
    (root / "apps/mobile/app.json").write_text("{}\n")
    (root / "apps/mobile/package.json").write_text("{}\n")
    (root / "skills-lock.json").write_text('{"version": 2, "skills": {}}\n')
    (root / ".agents/skills").mkdir(parents=True)

    features = adopted_features(root, REGISTRY)
    assert [(feature.feature_id, feature.version) for feature in features] == [
        ("web", REGISTRY.features["web"].version),
        ("styling", REGISTRY.features["styling"].version),
        ("database", REGISTRY.features["database"].version),
        ("mobile", REGISTRY.features["mobile"].version),
        ("agent-skills", REGISTRY.features["agent-skills"].version),
    ]


def test_resume_reuses_a_committed_scaffold_and_verifies_it_without_rewriting(tmp_path, release):
    root = _project(tmp_path)
    head = _commit(root)
    calls = []

    def verify(project_dir, **kwargs):
        calls.append((project_dir, kwargs))
        return AppTemplateVerification(True, ("typecheck passed",))

    release.setattr("sandbox.app_scaffolder._resume.verify_app_template_project", verify)
    before = {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in root.rglob("*") if path.is_file() and ".git" not in path.parts
    }
    result, verification = resume_scaffold(AppScaffoldRequest(project_name="demo", project_dir=root))

    assert verification is not None and verification.passed
    assert result.git_commit == head and result.git_branch == "main"
    assert result.installed_deps and result.git_committed and not result.template_release_error
    assert [feature.feature_id for feature in result.features] == ["web", "styling"]
    assert calls and calls[0][0] == root
    after = {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in root.rglob("*") if path.is_file() and ".git" not in path.parts
    }
    assert after == before, "resume never regenerates or rewrites project files"


def test_resume_refuses_a_dirty_checkout(tmp_path, release):
    root = _project(tmp_path)
    _commit(root)
    (root / "package.json").write_text("{}\n")
    with pytest.raises(ResumeError, match="uncommitted changes"):
        resume_scaffold(AppScaffoldRequest(project_name="demo", project_dir=root))


def test_resume_refuses_a_checkout_without_a_commit(tmp_path, release):
    root = _project(tmp_path)
    subprocess.run(["git", "-C", str(root), "init", "-b", "main"], check=True, capture_output=True)
    with pytest.raises(ResumeError, match="no committed scaffold"):
        resume_scaffold(AppScaffoldRequest(project_name="demo", project_dir=root))


def test_resume_refuses_a_checkout_without_the_web_feature(tmp_path, release):
    root = _project(tmp_path, ("styling",))
    _commit(root)
    with pytest.raises(ResumeError, match="No installed @repo/web"):
        resume_scaffold(AppScaffoldRequest(project_name="demo", project_dir=root))


def test_resume_returns_no_verification_without_a_release(monkeypatch, tmp_path):
    root = _project(tmp_path)
    _commit(root)
    monkeypatch.setattr("sandbox.app_scaffolder._resume.resolve_app_template_dir", lambda _template: TEMPLATE)
    monkeypatch.setattr("sandbox.app_scaffolder._resume.load_registry", lambda _template: REGISTRY)
    monkeypatch.setattr(
        "sandbox.app_scaffolder._resume.inspect_template_release",
        lambda *args, **kwargs: (None, "App Template content differs from immutable release tag."),
    )
    result, verification = resume_scaffold(AppScaffoldRequest(project_name="demo", project_dir=root))
    assert verification is None
    assert result.template_release is None and "differs" in (result.template_release_error or "")


def test_create_app_git_authorship_check_reads_the_repository_config(tmp_path, monkeypatch):
    from scripts.create_app import _has_git_authorship

    root = _project(tmp_path)
    subprocess.run(["git", "-C", str(root), "init", "-b", "main"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(root), "config", "user.name", "Test"], check=True)
    subprocess.run(["git", "-C", str(root), "config", "user.email", "test@example.com"], check=True)
    monkeypatch.delenv("GIT_AUTHOR_NAME", raising=False)
    monkeypatch.delenv("GIT_AUTHOR_EMAIL", raising=False)
    assert _has_git_authorship(root) is True

