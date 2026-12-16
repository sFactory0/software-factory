"""Adds Sandbox Features and workspace counts to the sandbox listing the Builder filters (ADR 0121)."""

from __future__ import annotations

from collections import Counter
from typing import Any

from sandbox.provenance import normalize_factory_commit
from sandbox.terminations import list_terminations, listing_entry
from sandbox.terminations._models import parse_iso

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
    app_name: str | None = None,
) -> list[dict[str, Any]]:
    """Returns the listing with `features` and `workspace_count` on every sandbox, plus sandboxes still booting.

    A booting sandbox has no Modal handle yet, so it is appended as a synthetic entry flagged `booting`.
    Recently stopped sandboxes are appended with their termination evidence.
    """
    records = {record.sandbox_id: record for record in store.list_sandbox_features()}
    terminations = {item.sandbox_id: item for item in list_terminations(store)}
    hosted: Counter[str] = Counter()
    for app in store.list_apps():
        hosted.update({app.sandbox_id, app.requested_sandbox_id} - {None})

    listed = []
    for sandbox in sandboxes:
        record = records.get(sandbox["id"])
        entry = {
            **sandbox,
            "backend": sandbox.get("backend", "modal"),
            "features": record.model_dump() if record else None,
            "software_factory_commit": _factory_commit(record, sandbox),
            "workspace_count": hosted[sandbox["id"]],
        }
        termination = terminations.get(sandbox["id"])
        if termination is not None and not sandbox.get("running", True):
            entry["termination"] = termination.model_dump()
        listed.append(entry)
    now = utc_now_iso()
    now_dt = parse_iso(now)
    for record in records.values():
        # Docker deletes the sandbox at its deadline, so an expired record is no longer running.
        expires_dt = parse_iso(record.expires_at) if record.backend == "docker" else None
        if expires_dt is not None and now_dt is not None and expires_dt <= now_dt:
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
    listed_ids = {row["id"] for row in listed}
    for termination in terminations.values():
        if termination.sandbox_id in listed_ids:
            continue
        if profile and profile != "all" and (termination.profile or None) != profile:
            continue
        if app_name and (termination.app_name or None) != app_name:
            continue
        listed.append(listing_entry(termination, workspace_count=hosted.get(termination.sandbox_id, 0)))
    return listed
