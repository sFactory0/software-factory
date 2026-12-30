"""Launch environment persisted for SSH sessions, with root-only files and snapshot refresh (ADR 0190)."""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path
import shlex
import stat
import struct
import subprocess

import pytest

from startup_support import inlined_startup, prepare_startup_fake_root, render_startup

pytestmark = pytest.mark.slow_sandbox

BASH = "/bin/bash"
HOST = "factory.example"
PORT = 2222
PRIVATE_KEY = (
    "-----BEGIN OPENSSH PRIVATE KEY-----\n"
    "SECRET_PRIVATE_KEY_BODY_ONE\n"
    "SECRET_PRIVATE_KEY_BODY_TWO\n"
    "-----END OPENSSH PRIVATE KEY-----\n"
)


def _key_blob(seed: int = 1) -> str:
    name = b"ssh-ed25519"
    body = bytes([seed]) * 32
    return base64.b64encode(struct.pack(">I", len(name)) + name + struct.pack(">I", len(body)) + body).decode("ascii")


def _pin(seed: int = 1) -> str:
    return f"[{HOST}]:{PORT} ssh-ed25519 {_key_blob(seed)}\n"


def _base_env(fake, **extra: str) -> dict[str, str]:
    path = os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin")
    env = {
        "HOME": str(fake.root),
        "PATH": f"{fake.bin_dir}:{path}",
        "LANG": "C",
        "RESUME_SNAPSHOT": "1",
        "TZ": "UTC",
        "ENABLE_CLOUDFLARE": "0",
        "ENABLE_T3": "0",
        "ENABLE_MODAL": "0",
        "ENABLE_SOPS": "0",
        "ENABLE_REACT_NATIVE": "0",
        "ENABLE_DOCKER": "0",
        "ENABLE_XFCE": "0",
        **extra,
    }
    return env


def _run_startup(fake, **extra: str) -> subprocess.CompletedProcess[str]:
    script = render_startup(fake, startup_sh=inlined_startup())
    result = subprocess.run([BASH, str(script)], env=_base_env(fake, **extra), capture_output=True, text=True)
    assert result.returncode == 0, f"{result.stderr}\n{result.stdout}"
    return result


def _startup(tmp_path: Path, **extra: str) -> tuple:
    fake = prepare_startup_fake_root(tmp_path)
    repo = fake.root / "software-factory"
    (repo / ".git").mkdir(parents=True)
    return fake, _run_startup(fake, **extra)


def _session_env_vars(session_env: Path, home: Path) -> dict[str, str]:
    """Read the environment a noninteractive SSH bash command sees through BASH_ENV."""
    result = subprocess.run(
        [BASH, "-c", "env -0"],
        env={"HOME": str(home), "PATH": "/usr/bin:/bin", "BASH_ENV": str(session_env)},
        capture_output=True, text=True, check=True,
    )
    return dict(line.split("=", 1) for line in result.stdout.split("\0") if "=" in line)


