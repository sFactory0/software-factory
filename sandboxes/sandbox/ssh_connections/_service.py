"""Factory Backend service for per-sandbox password-based SSH Connections."""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import urlparse

from fastapi import HTTPException, status
from pydantic import BaseModel

from sandbox.lifecycle import lookup_sandbox

from ._paths import SSH_TUNNEL_PORT, USERNAME_RE
from ._runtime import SSH_CONNECTIONS_RUNTIME

_NON_MODAL_REASON = (
    "SSH Connections require a Modal sandbox with an inbound port 22 tunnel; "
    "Docker Cloud and OpenShell expose no such tunnel."
)


class SshConnectionEntry(BaseModel):
    """One re-copyable password credential and its ssh client command."""

    username: str
    host: str
    port: int
    password: str
    created_at: str | None = None
    command: str


class SshConnectionsResponse(BaseModel):
    """Response payload for `GET /api/sandboxes/{sandbox_id}/ssh-connections`."""

    sandbox_id: str
    available: bool
    reason: str | None = None
    connections: list[SshConnectionEntry]


class DeleteSshConnectionResponse(BaseModel):
    """Response payload for `DELETE /api/sandboxes/{sandbox_id}/ssh-connections`."""

    deleted: bool
    username: str


def exec_json(sb: Any, *args: str, timeout: int = 20) -> Any:
    """Executes a sandbox command and parses stdout JSON; exception text never carries sandbox output."""
    proc = sb.exec(*args, timeout=timeout)
    rc = proc.wait()
    stdout = (proc.stdout.read() or "").strip() if getattr(proc, "stdout", None) else ""
    if rc != 0:
        raise RuntimeError(f"In-sandbox SSH connection command exited with status {rc}")
    return json.loads(stdout) if stdout else None


def resolve_ssh_tunnel(sb: Any) -> tuple[str | None, int | None, str | None]:
    """Resolves the Modal TCP tunnel on port 22 into (host, port, reason)."""
    if not hasattr(sb, "tunnels"):
        return None, None, "Inbound SSH tunnel (port 22) is unavailable for this sandbox."
    try:
        tunnels = sb.tunnels(timeout=2) or {}
    except Exception:
        return None, None, "Inbound SSH tunnel (port 22) could not be resolved for this sandbox."
    tunnel = tunnels.get(SSH_TUNNEL_PORT)
    if tunnel is None:
        return None, None, "Inbound SSH tunnel (port 22) is unavailable for this sandbox."

    tcp_socket = getattr(tunnel, "tcp_socket", None)
    if isinstance(tcp_socket, (tuple, list)) and len(tcp_socket) == 2:
        host, port = tcp_socket
        try:
            parsed_port = int(port)
        except (TypeError, ValueError):
            parsed_port = None
        if host and parsed_port and 0 < parsed_port < 65536:
            return str(host), parsed_port, None

    raw_url = getattr(tunnel, "url", None)
    if isinstance(raw_url, str) and raw_url.strip():
        candidate = raw_url.strip()
        parsed = urlparse(candidate if "://" in candidate else f"tcp://{candidate}")
        if parsed.hostname and parsed.port:
            return parsed.hostname, parsed.port, None
    return None, None, "Inbound SSH tunnel (port 22) did not expose a valid host and port."


def _non_modal_reason(sandbox_id: str) -> str | None:
    """Returns a reason when a sandbox ID belongs to Docker Cloud or OpenShell."""
    from sandbox.apps._store import get_default_store
    from sandbox.sandbox_backend import sandbox_backend

    return None if sandbox_backend(get_default_store(), sandbox_id) == "modal" else _NON_MODAL_REASON


