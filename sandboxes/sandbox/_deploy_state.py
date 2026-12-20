"""Shared self-deployment job state persistence and GitHub main cloning helpers."""

from __future__ import annotations

import base64
from pathlib import Path
import subprocess

from sandbox._time import utc_now_iso


def clone_latest_main(dest_dir: Path, *, org_name: str, gh_token: str) -> str:
    """Shallow-clones github.com/<org_name>/software-factory (main) and returns short commit SHA."""
    basic_b64 = base64.b64encode(f"x-access-token:{gh_token}".encode("utf-8")).decode("ascii")
    repo_url = f"https://github.com/{org_name}/software-factory.git"
    auth_cfg = f"http.https://github.com/.extraheader=AUTHORIZATION: basic {basic_b64}"
    clone_cmd = [
        "git",
        "-c",
        "credential.helper=",
        "-c",
        auth_cfg,
        "clone",
        "--depth",
        "1",
        "--branch",
        "main",
        "--single-branch",
        repo_url,
        str(dest_dir),
    ]
    res = subprocess.run(clone_cmd, capture_output=True, text=True, check=False)
    if res.returncode != 0:
        raise RuntimeError(
            f"Failed cloning {org_name}/software-factory (main): {res.stderr.strip() or res.stdout.strip()}"
        )

    rev = subprocess.run(
        ["git", "-C", str(dest_dir), "rev-parse", "--short", "HEAD"],
        capture_output=True,
        text=True,
        check=False,
    )
    if rev.returncode != 0 or not rev.stdout.strip():
        raise RuntimeError("Cloned repository did not yield a valid HEAD commit.")
    return rev.stdout.strip()


def read_full_head_commit(repo_dir: Path, fallback_short: str) -> str:
    """Resolves the full 40-char HEAD SHA when repo_dir is a Git checkout."""
    if not (repo_dir / ".git").exists():
        return fallback_short
    rev = subprocess.run(
        ["git", "-C", str(repo_dir), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=False,
    )
    if rev.returncode == 0 and rev.stdout.strip():
        return rev.stdout.strip()
    return fallback_short
