"""Modal Sandbox lifecycle facade: terminates Sandboxes and re-exports the lifecycle services at `sandbox.lifecycle`.

Listing lives in `sandbox._profile_listing`, ID lookup and probing in `sandbox._sandbox_lookup`, and connection metadata
in `sandbox._sandbox_metadata`. Callers keep importing from this module, so no import path changes.
"""

from __future__ import annotations

import logging
from typing import Any

from sandbox._profile_listing import (  # re-exported: callers import these from sandbox.lifecycle
    get_sandboxes,
    profile_listing_status,
    profile_scope,
)
from sandbox._sandbox_lookup import (  # re-exported: callers import these from sandbox.lifecycle
    lookup_sandbox,
    probe_sandbox_by_id,
)
from sandbox._sandbox_metadata import (  # re-exported: callers import these from sandbox.lifecycle
    _SANDBOX_METADATA_CACHE,
    clear_sandbox_metadata_cache,
    record_sandbox_connection_info,
    resolve_app_name,
    resolve_instance_name,
    resolve_sandbox_connection_info,
    update_sandbox_t3_pair_url,
)

logger = logging.getLogger(__name__)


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
        import modal

        from sandbox.modal_signins import settle_modal_termination

        providers = settle_modal_termination(sb, sandbox_id, profile=resolved_profile)
        clear_sandbox_metadata_cache(sandbox_id)
        from sandbox.t3_connect import cleanup_managed_sandbox
        cleanup_managed_sandbox(sandbox_id)
        try:
            exit_code = sb.poll()
        except modal.exception.NotFoundError:
            exit_code = None
        result = {
            "id": sandbox_id,
            "status": "terminated",
            "exit_code": exit_code,
            "profile": resolved_profile,
        }
        if providers.get("saved") or providers.get("held"):
            result["providers"] = providers
        return result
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
