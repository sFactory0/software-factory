"""Fake-root helpers for the startup SSH session-environment tests."""

from __future__ import annotations

import base64
import os
from pathlib import Path
import shlex
import stat
import struct
import subprocess

from startup_support import inlined_startup, prepare_startup_fake_root, render_startup

BASH = "/bin/bash"
HOST = "factory.example"
PORT = 2222
PRIVATE_KEY = (
    "-----BEGIN OPENSSH PRIVATE KEY-----\n"
    "SECRET_PRIVATE_KEY_BODY_ONE\n"
    "SECRET_PRIVATE_KEY_BODY_TWO\n"
    "-----END OPENSSH PRIVATE KEY-----\n"
)


def key_blob(seed: int = 1) -> str:
    name = b"ssh-ed25519"
    body = bytes([seed]) * 32
    return base64.b64encode(struct.pack(">I", len(name)) + name + struct.pack(">I", len(body)) + body).decode("ascii")


def pin(seed: int = 1) -> str:
    return f"[{HOST}]:{PORT} ssh-ed25519 {key_blob(seed)}\n"


def base_env(fake, **extra: str) -> dict[str, str]:
    return {
        "HOME": str(fake.root),
        "PATH": f"{fake.bin_dir}:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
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


def run_startup(fake, **extra: str) -> subprocess.CompletedProcess[str]:
    script = render_startup(fake, startup_sh=inlined_startup())
    result = subprocess.run([BASH, str(script)], env=base_env(fake, **extra), capture_output=True, text=True)
    assert result.returncode == 0, f"{result.stderr}\n{result.stdout}"
    return result


def startup(tmp_path: Path, *, workspace: str = "software-factory", **extra: str) -> tuple:
    fake = prepare_startup_fake_root(tmp_path)
    (fake.etc / "profile.d").mkdir(exist_ok=True)
    repo = fake.root / workspace
    (repo / ".git").mkdir(parents=True)
    if workspace != "software-factory":
        (fake.root / ".workspace-target-dir").write_text(str(repo))
    return fake, run_startup(fake, **extra)


def decode_env(output: str) -> dict[str, str]:
    return dict(line.split("=", 1) for line in output.split("\0") if "=" in line)


def session_env_vars(session_env: Path, home: Path, extra_env: dict[str, str] | None = None) -> dict[str, str]:
    """The environment a noninteractive SSH bash command sees through BASH_ENV."""
    env = {"HOME": str(home), "PATH": "/usr/bin:/bin", "BASH_ENV": str(session_env), **(extra_env or {})}
    result = subprocess.run([BASH, "-c", "env -0"], env=env, capture_output=True, text=True, check=True)
    return decode_env(result.stdout)


def pam_environment(environment_file: Path) -> dict[str, str]:
    """Parse /etc/environment as pam_env does: exported KEY=value lines, optional matching quotes."""
    values: dict[str, str] = {}
    for raw in environment_file.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[key] = value
    return values


def clean_pam_env(fake) -> dict[str, str]:
    """The PAM environment without BASH_ENV, as a non-bash process receives it."""
    env = pam_environment(fake.etc / "environment")
    env.pop("BASH_ENV", None)
    env["HOME"] = str(fake.root)
    return env


def pam_bash_env(fake) -> dict[str, str]:
    """The environment of a noninteractive SSH bash command: PAM /etc/environment + BASH_ENV."""
    env = pam_environment(fake.etc / "environment")
    env["HOME"] = str(fake.root)
    result = subprocess.run([BASH, "-c", "env -0"], env=env, capture_output=True, text=True, check=True)
    return decode_env(result.stdout)


def interactive_bash_env(fake) -> dict[str, str]:
    """The environment of an interactive bash shell: PAM /etc/environment + ~/.bashrc."""
    env = pam_environment(fake.etc / "environment")
    env.pop("BASH_ENV", None)
    env["HOME"] = str(fake.root)
    bashrc = fake.root / ".bashrc"
    result = subprocess.run(
        [BASH, "--noprofile", "--norc", "-c", f". {shlex.quote(str(bashrc))}; env -0"],
        env=env, capture_output=True, text=True, check=True,
    )
    return decode_env(result.stdout)


def mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)