def _mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def test_admin_launch_env_reaches_noninteractive_and_login_shells_with_private_files(tmp_path):
    pin = _pin(1)
    fake, result = _startup(
        tmp_path,
        WORKSTATION_KIND="modal-vm-sandbox",
        WORKSTATION_LABEL="Modal VM Sandbox",
        WORKSTATION_ACCESS_FACTORY_HOST="available",
        WORKSTATION_ACCESS_GITHUB="available",
        FACTORY_GITHUB_TOKEN_URL="https://api.example/api/device-access/github-token",
        FACTORY_GITHUB_CAPABILITY="SECRET_CAPABILITY_SENTINEL",
        FACTORY_API_URL="https://api.example",
        FACTORY_API_TOKEN="SECRET_API_TOKEN_SENTINEL",
        FACTORY_CREDENTIAL_SOURCES=json.dumps({"FACTORY_API_TOKEN": "dashboard"}),
        FACTORY_HOST_SSH_HOST=HOST,
        FACTORY_HOST_SSH_USER="root",
        FACTORY_HOST_SSH_PORT=str(PORT),
        FACTORY_HOST_SSH_PRIVATE_KEY=PRIVATE_KEY,
        FACTORY_HOST_KNOWN_HOSTS=pin,
        FACTORY_PROVIDER_STAGE_TOKEN="SECRET_STAGE_TOKEN_SENTINEL",
        MODAL_TOKENS="SECRET_MODAL_TOKENS_SENTINEL",
        GH_TOKEN="SECRET_BROAD_TOKEN_SENTINEL",
        GH_ORG_NAME="example-org",
        T3_PUBLIC_URL="https://t3.example",
    )
    session_env = fake.etc / "factory" / "session-env.sh"
    env_file = fake.etc / "environment"
    config_dir = fake.root / ".config" / "software-factory"
    key_file = config_dir / "factory_host_key"
    known_hosts = config_dir / "known_hosts"

    assert _mode(session_env) == 0o600
    assert _mode(config_dir) == 0o700
    assert _mode(key_file) == 0o600
    assert _mode(known_hosts) == 0o600
    assert key_file.read_text() == PRIVATE_KEY
    assert known_hosts.read_text() == pin

    shell_env = _session_env_vars(session_env, fake.root)
    assert shell_env["WORKSTATION_KIND"] == "modal-vm-sandbox"
    assert shell_env["WORKSTATION_ACCESS_FACTORY_HOST"] == "available"
    assert shell_env["WORKSTATION_ACCESS_GITHUB"] == "available"
    assert shell_env["FACTORY_GITHUB_TOKEN_URL"] == "https://api.example/api/device-access/github-token"
    assert shell_env["FACTORY_GITHUB_CAPABILITY"] == "SECRET_CAPABILITY_SENTINEL"
    assert shell_env["FACTORY_API_URL"] == "https://api.example"
    assert shell_env["FACTORY_API_TOKEN"] == "SECRET_API_TOKEN_SENTINEL"
    assert json.loads(shell_env["FACTORY_CREDENTIAL_SOURCES"]) == {"FACTORY_API_TOKEN": "dashboard"}
    assert shell_env["FACTORY_HOST_SSH_HOST"] == HOST
    assert shell_env["FACTORY_HOST_SSH_USER"] == "root"
    assert shell_env["FACTORY_HOST_SSH_PORT"] == str(PORT)
    assert shell_env["FACTORY_HOST_SSH_KEY"] == str(key_file)
    assert shell_env["FACTORY_HOST_KNOWN_HOSTS"] == pin
    assert "/opt/sf-worktree-bin" in shell_env["PATH"].split(":")
    assert "FACTORY_HOST_SSH_PRIVATE_KEY" not in shell_env
    for secret in ("SECRET_PRIVATE_KEY_BODY", "SECRET_STAGE_TOKEN_SENTINEL", "SECRET_MODAL_TOKENS_SENTINEL", "SECRET_BROAD_TOKEN_SENTINEL"):
        assert secret not in shlex.quote(str(shell_env))
        assert secret not in result.stdout and secret not in result.stderr
    assert "SOFTWARE_FACTORY_COMMIT" not in shell_env
    assert "GH_REPO" not in shell_env
    assert "GH_TOKEN" not in shell_env

    assert _mode(env_file) == 0o600
    environment = env_file.read_text()
    assert f"BASH_ENV={session_env}" in environment
    assert "PATH=\"" in environment and "/opt/sf-worktree-bin" in environment
    assert "WORKSTATION_KIND='modal-vm-sandbox'" in environment
    assert "FACTORY_GITHUB_CAPABILITY='SECRET_CAPABILITY_SENTINEL'" in environment
    assert "FACTORY_CREDENTIAL_SOURCES='{\"FACTORY_API_TOKEN\": \"dashboard\"}'" in environment
    assert "SECRET_PRIVATE_KEY_BODY" not in environment
    assert pin.strip() not in environment  # multiline values go only in the root-only shell file and pin file
    assert (fake.etc / "profile.d" / "zz-factory-session-env.sh").is_file()
    assert f". {shlex.quote(str(session_env))}" in (fake.root / ".bashrc").read_text()


