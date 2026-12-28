"""GitHub sync safely adopts owned legacy host directories."""

import os
from pathlib import Path
import subprocess

import pytest

from sandbox.app_deploy._deploy import sync_github_app_on_vps
from sandbox.infra_deploy import VpsSshConfig

pytestmark = pytest.mark.slow_sandbox


@pytest.fixture
def git_sync(tmp_path, monkeypatch):
    source = tmp_path / "source"
    source.mkdir()
    subprocess.run(["git", "init", "-b", "main", str(source)], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(source), "config", "user.email", "test@example.invalid"], check=True)
    subprocess.run(["git", "-C", str(source), "config", "user.name", "Test"], check=True)
    (source / "docker-compose.yml").write_text("services: {}\n")
    (source / "tracked.txt").write_text("from git\n")
    subprocess.run(["git", "-C", str(source), "add", "."], check=True)
    subprocess.run(["git", "-C", str(source), "commit", "-m", "initial"], check=True, capture_output=True)
    root = tmp_path / "host"
    root.mkdir()
    config = VpsSshConfig(host="unused", key_path=tmp_path / "key")
    (tmp_path / "key").write_text("unused")
    (tmp_path / "key").chmod(0o600)

    def run(_config, script, timeout=180):
        script = script.replace("https://github.com/test-org/my-app.git", str(source))
        return subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=timeout)

    monkeypatch.setattr("sandbox.app_deploy._deploy._ssh_run", run)
    return root, config


def test_owned_non_git_directory_is_adopted_with_runtime_files(git_sync, capsys):
    root, config = git_sync
    app = root / "my-app"
    app.mkdir()
    (app / ".env").write_text("KEEP=env\n")
    (app / ".certs").mkdir()
    (app / ".certs/ca.crt").write_text("certificate\n")
    (app / "old-only.txt").write_text("retained in backup\n")

    sync_github_app_on_vps(config, "test-org", "my-app", "main", str(app), "token", ownership=object())

    backup = root / "my-app.before-git-adoption"
    assert (app / ".git").is_dir()
    assert (app / "tracked.txt").read_text() == "from git\n"
    assert (app / ".env").read_text() == "KEEP=env\n"
    assert (app / ".certs/ca.crt").read_text() == "certificate\n"
    assert backup.is_dir() and (backup / "old-only.txt").is_file()
    assert "previous copy is at" in capsys.readouterr().out


def test_non_git_directory_without_ownership_authorization_is_untouched(git_sync):
    root, config = git_sync
    app = root / "my-app"
    app.mkdir()
    (app / "keep.txt").write_text("untouched\n")

    with pytest.raises(RuntimeError, match="not a git clone"):
        sync_github_app_on_vps(config, "test-org", "my-app", "main", str(app), "token")
    assert (app / "keep.txt").read_text() == "untouched\n"


def test_adoption_uses_a_unique_backup_name_when_the_default_exists(git_sync):
    root, config = git_sync
    app = root / "my-app"
    app.mkdir()
    (app / "keep.txt").write_text("old source\n")
    (root / "my-app.before-git-adoption").mkdir()

    sync_github_app_on_vps(config, "test-org", "my-app", "main", str(app), "token", ownership=object())

    assert (root / "my-app.before-git-adoption").is_dir()
    assert (root / "my-app.before-git-adoption.1/keep.txt").read_text() == "old source\n"


def test_adoption_failure_restores_original_directory(git_sync, tmp_path):
    root, config = git_sync
    app = root / "my-app"
    app.mkdir()
    (app / ".env").write_text("KEEP=env\n")
    (app / "original.txt").write_text("usable\n")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    marker = tmp_path / "failed-once"
    mv = bin_dir / "mv"
    mv.write_text(
        "#!/bin/sh\n"
        f"if [ \"$2\" = {str(app)!r} ] && [ ! -e {str(marker)!r} ]; then touch {str(marker)!r}; exit 1; fi\n"
        "exec /bin/mv \"$@\"\n"
    )
    mv.chmod(0o755)
    old_path = os.environ.get("PATH", "")
    os.environ["PATH"] = f"{bin_dir}:{old_path}"
    try:
        with pytest.raises(RuntimeError):
            sync_github_app_on_vps(
                config, "test-org", "my-app", "main", str(app), "token", ownership=object()
            )
    finally:
        os.environ["PATH"] = old_path
    assert (app / "original.txt").read_text() == "usable\n"
    assert (app / ".env").read_text() == "KEEP=env\n"


def test_git_checkout_updates_and_empty_directory_clones(git_sync):
    root, config = git_sync
    existing = root / "existing"
    source = root.parent / "source"
    subprocess.run(["git", "clone", str(source), str(existing)], check=True, capture_output=True)
    (source / "tracked.txt").write_text("updated from git\n")
    subprocess.run(["git", "-C", str(source), "add", "tracked.txt"], check=True)
    subprocess.run(["git", "-C", str(source), "commit", "-m", "update"], check=True, capture_output=True)
    # The fixture repository lives next to host, so use the same authenticated sync path.
    # Replace the placeholder destination checkout origin before invoking it.
    sync_github_app_on_vps(config, "test-org", "my-app", "main", str(existing), "token")
    empty = root / "empty"
    empty.mkdir()
    sync_github_app_on_vps(config, "test-org", "my-app", "main", str(empty), "token")
    assert (existing / ".git").is_dir()
    assert (existing / "tracked.txt").read_text() == "updated from git\n"
    assert (empty / ".git").is_dir() and (empty / "tracked.txt").is_file()
