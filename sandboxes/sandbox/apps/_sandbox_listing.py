"""Adds Sandbox Features and workspace counts to the sandbox listing the Builder filters (ADR 0121)."""

from __future__ import annotations

from collections import Counter
from typing import Any

from sandbox.provenance import normalize_factory_commit

from ._coordination import _stale
from ._hosting import SANDBOX_BOOT_STALE_SECS
from ._models import utc_now_iso
from ._store import FactoryStateStore


def _factory_commit(record: Any, sandbox: dict[str, Any] | None = None) -> str | None:
    return normalize_factory_commit(getattr(record, "software_factory_commit", None) if record else None) or (
        normalize_factory_commit((sandbox or {}).get("software_factory_commit"))
    )


def enrich_sandbox_listing(
    store: FactoryStateStore,
    sandboxes: list[dict[str, Any]],
    *,
    profile: str | None = None,
) -> list[dict[str, Any]]:
    """Returns the listing with `features` and `workspace_count` on every sandbox, plus sandboxes still booting.

    A booting sandbox has no Modal handle yet, so it is appended as a synthetic entry flagged `booting`.
    """
    records = {record.sandbox_id: record for record in store.list_sandbox_features()}
    hosted: Counter[str] = Counter()
    for app in store.list_apps():
        hosted.update({app.sandbox_id, app.requested_sandbox_id} - {None})

    listed = [
        {
            **sandbox,
            "backend": sandbox.get("backend", "modal"),
            "features": records[sandbox["id"]].model_dump() if sandbox["id"] in records else None,
            "software_factory_commit": _factory_commit(records.get(sandbox["id"]), sandbox),
            "workspace_count": hosted[sandbox["id"]],
        }
        for sandbox in sandboxes
    ]
    now = utc_now_iso()
    for record in records.values():
        # Docker deletes the sandbox at its deadline, so an expired record is no longer running.
        if record.backend == "docker" and record.expires_at and record.expires_at <= now:
            continue
        if record.backend in {"openshell", "docker"} and record.status != "booting":
            listed.append({
                "id": record.sandbox_id,
                "name": record.sandbox_name or (
                    "Docker sandbox" if record.backend == "docker" else "OpenShell sandbox"
                ),
                "running": True, "exit_code": None, "app_name": record.app_name, "profile": None,
                "backend": record.backend, "device_id": record.device_id, "device_name": record.device_name,
                "t3_url": record.t3_url, "t3_pair_url": record.t3_pair_url, "expires_at": record.expires_at,
                "created_at": record.created_at, "features": record.model_dump(),
                "software_factory_commit": _factory_commit(record),
                "workspace_count": hosted[record.sandbox_id],
            })
            continue
        if record.status != "booting" or _stale(record.updated_at, SANDBOX_BOOT_STALE_SECS):
            continue
        if profile and profile != "all" and record.profile != profile:
            continue
        listed.append({
            "id": record.sandbox_id, "name": record.sandbox_name or "Booting sandbox", "running": False,
            "booting": True, "exit_code": None, "app_name": record.app_name, "profile": record.profile,
            "created_at": record.created_at, "features": record.model_dump(),
            "software_factory_commit": _factory_commit(record),
            "workspace_count": hosted[record.sandbox_id],
        })
    return listed