def test_admin_session_env_keeps_strict_host_key_checking_on_the_delivered_pin(tmp_path, monkeypatch):
    pin = _pin(2)
    fake, _ = _startup(
        tmp_path,
        WORKSTATION_KIND="modal-vm-sandbox",
        FACTORY_HOST_SSH_HOST=HOST,
        FACTORY_HOST_SSH_USER="root",
        FACTORY_HOST_SSH_PORT=str(PORT),
        FACTORY_HOST_SSH_PRIVATE_KEY=PRIVATE_KEY,
        FACTORY_HOST_KNOWN_HOSTS=pin,
    )
    session_env = fake.etc / "factory" / "session-env.sh"
    shell_env = _session_env_vars(session_env, fake.root)
    from sandbox.host_key import _resolve
    from sandbox._infra_helpers import build_ssh_cmd

    monkeypatch.setattr("sandbox.host_key.ensure_known_hosts", _resolve.ensure_known_hosts)
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.setenv("HOME", str(fake.root))
    for name in ("FACTORY_HOST_SSH_HOST", "FACTORY_HOST_SSH_USER", "FACTORY_HOST_SSH_PORT", "FACTORY_HOST_SSH_KEY", "FACTORY_HOST_KNOWN_HOSTS"):
        monkeypatch.setenv(name, shell_env[name])
    from sandbox.infra_deploy import resolve_vps_ssh_config

    config = resolve_vps_ssh_config(dotenv={})
    assert config.host == HOST and config.port == PORT and config.key_path == fake.root / ".config" / "software-factory" / "factory_host_key"
    assert _mode(config.key_path) == 0o600
    command = build_ssh_cmd(config, "exit 0")
    assert "StrictHostKeyChecking=yes" in command
    assert "GlobalKnownHostsFile=/dev/null" in command
    known_option = next(item for item in command if item.startswith("UserKnownHostsFile="))
    known_path = Path(known_option.split("=", 1)[1].strip('"'))
    assert known_path == fake.root / ".config" / "software-factory" / "known_hosts"
    assert known_path.read_text() == pin
    assert str(config.key_path) in command


