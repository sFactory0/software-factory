"""Shared App Template fixture for the scaffolder tests."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture(scope="session")
def app_template(tmp_path_factory) -> Path:
    """A read-only App Template copy that every scaffold in the session reads from.

    The scaffolder verifies its release by walking the whole template directory. A development checkout also holds
    the installed node_modules of the template (about 20,000 files), so each scaffold cost over a second. The copy
    holds the files git would commit (tracked or not ignored) in a clone that keeps the repository tags, so the
    release check and the scaffolded output match the checkout.
    """
    root = tmp_path_factory.mktemp("app-template") / "repo"
    subprocess.run(["git", "clone", "--quiet", "--local", "--no-checkout", str(REPO_ROOT), str(root)], check=True)
    listing = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", "app-template"],
        capture_output=True,
        check=True,
    ).stdout
    for name in filter(None, listing.split(b"\0")):
        source = REPO_ROOT / os.fsdecode(name)
        if source.is_file():
            target = root / os.fsdecode(name)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
    return root / "app-template"
