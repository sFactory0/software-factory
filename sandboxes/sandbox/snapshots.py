"""Modal Sandbox Snapshot Registry and Lifecycle Manager.

Persists and manages metadata for captured filesystem snapshots using a named
modal.Dict ('sandbox-snapshots') with a local JSON file fallback, and provides
the canonical capture_sandbox_snapshot lifecycle seam.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
import logging
from pathlib import Path
from typing import Any

import modal

from sandbox.config import DEFAULT_SNAPSHOT_TIMEOUT
from sandbox.provenance import normalize_factory_commit
from sandbox.snapshot_provenance import (
    _normalize_repository_name,
    _source_repository,
    _source_repository_owner,
    sandbox_creation_provenance,
    snapshot_repository,
    snapshot_repository_identity,
)
from sandbox._sandbox_startup import _sandbox_has_t3
from sandbox.launch_options import (
    SandboxLaunchConfiguration,
    SnapshotLaunchConfigError,
    parse_launch_configuration,
)

logger = logging.getLogger(__name__)

SNAPSHOT_DICT_NAME = "sandbox-snapshots"
LOCAL_REGISTRY_FILE = Path.home() / ".modal" / "sandbox-snapshots.json"


class SnapshotOwnerTerminationError(ValueError):
    """Refuses to terminate a sandbox owned by another Modal profile that the environment client cannot see."""


@dataclass(frozen=True)
class SnapshotResult:
    sandbox_id: str
    image_id: str
    ttl_days: int
    ttl_seconds: int
    terminated: bool
    name: str = ""
    is_vm: bool = False
    profile: str | None = None
    software_factory_commit: str | None = None
    software_factory_dirty: str | None = None
    rootfs_bytes: int | None = None

    def to_response(self) -> Any:
        from sandbox.core import SnapshotResponse

        return SnapshotResponse(
            sandbox_id=self.sandbox_id,
            image_id=self.image_id,
            ttl_days=self.ttl_days,
            ttl_seconds=self.ttl_seconds,
            terminated=self.terminated,
            rootfs_bytes=self.rootfs_bytes,
        )


def _get_local_registry_path() -> Path:
    """Returns local fallback JSON path and ensures parent directory exists."""
    LOCAL_REGISTRY_FILE.parent.mkdir(parents=True, exist_ok=True)
    return LOCAL_REGISTRY_FILE


def _load_local_registry() -> dict[str, dict[str, Any]]:
    """Loads snapshots from local JSON file fallback."""
    path = _get_local_registry_path()
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except Exception as exc:
        logger.warning("Failed to parse local snapshot registry: %s", exc)
    return {}


def _save_local_registry(data: dict[str, dict[str, Any]]) -> None:
    """Saves snapshots to local JSON file fallback."""
    path = _get_local_registry_path()
    try:
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    except Exception as exc:
        logger.warning("Failed to save local snapshot registry: %s", exc)


def _get_modal_dict(store_name: str = SNAPSHOT_DICT_NAME) -> modal.Dict | None:
    """Attempts to resolve the cloud modal.Dict; returns None on connection or auth failure."""
    try:
        return modal.Dict.from_name(store_name, create_if_missing=True)
    except Exception as exc:
        logger.debug("modal.Dict lookup failed (%s); falling back to local registry", exc)
        return None


def record_snapshot(
    image_id: str,
    sandbox_id: str,
    name: str = "",
    ttl_days: int = 30,
    is_vm: bool = False,
    profile: str | None = None,
    store_name: str = SNAPSHOT_DICT_NAME,
    software_factory_commit: str | None = None,
    software_factory_dirty: str | None = None,
    rootfs_bytes: int | None = None,
    source_sandbox_name: str | None = None,
    has_t3: bool | None = None,
    repository: str | None = None,
    repository_owner: str | None = None,
    launch_config: SandboxLaunchConfiguration | dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Records metadata for a captured snapshot in the registry."""
    parsed_config: SandboxLaunchConfiguration | None = None
    if launch_config is not None:
        parsed_config = parse_launch_configuration(launch_config)
        if parsed_config is None:
            raise SnapshotLaunchConfigError("Snapshot launch configuration must be complete before recording.")
    now_iso = datetime.now(timezone.utc).isoformat()
    record: dict[str, Any] = {
        "image_id": image_id,
        "sandbox_id": sandbox_id,
        "source_sandbox_name": source_sandbox_name,
        **({"repository": repository} if repository else {}),
        **({"repository_owner": repository_owner} if repository_owner else {}),
        "name": name.strip() if name else f"snapshot-{image_id[:10]}",
        "created_at": now_iso,
        "ttl_days": ttl_days,
        "ttl_seconds": ttl_days * 86400,
        "is_vm": is_vm,
        "profile": profile,
        "software_factory_commit": normalize_factory_commit(software_factory_commit),
        "software_factory_dirty": software_factory_dirty or "0",
        "rootfs_bytes": rootfs_bytes,
        "has_t3": has_t3,
        **({"launch_config": parsed_config.model_dump()} if parsed_config is not None else {}),
    }

    modal_dict = _get_modal_dict(store_name)
    if modal_dict is not None:
        try:
            modal_dict[image_id] = record
            return record
        except Exception as exc:
            logger.warning("Failed to write snapshot to modal.Dict: %s; saving locally", exc)

    local_data = _load_local_registry()
    local_data[image_id] = record
    _save_local_registry(local_data)
    return record


