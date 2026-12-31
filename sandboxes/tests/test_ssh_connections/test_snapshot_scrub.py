"""Snapshot-resume scrubbing of generated SSH Connection state before sshd starts."""

from __future__ import annotations

import os
from pathlib import Path
import stat
import subprocess
import sys

import pytest

from sandbox._sandbox_startup import INSTALL_DEFAULTS, RESTORE_INSTALL_DEFAULTS
from sandbox.ssh_connections._scrub import SSH_CONNECTIONS_SCRUB
from sandbox.ssh_connections._paths import DROP_IN_CONTENT

pytestmark = pytest.mark.slow_sandbox


def _plant_generated_state(root: Path) -> tuple[Path, Path, Path, Path]:
    for relative in ("etc/factory", "etc/ssh/sshd_config.d", "root"):
        (root / relative).mkdir(parents=True, exist_ok=True)
    store = root / "etc/factory/ssh-connections.json"
    drop_in = root / "etc/ssh/sshd_config.d/00-sf-connections.conf"
    modal_conf = root / "etc/ssh/sshd_config.d/modal.conf"
    passwd = root / "etc/passwd"
    shadow = root / "etc/shadow"
    store.write_text('[{"username": "sf-12345678", "password": "synthetic-password"}]\n', encoding="utf-8")
    store.chmod(0o600)
    drop_in.write_text(DROP_IN_CONTENT, encoding="utf-8")
    modal_conf.write_text("PermitRootLogin prohibit-password\nPasswordAuthentication no\n", encoding="utf-8")
    passwd.write_text(
        "root:x:0:0:root:/root:/bin/bash\n"
        "sf-12345678:x:0:0::/root:/bin/bash\n"
        "sf-abcdef01:x:0:0::/root:/bin/bash\n"
        "sf-custom:x:1000:1000::/home/sf-custom:/bin/bash\n"
        "developer:x:1001:1001::/home/developer:/bin/bash\n",
        encoding="utf-8",
    )
    shadow.write_text(
        "root:!:0::0:99999:7:::\n"
        "sf-12345678:$6$synthA:0::0:99999:7:::\n"
        "sf-abcdef01:$6$synthB:0::0:99999:7:::\n"
        "sf-custom:!:19000::0:99999:7:::\n"
        "developer:$6$synthC:0::0:99999:7:::\n",
        encoding="utf-8",
    )
    shadow.chmod(0o600)
    return store, drop_in, passwd, shadow


def test_scrub_removes_only_generated_connection_files_and_alias_entries(tmp_path):
    root = tmp_path / "root"
    store, drop_in, passwd, shadow = _plant_generated_state(root)

    subprocess.run([sys.executable, "-c", SSH_CONNECTIONS_SCRUB, str(root)], check=True, timeout=10)

    assert not store.exists()
    assert not drop_in.exists()
    assert (root / "etc/ssh/sshd_config.d/modal.conf").is_file()
    assert all(
        "synthetic-password" not in path.read_text(encoding="utf-8", errors="replace")
        for path in root.rglob("*") if path.is_file()
    )
    assert passwd.read_text(encoding="utf-8") == (
        "root:x:0:0:root:/root:/bin/bash\n"
        "sf-custom:x:1000:1000::/home/sf-custom:/bin/bash\n"
        "developer:x:1001:1001::/home/developer:/bin/bash\n"
    )
    assert shadow.read_text(encoding="utf-8") == (
        "root:!:0::0:99999:7:::\n"
        "sf-custom:!:19000::0:99999:7:::\n"
        "developer:$6$synthC:0::0:99999:7:::\n"
    )
    assert stat.S_IMODE(shadow.stat().st_mode) == 0o600


def test_restore_install_defaults_scrubs_before_startup_command(tmp_path, monkeypatch):
    root = tmp_path / "root"
    store, drop_in, passwd, shadow = _plant_generated_state(root)
    provider_scrub_root = tmp_path / "provider-root"
    provider_scrub_root.mkdir()
    (provider_scrub_root / ".claude.json").write_text("synthetic", encoding="utf-8")
    scrub_marker = tmp_path / "scrubbed"
    ready = tmp_path / "ready"
    started = tmp_path / "started"
    ready.write_text("stage-token\n", encoding="utf-8")

    script = (
        RESTORE_INSTALL_DEFAULTS
        .replace("['factory-provider-scrub', '/root']", f"['factory-provider-scrub', {str(provider_scrub_root)!r}]")
        .replace("Path('/root/.factory-snapshot-scrubbed')", f"Path({str(scrub_marker)!r})")
        .replace("Path('/root/.factory-providers-ready')", f"Path({str(ready)!r})")
    )
    monkeypatch.setenv("SF_SSH_CONNECTIONS_ROOT", str(root))
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "FACTORY_PROVIDER_STAGE_TOKEN": "stage-token",
        "SF_SSH_CONNECTIONS_ROOT": str(root),
    }
    completed = subprocess.run(
        [sys.executable, "-c", script, "{}", sys.executable, "-c", f"open({str(started)!r}, 'w').close()"],
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    assert started.is_file()
    assert scrub_marker.is_file()
    assert not (provider_scrub_root / ".claude.json").exists()
    assert not store.exists() and not drop_in.exists()
    assert "sf-12345678" not in passwd.read_text(encoding="utf-8")
    assert "sf-12345678" not in shadow.read_text(encoding="utf-8")


def test_fresh_launch_defaults_do_not_scrub_existing_connections(tmp_path):
    root = tmp_path / "root"
    store, drop_in, passwd, _ = _plant_generated_state(root)
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "SF_SSH_CONNECTIONS_ROOT": str(root),
    }
    completed = subprocess.run(
        [sys.executable, "-c", INSTALL_DEFAULTS, "{}", sys.executable, "-c", "pass"],
        env=env,
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    assert store.is_file() and drop_in.is_file()
    assert "sf-12345678" in passwd.read_text(encoding="utf-8")