def test_non_admin_and_snapshot_restore_remove_stale_host_files_and_env(tmp_path):
    pin = _pin(3)
    fake, _ = _startup(
        tmp_path,
        WORKSTATION_KIND="modal-vm-sandbox",
        FACTORY_HOST_SSH_HOST=HOST,
        FACTORY_HOST_SSH_USER="root",
        FACTORY_HOST_SSH_PORT=str(PORT),
        FACTORY_HOST_SSH_PRIVATE_KEY=PRIVATE_KEY,
        FACTORY_HOST_KNOWN_HOSTS=pin,
        FACTORY_API_TOKEN="OLD_TOKEN_SENTINEL",
    )
    config_dir = fake.root / ".config" / "software-factory"
    assert (config_dir / "factory_host_key").exists() and (config_dir / "known_hosts").exists()
    environment = fake.etc / "environment"
    environment.write_text(environment.read_text() + "SOFTWARE_FACTORY_COMMIT=stale\nGH_REPO=example/stale\n")
    bashrc = fake.root / ".bashrc"
    bashrc.write_text(bashrc.read_text() + "export SOFTWARE_FACTORY_COMMIT=stale\nexport GH_REPO=example/stale\n")
    # Simulate a restored snapshot: old state is present before the new launch refreshes it.
    _run_startup(
        fake,
        WORKSTATION_KIND="modal-vm-sandbox",
        FACTORY_API_TOKEN="NEW_TOKEN_SENTINEL",
    )
    session_env = fake.etc / "factory" / "session-env.sh"
    shell_env = _session_env_vars(session_env, fake.root)
    assert not (config_dir / "factory_host_key").exists()
    assert not (config_dir / "known_hosts").exists()
    assert "FACTORY_HOST_SSH_HOST" not in shell_env and "FACTORY_HOST_SSH_KEY" not in shell_env
    assert "FACTORY_HOST_KNOWN_HOSTS" not in shell_env
    assert shell_env["FACTORY_API_TOKEN"] == "NEW_TOKEN_SENTINEL"
    assert "OLD_TOKEN_SENTINEL" not in session_env.read_text()
    assert "SOFTWARE_FACTORY_COMMIT" not in shell_env
    assert "GH_REPO" not in shell_env
    assert "SOFTWARE_FACTORY_COMMIT" not in environment.read_text()
    assert "GH_REPO" not in environment.read_text()
    assert "SECRET_PRIVATE_KEY_BODY" not in session_env.read_text()
    from sandbox.infra_deploy import resolve_vps_ssh_config

    with pytest.raises(ValueError, match="Missing VPS SSH host"):
        resolve_vps_ssh_config(dotenv={})
    # Interactive login shells source .bashrc after the appended export lines, so the stale exports are cleared there too.
    login = subprocess.run(
        [BASH, "--noprofile", "--norc", "-c", f". {shlex.quote(str(bashrc))}; env -0"],
        env={"HOME": str(fake.root), "PATH": "/usr/bin:/bin"},
        capture_output=True, text=True, check=True,
    )
    login_env = dict(line.split("=", 1) for line in login.stdout.split("\0") if "=" in line)
    assert "SOFTWARE_FACTORY_COMMIT" not in login_env and "GH_REPO" not in login_env


def test_snapshot_restore_replaces_old_admin_connection_and_pin(tmp_path):
    first_pin, second_pin = _pin(4), _pin(5)
    fake, _ = _startup(
        tmp_path,
        WORKSTATION_KIND="modal-vm-sandbox",
        FACTORY_HOST_SSH_HOST=HOST,
        FACTORY_HOST_SSH_PORT=str(PORT),
        FACTORY_HOST_SSH_PRIVATE_KEY=PRIVATE_KEY,
        FACTORY_HOST_KNOWN_HOSTS=first_pin,
        FACTORY_GITHUB_CAPABILITY="OLD_CAPABILITY_SENTINEL",
    )
    new_key = PRIVATE_KEY.replace("SECRET_PRIVATE_KEY_BODY_ONE", "SECRET_PRIVATE_KEY_BODY_NEW")
    _run_startup(
        fake,
        WORKSTATION_KIND="modal-vm-sandbox",
        FACTORY_HOST_SSH_HOST=HOST,
        FACTORY_HOST_SSH_PORT=str(PORT),
        FACTORY_HOST_SSH_PRIVATE_KEY=new_key,
        FACTORY_HOST_KNOWN_HOSTS=second_pin,
        FACTORY_GITHUB_CAPABILITY="NEW_CAPABILITY_SENTINEL",
    )
    session_env = fake.etc / "factory" / "session-env.sh"
    text = session_env.read_text()
    key_file = fake.root / ".config" / "software-factory" / "factory_host_key"
    known_hosts = fake.root / ".config" / "software-factory" / "known_hosts"
    assert key_file.read_text() == new_key
    assert known_hosts.read_text() == second_pin
    assert "OLD_CAPABILITY_SENTINEL" not in text and "NEW_CAPABILITY_SENTINEL" in text
    assert "SECRET_PRIVATE_KEY_BODY_ONE" not in key_file.read_text()
    assert _mode(session_env) == 0o600 and _mode(key_file) == 0o600 and _mode(known_hosts) == 0o600
