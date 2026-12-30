"""`check-sf --context` names the checkout's owner/repository and recorded launch commit (ADR 0190)."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess

import pytest

from shared import sandbox_context
from shared.sandbox_context_format import format_context
from shared.sandbox_context_repo import launch_commit, repository_identity


def _repository(root: Path) -> Path:
    root.mkdir()
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "GIT_CONFIG_NOSYSTEM": "1",
        "HOME": str(root.parent),
    }
    for argv in (
        ["git", "init", "-b", "main", str(root)],
        ["git", "-C", str(root), "config", "user.name", "Test"],
        ["git", "-C", str(root), "config", "user.email", "test@example.com"],
    ):
        subprocess.run(argv, check=True, capture_output=True, env=env)
    (root / "README.md").write_text("context\n")
    subprocess.run(["git", "-C", str(root), "add", "README.md"], check=True, capture_output=True, env=env)
    subprocess.run(["git", "-C", str(root), "commit", "-m", "initial"], check=True, capture_output=True, env=env)
    return root


def _report(root: Path, version: dict) -> dict:
    version_file = root.parent / "version.json"
    version_file.write_text(json.dumps(version))
    return sandbox_context.gather(
        cwd=root,
        env={"PATH": os.environ.get("PATH", "/usr/bin:/bin")},
        version_file=version_file,
    )


@pytest.mark.parametrize("remote", [
    "https://github.com/acme/software-factory.git",
    "git@github.com:acme/software-factory.git",
    "ssh://git@github.com/acme/software-factory.git",
    "https://user:token@github.com/acme/software-factory.git",
])
def test_repository_identity_is_derived_from_the_checkout_origin(tmp_path, remote):
    root = _repository(tmp_path / "repo")
    subprocess.run(["git", "-C", str(root), "remote", "add", "origin", remote], check=True)
    report = _report(root, {"commit": "a" * 40, "commit_short": "aaaaaaa", "target_dir": str(root)})

    assert report["repository"]["identity"] == "acme/software-factory"
    text = format_context(report)
    assert "Repository:" in text and "acme/software-factory" in text
    assert "token" not in text


def test_context_shows_the_recorded_launch_commit(tmp_path):
    root = _repository(tmp_path / "repo")
    subprocess.run(
        ["git", "-C", str(root), "remote", "add", "origin", "https://github.com/example-org/software-factory"],
        check=True,
    )
    commit = "1234567890abcdef1234567890abcdef12345678"
    report = _report(root, {"commit": commit, "commit_short": commit[:7], "target_dir": str(root)})

    assert report["repository"]["launch_commit"] == commit
    text = format_context(report)
    assert "Repository:" in text and "example-org/software-factory" in text
    assert "Launch commit:" in text and commit in text


def test_snapshot_lineage_reports_the_resumed_launch_commit(tmp_path):
    root = _repository(tmp_path / "repo")
    origin, resumed = "a" * 40, "b" * 40
    report = _report(root, {
        "origin_commit": origin,
        "resumed_commit": resumed,
        "resumed_at": "2026-12-30T00:00:00Z",
        "target_dir": str(root),
    })

    assert report["repository"]["launch_commit"] == resumed
    assert resumed in format_context(report)
    assert launch_commit({"origin_commit": origin, "resumed_commit": resumed}) == resumed


def test_repository_identity_is_unknown_without_a_remote(tmp_path):
    root = _repository(tmp_path / "repo")
    report = _report(root, {"commit": "a" * 40, "target_dir": str(root)})

    assert report["repository"]["identity"] is None
    assert "Repository:" in format_context(report)


def test_repository_identity_parser_rejects_local_paths_and_keeps_owner_repo():
    assert repository_identity("https://github.com/Owner/Repo.git") == "Owner/Repo"
    assert repository_identity("git@github.com:Owner/Repo.git") == "Owner/Repo"
    assert repository_identity("/tmp/local/repo") is None
    assert repository_identity("") is None
