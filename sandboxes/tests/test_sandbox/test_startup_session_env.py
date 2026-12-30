"""Launch environment persisted for SSH sessions, with root-only files and snapshot refresh (ADR 0190)."""

from __future__ import annotations

from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess

import pytest

from startup_session_support import (
    BASH, HOST, PORT, PRIVATE_KEY, clean_pam_env, interactive_bash_env, mode,
    pam_environment, pin, run_startup, session_env_vars, startup,
)

pytestmark = pytest.mark.slow_sandbox


def test_admin_launch_env_reaches_noninteractive_and_login_shells_with_private_files(tmp_path):
    pin_value = pin(1)
    fake, result = startup(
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
        FACTORY_HOST_KNOWN_HOSTS=pin_value,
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

    assert mode(session_env) == 0o600
    assert mode(config_dir) == 0o700
    assert mode(key_file) == 0o600
    assert mode(known_hosts) == 0o600
    assert key_file.read_text() == PRIVATE_KEY
    assert known_hosts.read_text() == pin_value

    shell_env = session_env_vars(session_env, fake.root)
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
    assert shell_env["FACTORY_HOST_KNOWN_HOSTS"] == pin_value
    assert "/opt/sf-worktree-bin" in shell_env["PATH"].split(":")
    assert "FACTORY_HOST_SSH_PRIVATE_KEY" not in shell_env
    for secret in ("SECRET_PRIVATE_KEY_BODY", "SECRET_STAGE_TOKEN_SENTINEL", "SECRET_MODAL_TOKENS_SENTINEL", "SECRET_BROAD_TOKEN_SENTINEL"):
        assert secret not in shlex.quote(str(shell_env))
        assert secret not in result.stdout and secret not in result.stderr
    assert "SOFTWARE_FACTORY_COMMIT" not in shell_env
    assert "GH_REPO" not in shell_env
    assert "GH_TOKEN" not in shell_env

    assert mode(env_file) == 0o600
    environment = env_file.read_text()
    assert f"BASH_ENV={session_env}" in environment
    assert "PATH=\"" in environment and "/opt/sf-worktree-bin" in environment
    assert "WORKSTATION_KIND='modal-vm-sandbox'" in environment
    assert "FACTORY_GITHUB_CAPABILITY='SECRET_CAPABILITY_SENTINEL'" in environment
    assert "FACTORY_CREDENTIAL_SOURCES='{\"FACTORY_API_TOKEN\": \"dashboard\"}'" in environment
    assert "SECRET_PRIVATE_KEY_BODY" not in environment
    assert pin_value.strip() not in environment
    assert (fake.etc / "profile.d" / "zz-factory-session-env.sh").is_file()
    assert (fake.root / ".bashrc").read_text().splitlines()[0] == f". {shlex.quote(str(session_env))}"


def test_admin_session_env_keeps_strict_host_key_checking_on_the_delivered_pin(tmp_path, monkeypatch):
    pin_value = pin(2)
    fake, _ = startup(
        tmp_path,
        WORKSTATION_KIND="modal-vm-sandbox",
        FACTORY_HOST_SSH_HOST=HOST,
        FACTORY_HOST_SSH_USER="root",
        FACTORY_HOST_SSH_PORT=str(PORT),
        FACTORY_HOST_SSH_PRIVATE_KEY=PRIVATE_KEY,
        FACTORY_HOST_KNOWN_HOSTS=pin_value,
    )
    session_env = fake.etc / "factory" / "session-env.sh"
    shell_env = session_env_vars(session_env, fake.root)
    from sandbox.host_key import _resolve
    from sandbox._infra_helpers import build_ssh_cmd

    monkeypatch.setattr("sandbox.host_key.ensure_known_hosts", _resolve.ensure_known_hosts)
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.setenv("HOME", str(fake.root))
    for name in ("FACTORY_HOST_SSH_HOST", "FACTORY_HOST_SSH_USER", "FACTORY_HOST_SSH_PORT", "FACTORY_HOST_SSH_KEY", "FACTORY_HOST_KNOWN_HOSTS"):
        monkeypatch.setenv(name, shell_env[name])
    from sandbox.infra_deploy import resolve_vps_ssh_config

    config = resolve_vps_ssh_config(dotenv={})
    assert config.host == HOST and config.port == PORT
    assert config.key_path == fake.root / ".config" / "software-factory" / "factory_host_key"
    assert mode(config.key_path) == 0o600
    command = build_ssh_cmd(config, "exit 0")
    assert "StrictHostKeyChecking=yes" in command
    assert "GlobalKnownHostsFile=/dev/null" in command
    known_option = next(item for item in command if item.startswith("UserKnownHostsFile="))
    known_path = Path(known_option.split("=", 1)[1].strip('"'))
    assert known_path == fake.root / ".config" / "software-factory" / "known_hosts"
    assert known_path.read_text() == pin_value
    assert str(config.key_path) in command


def test_clean_pam_environment_and_profile_source_work_without_bash_env(tmp_path, monkeypatch):
    pin_value = pin(6)
    fake, _ = startup(
        tmp_path,
        WORKSTATION_KIND="modal-vm-sandbox",
        WORKSTATION_ACCESS_FACTORY_HOST="available",
        WORKSTATION_ACCESS_GITHUB="available",
        FACTORY_API_TOKEN="SECRET_API_TOKEN_SENTINEL",
        FACTORY_HOST_SSH_HOST=HOST,
        FACTORY_HOST_SSH_USER="root",
        FACTORY_HOST_SSH_PORT=str(PORT),
        FACTORY_HOST_SSH_PRIVATE_KEY=PRIVATE_KEY,
        FACTORY_HOST_KNOWN_HOSTS=pin_value,
    )
    env_file = fake.etc / "environment"
    session_env = fake.etc / "factory" / "session-env.sh"
    key_file = fake.root / ".config" / "software-factory" / "factory_host_key"
    known_hosts = fake.root / ".config" / "software-factory" / "known_hosts"
    venv_bin = fake.root / "software-factory" / ".venv" / "bin"
    venv_bin.mkdir(parents=True)
    stub = venv_bin / "modal-sandbox"
    stub.write_text("#!/bin/sh\nprintf 'mock-modal-sandbox:%s\\n' \"$*\"\n")
    stub.chmod(0o755)
    check_stub = fake.bin_dir / "check-sf"
    check_stub.write_text("#!/bin/sh\necho mock-check-sf\n")
    check_stub.chmod(0o755)

    parsed = pam_environment(env_file)
    assert parsed["WORKSTATION_KIND"] == "modal-vm-sandbox"
    assert parsed["FACTORY_API_TOKEN"] == "SECRET_API_TOKEN_SENTINEL"
    assert parsed["FACTORY_HOST_SSH_HOST"] == HOST
    assert parsed["FACTORY_HOST_SSH_KEY"] == str(key_file)
    assert "FACTORY_HOST_SSH_PRIVATE_KEY" not in parsed
    assert "FACTORY_HOST_SSH_PRIVATE_KEY_B64" not in parsed
    assert "FACTORY_HOST_KNOWN_HOSTS" not in parsed
    assert "BASH_ENV" in parsed
    clean = clean_pam_env(fake)
    assert "FACTORY_HOST_KNOWN_HOSTS" not in clean
    neutral = tmp_path / "neutral"
    neutral.mkdir()

    modal = shutil.which("modal-sandbox", path=clean["PATH"])
    check_sf = shutil.which("check-sf", path=clean["PATH"])
    assert modal == "/opt/sf-worktree-bin/modal-sandbox"
    assert check_sf == str(check_stub)
    resolved = subprocess.run(
        ["/bin/sh", "-c", "command -v modal-sandbox; command -v check-sf"],
        cwd=neutral, env=clean, capture_output=True, text=True, check=True,
    )
    lines = resolved.stdout.splitlines()
    assert lines[0] == "/opt/sf-worktree-bin/modal-sandbox"
    assert lines[1] == str(check_stub)
    ran = subprocess.run(
        ["modal-sandbox", "probe"], cwd=neutral, env=clean,
        capture_output=True, text=True, check=True,
    )
    assert ran.stdout.strip() == "mock-modal-sandbox:probe"

    from sandbox.host_key import _resolve
    from sandbox._infra_helpers import build_ssh_cmd
    from sandbox.infra_deploy import resolve_vps_ssh_config

    monkeypatch.setattr("sandbox.host_key.ensure_known_hosts", _resolve.ensure_known_hosts)
    with _patched_environ(clean):
        config = resolve_vps_ssh_config(dotenv={})
        command = build_ssh_cmd(config, "exit 0")
    assert config.host == HOST and config.port == PORT
    assert config.key_path == key_file
    assert "StrictHostKeyChecking=yes" in command
    assert "GlobalKnownHostsFile=/dev/null" in command
    assert str(known_hosts) in " ".join(command)
    assert known_hosts.read_text() == pin_value
    assert "BASH_ENV" not in clean

    profile = fake.etc / "profile.d" / "zz-factory-session-env.sh"
    login = subprocess.run(
        ["/usr/bin/env", "-i", f"HOME={fake.root}", "PATH=/usr/bin:/bin", BASH, "--noprofile", "--norc",
         "-c", f". {shlex.quote(str(profile))}; env -0"],
        capture_output=True, text=True, check=True,
    )
    login_env = dict(item.split("=", 1) for item in login.stdout.split("\0") if "=" in item)
    assert login_env["WORKSTATION_KIND"] == "modal-vm-sandbox"
    assert login_env["FACTORY_API_TOKEN"] == "SECRET_API_TOKEN_SENTINEL"
    assert "/opt/sf-worktree-bin" in login_env["PATH"].split(":")
    assert "BASH_ENV" not in clean
    assert (fake.etc / "profile.d" / "zz-factory-session-env.sh").read_text().find(str(session_env)) >= 0


def test_non_admin_and_snapshot_restore_remove_stale_host_files_and_env(tmp_path):
    pin_value = pin(3)
    fake, _ = startup(
        tmp_path,
        WORKSTATION_KIND="modal-vm-sandbox",
        FACTORY_HOST_SSH_HOST=HOST,
        FACTORY_HOST_SSH_USER="root",
        FACTORY_HOST_SSH_PORT=str(PORT),
        FACTORY_HOST_SSH_PRIVATE_KEY=PRIVATE_KEY,
        FACTORY_HOST_KNOWN_HOSTS=pin_value,
        FACTORY_API_TOKEN="OLD_TOKEN_SENTINEL",
    )
    config_dir = fake.root / ".config" / "software-factory"
    environment = fake.etc / "environment"
    environment.write_text(environment.read_text() + "SOFTWARE_FACTORY_COMMIT=stale\nGH_REPO=example/stale\nSTAGING_AGE_PRIVATE_KEY='STALE_STAGING_SENTINEL'\n")
    bashrc = fake.root / ".bashrc"
    bashrc.write_text(bashrc.read_text() + "export SOFTWARE_FACTORY_COMMIT=stale\nexport GH_REPO=example/stale\n")
    run_startup(fake, WORKSTATION_KIND="modal-vm-sandbox", FACTORY_API_TOKEN="NEW_TOKEN_SENTINEL")
    assert not (config_dir / "factory_host_key").exists()
    assert not (config_dir / "known_hosts").exists()
    session_env = fake.etc / "factory" / "session-env.sh"
    shell_env = session_env_vars(session_env, fake.root, {"STAGING_AGE_PRIVATE_KEY": "STALE_STAGING_SENTINEL"})
    session_text = session_env.read_text()
    host_assignment = r"(?m)^\s*(?:export\s+)?(?:FACTORY_HOST_SSH_\w+|FACTORY_HOST_KNOWN_HOSTS)="
    assert not re.search(host_assignment, session_text)
    assert not re.search(host_assignment, environment.read_text())
    assert not any(key.startswith("FACTORY_HOST_SSH_") or key == "FACTORY_HOST_KNOWN_HOSTS" for key in pam_environment(environment))
    assert HOST not in session_text and HOST not in environment.read_text()
    assert "FACTORY_HOST_SSH_HOST" not in shell_env and "FACTORY_HOST_SSH_KEY" not in shell_env
    assert "FACTORY_HOST_KNOWN_HOSTS" not in shell_env
    assert "STAGING_AGE_PRIVATE_KEY" not in shell_env
    assert shell_env["FACTORY_API_TOKEN"] == "NEW_TOKEN_SENTINEL"
    assert "OLD_TOKEN_SENTINEL" not in session_text
    assert "SOFTWARE_FACTORY_COMMIT" not in shell_env
    assert "GH_REPO" not in shell_env
    assert "SOFTWARE_FACTORY_COMMIT" not in environment.read_text()
    assert "GH_REPO" not in environment.read_text()
    assert "STALE_STAGING_SENTINEL" not in session_text and "STALE_STAGING_SENTINEL" not in environment.read_text()
    assert "SECRET_PRIVATE_KEY_BODY" not in session_text
    login_env = interactive_bash_env(fake)
    assert "SOFTWARE_FACTORY_COMMIT" not in login_env and "GH_REPO" not in login_env
    from sandbox.infra_deploy import resolve_vps_ssh_config

    with pytest.raises(ValueError, match="Missing VPS SSH host"):
        resolve_vps_ssh_config(dotenv={})


def test_snapshot_restore_replaces_old_admin_connection_and_pin(tmp_path):
    first_pin, second_pin = pin(4), pin(5)
    fake, _ = startup(
        tmp_path,
        WORKSTATION_KIND="modal-vm-sandbox",
        FACTORY_HOST_SSH_HOST=HOST,
        FACTORY_HOST_SSH_PORT=str(PORT),
        FACTORY_HOST_SSH_PRIVATE_KEY=PRIVATE_KEY,
        FACTORY_HOST_KNOWN_HOSTS=first_pin,
        FACTORY_GITHUB_CAPABILITY="OLD_CAPABILITY_SENTINEL",
    )
    new_key = PRIVATE_KEY.replace("SECRET_PRIVATE_KEY_BODY_ONE", "SECRET_PRIVATE_KEY_BODY_NEW")
    run_startup(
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
    assert mode(session_env) == 0o600 and mode(key_file) == 0o600 and mode(known_hosts) == 0o600


@contextmanager
def _patched_environ(values: dict[str, str]):
    old = os.environ.copy()
    os.environ.clear()
    os.environ.update(values)
    try:
        yield
    finally:
        os.environ.clear()
        os.environ.update(old)