def list_snapshots(
    profile: str | None = None,
    store_name: str = SNAPSHOT_DICT_NAME,
) -> list[dict[str, Any]]:
    """Lists available snapshots sorted by creation date descending, optionally filtered by profile."""
    snapshots: list[dict[str, Any]] = []

    modal_dict = _get_modal_dict(store_name)
    if modal_dict is not None:
        try:
            for item in modal_dict.values():
                if isinstance(item, dict) and "image_id" in item:
                    snapshots.append(item)
        except Exception as exc:
            logger.warning("Failed reading snapshots from modal.Dict: %s", exc)

    if not snapshots:
        local_data = _load_local_registry()
        for item in local_data.values():
            if isinstance(item, dict) and "image_id" in item:
                snapshots.append(item)

    if profile and profile != "all":
        snapshots = [s for s in snapshots if s.get("profile") == profile or s.get("profile") is None]

    snapshots.sort(key=lambda s: s.get("created_at", ""), reverse=True)
    return snapshots


def get_snapshot(image_id: str, store_name: str = SNAPSHOT_DICT_NAME) -> dict[str, Any] | None:
    """Retrieves a single snapshot by image ID."""
    modal_dict = _get_modal_dict(store_name)
    if modal_dict is not None:
        try:
            val = modal_dict.get(image_id)
            if isinstance(val, dict):
                return val
        except Exception:
            pass

    local_data = _load_local_registry()
    return local_data.get(image_id)


def snapshot_has_t3(image_id: str) -> bool | None:
    """Returns recorded T3 presence, or None for legacy snapshots without the field."""
    record = get_snapshot(image_id)
    if not record or not isinstance(record.get("has_t3"), bool):
        return None
    return record["has_t3"]


def snapshot_summary_view(record: dict[str, Any]) -> dict[str, Any]:
    """Returns a dashboard-safe projection of a snapshot record with restorability and redacted VNC secret."""
    config = parse_launch_configuration(record.get("launch_config"))
    out = dict(record)
    out["software_factory_commit"] = normalize_factory_commit(record.get("software_factory_commit"))
    if config is None:
        out["launch_config"] = None
        out["restorable"] = False
        return out
    dumped = config.model_dump()
    pw = dumped.pop("xfce_password", None)
    dumped["xfce_password"] = None
    dumped["xfce_password_configured"] = bool(pw)
    out["launch_config"] = dumped
    out["restorable"] = True
    return out


def delete_snapshot(image_id: str, store_name: str = SNAPSHOT_DICT_NAME) -> bool:
    """Removes a snapshot record from registry; returns True if deleted."""
    deleted = False

    modal_dict = _get_modal_dict(store_name)
    if modal_dict is not None:
        try:
            if hasattr(modal_dict, "pop"):
                val = modal_dict.pop(image_id, None)
                if val is not None:
                    deleted = True
            elif image_id in modal_dict:
                del modal_dict[image_id]
                deleted = True
        except Exception as exc:
            logger.warning("Failed to delete snapshot %s from modal.Dict: %s", image_id, exc)

    local_data = _load_local_registry()
    if image_id in local_data:
        del local_data[image_id]
        _save_local_registry(local_data)
        deleted = True

    return deleted


