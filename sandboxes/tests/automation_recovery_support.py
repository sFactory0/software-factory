"""Shared host-artifact fixtures for automation survival and restart tests."""
from __future__ import annotations

import json
import os
import shutil
import subprocess

from sandbox.apps._github_repos import CachedGitHubRepo, RepositoryCatalogCache
from sandbox.automations import Readiness, Task
from sandbox.automations._models import ModelSelection


def git(cwd, *args):
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(cwd),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_AUTHOR_NAME": "Fixture",
        "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
        "GIT_COMMITTER_NAME": "Fixture",
        "GIT_COMMITTER_EMAIL": "fixture@example.invalid",
    }
    return subprocess.run(
        ["git", "-C", str(cwd), *args],
        check=True,
        capture_output=True,
        text=True,
        env=env,
    ).stdout.strip()


def run_with_workspace(
    tmp_path, run_id: str, *, thread_id="thread-1", checkout=True, thread=True
):
    directory = tmp_path / "automations" / "runs" / run_id
    workspace = directory / "workspace"
    workspace.mkdir(parents=True)
    git(workspace, "init", "-q")
    (workspace / "README.md").write_text("base\n")
    git(workspace, "add", "README.md")
    git(workspace, "commit", "-qm", "Base")
    base = git(workspace, "rev-parse", "HEAD")
    if not checkout:
        for child in workspace.iterdir():
            if child.is_dir():
                shutil.rmtree(child)
            else:
                child.unlink()
        workspace.rmdir()
    meta = {"base_commit": base, "thread_id": thread_id, "thread_verified": True}
    if thread:
        (directory / "state" / "t3").mkdir(parents=True, exist_ok=True)
        (directory / "state" / "t3" / "state.json").write_text("{}")
    else:
        (directory / "state").mkdir(parents=True, exist_ok=True)
    (directory / "executor.json").write_text(json.dumps(meta), encoding="utf-8")
    return base


def task():
    return Task(
        id="task",
        name="Task",
        repo="acme/widgets",
        branch="main",
        prompt="Implement the issue",
        readiness=Readiness(ready=True, detail="ready"),
        image_digest="sha256:" + "c" * 64,
        required_checks=[["pytest", "-q"]],
        models=[ModelSelection(provider="codex", sign_in_id="s1", model="m1")],
    )


def catalog():
    return RepositoryCatalogCache(
        org="acme",
        repos=[
            CachedGitHubRepo(
                full_name="acme/widgets",
                name="widgets",
                owner="acme",
                default_branch="main",
            )
        ],
    )
