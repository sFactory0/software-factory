"""Keep optional Connect linking separate from successful sandbox provisioning."""

from __future__ import annotations

import logging
from typing import Any, Callable

from sandbox.apps._store import get_default_store
from sandbox.profiles import get_active_profile_name

from ._models import now_iso
from ._service import request_cleanup, request_link, status

logger = logging.getLogger(__name__)


def auto_link_launch(response: Any, *, enabled: bool,
                     profile: str | None, log_cb: Callable[[str], None] | None = None,
                     backend: str = "modal") -> Any:
    """Enqueue only Sandboxes-section launches; Connect never rolls back a launch.

    A Docker Cloud sandbox has no Modal Profile, so its link is recorded without one.
    """
    if not enabled:
        return response
    try:
        store = get_default_store()
        if status(store)["status"] != "signed_in":
            return response
        link_profile = None if backend == "docker" else (profile or get_active_profile_name() or "default")
        response.t3_connect = request_link(
            store, response.sandbox_id, link_profile, True,
            name=response.sandbox_name,
        )
        if log_cb:
            log_cb("T3 Connect linking requested. The sandbox is ready to use.")
    except Exception:
        response.t3_connect = {
            "sandbox_id": response.sandbox_id, "profile": profile,
            "name": response.sandbox_name, "status": "error", "desired": True,
            "error_code": "enqueue_failed",
            "error": "The sandbox is running. Use its T3 Connect toggle to retry linking.",
            "updated_at": now_iso(),
        }
        if log_cb:
            log_cb("Sandbox ready; T3 Connect linking needs a retry from Sandboxes.")
    return response


def cleanup_managed_sandbox(sandbox_id: str) -> None:
    """Retain cleanup intent after termination without changing its successful result."""
    try:
        store = get_default_store()
        if any(link["sandbox_id"] == sandbox_id for link in status(store)["links"]):
            request_cleanup(store, sandbox_id)
    except Exception:
        # The reconciliation worker also checks confirmed sandbox termination,
        # so a transient state failure here does not abandon the registration.
        logger.warning("T3 Connect cleanup will be retried by reconciliation for %s.", sandbox_id)
