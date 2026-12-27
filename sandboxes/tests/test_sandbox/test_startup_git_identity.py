"""Startup Git identity precedence: repo-local identity wins over host defaults (issue #1037)."""

import os
from pathlib import Path
import shlex
import shutil
import subprocess

import pytest

from startup_support import inlined_startup, inlined_startup_text

BASH = shutil.which("bash")
GIT = shutil.which("git")
IDENTITY_KEYS = (
    "GIT_AUTHOR_NAME",
    "GIT_AUTHOR_EMAIL",
    "GIT_COMMITTER_NAME",
    "GIT_COMMITTER_EMAIL",
)


def _git_config_value(path: Path, key: str) -> str:
    result = subprocess.run(
        [GIT, "config", "--file", str(path), "--get", key],
        capture_output=True,
        text=True,
        check=True,
        env={"PATH": os.environ.get("PATH", "")},
    )
    return result.stdout.strip()


def _run_startup(tmp_path: Path, *, default_name: str | None, default_email: str | None, legacy_env: dict[str, str]) -> dict:
    if BASH is None or GIT is None:
        pytest.skip("bash and git are required to run the startup identity check")
    path = os.environ.get("PATH", "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin")
    root = tmp_path / "root"
    repo = root / "demo-repo"
    repo.mkdir(parents=True)
    git_env = {
        "PATH": path,
        "HOME": str(root),
        "LANG": "C",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": str(root / ".gitconfig"),
    }
    subprocess.run([GIT, "init", "-b", "main", str(repo)], check=True, capture_output=True, env=git_env)
    subprocess.run([GIT, "-C", str(repo), "config", "--local", "user.name", "Repo Author"], check=True, env=git_env)
    subprocess.run([GIT, "-C", str(repo), "config", "--local", "user.email", "repo@example.com"], check=True, env=git_env)
    subprocess.run([GIT, "-C", str(repo), "commit", "--allow-empty", "-m", "initial"], check=True, capture_output=True, env=git_env)

    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    (fake_bin / "repo-bootstrap").write_text("#!/bin/sh\nexit 0\n")
    (fake_bin / "repo-bootstrap").chmod(0o755)
    etc_env = tmp_path / "etc-environment"
    result_file = tmp_path / "after.txt"
    env_dump = tmp_path / "env.txt"
    after_script = tmp_path / "after.sh"
    after_script.write_text(
        f"""#!/usr/bin/env bash
set -euo pipefail
cd {shlex.quote(str(repo))}
{{
    echo "AUTHOR=$(git var GIT_AUTHOR_IDENT)"
    echo "COMMITTER=$(git var GIT_COMMITTER_IDENT)"
    git commit --quiet --allow-empty -m "precedence probe"
    echo "COMMIT=$(git log -1 --format='%an <%ae>|%cn <%ce>')"
}} > {shlex.quote(str(result_file))}
env > {shlex.quote(str(env_dump))}
""",
        encoding="utf-8",
    )
    run_script = tmp_path / "run_startup.sh"
    with run_script.open("w", encoding="utf-8") as output:
        subprocess.run(
            [
                "sed",
                "-e", f"s|/root|{root}|g",
                "-e", f"s|/usr/local/bin|{fake_bin}|g",
                "-e", f"s|/etc/software-factory-version.json|{tmp_path}/etc-software-factory-version.json|g",
                "-e", f"s|/etc/environment|{etc_env}|g",
                "-e", f"s|/etc/timezone|{tmp_path}/etc-timezone|g",
                "-e", f"s|/etc/localtime|{tmp_path}/etc-localtime|g",
                "-e", "s|/usr/sbin/sshd|true|g",
                "-e", f"s|exec sleep infinity|bash {shlex.quote(str(after_script))}|g",
                str(inlined_startup()),
            ],
            check=True,
            stdout=output,
        )

    env = {
        "PATH": path,
        "HOME": str(root),
        "LANG": "C",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": str(root / ".gitconfig"),
        "RESUME_SNAPSHOT": "1",
        "GH_REPO": "example/demo-repo",
        "ENABLE_CLOUDFLARE": "0",
        "ENABLE_T3": "0",
        "ENABLE_ANTIGRAVITY": "0",
        "ENABLE_OPENCODE": "0",
        "ENABLE_MODAL": "0",
        "ENABLE_SOPS": "0",
        "ENABLE_PI": "0",
        "ENABLE_REACT_NATIVE": "0",
        "ENABLE_HERDR": "0",
    }
    if default_name is not None:
        env["DEFAULT_GIT_NAME"] = default_name
    if default_email is not None:
        env["DEFAULT_GIT_EMAIL"] = default_email
    env.update(legacy_env)
    result = subprocess.run([BASH, str(run_script)], env=env, capture_output=True, text=True)
    assert result.returncode == 0, f"startup.sh failed: {result.stderr}\nstdout: {result.stdout}"

    values = dict(line.split("=", 1) for line in result_file.read_text(encoding="utf-8").splitlines())
    env_keys = {
        line.split("=", 1)[0]
        for line in env_dump.read_text(encoding="utf-8").splitlines()
        if "=" in line
    }
    return {
        "author": values["AUTHOR"],
        "committer": values["COMMITTER"],
        "commit": values["COMMIT"],
        "env_keys": env_keys,
        "bashrc": (root / ".bashrc").read_text(encoding="utf-8"),
        "etc_env": etc_env.read_text(encoding="utf-8"),
        "global_name": _git_config_value(root / ".gitconfig", "user.name"),
        "global_email": _git_config_value(root / ".gitconfig", "user.email"),
    }


