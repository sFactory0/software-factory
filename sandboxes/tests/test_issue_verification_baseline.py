"""Latest-main checkout for an Issue Verification Session, against real temporary Git remotes."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest
from sandbox.issue_workspace import GitBaseline, PreparationError

ROOT = Path(__file__).resolve().parents[2]


def git(*args: str, cwd: Path | None = None) -> str:
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(cwd or ROOT),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_AUTHOR_NAME": "Fixture",
        "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
        "GIT_COMMITTER_NAME": "Fixture",
        "GIT_COMMITTER_EMAIL": "fixture@example.invalid",
    }
    return subprocess.run(
        ["git", *args],
        cwd=str(cwd) if cwd else None,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


def commit(work: Path, path: str, text: str) -> str:
    (work / path).write_text(text, encoding="utf-8")
    git("add", path, cwd=work)
    git("commit", "-m", f"Change {path}", cwd=work)
    return git("rev-parse", "HEAD", cwd=work)


def remote_with_main(tmp_path: Path) -> tuple[Path, Path, str]:
    remote = tmp_path / "remote.git"
    git("init", "--bare", "--initial-branch=main", str(remote))
    work = tmp_path / "work"
    git("clone", str(remote), str(work))
    first = commit(work, "README.md", "first\n")
    git("push", "origin", "main", cwd=work)
    return remote, work, first


def baseline_for(tmp_path: Path, remote: Path) -> GitBaseline:
    return GitBaseline(
        tmp_path / "repository-cache",
        remote_resolver=lambda _repo: remote.as_uri(),
    )


def test_first_preparation_clones_the_remote_and_checks_out_main(tmp_path):
    remote, _work, first = remote_with_main(tmp_path)
    checkout = tmp_path / "session-one"
    checkout.mkdir()
    adapter = baseline_for(tmp_path, remote)

    baseline = adapter.prepare("acme/widgets", checkout)

    assert baseline.ref == "refs/heads/main"
    assert baseline.commit == first
    assert baseline.verified_at
    assert git("rev-parse", "HEAD", cwd=checkout) == first
    cache = tmp_path / "repository-cache" / "issue-workspace" / "repositories" / "acme" / "widgets.git"
    assert cache.is_dir()
    assert git("rev-parse", "--is-bare-repository", cwd=cache) == "true"


def test_later_preparation_fetches_moved_main_and_records_that_commit(tmp_path):
    remote, work, first = remote_with_main(tmp_path)
    adapter = baseline_for(tmp_path, remote)
    first_checkout = tmp_path / "session-one"
    first_checkout.mkdir()
    assert adapter.prepare("acme/widgets", first_checkout).commit == first

    second = commit(work, "README.md", "second\n")
    git("push", "origin", "main", cwd=work)
    second_checkout = tmp_path / "session-two"
    second_checkout.mkdir()

    baseline = adapter.prepare("acme/widgets", second_checkout)

    assert baseline.commit == second
    assert baseline.commit != first
    assert git("rev-parse", "HEAD", cwd=second_checkout) == second
    cache = tmp_path / "repository-cache" / "issue-workspace" / "repositories" / "acme" / "widgets.git"
    assert git("rev-parse", "refs/heads/main", cwd=cache) == second


def test_can_restore_and_restore_rebuild_the_exact_recorded_baseline(tmp_path):
    remote, work, first = remote_with_main(tmp_path)
    adapter = baseline_for(tmp_path, remote)
    first_checkout = tmp_path / "session-one"
    first_checkout.mkdir()
    assert adapter.prepare("acme/widgets", first_checkout).commit == first
    moved = commit(work, "README.md", "second\n")
    git("push", "origin", "main", cwd=work)
    second_checkout = tmp_path / "session-two"
    second_checkout.mkdir()
    assert adapter.prepare("acme/widgets", second_checkout).commit == moved
    assert adapter.can_restore("acme/widgets", first) is True
    assert adapter.can_restore("acme/widgets", "f" * 40) is False
    assert adapter.can_restore("other/repo", first) is False

    restored = tmp_path / "restored"
    restored.mkdir()
    baseline = adapter.restore("acme/widgets", restored, first)

    assert baseline.commit == first
    assert git("rev-parse", "HEAD", cwd=restored) == first
    assert (restored / "README.md").read_text() == "first\n"
    with pytest.raises(PreparationError, match="cannot be rebuilt"):
        adapter.restore("acme/widgets", tmp_path / "missing", "f" * 40)


def test_an_arbitrary_remote_branch_is_never_substituted_for_main(tmp_path):
    remote, work, first = remote_with_main(tmp_path)
    adapter = baseline_for(tmp_path, remote)
    first_checkout = tmp_path / "session-one"
    first_checkout.mkdir()
    assert adapter.prepare("acme/widgets", first_checkout).commit == first

    git("checkout", "-b", "automation-branch", cwd=work)
    unrelated = commit(work, "README.md", "automation branch\n")
    git("push", "origin", "automation-branch", cwd=work)
    git("checkout", "main", cwd=work)
    main = commit(work, "README.md", "latest main\n")
    git("push", "origin", "main", cwd=work)
    checkout = tmp_path / "session-two"
    checkout.mkdir()

    baseline = adapter.prepare("acme/widgets", checkout)

    assert baseline.commit == main != unrelated
    assert git("rev-parse", "HEAD", cwd=checkout) == main
    with pytest.raises(subprocess.CalledProcessError):
        git("rev-parse", "automation-branch", cwd=checkout)


def test_resolve_reports_moved_main_without_creating_a_checkout(tmp_path):
    remote, work, first = remote_with_main(tmp_path)
    adapter = baseline_for(tmp_path, remote)
    assert adapter.resolve("acme/widgets") == first

    second = commit(work, "README.md", "moved\n")
    git("push", "origin", "main", cwd=work)

    assert adapter.resolve("acme/widgets") == second != first
    assert list((tmp_path / "repository-cache").rglob("HEAD")) == [
        tmp_path / "repository-cache" / "issue-workspace" / "repositories" / "acme" / "widgets.git" / "HEAD"
    ]


def test_missing_main_is_a_preparation_error_and_creates_no_assessment_checkout(
    tmp_path,
):
    remote = tmp_path / "master-only.git"
    git("init", "--bare", "--initial-branch=master", str(remote))
    work = tmp_path / "master-work"
    git("clone", str(remote), str(work))
    commit(work, "README.md", "master only\n")
    git("push", "origin", "master", cwd=work)
    checkout = tmp_path / "session"
    checkout.mkdir()

    with pytest.raises(PreparationError, match="main"):
        baseline_for(tmp_path, remote).prepare("acme/widgets", checkout)

    assert not any(checkout.iterdir())


def test_unresolvable_remote_is_a_preparation_error(tmp_path):
    checkout = tmp_path / "session"
    checkout.mkdir()
    missing = (tmp_path / "does-not-exist.git").as_uri()

    with pytest.raises(PreparationError, match="prepared|main") as error:
        GitBaseline(
            tmp_path / "repository-cache",
            remote_resolver=lambda _repo: missing,
        ).prepare("acme/widgets", checkout)

    assert "prepared" in str(error.value) or "main" in str(error.value)
