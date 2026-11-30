"""State authority transport: only named, serializable domain operations cross this seam."""

from typing import Callable

from ._store import FactoryStateStore

# No callback-based mutations cross the worker seam. The authority owns transitions.
READ_ONLY_STATE_OPERATIONS = frozenset({
    "list_issue_drafts", "get_issue_draft",
    "get_quota_state",
    "codex_profile_status_records",
    "claude_profile_status_records",
    "get_app", "list_apps", "list_apps_and_primes",
    "get_launch",
    "get_prime", "list_primes",
    "get_repo_catalog", "get_scratchpad_catalog", "get_factory_settings",
    "get_dashboard_deploy", "get_latest_dashboard_deploy",
    "get_docs_deploy", "get_latest_docs_deploy",
})

_OPERATIONS = READ_ONLY_STATE_OPERATIONS | frozenset({
    "create_issue_draft", "save_issue_draft", "apply_issue_improvement",
    "discard_issue_draft", "claim_issue_publication", "finish_issue_publication",
    "codex_profile_operation",
    "claude_profile_operation",
    "set_quota_enabled", "claim_quota_run", "finish_quota_run", "reserve_quota_ping", "record_quota_observation",
    "delete_app", "delete_apps_for_sandbox", "update_app_if_current_request",
    "create_app_and_launch", "record_launch_stage", "append_launch_logs",
    "claim_prime", "bind_prime_sandbox", "mark_prime_ready",
    "mark_prime_stopped", "release_prime_claim", "reserve_dev_port", "fail_launch_request",
    "save_repo_catalog", "save_scratchpad_catalog", "save_factory_settings",
    "record_scratchpad_commit", "cache_scratchpad_body", "delete_scratchpad_note_cache",
    "claim_launch_execution", "assert_request_active", "complete_launch_request",
    "create_dashboard_deploy", "update_dashboard_deploy",
    "create_docs_deploy", "update_docs_deploy",
})


def dispatch_state_operation(store: FactoryStateStore, operation: str, args: tuple, kwargs: dict):
    """Executes one whole transition inside the single authority, never in a worker."""
    if operation not in _OPERATIONS:
        raise ValueError(f"Unsupported factory state operation: {operation}")
    # Fail closed if the SQLite transaction or lock raises.
    with store._lock:
        return getattr(store, operation)(*args, **kwargs)


class FactoryStateClient:
    """Worker adapter for the same state interface, with no local cache or Volume mount.

    Modal serializes arguments/results, including the domain records. Keeping the
    transport adapter here makes it possible to verify the identical dispatch seam
    against a state authority in a separate OS process without cloud resources.
    """

    def __init__(self, send: Callable):
        self._send = send

    def __getattr__(self, operation: str):
        if operation not in _OPERATIONS:
            raise AttributeError(operation)
        return lambda *args, **kwargs: self._send(operation, args, kwargs)
