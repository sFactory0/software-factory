"""The environment fingerprint names committed content, so generated output never changes the tag (ADR 0201).

Inside a git work tree only tracked files count. Outside one (the Factory Backend container) every file counts,
as before. A clean checkout names the same image either way, so a published tag stays valid.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from shared.image._dockerfile import environment_fingerprint


def _git(repo: Path, *args: str) -> None:
    environment = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, env=environment)


def _repository(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    (repo / "shared").mkdir(parents=True)
    _git(repo, "init", "-q")
    (repo / "shared" / "startup.sh").write_text("echo one\n", encoding="utf-8")
    _git(repo, "add", "shared/startup.sh")
    return repo


def test_generated_output_in_a_git_work_tree_never_changes_the_fingerprint(tmp_path):
    repo = _repository(tmp_path)
    sources = ((repo / "shared", "shared"),)
    first = environment_fingerprint(sources=sources)

    (repo / "shared" / "dist").mkdir()
    (repo / "shared" / "dist" / "bundle.js").write_text("built\n", encoding="utf-8")
    (repo / "shared" / "scratch.log").write_text("noise\n", encoding="utf-8")

    assert environment_fingerprint(sources=sources) == first


def test_an_edit_to_a_tracked_file_still_changes_the_fingerprint(tmp_path):
    repo = _repository(tmp_path)
    sources = ((repo / "shared", "shared"),)
    first = environment_fingerprint(sources=sources)

    (repo / "shared" / "startup.sh").write_text("echo two\n", encoding="utf-8")

    assert environment_fingerprint(sources=sources) != first


def test_a_clean_checkout_names_the_same_image_as_a_copy_outside_git(tmp_path):
    repo = _repository(tmp_path)
    # A sibling of the repository, so no git work tree holds it: every file is hashed, as the container does.
    copy = tmp_path / "copy"
    shutil.copytree(repo / "shared", copy / "shared")

    assert environment_fingerprint(sources=((repo / "shared", "shared"),)) == environment_fingerprint(
        sources=((copy / "shared", "shared"),)
    )


def test_a_directory_outside_git_hashes_every_file_it_holds(tmp_path):
    copy = tmp_path / "copy"
    (copy / "shared").mkdir(parents=True)
    (copy / "shared" / "startup.sh").write_text("echo one\n", encoding="utf-8")
    sources = ((copy / "shared", "shared"),)
    first = environment_fingerprint(sources=sources)

    (copy / "shared" / "extra.sh").write_text("echo two\n", encoding="utf-8")

    assert environment_fingerprint(sources=sources) != first