def _entry(item: dict[str, Any], host: str, port: int) -> SshConnectionEntry | None:
    username = item.get("username")
    password = item.get("password")
    if not isinstance(username, str) or not USERNAME_RE.fullmatch(username) or not isinstance(password, str):
        return None
    created_at = item.get("created_at")
    return SshConnectionEntry(
        username=username,
        host=host,
        port=port,
        password=password,
        created_at=created_at if isinstance(created_at, str) else None,
        command=f"ssh {username}@{host} -p {port}",
    )


def _runtime(sb: Any, action: str, *args: str) -> Any:
    try:
        return exec_json(sb, "python3", "-c", SSH_CONNECTIONS_RUNTIME, action, *args, timeout=20)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Failed managing SSH connections inside sandbox: {type(exc).__name__}",
        ) from exc


def list_ssh_connections(sandbox_id: str, profile: str | None = None) -> SshConnectionsResponse:
    """Reads active SSH Connections from the running sandbox's root-only connection store."""
    reason = _non_modal_reason(sandbox_id)
    if reason:
        return SshConnectionsResponse(sandbox_id=sandbox_id, available=False, reason=reason, connections=[])
    sb, _, error_msg = lookup_sandbox(sandbox_id, profile=profile)
    if sb is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=error_msg or f"Sandbox '{sandbox_id}' not found.",
        )
    if sb.poll() is not None:
        return SshConnectionsResponse(
            sandbox_id=sandbox_id, available=False, reason="Sandbox is not running.", connections=[],
        )
    host, port, tunnel_reason = resolve_ssh_tunnel(sb)
    if host is None or port is None:
        return SshConnectionsResponse(sandbox_id=sandbox_id, available=False, reason=tunnel_reason, connections=[])

    result = _runtime(sb, "list")
    items = result.get("connections", []) if isinstance(result, dict) else []
    entries = [_entry(item, host, port) for item in items if isinstance(item, dict)]
    return SshConnectionsResponse(
        sandbox_id=sandbox_id,
        available=True,
        connections=[entry for entry in entries if entry is not None],
    )


def create_ssh_connection(sandbox_id: str, profile: str | None = None) -> SshConnectionEntry:
    """Generates one UID-0 alias user and password inside a running Modal sandbox."""
    reason = _non_modal_reason(sandbox_id)
    if reason:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=reason)
    sb, _, error_msg = lookup_sandbox(sandbox_id, profile=profile)
    if sb is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=error_msg or f"Sandbox '{sandbox_id}' not found.",
        )
    if sb.poll() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot generate an SSH connection for a stopped sandbox.",
        )
    host, port, tunnel_reason = resolve_ssh_tunnel(sb)
    if host is None or port is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=tunnel_reason)

    result = _runtime(sb, "create")
    entry = _entry(result, host, port) if isinstance(result, dict) else None
    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="In-sandbox runtime did not return a valid SSH connection.",
        )
    return entry


def delete_ssh_connection(
    sandbox_id: str, username: str, profile: str | None = None,
) -> DeleteSshConnectionResponse:
    """Deletes one alias user, kills only its exact sshd sessions, and removes the last drop-in."""
    reason = _non_modal_reason(sandbox_id)
    if reason:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=reason)
    if not USERNAME_RE.fullmatch(username):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid SSH connection username; expected sf-<8 hex characters>.",
        )
    sb, _, error_msg = lookup_sandbox(sandbox_id, profile=profile)
    if sb is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=error_msg or f"Sandbox '{sandbox_id}' not found.",
        )
    if sb.poll() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot delete an SSH connection from a stopped sandbox.",
        )

    result = _runtime(sb, "delete", username)
    if isinstance(result, dict) and result.get("error") == "not_found":
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"SSH connection '{username}' does not exist on this sandbox.",
        )
    if isinstance(result, dict) and result.get("error") == "reload_failed":
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="OpenSSH reload failed; SSH connection deletion was rolled back.",
        )
    if not isinstance(result, dict) or result.get("ok") is not True:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="In-sandbox runtime did not confirm SSH connection deletion.",
        )
    return DeleteSshConnectionResponse(deleted=True, username=username)
