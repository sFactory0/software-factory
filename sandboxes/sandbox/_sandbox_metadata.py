"""Sandbox connection and identity metadata: the in-process cache and the resolvers that fill it.

``sandbox.lifecycle`` re-exports these names, so existing callers keep importing them from there.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from typing import Any

import modal

logger = logging.getLogger(__name__)

_T3_PAIRING_RETRY_COOLDOWN_SECS = 30.0
_METADATA_CACHE_LOCK = threading.Lock()
_SANDBOX_METADATA_CACHE: dict[str, dict[str, Any]] = {}


def record_sandbox_connection_info(
    sandbox_id: str,
    ssh_command: str | None = None,
    ssh_config: str | None = None,
    t3_pair_url: str | None = None,
    has_t3: bool = False,
    created_at: str | None = None,
    timeout_secs: int | None = None,
) -> None:
    """Pre-populates or updates connection metadata in cache for a sandbox."""
    with _METADATA_CACHE_LOCK:
        _SANDBOX_METADATA_CACHE[sandbox_id] = {
            "ssh_command": ssh_command or f"modal shell {sandbox_id}",
            "ssh_config": ssh_config,
            "t3_pair_url": t3_pair_url,
            "has_t3": has_t3,
            "t3_checked_at": time.monotonic(),
            "created_at": created_at,
            "timeout_secs": timeout_secs,
        }


def update_sandbox_t3_pair_url(sandbox_id: str, t3_pair_url: str | None) -> None:
    """Updates cached t3_pair_url for a sandbox while preserving existing SSH/lifespan metadata."""
    if not t3_pair_url:
        return
    with _METADATA_CACHE_LOCK:
        cached = _SANDBOX_METADATA_CACHE.get(sandbox_id)
        if cached is not None:
            cached["t3_pair_url"] = t3_pair_url
            cached["has_t3"] = True
            cached["t3_checked_at"] = time.monotonic()
            return
        _SANDBOX_METADATA_CACHE[sandbox_id] = {
            "t3_pair_url": t3_pair_url,
            "has_t3": True,
            "t3_checked_at": time.monotonic(),
        }


def clear_sandbox_metadata_cache(sandbox_id: str | None = None) -> None:
    """Clears cached connection metadata and cost entries for a sandbox or entirely."""
    from sandbox.costs import clear_sandbox_cost_cache

    with _METADATA_CACHE_LOCK:
        if sandbox_id:
            _SANDBOX_METADATA_CACHE.pop(sandbox_id, None)
        else:
            _SANDBOX_METADATA_CACHE.clear()
    clear_sandbox_cost_cache(sandbox_id)


def resolve_sandbox_connection_info(sb: modal.Sandbox) -> tuple[str | None, str | None]:
    """Resolves ssh_command and t3_pair_url for an active sandbox container with in-memory caching."""
    with _METADATA_CACHE_LOCK:
        cached = dict(_SANDBOX_METADATA_CACHE.get(sb.object_id) or {})
    if cached:
        t3_pair = cached.get("t3_pair_url")
        if t3_pair and "#token=" in t3_pair:
            return cached.get("ssh_command"), t3_pair
        if cached.get("ssh_command") and not cached.get("has_t3"):
            return cached.get("ssh_command"), None
        if (
            cached.get("ssh_command")
            and cached.get("has_t3")
            and (time.monotonic() - float(cached.get("t3_checked_at", 0.0))) < _T3_PAIRING_RETRY_COOLDOWN_SECS
        ):
            return cached.get("ssh_command"), t3_pair

    ssh_command = None
    ssh_host = None
    ssh_port = None
    t3_pair_url = None
    has_t3 = False

    try:
        tunnels = sb.tunnels(timeout=2) if hasattr(sb, "tunnels") else {}
        if tunnels and 22 in tunnels:
            tcp_sock = getattr(tunnels[22], "tcp_socket", None)
            if tcp_sock:
                ssh_host, ssh_port = tcp_sock
                ssh_command = (
                    f"ssh -i ~/.ssh/modal-sandbox -o StrictHostKeyChecking=no -p {ssh_port} root@{ssh_host}"
                )

        if tunnels and 3775 in tunnels:
            has_t3 = True
            t3_tunnel_url = getattr(tunnels[3775], "url", None)
            if t3_tunnel_url:
                # The running server's public URL, not a Pairing URL: never mint access here.
                t3_pair_url = t3_tunnel_url.rstrip("/")
    except Exception as exc:
        logger.debug("Failed resolving tunnels for %s: %s", sb.object_id, exc)

    if not ssh_command:
        ssh_command = f"modal shell {sb.object_id}"

    with _METADATA_CACHE_LOCK:
        _SANDBOX_METADATA_CACHE[sb.object_id] = {
            "ssh_command": ssh_command,
            "ssh_host": ssh_host,
            "ssh_port": ssh_port,
            "t3_pair_url": t3_pair_url,
            "has_t3": has_t3,
            "t3_checked_at": time.monotonic(),
        }
    return ssh_command, t3_pair_url


def _tags_for(sb: modal.Sandbox, tags: dict | None) -> dict:
    """The sandbox's tag dict, reading Modal once only when the caller did not pass one."""
    if tags is None:
        tags = sb.get_tags() if hasattr(sb, "get_tags") else {}
    return tags if isinstance(tags, dict) else {}


def resolve_instance_name(sb: modal.Sandbox, allow_exec: bool = True, tags: dict | None = None) -> str | None:
    """Attempts to resolve the instance name configured inside the sandbox container.

    The tags are read for any sandbox unless the caller already fetched them. The exec probes run only when
    allow_exec is true, because a finished sandbox cannot exec.
    """
    tags = _tags_for(sb, tags)
    if "instance_name" in tags:
        return tags["instance_name"]
    if "name" in tags:
        return tags["name"]
    if not allow_exec:
        return None

    try:
        proc = sb.exec("cat", "/tmp/agy-remote-control.log")
        out = proc.stdout.read()
        for line in out.splitlines():
            if "Instance name set to" in line and '"' in line:
                return line.split('"')[1]
    except Exception:
        pass

    try:
        proc = sb.exec("cat", "/root/.gemini/config/config.json")
        data = json.loads(proc.stdout.read())
        cfg_name = data.get("userSettings", {}).get("cliRemoteControlHostname")
        if cfg_name:
            return cfg_name
    except Exception:
        pass

    try:
        proc = sb.exec("printenv")
        out = proc.stdout.read()
        env_dict = {}
        for line in out.splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                env_dict[k] = v
        if "SANDBOX_NAME" in env_dict:
            return env_dict["SANDBOX_NAME"]
        if "APP_NAME" in env_dict:
            return env_dict["APP_NAME"]
    except Exception:
        pass

    return None


def resolve_app_name(
    sb: modal.Sandbox,
    fallback: str | None = None,
    allow_exec: bool = True,
    tags: dict | None = None,
) -> str | None:
    """Attempts to resolve the logical Modal App name or ID for a sandbox.

    The tag is read for any sandbox unless the caller already fetched it. The printenv exec runs only when
    allow_exec is true, because a finished sandbox cannot exec.
    """
    tags = _tags_for(sb, tags)
    if "app_name" in tags:
        return tags["app_name"]

    if not allow_exec:
        return fallback

    try:
        proc = sb.exec("printenv", "MODAL_APP_NAME")
        out = proc.stdout.read().strip()
        if out:
            return out
    except Exception:
        pass

    return fallback
