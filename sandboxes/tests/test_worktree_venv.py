"""The worktree resolver picks and creates Worktree Virtualenvs (ADR 0174)."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
from shared import worktree_venv

pytestmark = pytest.mark.slow_sandbox

REPO_ROOT = Path(__file__).resolve().parents[2]


def _executable(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\n", encoding="utf-8")
    path.chmod(0o755)
    return path


def _linked_worktree(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / ".git").write_text("gitdir: /repo/.git/worktrees/x\n", encoding="utf-8")
    return root


def _installer(*, returncode: int = 0, output: str = ""):
    calls: list[list[str]] = []

    def runner(argv, env, *, stdout=None):
        calls.append(list(argv))
        if output:
            assert stdout is not None
            stdout.write(output)
            stdout.flush()
        if returncode == 0:
            root = Path(argv[argv.index("--directory") + 1])
            for name in ("python", "python3", "pip", "pytest", "modal-sandbox"):
                _executable(root / ".venv" / "bin" / name)
        return subprocess.CompletedProcess(argv, returncode, "", "")

    return runner, calls


def test_the_nearest_worktree_venv_wins(tmp_path):
    root = _linked_worktree(tmp_path / "worktree")
    target = _executable(root / ".venv" / "bin" / "python3")
    nested = root / "sandboxes" / "tests"
    nested.mkdir(parents=True)

    assert worktree_venv.find_existing_venv(nested, "python3") == target


def test_a_venv_outside_the_repository_is_not_used(tmp_path):
    _executable(tmp_path / ".venv" / "bin" / "python3")
    root = _linked_worktree(tmp_path / "worktree")

    assert worktree_venv.find_existing_venv(root, "python3") is None


def test_a_linked_worktree_root_is_detected_from_a_git_file(tmp_path):
    root = _linked_worktree(tmp_path / "worktree")
    nested = root / "dashboard"
    nested.mkdir()

    assert worktree_venv.find_worktree_root(nested) == root


def test_the_main_checkout_is_not_a_worktree(tmp_path):
    main = tmp_path / "main"
    (main / ".git").mkdir(parents=True)

    assert worktree_venv.find_worktree_root(main) is None


def test_no_repository_has_no_worktree(tmp_path):
    plain = tmp_path / "plain"
    plain.mkdir()

    assert worktree_venv.find_worktree_root(plain) is None


def test_creation_requires_modal_tooling(tmp_path, monkeypatch):
    monkeypatch.delenv("ENABLE_MODAL", raising=False)
    root = _linked_worktree(tmp_path / "worktree")
    (root / "requirements.txt").write_text("-e .\n", encoding="utf-8")
    runner, calls = _installer()

    assert worktree_venv.ensure_venv(root, "python3", runner=runner) is None
    assert calls == []


def test_creation_requires_requirements(tmp_path, monkeypatch):
    monkeypatch.setenv("ENABLE_MODAL", "1")
    root = _linked_worktree(tmp_path / "worktree")
    runner, calls = _installer()

    assert worktree_venv.ensure_venv(root, "python3", runner=runner) is None
    assert calls == []


def test_a_worktree_venv_is_created_once_through_repo_bootstrap(tmp_path, monkeypatch):
    monkeypatch.setenv("ENABLE_MODAL", "1")
    root = _linked_worktree(tmp_path / "worktree")
    (root / "requirements.txt").write_text("-e .\n", encoding="utf-8")
    bootstrap = _executable(tmp_path / "bin" / "repo-bootstrap")
    monkeypatch.setenv("PATH", str(bootstrap.parent))
    runner, calls = _installer()

    target = worktree_venv.ensure_venv(root, "pytest", runner=runner)

    assert target == root / ".venv" / "bin" / "pytest"
    assert calls == [[str(bootstrap), "--directory", str(root), "--include", "python"]]
    assert worktree_venv.ensure_venv(root, "pytest", runner=runner) == target
    assert len(calls) == 1


def test_bootstrap_output_is_forwarded_to_stderr_only(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("ENABLE_MODAL", "1")
    root = _linked_worktree(tmp_path / "worktree")
    (root / "requirements.txt").write_text("-e .\n", encoding="utf-8")
    _executable(tmp_path / "bin" / "repo-bootstrap")
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    progress = "repo-bootstrap: pnpm install\nchild package manager stdout\n"
    runner, _ = _installer(output=progress)

    assert worktree_venv.ensure_venv(root, "python3", runner=runner) is not None
    captured = capsys.readouterr()
    assert captured.out == ""
    assert progress in captured.err


def test_the_resolver_keeps_bootstrap_output_off_wrapped_stdout(tmp_path):
    root = _linked_worktree(tmp_path / "worktree")
    (root / "requirements.txt").write_text("-e .\n", encoding="utf-8")
    binaries = tmp_path / "bin"
    binaries.mkdir()
    pnpm = binaries / "pnpm"
    pnpm.write_text("#!/bin/sh\necho 'pnpm child stdout'\n", encoding="utf-8")
    pnpm.chmod(0o755)
    bootstrap = binaries / "repo-bootstrap"
    bootstrap.write_text(
        "#!/bin/sh\n"
        'root=""\n'
        'while [ "$#" -gt 0 ]; do\n'
        '  case "$1" in\n'
        '    --directory) root="$2"; shift 2 ;;\n'
        "    *) shift ;;\n"
        "  esac\n"
        "done\n"
        "echo 'repo-bootstrap: pnpm install'\n"
        "pnpm install\n"
        'mkdir -p "$root/.venv/bin"\n'
        "for name in python python3 pip pytest modal-sandbox; do\n"
        '  echo "#!/bin/sh" > "$root/.venv/bin/$name"\n'
        '  chmod 0755 "$root/.venv/bin/$name"\n'
        "done\n"
        'echo "#!/bin/sh" > "$root/.venv/bin/python3"\n'
        'echo "echo wrapped-command-stdout" >> "$root/.venv/bin/python3"\n'
        'chmod 0755 "$root/.venv/bin/python3"\n',
        encoding="utf-8",
    )
    bootstrap.chmod(0o755)
    script = tmp_path / "run_resolver.py"
    script.write_text(
        "import sys\n"
        f"sys.path.insert(0, {str(REPO_ROOT / 'sandboxes')!r})\n"
        'sys.argv = ["python3"]\n'
        "from shared import worktree_venv\n"
        "raise SystemExit(worktree_venv.main([]))\n",
        encoding="utf-8",
    )
    env = {
        "ENABLE_MODAL": "1",
        "PATH": f"{binaries}:/usr/bin:/bin",
        "HOME": str(tmp_path),
        "TMPDIR": str(tmp_path),
    }

    result = subprocess.run(
        [sys.executable, str(script)],
        cwd=root,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "wrapped-command-stdout\n"
    assert "repo-bootstrap: pnpm install" in result.stderr
    assert "pnpm child stdout" in result.stderr


def test_a_failed_creation_warns_and_falls_back(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("ENABLE_MODAL", "1")
    root = _linked_worktree(tmp_path / "worktree")
    (root / "requirements.txt").write_text("-e .\n", encoding="utf-8")
    _executable(tmp_path / "bin" / "repo-bootstrap")
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    runner, _ = _installer(returncode=1)

    assert worktree_venv.ensure_venv(root, "python3", runner=runner) is None
    assert "could not create" in capsys.readouterr().err


def test_which_skips_the_resolver_directory(tmp_path, monkeypatch):
    wrapper = tmp_path / "wrapper"
    other = tmp_path / "other"
    _executable(wrapper / "python3")
    target = _executable(other / "python3")
    monkeypatch.setenv("PATH", f"{wrapper}:{other}")

    assert worktree_venv.which("python3", exclude=wrapper) == str(target)


def test_resolve_target_uses_the_nearest_venv_before_creating(tmp_path):
    root = _linked_worktree(tmp_path / "worktree")
    target = _executable(root / ".venv" / "bin" / "python3")
    (root / "requirements.txt").write_text("-e .\n", encoding="utf-8")

    assert worktree_venv.resolve_target("python3", cwd=root) == target


def test_activate_points_the_process_at_the_venv(tmp_path, monkeypatch):
    venv = tmp_path / "worktree" / ".venv"
    (venv / "bin").mkdir(parents=True)
    (venv / "pyvenv.cfg").write_text("home = /usr/bin\n", encoding="utf-8")
    target = _executable(venv / "bin" / "python3")
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    monkeypatch.setenv("VIRTUAL_ENV", "/shared/.venv")

    worktree_venv.activate(target)

    assert Path(os.environ["VIRTUAL_ENV"]) == venv
    assert os.environ["PATH"].split(":")[0] == str(venv / "bin")


@pytest.mark.parametrize("name", ["python3", "pytest", "pip", "modal-sandbox"])
def test_the_image_wraps_the_agreed_tool_names(name, tmp_path, monkeypatch):
    root = _linked_worktree(tmp_path / "worktree")
    (root / "requirements.txt").write_text("-e .\n", encoding="utf-8")
    monkeypatch.setenv("ENABLE_MODAL", "1")
    _executable(tmp_path / "bin" / "repo-bootstrap")
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    runner, _ = _installer()

    target = worktree_venv.ensure_venv(root, name, runner=runner)

    assert target is not None


def test_root_gitignore_ignores_a_venv_directory_and_symlink(tmp_path):
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    (checkout / ".gitignore").write_text(
        (REPO_ROOT / ".gitignore").read_text(encoding="utf-8"), encoding="utf-8"
    )
    subprocess.run(["git", "init", "-q"], cwd=checkout, check=True)
    (checkout / ".venv").mkdir()
    directory = subprocess.run(
        ["git", "check-ignore", "-q", ".venv"], cwd=checkout
    )
    assert directory.returncode == 0, "the root .gitignore must ignore a .venv directory"
    (checkout / ".venv").rmdir()
    target = tmp_path / "shared-venv"
    target.mkdir()
    (checkout / ".venv").symlink_to(target)
    symlink = subprocess.run(
        ["git", "check-ignore", "-q", ".venv"], cwd=checkout
    )
    assert symlink.returncode == 0, "the root .gitignore must ignore a symlinked .venv"
