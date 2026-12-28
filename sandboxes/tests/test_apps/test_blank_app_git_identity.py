"""Blank-app and dev-port commits use only a configured Git identity, never a synthetic one (ADR 0066, issue #918).

The sandbox commands run on this host under a private Git configuration, so the real git behavior is exercised.
"""

from __future__ import annotations

import io
import json
import os
import re
import subprocess
from pathlib import Path

import pytest

from sandbox.apps._workspace import configure_nextjs_dev_port, ensure_blank_git_workspace

pytestmark = pytest.mark.slow_sandbox

IDENTITY_NAME = "Sandbox Tester"
IDENTITY_EMAIL = "tester@example.test"
FORBIDDEN_TOKENS = ("Factory Operator", "operator@", "GIT_AUTHOR_", "GIT_COMMITTER_")
COMMIT_OVERRIDE = re.compile(r"-c[\s',]+user\.")


class _Finished:
    """Mimics the process handle that a Modal exec returns, backed by a completed local run."""

    def __init__(self, result: subprocess.CompletedProcess[str]) -> None:
        self.returncode = result.returncode
        self.stdout = io.StringIO(result.stdout)
        self.stderr = io.StringIO(result.stderr)

    def wait(self) -> int:
        return self.returncode


class LocalSandbox:
    """Runs each sandbox command on this host under a controlled environment and records the command."""

    def __init__(self, env: dict[str, str]) -> None:
        self.env = env
        self.commands: list[tuple[str, ...]] = []

    def exec(self, *cmd: str, timeout: int = 60) -> _Finished:
        self.commands.append(cmd)
        result = subprocess.run(cmd, capture_output=True, text=True, env=self.env, timeout=timeout, check=False)
        return _Finished(result)


@pytest.fixture
def git_home(tmp_path: Path) -> Path:
    home = tmp_path / "home"
    home.mkdir()
    return home


@pytest.fixture
def sandbox(git_home: Path) -> LocalSandbox:
    # Only the private global config supplies identity: no system config and no ambient GIT_* variables.
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(git_home),
        "GIT_CONFIG_GLOBAL": str(git_home / ".gitconfig"),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_TERMINAL_PROMPT": "0",
    }
    return LocalSandbox(env)


def _write_global_config(home: Path, *, identity: bool, hooks_dir: Path | None = None) -> None:
    lines: list[str] = []
    if identity:
        lines += ["[user]", f"\tname = {IDENTITY_NAME}", f"\temail = {IDENTITY_EMAIL}"]
    if hooks_dir is not None:
        lines += ["[core]", f"\thooksPath = {hooks_dir}"]
    (home / ".gitconfig").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _git(repo: Path, env: dict[str, str], *args: str) -> str:
    result = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, env=env, check=True)
    return result.stdout.strip()


def _head_summary(repo: Path, env: dict[str, str]) -> str | None:
    """Returns 'name|email|subject' for HEAD, or None when the repository has no commit."""
    probe = subprocess.run(["git", "-C", str(repo), "rev-parse", "--verify", "HEAD"], capture_output=True, env=env)
    if probe.returncode != 0:
        return None
    return _git(repo, env, "log", "-1", "--format=%an|%ae|%s")


def _scaffold_web_app(app_dir: Path, env: dict[str, str]) -> None:
    """A Next.js-style checkout whose one commit is made by the test, so the dev-port step has a HEAD to follow."""
    (app_dir / "apps" / "web").mkdir(parents=True)
    package = {"name": "web", "scripts": {"dev": "next dev"}}
    (app_dir / "apps" / "web" / "package.json").write_text(json.dumps(package, indent=2) + "\n", encoding="utf-8")
    _git(app_dir, env, "init", "-b", "main")
    _git(app_dir, env, "add", "-A")
    _git(app_dir, env, "commit", "-m", "scaffold")