def _measure_rootfs_used_bytes(sandbox: modal.Sandbox) -> int | None:
    """Measures apparent used bytes of `/` inside a live sandbox before snapshot capture.

    Returns exact used bytes via `df -B1 /` or `df -Pk /`, or None if unavailable.
    """
    try:
        proc = sandbox.exec(
            "sh",
            "-c",
            "df -B1 / 2>/dev/null | awk 'NR==2 {print $3}'",
        )
        if proc.wait() == 0:
            raw = (proc.stdout.read() or "").strip()
            if raw.isdigit():
                return int(raw)
        fallback = sandbox.exec(
            "sh",
            "-c",
            "df -Pk / 2>/dev/null | awk 'NR==2 {print $3}'",
        )
        if fallback.wait() == 0:
            raw_kb = (fallback.stdout.read() or "").strip()
            if raw_kb.isdigit():
                return int(raw_kb) * 1024
    except Exception:
        return None
    return None


def _require_sandbox_launch_config(
    sandbox_id: str,
    launch_config: SandboxLaunchConfiguration | dict[str, Any] | None = None,
) -> SandboxLaunchConfiguration:
    if launch_config is not None:
        parsed = parse_launch_configuration(launch_config)
    else:
        from sandbox.apps._store import get_default_store

        features = get_default_store().get_sandbox_features(sandbox_id)
        parsed = parse_launch_configuration(features.launch_config if features else None)
    if parsed is None:
        raise SnapshotLaunchConfigError(
            f"Snapshot capture is blocked for sandbox {sandbox_id}: no complete recorded launch configuration "
            "was found. Relaunch the sandbox to enable snapshot capture."
        )
    return parsed


def _environment_client_sees(sandbox_id: str) -> bool:
    """Whether the environment client, the default client termination used before discovery, sees the sandbox.

    Visibility decides ownership: a sandbox is visible to one workspace only. A configured profile name does not,
    because the active profile is often the environment's own workspace.
    """
    try:
        modal.Sandbox.from_id(sandbox_id).poll()
    except Exception:
        return False
    return True


