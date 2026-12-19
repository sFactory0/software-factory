"""Pinned Factory Host key carried in Deployment Backend snapshots."""

from __future__ import annotations

import os
from pathlib import Path

from sandbox import host_ssh

from ._errors import HostKeyNotPinned
from ._known_hosts import host_pattern, lines_for, read_local, write_local

FACTORY_HOST_KNOWN_HOSTS = "FACTORY_HOST_KNOWN_HOSTS"


def pin_for_snapshot(config) -> str:
    """Read a confirmed pin from the local copy or the Factory Config Store for one target."""
    from ._resolve import ensure_known_hosts

    path = ensure_known_hosts(config)
    text = read_local(path) or ""
    host, port = config.host, int(config.port)
    selected = [f"{host_pattern(host, port)} {kind} {key}" for kind, key in lines_for(text, host, port)]
    return validate_snapshot_pin("\n".join(selected), host, port)


def validate_snapshot_pin(text: str | None, host: str, port: int) -> str:
    """Return the pin text when it names the configured target, otherwise fail before SSH starts."""
    if text and lines_for(text, host, port):
        return text if text.endswith("\n") else text + "\n"
    raise HostKeyNotPinned(host, port, [])


def write_job_known_hosts(values: dict[str, str], path: Path) -> Path:
    """Materialize this snapshot's pin for one job with private directory and file permissions."""
    host = host_ssh.read(values, host_ssh.HOST).strip()
    raw_port = host_ssh.read(values, host_ssh.PORT).strip()
    port = int(raw_port) if raw_port else 22
    if not host:
        raise ValueError("Cannot verify the Factory Host pin: FACTORY_HOST_SSH_HOST is missing.")
    text = validate_snapshot_pin(values.get(FACTORY_HOST_KNOWN_HOSTS), host, port)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    path.parent.chmod(0o700)
    result = write_local(text, path)
    os.chmod(result, 0o600)
    return result
