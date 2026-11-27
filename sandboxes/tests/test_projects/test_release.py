"""Published App Template tag validation and staged content attestations."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

from sandbox.app_scaffolder._release import (
    ATTESTATION_FILE,
    create_staging_attestation,
    inspect_template_release,
)


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, text=True)


def _published_template(tmp_path: Path) -> Path:
    root = tmp_path / "factory"
    template = root / "app-template"
    (template / "base").mkdir(parents=True)
    (template / "VERSION").write_text("1.0.0\n", encoding="utf-8")
    (template / "base" / "index.txt").write_text("template\n", encoding="utf-8")
    _git(root, "init", "-b", "main")
    _git(root, "config", "user.name", "Test")
    _git(root, "config", "user.email", "test@example.com")
    _git(root, "add", "app-template")
    _git(root, "commit", "-m", "release template")
    _git(root, "tag", "app-template/v1.0.0")
    return template


def test_template_release_requires_exact_immutable_tag_tree(tmp_path):
    template = _published_template(tmp_path)
    release, reason = inspect_template_release(template)
    assert reason is None
    assert release.version == "1.0.0"
    assert release.tag == "app-template/v1.0.0"
    assert len(release.source_commit) == 40

    (template / "base" / "index.txt").write_text("local edit\n", encoding="utf-8")
    changed, reason = inspect_template_release(template)
    assert changed is None
    assert "differs" in reason


def test_staged_release_attestation_detects_template_content_changes(tmp_path):
    source = _published_template(tmp_path)
    release = create_staging_attestation(source)
    assert release and release["version"] == "1.0.0"

    staged = tmp_path / "staged"
    shutil.copytree(source, staged)
    (staged / ATTESTATION_FILE).write_text(json.dumps(release), encoding="utf-8")
    untrusted, _ = inspect_template_release(staged)
    assert untrusted is None
    verified, reason = inspect_template_release(staged, allow_staged_attestation=True)
    assert reason is None
    assert verified.source_commit == release["source_commit"]

    (staged / "base" / "index.txt").write_text("tampered\n", encoding="utf-8")
    verified, reason = inspect_template_release(staged, allow_staged_attestation=True)
    assert verified is None
    assert "changed" in reason


def test_app_template_version_is_a_dedicated_release_file():
    repo_root = Path(__file__).resolve().parents[3]
    assert (repo_root / "app-template" / "VERSION").read_text(encoding="utf-8").strip() == "1.0.0"
