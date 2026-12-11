"""Adding and removing one Trusted Device's SSH key on the Factory Host."""

from __future__ import annotations

import base64
import ipaddress
import re
import subprocess
import tempfile
from pathlib import Path

from ..host_config import _factory_host
from ..host_config import _validators as validators
from ..host_config._errors import Rejected, Unavailable

COMMENT_PREFIX = "software-factory-device:"
_KEY_TIMEOUT = 20


def _run(connection: _factory_host.Connection, command: str, *, timeout: int = _KEY_TIMEOUT) -> str:
    """Run one strict SSH command with the saved connection and its confirmed host keys."""
    from .._infra_helpers import VpsSshConfig, build_ssh_cmd

    with tempfile.TemporaryDirectory(prefix="factory-device-key-") as directory:
        key_path = Path(directory) / "id_ed25519"
        key_path.write_text(connection.private_key, encoding="utf-8")
        key_path.chmod(0o600)
        known_hosts = Path(directory) / "known_hosts"
        known_hosts.write_text(_factory_host.known_hosts_text(connection), encoding="utf-8")
        known_hosts.chmod(0o600)
        argv = build_ssh_cmd(
            VpsSshConfig(
                host=connection.host,
                user=connection.user,
                port=connection.port,
                key_path=key_path,
            ),
            command,
            known_hosts=known_hosts,
            extra_options=(
                "BatchMode=yes",
                "IdentitiesOnly=yes",
                "PasswordAuthentication=no",
                f"ConnectTimeout={timeout}",
            ),
        )
        try:
            result = subprocess.run(argv, capture_output=True, text=True, timeout=timeout + 10, check=False)
        except FileNotFoundError:
            raise Unavailable("The SSH client is not installed on the Factory Host.") from None
        except subprocess.TimeoutExpired:
            raise Unavailable(f"No SSH answer from {connection.host}:{connection.port} within {timeout}s.") from None
        except OSError as exc:
            raise Unavailable(f"Cannot run SSH: {type(exc).__name__}.") from None
    if result.returncode == 0:
        return result.stdout
    from ..host_key._resolve import explain_ssh_failure

    explanation = explain_ssh_failure(result.stderr or "", connection.host, connection.port)
    if explanation:
        raise Rejected(explanation)
    detail = next((line.strip() for line in (result.stderr or "").splitlines() if line.strip()), "")
    raise Rejected(f"SSH failed: {detail[:300] or 'the host refused the connection.'}")


def _marker(device_id: str) -> str:
    return f"{COMMENT_PREFIX}{device_id}"


def add_key(device_id: str, public_key: str) -> None:
    """Append the device's public key once, replacing any earlier key for the same device."""
    connection = _factory_host.load()
    if connection is None:
        raise Rejected("Save and verify the Factory Host connection before installing device access.")
    parts = validators.ssh_public_key(public_key).split()
    key = f"{parts[0]} {parts[1]}"
    marker = _marker(device_id)
    line = f"{key} {marker}\n"
    encoded = base64.b64encode(line.encode("utf-8")).decode("ascii")
    command = (
        "set -e; mkdir -p \"$HOME/.ssh\"; chmod 700 \"$HOME/.ssh\"; "
        "touch \"$HOME/.ssh/authorized_keys\"; chmod 600 \"$HOME/.ssh/authorized_keys\"; "
        "tmp=\"$(mktemp)\"; (grep -vF -- "
        f"'{marker}' \"$HOME/.ssh/authorized_keys\" > \"$tmp\" || true); "
        f"printf '\\n' >> \"$tmp\"; printf %s '{encoded}' | base64 -d >> \"$tmp\"; "
        "mv \"$tmp\" \"$HOME/.ssh/authorized_keys\""
    )
    _run(connection, command)


def route_interface(address: str) -> str | None:
    """The interface the Factory Host's kernel uses to reach one IPv4 address, or None when it has no route."""
    connection = _factory_host.load()
    if connection is None:
        raise Rejected("Save and verify the Factory Host connection before reaching a device over Tailscale.")
    target = str(ipaddress.IPv4Address(address))
    output = _run(connection, f"ip -o route get {target} 2>/dev/null || true")
    return parse_route_interface(output)


def parse_route_interface(output: str) -> str | None:
    """Read the `dev` field of `ip -o route get` output, such as `100.64.0.9 dev tailscale0 table 52 src ...`."""
    match = re.search(r"\bdev (\S+)", output)
    return match.group(1) if match else None


def remove_key(device_id: str) -> None:
    """Remove every authorized key carrying this device's marker; a missing file is already clean."""
    connection = _factory_host.load()
    if connection is None:
        raise Rejected("The Factory Host connection is not saved, so its authorized keys cannot be cleaned up.")
    marker = _marker(device_id)
    command = (
        "if [ -f \"$HOME/.ssh/authorized_keys\" ]; then "
        "tmp=\"$(mktemp)\"; (grep -vF -- "
        f"'{marker}' \"$HOME/.ssh/authorized_keys\" > \"$tmp\" || true); "
        "mv \"$tmp\" \"$HOME/.ssh/authorized_keys\"; chmod 600 \"$HOME/.ssh/authorized_keys\"; fi"
    )
    _run(connection, command)