def capture_sandbox_snapshot(
    sandbox_id: str,
    ttl_days: int = 30,
    terminate: bool = False,
    name: str = "",
    profile: str | None = None,
    client: modal.Client | None = None,
    timeout: int = DEFAULT_SNAPSHOT_TIMEOUT,
    store_name: str = SNAPSHOT_DICT_NAME,
    echo: bool = False,
    launch_config: SandboxLaunchConfiguration | dict[str, Any] | None = None,
    *,
    refuse_owner_termination: bool = False,
) -> SnapshotResult:
    """Flushes buffers, captures a filesystem snapshot, records it in the registry, and optionally terminates.

    The recorded profile is the Modal Profile whose own credentials served the capture, or None.

    With `refuse_owner_termination` (the CLI sets it), `terminate` is refused before any capture when discovery
    assigned the sandbox to another Modal Profile and the environment client cannot see it.
    """
    resolved_config = _require_sandbox_launch_config(sandbox_id, launch_config)
    if echo:
        print(f"🔄 Flushing filesystem buffers inside sandbox {sandbox_id}...")

    target_client = client
    target_profile = profile
    discovered_profile: str | None = None
    if target_client is None and target_profile:
        try:
            from sandbox.profiles import get_client_for_profile

            target_client = get_client_for_profile(target_profile)
        except Exception:
            target_client = None
    elif target_client is None:
        try:
            from sandbox.profiles import get_all_clients

            for prof_name, cli in get_all_clients().items():
                try:
                    sb_probe = modal.Sandbox.from_id(sandbox_id, client=cli)
                    sb_probe.poll()
                    target_client = cli
                    target_profile = prof_name
                    discovered_profile = prof_name
                    break
                except Exception:
                    pass
        except Exception:
            pass
    owner = discovered_profile  # the guard keys on this owner, not on the name kept below
    # Keep a name only when that profile's own credentials served the capture. The environment client serves an
    # unconfigured or credential-less name, whose label is for resolution only (ADR 0045 decision 3; ADR 0071).
    from sandbox.profiles import has_own_client

    if target_profile and not has_own_client(target_profile):
        target_profile = discovered_profile = None
    if owner is not None:
        # Only the CLI opts in. Dashboard and Factory Host termination reach is an operator decision.
        if refuse_owner_termination and terminate and not _environment_client_sees(sandbox_id):
            raise SnapshotOwnerTerminationError(
                f"Sandbox {sandbox_id} is owned by Modal profile '{owner}' and is not visible to the "
                "environment client. Nothing was captured and nothing was terminated: termination of a sandbox owned "
                "by another profile is reserved to the operator (ADR 0238). Snapshot it without termination, or ask "
                "the operator to terminate it."
            )
    if echo and discovered_profile is not None:
        print(f"🔎 Sandbox {sandbox_id} belongs to Modal profile '{discovered_profile}'; capturing through it.")

    sandbox = (
        modal.Sandbox.from_id(sandbox_id, client=target_client)
        if target_client
        else modal.Sandbox.from_id(sandbox_id)
    )
    source_sandbox_name = None
    try:
        from sandbox.lifecycle import resolve_instance_name

        source_sandbox_name = resolve_instance_name(sandbox)
    except Exception as exc:
        logger.warning("Failed to resolve source sandbox name for %s: %s", sandbox_id, exc)
    repository = _source_repository(sandbox) or _normalize_repository_name(resolved_config.repo)
    repository_owner = _source_repository_owner(sandbox)
    creation_commit, creation_dirty = sandbox_creation_provenance(sandbox)

    sync_proc = sandbox.exec("sync")
    sync_proc.wait()

    is_vm = resolved_config.vm
    if not is_vm:
        try:
            vm_proc = sandbox.exec("sh", "-c", "[ -S /var/run/docker.sock ] || [ -f /swapfile ]")
            if vm_proc.wait() == 0:
                is_vm = True
        except Exception:
            is_vm = False

    if is_vm and echo:
        print(
            "⚠️  Notice: VM Sandbox detected. Mounted volumes and Docker daemon storage "
            "(/var/lib/docker) are ephemeral and not persisted in root filesystem snapshots."
        )

    rootfs_bytes = _measure_rootfs_used_bytes(sandbox)
    has_t3 = _sandbox_has_t3(sandbox)

    ttl_seconds = ttl_days * 86400
    if echo:
        print(f"📸 Capturing filesystem snapshot (retention: {ttl_days} days, timeout: {timeout}s)...")
    snapshot_image = sandbox.snapshot_filesystem(timeout=timeout, ttl=ttl_seconds)
    image_id = snapshot_image.object_id

    record: dict[str, Any] | None = None
    try:
        record_kwargs: dict[str, Any] = {
            "image_id": image_id,
            "sandbox_id": sandbox_id,
            "source_sandbox_name": source_sandbox_name,
            "repository": repository,
            "repository_owner": repository_owner,
            "name": name,
            "ttl_days": ttl_days,
            "is_vm": is_vm,
            "profile": target_profile,
            "store_name": store_name,
            "has_t3": has_t3,
            "launch_config": resolved_config,
        }
        if rootfs_bytes is not None:
            record_kwargs["rootfs_bytes"] = rootfs_bytes
        if creation_commit is not None:
            record_kwargs["software_factory_commit"] = creation_commit
        if creation_dirty is not None:
            record_kwargs["software_factory_dirty"] = creation_dirty
        record = record_snapshot(**record_kwargs)
    except Exception as exc:
        logger.warning("Failed to record snapshot %s in registry: %s", image_id, exc)

    if echo:
        vm_flag = " --vm" if is_vm else ""
        print("\n" + "=" * 60)
        print("📸  Filesystem Snapshot Captured!")
        print(f"  • Sandbox ID:  {sandbox_id}")
        print(f"  • Image ID:    {image_id}")
        print(f"  • Retention:   {ttl_days} days ({ttl_seconds}s)")
        print(f"  • Resume:      modal-sandbox --from-snapshot {image_id} --name resumed-sandbox{vm_flag}")
        print("=" * 60 + "\n")

    if terminate:
        if echo:
            print(f"🧹 Terminating sandbox {sandbox_id}...")
        sandbox.terminate()
        from sandbox.github_app._modal import revoke_modal_access
        from sandbox.t3_connect import cleanup_managed_sandbox
        cleanup_managed_sandbox(sandbox_id)
        revoke_modal_access(sandbox_id)
        if echo:
            print(f"✅ Sandbox {sandbox_id} terminated.")
    elif echo:
        print(f"ℹ️  Sandbox {sandbox_id} remains running (non-destructive snapshot).")

    return SnapshotResult(
        sandbox_id=sandbox_id,
        image_id=image_id,
        ttl_days=ttl_days,
        ttl_seconds=ttl_seconds,
        terminated=terminate,
        name=record.get("name", name) if record else name,
        is_vm=is_vm,
        profile=target_profile,
        software_factory_commit=record.get("software_factory_commit") if record else None,
        software_factory_dirty=record.get("software_factory_dirty") if record else None,
        rootfs_bytes=rootfs_bytes,
    )
