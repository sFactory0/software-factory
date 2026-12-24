"""Modal Sandbox Lifecycle and Inspection Services.

Provides functions to discover, inspect, and terminate running sandboxes
across Modal Apps, environments, and multi-tenant workspace profiles.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import logging
import threading
import time
from typing import Any

import modal

from sandbox.profiles import get_active_profile_name, get_all_clients, get_client_for_profile, load_profiles_config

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


def resolve_instance_name(sb: modal.Sandbox) -> str | None:
    """Attempts to resolve the instance name configured inside the sandbox container."""
    tags = sb.get_tags() if hasattr(sb, "get_tags") else {}
    if "instance_name" in tags:
        return tags["instance_name"]
    if "name" in tags:
        return tags["name"]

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


def resolve_app_name(sb: modal.Sandbox, fallback: str | None = None) -> str | None:
    """Attempts to resolve the logical Modal App name or ID for a sandbox."""
    tags = sb.get_tags() if hasattr(sb, "get_tags") else {}
    if "app_name" in tags:
        return tags["app_name"]

    try:
        proc = sb.exec("printenv", "MODAL_APP_NAME")
        out = proc.stdout.read().strip()
        if out:
            return out
    except Exception:
        pass

    return fallback


def _inspect_sandbox(
    sb: modal.Sandbox,
    profile_name: str,
    target_app: str | None,
    all_apps: bool,
) -> dict[str, Any]:
    """Inspects one Modal sandbox handle for status, tags, lifespan, and connection info."""
    poll_code = sb.poll()
    is_running = poll_code is None
    tags = sb.get_tags() if hasattr(sb, "get_tags") else {}
    with _METADATA_CACHE_LOCK:
        cached = dict(_SANDBOX_METADATA_CACHE.get(sb.object_id, {}))
    created_at = (
        cached.get("created_at")
        or (tags.get("created_at") if isinstance(tags, dict) else None)
        or getattr(sb, "created_at", None)
        or getattr(sb, "_created_at", None)
    )
    if isinstance(created_at, (int, float)):
        from datetime import datetime, timezone
        created_at = datetime.fromtimestamp(created_at, timezone.utc).isoformat()

    raw_timeout = (
        cached.get("timeout_secs")
        or (tags.get("timeout_secs") if isinstance(tags, dict) else None)
        or getattr(sb, "timeout_secs", None)
        or getattr(sb, "_timeout_secs", None)
    )
    try:
        timeout_secs = int(raw_timeout) if raw_timeout is not None else None
    except (ValueError, TypeError):
        timeout_secs = None

    if is_running:
        name = resolve_instance_name(sb)
        ssh_command, t3_pair_url = resolve_sandbox_connection_info(sb)
        with _METADATA_CACHE_LOCK:
            cached_meta = _SANDBOX_METADATA_CACHE.get(sb.object_id, {})
            ssh_config = cached_meta.get("ssh_config")
            if not ssh_config and cached_meta.get("ssh_host") and cached_meta.get("ssh_port"):
                from sandbox.formatting import generate_ssh_config_snippet
                ssh_config = generate_ssh_config_snippet(
                    instance_name=name or sb.object_id,
                    ssh_host=cached_meta["ssh_host"],
                    ssh_port=cached_meta["ssh_port"],
                )
                cached_meta["ssh_config"] = ssh_config
    else:
        name = None
        ssh_command = None
        ssh_config = None
        t3_pair_url = None
        with _METADATA_CACHE_LOCK:
            _SANDBOX_METADATA_CACHE.pop(sb.object_id, None)

    app_id_fallback = getattr(sb, "app_id", getattr(sb, "_app_id", None))
    app_label = target_app
    if all_apps or not app_label:
        resolved = resolve_app_name(sb, fallback=app_id_fallback) if is_running else app_id_fallback
        app_label = resolved or target_app
    return {
        "id": sb.object_id,
        "name": name,
        "running": is_running,
        "exit_code": poll_code,
        "app_name": app_label,
        "profile": profile_name,
        "ssh_command": ssh_command,
        "ssh_config": ssh_config,
        "t3_pair_url": t3_pair_url,
        "created_at": created_at,
        "timeout_secs": timeout_secs,
        "software_factory_commit": tags.get("software_factory_commit") if isinstance(tags, dict) else None,
    }


def _query_profile_sandboxes(
    client: modal.Client,
    profile_name: str,
    app_name: str | None,
    all_apps: bool,
    lookup_failures: list[dict[str, str]] | None = None,
) -> list[dict[str, Any]]:
    """Queries sandboxes for a single profile client."""
    target_app = app_name
    if not all_apps and target_app is None:
        target_app = "software-factory"

    app_id = None
    if target_app and not all_apps:
        try:
            app = modal.App.lookup(target_app, client=client)
            app_id = app.app_id
        except Exception as exc:
            logger.debug("App '%s' not found for profile '%s': %s", target_app, profile_name, exc)
            if lookup_failures is not None:
                lookup_failures.append({"profile": profile_name, "app": target_app, "error": str(exc)})
            return []

    try:
        sb_generator = (
            modal.Sandbox.list(app_id=app_id, client=client)
            if app_id
            else modal.Sandbox.list(client=client)
        )
        raw_sandboxes = list(sb_generator)
    except Exception as exc:
        logger.warning(
            "Failed listing sandboxes under profile '%s': %s", profile_name, exc
        )
        return []

    if len(raw_sandboxes) <= 1:
        return [_inspect_sandbox(sb, profile_name, target_app, all_apps) for sb in raw_sandboxes]

    workers = min(6, len(raw_sandboxes))
    with ThreadPoolExecutor(max_workers=workers) as executor:
        return list(
            executor.map(
                lambda sb: _inspect_sandbox(sb, profile_name, target_app, all_apps),
                raw_sandboxes,
            )
        )


def get_sandboxes(
    app_name: str | None = "software-factory",
    all_apps: bool = False,
    profile: str | None = None,
    lookup_failures: list[dict[str, str]] | None = None,
) -> list[dict[str, Any]]:
    """Fetches and inspects active Modal sandboxes scoped or aggregated across profiles."""
    if profile == "all":
        all_clients = get_all_clients()
        if not all_clients:
            return []

        def _query_one(item: tuple[str, modal.Client]) -> list[dict[str, Any]]:
            prof_name, client = item
            try:
                return _query_profile_sandboxes(client, prof_name, app_name, all_apps, lookup_failures)
            except Exception as exc:
                logger.warning("Error aggregating sandboxes for profile '%s': %s", prof_name, exc)
                return []

        items = list(all_clients.items())
        if len(items) == 1:
            return _query_one(items[0])
        aggregated: list[dict[str, Any]] = []
        with ThreadPoolExecutor(max_workers=min(4, len(items))) as executor:
            for chunk in executor.map(_query_one, items):
                aggregated.extend(chunk)
        return aggregated

    target_profile = profile or get_active_profile_name()
    try:
        client = get_client_for_profile(target_profile)
        return _query_profile_sandboxes(client, target_profile or "default", app_name, all_apps, lookup_failures)
    except Exception as exc:
        logger.error("Failed to query sandboxes for profile '%s': %s", target_profile, exc)
        return []


def lookup_sandbox(
    sandbox_id: str,
    profile: str | None = None,
) -> tuple[modal.Sandbox | None, str | None, str | None]:
    """Resolves a Modal sandbox handle by ID across the specified or configured profiles."""
    if profile and profile != "all":
        try:
            client = get_client_for_profile(profile)
            sb = modal.Sandbox.from_id(sandbox_id, client=client)
            return sb, profile, None
        except Exception as exc:
            logger.error(
                "Failed to lookup sandbox %s with profile %s: %s",
                sandbox_id,
                profile,
                exc,
            )
            return None, profile, str(exc)

    active_profile = get_active_profile_name()
    if active_profile:
        try:
            client = get_client_for_profile(active_profile)
            sb = modal.Sandbox.from_id(sandbox_id, client=client)
            return sb, active_profile, None
        except Exception as exc:
            logger.debug(
                "Active profile %s lookup failed for %s: %s; trying other profiles",
                active_profile,
                sandbox_id,
                exc,
            )

    all_clients = get_all_clients()
    last_error: Exception | None = None
    for prof_name, client in all_clients.items():
        if prof_name == active_profile:
            continue
        try:
            sb = modal.Sandbox.from_id(sandbox_id, client=client)
            return sb, prof_name, None
        except Exception as exc:
            last_error = exc
            logger.debug(
                "Sandbox %s lookup failed under profile %s: %s",
                sandbox_id,
                prof_name,
                exc,
            )

    error_msg = str(last_error) if last_error else "Sandbox not found in any profile"
    return None, None, error_msg


def probe_sandbox_by_id(sandbox_id: str) -> dict[str, Any]:
    """Read-only per-ID probe: asks each configured profile, with only its own credentials, about one sandbox.

    Never uses Client.from_env(), lists sandboxes or terminates. An empty listing is never absence.
    """
    outcomes: list[dict[str, Any]] = []
    for name, creds in load_profiles_config().items():
        if not (creds.get("token_id") and creds.get("token_secret")):
            outcomes.append({"profile": name, "outcome": "inconclusive", "error": "no credentials"})
            continue
        try:
            client = modal.Client.from_credentials(creds["token_id"], creds["token_secret"])
            code = modal.Sandbox.from_id(sandbox_id, client=client).poll()
            outcomes.append({"profile": name, "outcome": "running" if code is None else "exited", "exit_code": code})
        except modal.exception.NotFoundError:
            outcomes.append({"profile": name, "outcome": "not_found"})
        except Exception as exc:
            outcomes.append({"profile": name, "outcome": "inconclusive", "error": str(exc)})
    if not outcomes:
        outcomes.append({"profile": None, "outcome": "inconclusive", "error": "no configured profiles"})
    hit = next((o for o in outcomes if o["outcome"] in ("running", "exited")), None)
    absent = all(o["outcome"] == "not_found" for o in outcomes)
    status = "found" if hit else "absent" if absent else "inconclusive"
    return {
        "id": sandbox_id,
        "status": status,
        "owner_profile": hit["profile"] if hit else None,
        "creator": "unresolved" if hit else None,
        "profiles": outcomes,
    }


def terminate_sandbox(sandbox_id: str, profile: str | None = None) -> dict[str, Any]:
    """Terminates a single sandbox by object ID, using the matching profile client."""
    sb, resolved_profile, error_msg = lookup_sandbox(sandbox_id, profile=profile)
    if sb is None:
        result: dict[str, Any] = {
            "id": sandbox_id,
            "status": "error",
            "error": error_msg or "Sandbox not found in any profile",
        }
        if resolved_profile:
            result["profile"] = resolved_profile
        return result

    try:
        sb.terminate(wait=True)
        clear_sandbox_metadata_cache(sandbox_id)
        from sandbox.t3_connect import cleanup_managed_sandbox
        cleanup_managed_sandbox(sandbox_id)
        return {
            "id": sandbox_id,
            "status": "terminated",
            "exit_code": sb.poll(),
            "profile": resolved_profile,
        }
    except Exception as exc:
        logger.error(
            "Failed to terminate sandbox %s with profile %s: %s",
            sandbox_id,
            resolved_profile,
            exc,
        )
        out: dict[str, Any] = {
            "id": sandbox_id,
            "status": "error",
            "error": str(exc),
        }
        if resolved_profile:
            out["profile"] = resolved_profile
        return out


def terminate_sandboxes(
    target_ids: list[str],
    dry_run: bool = False,
    profile: str | None = None,
) -> list[dict[str, Any]]:
    """Terminates multiple sandboxes by their object ID."""
    results = []
    for sb_id in target_ids:
        if dry_run:
            results.append({"id": sb_id, "status": "dry-run", "exit_code": None})
            continue

        results.append(terminate_sandbox(sb_id, profile=profile))
    return results