def _assert_no_identity_override(sandbox: LocalSandbox) -> None:
    """Every command the sandbox ran avoids synthetic identities and env or -c identity overrides."""
    assert sandbox.commands, "the sandbox ran no commands"
    for cmd in sandbox.commands:
        text = " ".join(cmd)
        for token in FORBIDDEN_TOKENS:
            assert token not in text, f"{token!r} appears in a sandbox command"
        assert not COMMIT_OVERRIDE.search(text), "a -c user.* override appears in a sandbox command"


def test_blank_workspace_initial_commit_uses_the_configured_identity(git_home: Path, sandbox: LocalSandbox, tmp_path: Path):
    _write_global_config(git_home, identity=True)
    app_dir = tmp_path / "blank-app"

    ensure_blank_git_workspace(sandbox, str(app_dir))

    assert _head_summary(app_dir, sandbox.env) == f"{IDENTITY_NAME}|{IDENTITY_EMAIL}|initial commit"
    _assert_no_identity_override(sandbox)


def test_blank_workspace_skips_the_initial_commit_without_an_identity(git_home: Path, sandbox: LocalSandbox, tmp_path: Path):
    _write_global_config(git_home, identity=False)
    app_dir = tmp_path / "blank-app"

    ensure_blank_git_workspace(sandbox, str(app_dir))

    assert (app_dir / ".git").is_dir()
    assert (app_dir / ".gitignore").is_file()
    assert _head_summary(app_dir, sandbox.env) is None
    _assert_no_identity_override(sandbox)


def test_blank_workspace_surfaces_a_failed_initial_commit(git_home: Path, sandbox: LocalSandbox, tmp_path: Path):
    hooks_dir = git_home / "hooks"
    hooks_dir.mkdir()
    hook = hooks_dir / "pre-commit"
    hook.write_text("#!/bin/sh\necho rejected-by-hook >&2\nexit 1\n", encoding="utf-8")
    hook.chmod(0o755)
    _write_global_config(git_home, identity=True, hooks_dir=hooks_dir)
    app_dir = tmp_path / "blank-app"

    with pytest.raises(RuntimeError, match="rejected-by-hook"):
        ensure_blank_git_workspace(sandbox, str(app_dir))

    assert _head_summary(app_dir, sandbox.env) is None


def test_dev_port_commit_uses_the_configured_identity(git_home: Path, sandbox: LocalSandbox, tmp_path: Path):
    _write_global_config(git_home, identity=True)
    app_dir = tmp_path / "web-app"
    _scaffold_web_app(app_dir, sandbox.env)

    configure_nextjs_dev_port(sandbox, str(app_dir), 3005)

    assert _head_summary(app_dir, sandbox.env) == f"{IDENTITY_NAME}|{IDENTITY_EMAIL}|chore: bind web dev port 3005"
    committed = json.loads(_git(app_dir, sandbox.env, "show", "HEAD:apps/web/package.json"))
    assert committed["scripts"]["dev"] == "next dev -p 3005"
    _assert_no_identity_override(sandbox)


def test_dev_port_edits_stay_unstaged_without_an_identity(git_home: Path, sandbox: LocalSandbox, tmp_path: Path):
    _write_global_config(git_home, identity=True)
    app_dir = tmp_path / "web-app"
    _scaffold_web_app(app_dir, sandbox.env)
    _write_global_config(git_home, identity=False)

    configure_nextjs_dev_port(sandbox, str(app_dir), 3005)

    assert _head_summary(app_dir, sandbox.env) == f"{IDENTITY_NAME}|{IDENTITY_EMAIL}|scaffold"
    assert _git(app_dir, sandbox.env, "diff", "--cached", "--name-only") == ""
    assert "apps/web/package.json" in _git(app_dir, sandbox.env, "diff", "--name-only").split()
    assert "next dev -p 3005" in (app_dir / "apps" / "web" / "package.json").read_text(encoding="utf-8")
    _assert_no_identity_override(sandbox)