def _assert_repo_local_identity_has_precedence(result: dict) -> None:
    assert result["author"].startswith("Repo Author <repo@example.com> ")
    assert result["committer"].startswith("Repo Author <repo@example.com> ")
    assert result["commit"] == "Repo Author <repo@example.com>|Repo Author <repo@example.com>"
    for key in IDENTITY_KEYS:
        assert key not in result["env_keys"]
    for persisted in (result["bashrc"], result["etc_env"]):
        assert "GIT_AUTHOR_" not in persisted
        assert "GIT_COMMITTER_" not in persisted


def test_startup_leaves_repo_local_identity_above_host_defaults(tmp_path):
    result = _run_startup(
        tmp_path,
        default_name="Host Default",
        default_email="default@example.com",
        legacy_env={
            "GIT_AUTHOR_NAME": "Legacy Author",
            "GIT_AUTHOR_EMAIL": "legacy@example.com",
            "GIT_COMMITTER_NAME": "Legacy Committer",
            "GIT_COMMITTER_EMAIL": "legacy@example.com",
        },
    )
    _assert_repo_local_identity_has_precedence(result)
    assert result["global_name"] == "Host Default"
    assert result["global_email"] == "default@example.com"


def test_legacy_git_author_input_feeds_global_config_only(tmp_path):
    result = _run_startup(
        tmp_path,
        default_name=None,
        default_email=None,
        legacy_env={"GIT_AUTHOR_NAME": "Legacy Author", "GIT_AUTHOR_EMAIL": "legacy@example.com"},
    )
    _assert_repo_local_identity_has_precedence(result)
    assert result["global_name"] == "Legacy Author"
    assert result["global_email"] == "legacy@example.com"


def test_startup_script_has_no_git_identity_export_or_persistence_block():
    content = inlined_startup_text()
    for token in (
        "export GIT_AUTHOR_NAME",
        "export GIT_AUTHOR_EMAIL",
        "export GIT_COMMITTER_NAME",
        "export GIT_COMMITTER_EMAIL",
        'GIT_AUTHOR_NAME=\\"',
        'GIT_AUTHOR_EMAIL=\\"',
        'GIT_COMMITTER_NAME=\\"',
        'GIT_COMMITTER_EMAIL=\\"',
    ):
        assert token not in content
    assert "unset GIT_AUTHOR_NAME GIT_AUTHOR_EMAIL GIT_COMMITTER_NAME GIT_COMMITTER_EMAIL" in content
